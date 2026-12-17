"""Public API for the website form: uvicorn api:app --port 8000"""
from __future__ import annotations

import hmac
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator
from urllib.parse import parse_qsl

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from core.config import BASE_DIR, settings, setup_logging
from core.schemas import WebEnquiry
from data.seed import bootstrap
from services import intake

log = logging.getLogger(__name__)
MAX_BYTES = 64 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    bootstrap()
    yield


app = FastAPI(title="Maharshi Enquiry API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                   allow_methods=["POST"], allow_headers=["Content-Type", "X-API-Key"])


def _parse(body: bytes, content_type: str) -> dict[str, Any]:
    """Accept JSON or a plain HTML form post. Unreadable input is kept as a message, not rejected."""
    text = body.decode("utf-8", "replace")
    if "form-urlencoded" in content_type:
        return dict(parse_qsl(text))
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"message": text}
    return data if isinstance(data, dict) else {"message": text}


@app.post("/api/enquiry", status_code=201, openapi_extra={
    "requestBody": {"required": True, "content": {"application/json": {"schema": WebEnquiry.model_json_schema()}}}})
async def create_enquiry(request: Request, background: BackgroundTasks) -> dict[str, Any]:
    """Save the enquiry, confirm it, then run the AI in the background. The retry queue covers a crash in between."""
    if settings.api_key and not hmac.compare_digest(request.headers.get("X-API-Key", "").encode(), settings.api_key.encode()):
        raise HTTPException(401, "Missing or wrong X-API-Key")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "The enquiry is too large")
    data = _parse(body, request.headers.get("content-type", ""))
    if not any(str(v or "").strip() for v in data.values()):
        raise HTTPException(422, "The enquiry is empty")
    if not any(str(data.get(k) or "").strip() for k in WebEnquiry.model_fields):
        data["message"] = json.dumps(data, ensure_ascii=False)  # unknown field names: keep them readable
    result = await run_in_threadpool(intake.capture_form, "api", data)
    if not result.duplicate:
        background.add_task(intake.process, result.raw_id)
    return {"status": "duplicate" if result.duplicate else "received", "reference": f"RAW-{result.raw_id}"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/form", include_in_schema=False)
def form() -> FileResponse:
    """Sample website form that posts to the API."""
    return FileResponse(BASE_DIR / "data" / "website_form.html")
