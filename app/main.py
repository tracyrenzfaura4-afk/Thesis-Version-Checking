import json
import uuid
from pathlib import Path
from typing import Any
from zipfile import BadZipFile

import httpx
import pymupdf as fitz
from docx.opc.exceptions import PackageNotFoundError
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.analyzer import analyze_document
from app.ingestion import inspect_and_chunk
from app.vector_store import (
    add_document_chunks,
    delete_document_chunks,
    list_indexed_documents,
    search_chunks,
)

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
MODEL_NAME = "gemma4:e2b"
MAX_UPLOAD_SIZE = 20 * 1024 * 1024

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = (PROJECT_ROOT / "static").resolve()
DATA_DIR = (PROJECT_ROOT / "data").resolve()
UPLOAD_DIR = (PROJECT_ROOT / "data" / "uploads").resolve()
RECORDS_FILE = (DATA_DIR / "document_records.json").resolve()

app = FastAPI(title="Local Legal Research Workspace")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class DocumentSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=10)


def sanitize_filename(filename: str | None) -> str:
    safe_name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("A valid filename is required.")
    if any(ord(character) < 32 or character in '<>:"|?*' for character in safe_name):
        raise ValueError("The filename contains unsupported characters.")
    if safe_name.split(".", 1)[0].upper() in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }:
        raise ValueError("The filename is reserved by the operating system.")
    if Path(safe_name).suffix.lower() not in {
        ".pdf", ".docx", ".png", ".jpg", ".jpeg"
    }:
        raise ValueError("Only PDF, DOCX, PNG, JPG, and JPEG documents are supported.")
    return safe_name


def load_document_records() -> dict[str, dict[str, Any]]:
    if not RECORDS_FILE.exists():
        return {}
    records = json.loads(RECORDS_FILE.read_text(encoding="utf-8"))
    if not isinstance(records, dict):
        raise ValueError("The saved document records file is not a JSON object.")
    return records


def save_document_records(records: dict[str, dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = DATA_DIR / f".document_records.{uuid.uuid4().hex}.tmp"
    try:
        temporary_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(RECORDS_FILE)
    finally:
        temporary_path.unlink(missing_ok=True)


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "mode": "local-only"}


@app.post("/chat")
async def chat(request: ChatRequest) -> dict[str, str]:
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Act as a local legal research assistant. Stay concise and factual, "
                    "and never invent citations."
                ),
            },
            {"role": "user", "content": request.message},
        ],
        "stream": False,
        "options": {"temperature": 0.2, "num_ctx": 8192},
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(OLLAMA_URL, json=payload)
            response.raise_for_status()
    except httpx.ConnectError as exc:
        raise HTTPException(
            status_code=503,
            detail="Ollama is unreachable on 127.0.0.1:11434.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=500,
            detail="The request to Ollama failed.",
        ) from exc

    result = response.json()
    reply = result.get("message", {}).get("content", "")
    return {"model": MODEL_NAME, "reply": reply}


@app.post("/documents/upload")
async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        filename = sanitize_filename(file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    temporary_path = UPLOAD_DIR / f".{uuid.uuid4().hex}{Path(filename).suffix.lower()}"
    saved_size = 0
    try:
        with temporary_path.open("wb") as saved_file:
            while content := await file.read(1024 * 1024):
                saved_size += len(content)
                if saved_size > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="Files must be 20 MB or smaller.",
                    )
                saved_file.write(content)

        inspection = await inspect_and_chunk(temporary_path, filename)
        if not inspection["chunks"]:
            raise ValueError("No readable text was found in this document.")
        chunk_count = await add_document_chunks(filename, inspection["chunks"])
        try:
            analysis = await analyze_document(inspection["extracted_text"], filename)
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        temporary_path.replace(UPLOAD_DIR / filename)
        records = load_document_records()
        record: dict[str, Any] = {
            "filename": filename,
            "content_mode": inspection["content_mode"],
            "chunk_count": chunk_count,
            "vision_pages_processed": inspection["vision_pages_processed"],
            "analysis": analysis,
        }
        if warning := inspection.get("warning"):
            record["warning"] = warning
        records[filename] = record
        save_document_records(records)
        return {
            "filename": filename,
            "chunk_count": chunk_count,
            "status": "indexed",
            "inspection": inspection,
            "analysis": analysis,
        }
    except (ValueError, fitz.FileDataError, PackageNotFoundError, BadZipFile) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "Could not read or analyze the document using local Ollama. "
                "Check that Ollama is running on 127.0.0.1:11434."
            ),
        ) from exc
    finally:
        await file.close()
        temporary_path.unlink(missing_ok=True)


@app.get("/documents")
async def get_documents() -> dict[str, list[dict[str, Any]]]:
    records = load_document_records()
    documents_by_name: dict[str, dict[str, Any]] = {
        str(document["filename"]): dict(document)
        for document in list_indexed_documents()
    }
    for filename, record in records.items():
        documents_by_name.setdefault(filename, {"filename": filename})
        documents_by_name[filename].update(record)
    return {
        "documents": sorted(
            documents_by_name.values(),
            key=lambda document: str(document["filename"]).casefold(),
        )
    }


@app.delete("/documents/{filename}")
async def remove_document(filename: str) -> dict[str, str | int]:
    try:
        safe_name = sanitize_filename(filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    file_path = (UPLOAD_DIR / safe_name).resolve()
    if file_path.parent != UPLOAD_DIR:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    records = load_document_records()
    chunk_count = delete_document_chunks(safe_name)
    file_exists = file_path.is_file()
    if file_exists:
        file_path.unlink()
    record_exists = safe_name in records
    if record_exists:
        del records[safe_name]
        save_document_records(records)
    if not chunk_count and not file_exists and not record_exists:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"filename": safe_name, "deleted_chunks": chunk_count}


@app.post("/documents/search")
async def document_search(
    request: DocumentSearchRequest,
) -> dict[str, list[dict[str, str | float]]]:
    try:
        matches = await search_chunks(request.query, request.top_k)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not create query embeddings. Check that Ollama is running locally.",
        ) from exc
    return {
        "results": [
            {
                "filename": match["metadata"]["filename"],
                "page_or_section": match["metadata"]["page_or_section"],
                "distance": match["distance"],
                "similarity": match["similarity"],
                "text_preview": match["text"][:400],
            }
            for match in matches
        ]
    }
