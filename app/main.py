"""OjaSense AI - WhatsApp market assistant for Port Harcourt farmers and traders."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .ai import Brain
from .prices import PriceBook, parse_price_command

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="OjaSense AI")
book = PriceBook()
brain = Brain(book)


def agent_numbers() -> set[str]:
    raw = os.getenv("AGENT_NUMBERS", "")
    return {n.strip().replace("whatsapp:", "") for n in raw.split(",") if n.strip()}


async def handle_text(user_id: str, text: str) -> str:
    """Shared logic for WhatsApp and the web demo."""
    if text.strip().lower().startswith("price "):
        if user_id.replace("whatsapp:", "") not in agent_numbers():
            return "Only registered market agents can post prices. Ask me any price question instead."
        parsed = parse_price_command(text, book)
        if isinstance(parsed, str):
            return parsed
        if parsed:
            item, market, amount = parsed
            book.add_report(item, market, amount, reporter=user_id)
            return f"Saved: {book.items[item]['name']} at {market} = N{amount:,}. Thank you!"
    return await brain.reply(user_id, text)


# ---- Twilio WhatsApp webhook ---------------------------------------------
def twilio_signature_ok(request: Request, form: dict) -> bool:
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    if not (token and base):  # validation off until both are set
        return True
    url = base + request.url.path
    payload = url + "".join(k + form[k] for k in sorted(form))
    digest = hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, request.headers.get("X-Twilio-Signature", ""))


def twiml(message: str) -> Response:
    body = f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{escape(message)}</Message></Response>'
    return Response(content=body, media_type="application/xml")


@app.post("/whatsapp")
async def whatsapp(request: Request):
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not twilio_signature_ok(request, form):
        raise HTTPException(status_code=403, detail="Bad signature")

    user = form.get("From", "unknown")
    text = form.get("Body", "").strip()
    heard = ""

    if int(form.get("NumMedia", "0") or 0) > 0 and form.get("MediaContentType0", "").startswith("audio"):
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                r = await client.get(
                    form["MediaUrl0"],
                    auth=(os.getenv("TWILIO_ACCOUNT_SID", ""), os.getenv("TWILIO_AUTH_TOKEN", "")),
                )
                r.raise_for_status()
            text = await brain.transcribe(r.content, form["MediaContentType0"])
            heard = f'(I hear: "{text}")\n\n'
        except Exception:
            return twiml("Sorry, I no fit hear that voice note. Abeg try again or type am.")

    if not text:
        return twiml("Hello! I be OjaSense. Ask me price of garri, pepper, tomatoes, beans and more, or send voice note.")

    answer = await handle_text(user, text)
    return twiml(heard + answer)


# ---- Web demo (for judges without WhatsApp) -------------------------------
class ChatIn(BaseModel):
    session: str
    message: str


_hits: dict[str, list[float]] = defaultdict(list)


@app.post("/api/chat")
async def chat(body: ChatIn, request: Request):
    ip = request.client.host if request.client else "?"
    now = time.time()
    _hits[ip] = [t for t in _hits[ip] if now - t < 60]
    if len(_hits[ip]) >= 15:
        raise HTTPException(status_code=429, detail="Slow down small")
    _hits[ip].append(now)
    msg = body.message.strip()[:500]
    if not msg:
        raise HTTPException(status_code=400, detail="Empty message")
    return {"reply": await handle_text(f"web:{body.session[:40]}", msg)}


@app.get("/api/prices")
def prices():
    return {
        key: {
            "name": item["name"],
            "unit": item["unit"],
            "reference": item.get("reference"),
            "reports": book.latest_reports(key),
        }
        for key, item in book.items.items()
    }


@app.get("/")
def demo_page():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "ai": bool(os.getenv("LLM_API_KEY"))}
