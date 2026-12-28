"""
Website Chatbot Proxy
---------------------
A small web service that sits between the website's chat widget and Langflow.

Why it exists:
- The Langflow API key stays here, on the server. It never reaches the visitor's browser.
- It only ever runs ONE flow (the chatbot), so nobody can trigger the sync or other flows.
- It only accepts requests from the websites listed in ALLOWED_ORIGINS (CORS).
- It limits how many questions each visitor can send per minute (protects the API bill).
- It limits message length (stops huge, expensive inputs).

Run locally:
    uvicorn app:app --port 8000 --reload
"""

import os
import re
import time
import uuid
from collections import defaultdict, deque

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()  # reads settings from a .env file next to this script

# ---------- Settings (from .env) ----------
LANGFLOW_URL = os.getenv("LANGFLOW_URL", "http://localhost:7860").rstrip("/")
LANGFLOW_FLOW_ID = os.getenv("LANGFLOW_FLOW_ID", "")
LANGFLOW_API_KEY = os.getenv("LANGFLOW_API_KEY", "")
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "500"))
LANGFLOW_TIMEOUT_SECONDS = float(os.getenv("LANGFLOW_TIMEOUT_SECONDS", "120"))


if not LANGFLOW_FLOW_ID or not LANGFLOW_API_KEY:
    raise RuntimeError("Set LANGFLOW_FLOW_ID and LANGFLOW_API_KEY in the .env file.")

app = FastAPI(title="Website Chatbot Proxy", docs_url=None, redoc_url=None)

# CORS: browsers only let pages from these origins call us.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type"],
)


# ---------- Request / response shapes ----------
class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    answer: str
    session_id: str


# ---------- Rate limiting (simple, in memory) ----------
# For each visitor IP, remember the times of their recent requests.
_recent_requests: dict[str, deque] = defaultdict(deque)


def check_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    window = _recent_requests[client_ip]
    while window and now - window[0] > 60:  # forget requests older than 60 seconds
        window.popleft()
    if len(window) >= RATE_LIMIT_PER_MINUTE:
        raise HTTPException(status_code=429, detail="Too many messages. Please wait a minute and try again.")
    window.append(now)


def client_ip_of(request: Request) -> str:
    # Uvicorn fills request.client with the real visitor IP. It only trusts the X-Forwarded-For
    # header from addresses in --forwarded-allow-ips (default 127.0.0.1, i.e. an nginx on the same
    # machine), so visitors calling us directly cannot fake their IP to dodge the rate limit.
    return request.client.host if request.client else "unknown"


# ---------- Reading Langflow's answer ----------
def extract_answer(data: dict) -> str:
    """Langflow nests the chat text a few levels deep; this digs it out."""
    try:
        return data["outputs"][0]["outputs"][0]["results"]["message"]["text"]
    except (KeyError, IndexError, TypeError):
        pass
    # Fallback: search the response for the first message text.
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            message = item.get("message")
            if isinstance(message, dict) and isinstance(message.get("text"), str):
                return message["text"]
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    raise ValueError("No answer text found in Langflow's response.")


SESSION_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


# ---------- Endpoints ----------
@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    check_rate_limit(client_ip_of(request))

    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Please type a question.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise HTTPException(
            status_code=400, detail=f"Please keep your question under {MAX_MESSAGE_CHARS} characters."
        )

    session_id = body.session_id if body.session_id and SESSION_ID_RE.match(body.session_id) else str(uuid.uuid4())

    payload = {
        "input_value": message,
        "input_type": "chat",
        "output_type": "chat",
        "session_id": session_id,
    }
    try:
        async with httpx.AsyncClient(timeout=LANGFLOW_TIMEOUT_SECONDS) as client:
            response = await client.post(
                f"{LANGFLOW_URL}/api/v1/run/{LANGFLOW_FLOW_ID}",
                json=payload,
                headers={"x-api-key": LANGFLOW_API_KEY},
            )
        response.raise_for_status()
        answer = extract_answer(response.json())
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="The assistant took too long to answer. Please try again.")
    except (httpx.HTTPError, ValueError) as err:
        print(f"[proxy] Langflow error: {err!r}")  # visible in the server log, not to the visitor
        raise HTTPException(status_code=502, detail="The assistant is temporarily unavailable. Please try again later.")

    return ChatResponse(answer=answer, session_id=session_id)
