from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
MODEL_NAME = "gemma4:e2b"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = (PROJECT_ROOT / "static").resolve()

app = FastAPI(title="Local Legal Research Workspace")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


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
