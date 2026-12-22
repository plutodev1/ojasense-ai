"""OjaSense AI - Telegram/WhatsApp market assistant for Port Harcourt farmers and traders."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .agents import Agents, is_admin
from .ai import Brain
from .prices import PriceBook, parse_price_command

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="OjaSense AI")
book = PriceBook()
brain = Brain(book)
agents = Agents(book)
book.stall_lookup = agents.stalls_for


def _agent_key(value: str) -> str:
    """Normalise an agent id: case, spaces, '@', 'whatsapp:' and 'tg:' prefixes don't matter."""
    v = value.strip().lower().replace("whatsapp:", "").replace("tg:", "").lstrip("@").replace(" ", "")
    return v


def agent_numbers() -> set[str]:
    raw = os.getenv("AGENT_NUMBERS", "")
    return {_agent_key(n) for n in raw.split(",") if n.strip()}


def is_agent(user_id: str) -> bool:
    ids = {_agent_key(part) for part in user_id.split("|")}
    if ids & agent_numbers():
        return True
    try:
        return agents.get(user_id) is not None  # joined with an invite code
    except Exception:
        return False


def channel_of(user_id: str) -> str:
    if user_id.startswith("web:"):
        return "web"
    if user_id.startswith("whatsapp:") or user_id.startswith("+"):
        return "whatsapp"
    return "telegram"


def user_hash(user_id: str) -> str:
    """Anonymous, stable id per user, so we can count people without storing who they are."""
    key = user_id.split("|")[-1]  # Telegram: numeric id, stable even if the username changes
    salt = os.getenv("STATS_SALT", "ojasense")
    return hashlib.sha256(f"{salt}:{key}".encode()).hexdigest()[:16]


async def handle_text(user_id: str, text: str, voice: bool = False) -> str:
    """Shared logic for Telegram, WhatsApp and the web demo, plus anonymous usage tracking."""
    reply, kind = await _respond(user_id, text)
    items = book.find_items(text) if text else []
    book.log_event(channel_of(user_id), user_hash(user_id), "voice" if voice and kind == "question" else kind,
                   items[0] if items else None)
    return reply


async def _respond(user_id: str, text: str) -> tuple[str, str]:
    if text.strip().lower().lstrip("/") == "whoami":
        shown = user_id.split("|")[0]
        return f"Your agent ID: {shown}\nAgent status: {'YES ✅' if is_agent(user_id) else 'not yet'}", "whoami"
    agent_reply = agent_command(user_id, text.strip())
    if agent_reply is not None:
        return agent_reply
    reply = handle_command(text.strip())
    if reply is not None:
        brain.remember(user_id, text, reply)  # so follow-ups like "in Mile 1" have context
        return reply, "command"
    force = text.strip().endswith("!")
    if force:
        text = text.strip().rstrip("!").strip()
    last = text.strip().split()[-1].replace(",", "").lstrip("N₦") if text.strip() else ""
    words = text.strip().split()
    looks_like_post = (len(words) >= 4 and words[0].lower() == "price" and last.isdigit()
                       and words[1].lower() not in ("of", "for", "in", "at"))
    if looks_like_post:
        if not is_agent(user_id):
            return ("Only registered market agents can post prices. Ask me any price question instead.\n"
                    "Market trader or student? Get an agent code from Favour, then send: JOIN OJA-XXXXX"), "blocked_post"
        parsed = parse_price_command(text, book)
        if isinstance(parsed, str):
            return parsed, "agent_post_error"
        if parsed:
            item, market, amount = parsed
            ref = book.items[item].get("reference")
            if not force and book.is_outlier(item, amount):
                return (f"N{amount:,} for {book.items[item]['name']} looks far from normal "
                        f"(about N{ref['low']:,}-N{ref['high']:,} per {book.items[item]['unit']}). "
                        f"If it's correct, send it again with ! at the end: PRICE {text.split(None, 1)[1]}!"), "agent_post_check"
            book.add_report(item, market, amount, reporter=user_id)
            return f"Saved: {book.items[item]['name']} at {market} = N{amount:,}. Thank you!", "agent_post"
    return await brain.reply(user_id, text), "question"


WELCOME = (
    "Hello! I be OjaSense 🧺\n"
    "Ask me price of garri, rice, beans, pepper, tomatoes, palm oil and more, "
    "in Pidgin or English, by text or voice note.\n\n"
    "Commands:\n"
    "prices - today's price board\n"
    "prices garri - one item, all markets\n"
    "markets - markets we track\n"
    "markets Mile 1 - live prices at one market\n"
    "compare garri - every market side by side, cheapest first\n"
    "compare - price pool: cheapest market for everything\n"
    "help - how to use OjaSense\n"
    "(On Telegram you can also tap Menu.)\n\n"
    "Market trader? Post your prices and OjaSense sends buyers to your stall. Got an agent code? Send: JOIN OJA-XXXXX"
)


def agent_command(user_id: str, text: str) -> tuple[str, str] | None:
    """Agent sign-up, stall listing, stats, leaderboard, invite links and admin codes."""
    words = text.split()
    if not words:
        return None
    first = words[0].lower().lstrip("/").split("@")[0]
    rest = text[len(words[0]):].strip()
    if first == "start" and rest:  # t.me/OjaSenseBot?start=CHOBA123 (an agent's invite link)
        try:
            agents.record_referral(rest.split()[0], user_hash(user_id), user_id)
        except Exception:
            pass
        return WELCOME, "referral"
    if first == "join" and len(words) == 2 and words[1].upper().startswith("OJA-"):
        username = user_id.split("|")[0] if "|" in user_id else ""
        return agents.join(user_id, username, words[1]), "agent_join"
    if first == "stall":
        return agents.set_stall(user_id, rest), "agent_stall"
    if first in ("mystats", "stats", "myweek"):
        return agents.mystats(user_id), "agent_stats"
    if first in ("leaderboard", "top"):
        return agents.leaderboard(), "leaderboard"
    if first == "newcode" and is_admin(user_id):
        kind = "student" if words[1:2] and words[1].lower().startswith("stud") else "trader"
        market = book.find_market(" ".join(words[2:]) if len(words) > 2 else "")
        n = int(words[-1]) if words[-1].isdigit() and len(words) > 1 else 1
        codes = [agents.new_invite(kind, market) for _ in range(max(1, min(n, 20)))]
        return (f"New {kind} code{'s' if len(codes) > 1 else ''}{' for ' + market if market else ''} (one person each):\n"
                + "\n".join(codes) + "\n\nThey send: JOIN " + codes[0]), "admin"
    if first == "agents" and is_admin(user_id):
        return agents.admin_list(), "admin"
    return None


def handle_command(text: str) -> str | None:
    """Slash commands. Returns None when the text is not a known command."""
    words = text.split()
    first = words[0].lower() if words else ""
    # Natural questions ("price of yam in Choba", "prices for garri at Mile 1") go to the AI,
    # which understands the market and remembers the conversation.
    filler = {"of", "in", "for", "at", "for", "how", "much", "be", "dey", "na", "the", "today", "now"}
    if not text.startswith("/") and any(w.lower().strip("?.,!") in filler for w in words[1:]):
        return None
    singular = {"price": "prices", "market": "markets"}
    # "price" alone or "price garri" (no amount) is a question; "PRICE garri Mile 1 26000" stays an agent post
    if not text.startswith("/") and first in singular and not (words[-1].replace(",", "").rstrip("!").isdigit()):
        text = "/" + singular[first] + text[len(words[0]):]
    elif not text.startswith("/") and first in ("prices", "markets", "help", "menu", "start", "hi", "hello",
                                                  "compare", "cheapest", "pool"):
        text = "/" + text  # chat users rarely type slashes
    if not text.startswith("/"):
        return None
    head, _, arg = text.partition(" ")
    cmd = head.split("@")[0].lower()  # "/prices@OjaSenseBot" -> "/prices"
    cmd = {"/price": "/prices", "/market": "/markets", "/cheapest": "/compare"}.get(cmd, cmd)
    arg = arg.strip()
    if cmd in ("/start", "/help", "/menu", "/hi", "/hello"):
        return WELCOME
    if cmd == "/compare":
        if not arg:
            return book.pool()
        keys = book.find_items(arg)
        if not keys:
            return "I no know that item yet. Try: compare garri, compare pepper, compare rice"
        return "\n\n".join(book.compare(k) for k in keys)
    if cmd == "/pool":
        return book.pool()
    if cmd == "/prices":
        if arg:
            keys = book.find_items(arg)
            if not keys:
                return "I no know that item yet. Try: " + ", ".join(i["name"] for i in list(book.items.values())[:8])
            return "\n\n".join(book.item_summary(k) for k in keys)
        lines = [book.board_line(k) for k in book.items]
        return ("📊 OjaSense price board\n\n" + "\n".join(lines) +
                "\n\nLive = reported today by PH market agents. Reference = recent wholesale range."
                "\nFor one item: /prices garri")
    if cmd == "/markets":
        if arg:
            market = book.find_market(arg)
            if not market:
                return "Market not recognised. We track: " + ", ".join(book.markets)
            lines = book.market_board(market)
            if not lines:
                return f"No live reports from {market} in the last 2 weeks yet. Try /prices for reference prices."
            return f"📍 Live prices at {market}\n\n" + "\n".join(lines)
        return ("📍 Markets we track in Port Harcourt:\n" + "\n".join("• " + m for m in book.markets) +
                "\n\nFor one market: /markets Mile 1")
    return None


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
    message = message[:1590]  # WhatsApp via Twilio caps a message at 1600 characters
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

    if not text and heard:
        return twiml("I no hear am well 🙏 Abeg talk again small slow, or type am.")
    if not text:
        return twiml("Hello! I be OjaSense. Ask me price of garri, pepper, tomatoes, beans and more, or send voice note.")

    answer = await handle_text(user, text)
    return twiml(heard + answer)


# ---- Meta WhatsApp Cloud API webhook --------------------------------------
GRAPH = "https://graph.facebook.com/" + os.getenv("GRAPH_VERSION", "v27.0")
_seen_ids: list[str] = []


@app.get("/meta/webhook")
def meta_verify(request: Request):
    q = request.query_params
    token = os.getenv("WA_VERIFY_TOKEN", "")
    if q.get("hub.mode") == "subscribe" and token and q.get("hub.verify_token") == token:
        return Response(content=q.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(status_code=403, detail="Verification failed")


def meta_signature_ok(raw: bytes, header: str) -> bool:
    secret = os.getenv("WA_APP_SECRET", "")
    if not secret:  # validation off until the app secret is set
        return True
    expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")


async def meta_send(to: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(
            f"{GRAPH}/{os.getenv('WA_PHONE_NUMBER_ID', '')}/messages",
            headers={"Authorization": f"Bearer {os.getenv('WA_TOKEN', '')}"},
            json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text[:4000]}},
        )


async def meta_download(media_id: str) -> tuple[bytes, str]:
    auth = {"Authorization": f"Bearer {os.getenv('WA_TOKEN', '')}"}
    async with httpx.AsyncClient(timeout=20) as client:
        meta = (await client.get(f"{GRAPH}/{media_id}", headers=auth)).json()
        r = await client.get(meta["url"], headers=auth)
        r.raise_for_status()
        return r.content, meta.get("mime_type", "audio/ogg").split(";")[0]


@app.post("/meta/webhook")
async def meta_incoming(request: Request):
    raw = await request.body()
    if not meta_signature_ok(raw, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=403, detail="Bad signature")
    try:
        msg = (await request.json())["entry"][0]["changes"][0]["value"]["messages"][0]
    except (KeyError, IndexError, ValueError):
        return {"ok": True}  # status updates etc.
    if msg.get("id") in _seen_ids:  # Meta retries; don't answer twice
        return {"ok": True}
    _seen_ids.append(msg.get("id"))
    del _seen_ids[:-200]

    user, kind, heard = msg.get("from", ""), msg.get("type"), ""
    if kind == "text":
        text = msg["text"]["body"].strip()
    elif kind == "audio":
        try:
            audio, mime = await meta_download(msg["audio"]["id"])
            text = await brain.transcribe(audio, mime)
            heard = f'(I hear: "{text}")\n\n'
        except Exception:
            await meta_send(user, "Sorry, I no fit hear that voice note. Abeg try again or type am.")
            return {"ok": True}
    else:
        await meta_send(user, "Send me text or voice note. Ask me price of garri, pepper, tomatoes and more.")
        return {"ok": True}

    answer = await handle_text("+" + user.lstrip("+"), text) if text else "Hello! I be OjaSense."
    await meta_send(user, heard + answer)
    return {"ok": True}


# ---- Telegram bot ----------------------------------------------------------
def tg_api(method: str) -> str:
    return f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN', '')}/{method}"


def tg_secret() -> str:
    # Derived from the bot token so no extra setting is needed.
    return hashlib.sha256(("ojasense:" + os.getenv("TELEGRAM_BOT_TOKEN", "")).encode()).hexdigest()[:32]


async def tg_send(chat_id: int, text: str) -> None:
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(tg_api("sendMessage"), json={"chat_id": chat_id, "text": text[:4000]})


TG_COMMANDS = [
    {"command": "prices", "description": "Today's price board (or /prices garri)"},
    {"command": "markets", "description": "Markets we track (or /markets Mile 1)"},
    {"command": "compare", "description": "Cheapest market for everything (or /compare garri)"},
    {"command": "mystats", "description": "Agents: your prices, buyers brought and invite link"},
    {"command": "leaderboard", "description": "Top market agents this week"},
    {"command": "help", "description": "How to use OjaSense"},
]
TG_ABOUT = "Daily food prices from Port Harcourt markets. Ask in Pidgin or English, by text or voice note."
TG_DESCRIPTION = (
    "I be OjaSense 🧺 Ask me the price of garri, rice, pepper, tomatoes and more at Mile 1, Oil Mill, "
    "Rumuokoro, Creek Road and Choba. I go also tell you where to sell and how to store your produce so e no spoil."
)


@app.get("/telegram/setup")
async def tg_setup(request: Request):
    """Open once in a browser after setting TELEGRAM_BOT_TOKEN: points Telegram at this app."""
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        raise HTTPException(status_code=400, detail="Set TELEGRAM_BOT_TOKEN in Vercel first, then redeploy.")
    url = str(request.base_url).replace("http://", "https://").rstrip("/") + "/telegram/webhook"
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(tg_api("setWebhook"), json={"url": url, "secret_token": tg_secret()})
        # Menu, profile text and description, so nothing has to be typed into BotFather.
        await client.post(tg_api("setMyCommands"), json={"commands": TG_COMMANDS})
        await client.post(tg_api("setMyShortDescription"), json={"short_description": TG_ABOUT})
        await client.post(tg_api("setMyDescription"), json={"description": TG_DESCRIPTION})
    ok = r.json().get("ok")
    return {"ok": ok, "webhook": url, "next": "Open your bot in Telegram and send a message." if ok else r.json()}


@app.post("/telegram/webhook")
async def tg_incoming(request: Request):
    if not hmac.compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), tg_secret()):
        raise HTTPException(status_code=403, detail="Bad secret")
    msg = (await request.json()).get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id:
        return {"ok": True}
    text, heard = (msg.get("text") or "").strip(), ""
    voice = msg.get("voice") or msg.get("audio")
    if voice:
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                path = (await client.get(tg_api("getFile"), params={"file_id": voice["file_id"]})).json()["result"]["file_path"]
                r = await client.get(f"https://api.telegram.org/file/bot{os.getenv('TELEGRAM_BOT_TOKEN', '')}/{path}")
                r.raise_for_status()
            text = await brain.transcribe(r.content, voice.get("mime_type", "audio/ogg"))
            heard = f'(I hear: "{text}")\n\n'
        except Exception:
            await tg_send(chat_id, "Sorry, I no fit hear that voice note. Abeg try again or type am.")
            return {"ok": True}
    if not text:
        await tg_send(chat_id, "I no hear am well 🙏 Abeg talk again small slow, or type am. Example: How much be garri for Mile 1?" if voice else WELCOME)
        return {"ok": True}
    sender = msg.get("from") or {}
    username = sender.get("username") or ""
    user = "|".join(x for x in (username, str(sender.get("id") or chat_id)) if x)
    if text.split("@")[0].strip().lower() == "/whoami":
        await tg_send(chat_id, f"Your agent ID: tg:{username or sender.get('id') or chat_id}\n"
                               f"Agent status: {'YES ✅' if is_agent(user) else 'not yet'}")
        book.log_event("telegram", user_hash(user), "whoami")
        return {"ok": True}
    await tg_send(chat_id, heard + await handle_text(user, text, voice=bool(voice)))
    return {"ok": True}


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


@app.get("/stats")
def stats(days: int = 30):
    """Anonymous usage totals. No message text, names or numbers are stored."""
    days = max(1, min(days, 365))
    events = book.events_since(time.time() - days * 86400)
    by = lambda key: dict(sorted(((k, sum(1 for e in events if e[key] == k)) for k in {e[key] for e in events}),
                                 key=lambda kv: -kv[1]))
    per_day: dict[str, int] = {}
    users_per_day: dict[str, set] = {}
    for e in events:
        d = time.strftime("%Y-%m-%d", time.gmtime(e["ts"] + 3600))  # WAT
        per_day[d] = per_day.get(d, 0) + 1
        users_per_day.setdefault(d, set()).add(e["user_hash"])
    items = [e["item"] for e in events if e["item"]]
    top_items = sorted(((book.items[i]["name"] if i in book.items else i, items.count(i)) for i in set(items)),
                       key=lambda kv: -kv[1])[:10]
    return {
        "period_days": days,
        "messages": len(events),
        "unique_users": len({e["user_hash"] for e in events}),
        "by_channel": by("channel"),
        "by_kind": by("kind"),
        "top_items": dict(top_items),
        "daily": {d: {"messages": per_day[d], "users": len(users_per_day[d])} for d in sorted(per_day)},
        "storage": "supabase" if book.supabase else "sqlite",
    }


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


@app.get("/api/channels")
def channels():
    """Public bot links for the website. Set in Vercel; nothing secret here."""
    number = "".join(ch for ch in os.getenv("WHATSAPP_NUMBER", "") if ch.isdigit())
    return {
        "telegram": os.getenv("TELEGRAM_BOT_USERNAME", "OjaSenseBot"),
        "whatsapp_number": number,
        "whatsapp_join": os.getenv("WHATSAPP_JOIN_CODE", "").strip(),
    }


@app.get("/")
def home_page():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/logo.png")
def logo():
    return FileResponse(ROOT / "static" / "logo.png", media_type="image/png")


@app.get("/health")
def health():
    return {
        "ok": True,
        "ai": bool(os.getenv("LLM_API_KEY")),
        "telegram": bool(os.getenv("TELEGRAM_BOT_TOKEN")),
        "whatsapp_twilio": bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN")),
        "storage": "supabase" if book.supabase else "sqlite",
    }


@app.get("/health/ai")
async def health_ai():
    """Makes one tiny AI call and reports why it fails. Never shows the key."""
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key:
        return {"ok": False, "problem": "LLM_API_KEY is not set"}
    base = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1").strip()
    model = os.getenv("LLM_MODEL", "openai/gpt-oss-120b").strip()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                                  json={"model": model, "messages": [{"role": "user", "content": "Say ok"}], "max_tokens": 5})
    except httpx.HTTPError as e:
        return {"ok": False, "problem": f"Could not reach {base}: {type(e).__name__}"}
    if r.status_code == 200:
        return {"ok": True, "model": model}
    try:
        detail = r.json().get("error", {}).get("message", "")[:200]
    except ValueError:
        detail = r.text[:200]
    return {"ok": False, "status": r.status_code, "problem": detail,
            "key_looks_like_groq": key.startswith("gsk_"), "key_length": len(key)}



@app.get("/health/db")
def health_db():
    """Checks the Supabase connection and says which kind of key is set. Never shows the key."""
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
    if not (url and key):
        return {"ok": False, "problem": "SUPABASE_URL or SUPABASE_SERVICE_KEY is not set"}
    kind = "unknown"
    if key.startswith("sb_secret_"):
        kind = "secret (correct)"
    elif key.startswith("sb_publishable_"):
        kind = "publishable (WRONG: use the secret key)"
    elif key.startswith("eyJ"):
        try:
            part = key.split(".")[1]
            role = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("role")
        except Exception:
            role = "?"
        kind = f"legacy JWT, role={role}" + (" (correct)" if role == "service_role" else " (WRONG: use service_role)")
    headers = {"apikey": key}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    try:
        r = httpx.get(f"{url}/rest/v1/reports", params={"select": "id", "limit": "1"}, headers=headers, timeout=10)
    except httpx.HTTPError as e:
        return {"ok": False, "key_type": kind, "problem": f"Could not reach {url}: {type(e).__name__}"}
    return {"ok": r.status_code == 200, "key_type": kind, "status": r.status_code,
            "url_host": url.split("//")[-1], "problem": None if r.status_code == 200 else r.text[:200]}
