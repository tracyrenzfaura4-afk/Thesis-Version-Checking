from pathlib import Path
from typing import Any

import chromadb
import httpx
from chromadb.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHROMA_DIR = (PROJECT_ROOT / "data" / "chroma_db").resolve()
OLLAMA_EMBED_URL = "http://127.0.0.1:11434/api/embed"
EMBEDDING_MODEL = "embeddinggemma-2:270m"
BATCH_SIZE = 16

CHROMA_DIR.mkdir(parents=True, exist_ok=True)
_client = chromadb.PersistentClient(
    path=str(CHROMA_DIR),
    settings=Settings(anonymized_telemetry=False),
)
_collection = _client.get_or_create_collection(
    name="legal_documents",
    metadata={"hnsw:space": "cosine"},
)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    embeddings: list[list[float]] = []
    async with httpx.AsyncClient(timeout=180.0) as client:
        for start in range(0, len(texts), BATCH_SIZE):
            response = await client.post(
                OLLAMA_EMBED_URL,
                json={
                    "model": EMBEDDING_MODEL,
                    "input": texts[start : start + BATCH_SIZE],
                },
            )
            response.raise_for_status()
            result = response.json()
            batch_embeddings = result.get("embeddings")
            expected_count = min(BATCH_SIZE, len(texts) - start)
            if not isinstance(batch_embeddings, list) or len(batch_embeddings) != expected_count:
                raise ValueError("Ollama returned an invalid embedding response.")
            embeddings.extend(batch_embeddings)
    return embeddings


async def add_document_chunks(
    filename: str, chunks: list[dict[str, Any]]
) -> int:
    if not chunks:
        raise ValueError("No readable text was found in this document.")
    embeddings = await embed_texts([chunk["text"] for chunk in chunks])
    ids = [f"{filename}:{chunk['metadata']['chunk_index']}" for chunk in chunks]

    existing = _collection.get(where={"filename": filename}, include=["metadatas"])
    _collection.upsert(
        ids=ids,
        documents=[chunk["text"] for chunk in chunks],
        metadatas=[chunk["metadata"] for chunk in chunks],
        embeddings=embeddings,
    )
    stale_ids = set(existing["ids"]) - set(ids)
    if stale_ids:
        _collection.delete(ids=list(stale_ids))
    return len(chunks)


def list_indexed_documents() -> list[dict[str, str | int]]:
    indexed = _collection.get(include=["metadatas"])
    counts: dict[str, int] = {}
    for metadata in indexed["metadatas"] or []:
        if metadata:
            filename = str(metadata["filename"])
            counts[filename] = counts.get(filename, 0) + 1
    return [
        {"filename": filename, "chunk_count": counts[filename]}
        for filename in sorted(counts, key=str.casefold)
    ]


def delete_document_chunks(filename: str) -> int:
    existing = _collection.get(
        where={"filename": filename},
        include=["metadatas"],
    )
    count = len(existing["ids"])
    if count:
        _collection.delete(where={"filename": filename})
    return count


async def search_chunks(query: str, top_k: int) -> list[dict[str, Any]]:
    query_embedding = (await embed_texts([query]))[0]
    matches = _collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )
    results: list[dict[str, Any]] = []
    documents = matches["documents"] or [[]]
    metadatas = matches["metadatas"] or [[]]
    distances = matches["distances"] or [[]]
    for text, metadata, distance in zip(documents[0], metadatas[0], distances[0]):
        if metadata is not None and distance is not None:
            results.append(
                {
                    "text": text or "",
                    "metadata": metadata,
                    "distance": float(distance),
                    "similarity": 1.0 - float(distance),
                }
            )
    return results
