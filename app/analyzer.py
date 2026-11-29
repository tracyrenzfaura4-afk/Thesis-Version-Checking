import json
from typing import Any

import httpx

OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"
ANALYSIS_MODEL = "gemma4:e2b"
ANALYSIS_TIMEOUT = 180.0
ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {
            "type": "string",
            "description": "Document category, such as Court Order, Contract, Affidavit, Complaint, or Unknown.",
        },
        "case_date": {
            "type": "string",
            "description": "Exact case or document date explicitly present in the text, otherwise Not found in document.",
        },
        "case_or_reference_number": {
            "type": "string",
            "description": "Explicit docket, G.R., or OR reference number, otherwise Not found in document.",
        },
        "order_or_ruling": {
            "type": "string",
            "description": "Brief court order, dispositive ruling, or main legal directive, otherwise Not found in document.",
        },
        "summary": {
            "type": "string",
            "description": "Concise 3 to 5 sentence factual summary grounded strictly in the document.",
        },
    },
    "required": [
        "document_type",
        "case_date",
        "case_or_reference_number",
        "order_or_ruling",
        "summary",
    ],
    "additionalProperties": False,
}


async def analyze_document(full_text: str, filename: str) -> dict[str, str]:
    if len(full_text) > 12_000:
        selected_text = (
            f"{full_text[:12_000]}\n\n[Middle of document omitted]\n\n"
            f"{full_text[-3_000:]}"
        )
    else:
        selected_text = full_text[:12_000]

    payload = {
        "model": ANALYSIS_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Analyze the supplied legal document and return only the requested "
                    "structured fields. Ground every statement strictly in the supplied "
                    "text. Never guess or invent dates, numbers, case references, "
                    "rulings, or facts. For missing information use exactly "
                    '"Not found in document". Keep the summary concise and factual, '
                    "in 3 to 5 sentences."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Filename: {filename}\n\n"
                    "Analyze this document:\n"
                    f"{selected_text}"
                ),
            },
        ],
        "stream": False,
        "format": ANALYSIS_SCHEMA,
        "options": {"temperature": 0.1, "num_ctx": 8192},
    }

    async with httpx.AsyncClient(timeout=ANALYSIS_TIMEOUT) as client:
        response = await client.post(OLLAMA_CHAT_URL, json=payload)
        response.raise_for_status()
    result = response.json()
    content = result.get("message", {}).get("content", "")
    try:
        analysis = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("Ollama returned invalid structured document analysis.") from exc

    required_keys = ANALYSIS_SCHEMA["required"]
    if not isinstance(analysis, dict) or set(analysis) != set(required_keys):
        raise ValueError("Ollama returned incomplete structured document analysis.")
    if any(not isinstance(analysis[key], str) for key in required_keys):
        raise ValueError("Ollama returned invalid values in document analysis.")
    return analysis
