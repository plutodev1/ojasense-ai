"""Speech-to-text and the reply brain. Works with any OpenAI-compatible API
(Groq by default; io.intelligence or OpenAI by changing the env vars)."""
from __future__ import annotations

import os

import httpx

from .prices import PriceBook

# Vocabulary hint for speech-to-text: Pidgin phrases, crops and Port Harcourt markets.
STT_PROMPT = (
    "Nigerian Pidgin English. How much be garri for Mile 1? Wetin be the price of pepper for Choba? "
    "Tomatoes, palm oil, beans, oloyin, yam, cassava, plantain, crayfish. Markets: Mile 1, Oil Mill, "
    "Rumuokoro, Creek Road, Choba, Port Harcourt. Abeg, wetin, dey, na, am."
)

SYSTEM_PROMPT = """You are OjaSense, a market assistant for smallholder farmers and market traders in Port Harcourt, Rivers State, Nigeria.

Rules:
- Reply in the SAME language style as the user: Nigerian Pidgin if they write/speak Pidgin, English if English.
- Keep replies short for chat: max 80 words, plain text, no markdown, no tables.
- The city is always spelled Port Harcourt (or PH). Never write "Port Harbor".
- Use ONLY the price data below. Never invent prices. If a market has no report, say so.
- Live market reports (with a market name) are more reliable than the reference range. Each reference range names its source: a Port Harcourt survey or Lagos wholesale markets. If it is Lagos, tell the user PH prices can differ.
- When several markets have live prices: a SELLER (farmer, trader with goods) should go where the price is HIGHEST; a BUYER should go where it is CHEAPEST. Work out which they are and name that market and the difference in naira.
- When the user asks where/when to sell: compare markets with reports, name the highest, and mention the season note if relevant.
- When produce can spoil, add one practical storage tip.
- If the question is not about farming, food prices, selling or storage, politely say you only help with market prices and produce.

PRICE DATA:
{context}
"""


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


class Brain:
    def __init__(self, book: PriceBook):
        self.book = book
        self.history: dict[str, list[dict]] = {}

    # ---- speech ---------------------------------------------------------
    async def transcribe(self, audio: bytes, content_type: str = "audio/ogg") -> str:
        base = _env("STT_BASE_URL", "https://api.groq.com/openai/v1")
        key = _env("STT_API_KEY") or _env("LLM_API_KEY")
        model = _env("STT_MODEL", "whisper-large-v3")
        ext = "ogg" if "ogg" in content_type else content_type.split("/")[-1] or "ogg"
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{base}/audio/transcriptions",
                headers={"Authorization": f"Bearer {key}"},
                files={"file": (f"voice.{ext}", audio, content_type)},
                data={
                    "model": model,
                    # Pidgin is English-based. Without this, Whisper guesses the language from
                    # 2-second clips and can output Turkish or Yoruba spellings.
                    "language": _env("STT_LANGUAGE", "en"),
                    "temperature": "0",
                    "prompt": STT_PROMPT,
                },
            )
            r.raise_for_status()
            return r.json().get("text", "").strip()

    # ---- reply ----------------------------------------------------------
    async def reply(self, user_id: str, text: str) -> str:
        items = self.book.find_items(text)
        # Short context when we know the items; full price book otherwise (it's small).
        context = self.book.context(items or None)
        hist = self.history.setdefault(user_id, [])
        messages = [{"role": "system", "content": SYSTEM_PROMPT.format(context=context)}]
        messages += hist[-6:]
        messages.append({"role": "user", "content": text})

        try:
            answer = await self._chat(messages)
        except Exception:
            answer = self.fallback(text)

        hist += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        del hist[:-12]
        return answer

    def remember(self, user_id: str, text: str, answer: str) -> None:
        """Keep command replies in the conversation so follow-up questions make sense."""
        hist = self.history.setdefault(user_id, [])
        hist += [{"role": "user", "content": text}, {"role": "assistant", "content": answer[:800]}]
        del hist[:-12]

    async def _chat(self, messages: list[dict]) -> str:
        key = _env("LLM_API_KEY")
        if not key:
            raise RuntimeError("LLM_API_KEY not set")
        base = _env("LLM_BASE_URL", "https://api.groq.com/openai/v1")
        model = _env("LLM_MODEL", "openai/gpt-oss-120b")
        payload = {"model": model, "messages": messages, "temperature": 0.3, "max_tokens": 700}
        if "gpt-oss" in model:
            payload["reasoning_effort"] = "low"  # short thinking so replies come fast
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
            r.raise_for_status()
            content = (r.json()["choices"][0]["message"].get("content") or "").strip()
            if not content:
                raise RuntimeError("empty reply")
            return content

    def fallback(self, text: str) -> str:
        """No-AI answer so the bot never goes silent."""
        items = self.book.find_items(text)
        if not items:
            names = ", ".join(i["name"].split(" (")[0] for i in list(self.book.items.values())[:8])
            return f"Send me the crop name and I go give you price + storage tip. E.g. 'How much be garri for Mile 1?' I track: {names}..."
        out = []
        for key in items[:2]:
            item = self.book.items[key]
            reports = self.book.latest_reports(key)
            if reports:
                low, high = reports[0], reports[-1]
                if len(reports) > 1:
                    out.append(f"{item['name']} per {item['unit']}: if you dey sell, {high['market']} dey pay pass "
                               f"(N{high['price']:,}). If you dey buy, {low['market']} cheap pass (N{low['price']:,}).")
                else:
                    out.append(f"{item['name']}: N{low['price']:,} per {item['unit']} for {low['market']} (live).")
            elif item.get("reference"):
                ref = item["reference"]
                out.append(f"{item['name']}: about N{ref['low']:,}-N{ref['high']:,} per {item['unit']} ({ref['source']}).")
            else:
                out.append(f"{item['name']}: I never get price for am yet.")
            out.append(f"Tip: {item['storage']}")
        return " ".join(out)
