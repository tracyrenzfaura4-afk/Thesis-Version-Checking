import base64
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import httpx
import pymupdf as fitz
from docx import Document

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
VISION_MODEL = "gemma4:e2b"
VISION_PAGE_LIMIT = 5
VISION_TIMEOUT = 180.0
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}


async def transcribe_image_with_gemma(image_bytes: bytes) -> str:
    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "model": VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Transcribe all visible text accurately. Preserve wording and "
                    "numbers as shown, and briefly describe any stamps, signatures, "
                    "or tables. Do not infer text that is not visible."
                ),
                "images": [encoded_image],
            }
        ],
        "stream": False,
        "options": {"temperature": 0.1},
    }
    async with httpx.AsyncClient(timeout=VISION_TIMEOUT) as client:
        response = await client.post(OLLAMA_CHAT_URL, json=payload)
        response.raise_for_status()
    result = response.json()
    return str(result.get("message", {}).get("content", "")).strip()


def _split_text(
    text: str, chunk_size: int = 800, overlap: int = 150
) -> list[tuple[str, int, int]]:
    source = text.strip()
    cursor = 0
    chunks: list[tuple[str, int, int]] = []
    while cursor < len(source):
        remaining = source[cursor:]
        if len(remaining) <= chunk_size:
            chunks.append((remaining, cursor, len(source)))
            break

        split_at = chunk_size
        boundary = max(chunk_size // 2, chunk_size - 120)
        candidates = [
            remaining.rfind("\n\n", boundary, chunk_size),
            remaining.rfind("\n", boundary, chunk_size),
            remaining.rfind(". ", boundary, chunk_size),
            remaining.rfind("? ", boundary, chunk_size),
            remaining.rfind("! ", boundary, chunk_size),
            remaining.rfind(" ", boundary, chunk_size),
        ]
        valid = [index for index in candidates if index > boundary]
        if valid:
            split_at = max(valid)

        raw_chunk = remaining[:split_at]
        chunk = raw_chunk.strip()
        if chunk:
            start = cursor + len(raw_chunk) - len(raw_chunk.lstrip())
            chunks.append((chunk, start, start + len(chunk)))
        cursor += max(split_at - overlap, 1)
    return chunks


def _add_chunks(
    chunks: list[dict[str, Any]],
    text: str,
    filename: str,
    file_type: str,
    page_or_section: str,
    source_type: str,
) -> None:
    for chunk_text, _, _ in _split_text(text):
        chunks.append(
            {
                "text": chunk_text,
                "metadata": {
                    "filename": filename,
                    "file_type": file_type,
                    "page_or_section": page_or_section,
                    "source_type": source_type,
                    "chunk_index": len(chunks),
                },
            }
        )


async def inspect_and_chunk(file_path: Path, filename: str) -> dict[str, Any]:
    suffix = file_path.suffix.lower()
    if suffix not in {".pdf", ".docx", *IMAGE_EXTENSIONS}:
        raise ValueError("Only PDF, DOCX, PNG, JPG, and JPEG documents are supported.")

    chunks: list[dict[str, Any]] = []
    text_parts: list[str] = []
    has_selectable_text = False
    has_image_content = False
    vision_pages_processed = 0
    skipped_vision_pages = 0

    if suffix == ".pdf":
        file_type = "pdf"
        with fitz.open(file_path) as document:
            for page_number, page in enumerate(document, start=1):
                selectable_text = page.get_text("text").strip()
                if selectable_text:
                    has_selectable_text = True
                    text_parts.append(
                        f"[Page {page_number} selectable text]\n{selectable_text}"
                    )
                    _add_chunks(
                        chunks,
                        selectable_text,
                        filename,
                        file_type,
                        f"page {page_number}",
                        "text",
                    )

                has_embedded_images = bool(page.get_images(full=True))
                needs_vision = len(selectable_text) < 40 or has_embedded_images
                if not needs_vision:
                    continue
                has_image_content = True
                if vision_pages_processed >= VISION_PAGE_LIMIT:
                    skipped_vision_pages += 1
                    continue

                pixmap = page.get_pixmap(
                    matrix=fitz.Matrix(150 / 72, 150 / 72),
                    alpha=False,
                )
                vision_text = await transcribe_image_with_gemma(
                    pixmap.tobytes("png")
                )
                vision_pages_processed += 1
                if vision_text:
                    text_parts.append(f"[Page {page_number} vision transcription]\n{vision_text}")
                    _add_chunks(
                        chunks,
                        vision_text,
                        filename,
                        file_type,
                        f"page {page_number}",
                        "vision",
                    )

    elif suffix == ".docx":
        file_type = "docx"
        document = Document(str(file_path))
        sections: list[list[tuple[int, str]]] = [[]]
        paragraph_number = 0
        for paragraph in document.paragraphs:
            paragraph_text = paragraph.text.strip()
            if not paragraph_text:
                continue
            paragraph_number += 1
            style_name = paragraph.style.name.lower() if paragraph.style else ""
            if style_name.startswith("heading") and sections[-1]:
                sections.append([])
            sections[-1].append((paragraph_number, paragraph_text))

        for section_number, paragraphs in enumerate(sections, start=1):
            if not paragraphs:
                continue
            section_text = "\n\n".join(text for _, text in paragraphs)
            paragraph_spans: list[tuple[int, int, int]] = []
            offset = 0
            for number, paragraph_text in paragraphs:
                paragraph_spans.append(
                    (offset, offset + len(paragraph_text), number)
                )
                offset += len(paragraph_text) + 2
            text_parts.append(f"[Section {section_number}]\n{section_text}")
            has_selectable_text = True
            for chunk_text, start, end in _split_text(section_text):
                included_paragraphs = [
                    number
                    for paragraph_start, paragraph_end, number in paragraph_spans
                    if paragraph_start < end and paragraph_end > start
                ]
                first_paragraph = min(included_paragraphs)
                last_paragraph = max(included_paragraphs)
                paragraph_location = (
                    f"paragraph {first_paragraph}"
                    if first_paragraph == last_paragraph
                    else f"paragraphs {first_paragraph}-{last_paragraph}"
                )
                chunks.append(
                    {
                        "text": chunk_text,
                        "metadata": {
                            "filename": filename,
                            "file_type": file_type,
                            "page_or_section": (
                                f"section {section_number}, {paragraph_location}"
                            ),
                            "source_type": "text",
                            "chunk_index": len(chunks),
                        },
                    }
                )

        with ZipFile(file_path) as archive:
            media_names = sorted(
                name
                for name in archive.namelist()
                if name.startswith("word/media/")
                and Path(name).suffix.lower() in IMAGE_EXTENSIONS
            )
            has_image_content = bool(media_names)
            for image_number, media_name in enumerate(
                media_names[:VISION_PAGE_LIMIT], start=1
            ):
                image_text = await transcribe_image_with_gemma(
                    archive.read(media_name)
                )
                vision_pages_processed += 1
                if image_text:
                    label = f"Embedded Image {image_number}"
                    text_parts.append(f"[{label}]\n{image_text}")
                    _add_chunks(
                        chunks,
                        image_text,
                        filename,
                        file_type,
                        label,
                        "vision",
                    )
            skipped_vision_pages = max(0, len(media_names) - VISION_PAGE_LIMIT)

    else:
        file_type = suffix[1:]
        has_image_content = True
        image_text = await transcribe_image_with_gemma(file_path.read_bytes())
        vision_pages_processed = 1
        if image_text:
            text_parts.append(f"[Image vision transcription]\n{image_text}")
            _add_chunks(
                chunks,
                image_text,
                filename,
                file_type,
                "image",
                "vision",
            )

    if has_selectable_text and has_image_content:
        content_mode = "mixed-text-and-image"
    elif has_image_content:
        content_mode = "image-only"
    else:
        content_mode = "text-only"

    warning = None
    if skipped_vision_pages:
        warning = (
            f"Vision processing was limited to {VISION_PAGE_LIMIT} pages/images; "
            f"{skipped_vision_pages} additional image page(s) were skipped."
        )

    result: dict[str, Any] = {
        "content_mode": content_mode,
        "extracted_text": "\n\n".join(text_parts),
        "chunks": chunks,
        "vision_pages_processed": vision_pages_processed,
    }
    if warning:
        result["warning"] = warning
    return result
