"""Price book: reference prices from data/prices.json + live market reports.

Reports are stored in Supabase when SUPABASE_URL and SUPABASE_SERVICE_KEY are set
(permanent), otherwise in a local SQLite file (fine for local runs and demos).
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SEED_FILE = ROOT / "data" / "prices.json"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower()).strip()


class PriceBook:
    def __init__(self, db_path: str | None = None, seed_file: Path = SEED_FILE):
        self.seed = json.loads(Path(seed_file).read_text())
        self.items = {i["key"]: i for i in self.seed["items"]}
        self.markets = self.seed["markets"]
        default_db = "/tmp/ojasense.db" if os.getenv("VERCEL") else str(ROOT / "data" / "ojasense.db")
        self.db_path = db_path or os.getenv("DB_PATH", default_db)
        self.stall_lookup = None  # set by the app: item_key -> {market: stall}
        self._init_db()

    # ---- storage -------------------------------------------------------
    @property
    def supabase(self) -> bool:
        return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_KEY"))

    def _sb(self, method: str, params: dict | None = None, json_body=None, table: str = "reports"):
        key = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
        headers = {"apikey": key, "Prefer": "return=minimal"}
        if key.startswith("eyJ"):  # legacy service_role JWT; new sb_secret_ keys go in apikey only
            headers["Authorization"] = f"Bearer {key}"
        url = os.getenv("SUPABASE_URL", "").rstrip("/") + "/rest/v1/" + table
        r = httpx.request(method, url, params=params, json=json_body, headers=headers, timeout=10)
        r.raise_for_status()
        return r.json() if r.content else None

    def _conn(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        if self.supabase:
            return  # table is created once with supabase/schema.sql
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item TEXT NOT NULL, market TEXT NOT NULL,
                    price INTEGER NOT NULL, reporter TEXT, ts REAL NOT NULL)"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, channel TEXT NOT NULL,
                    user_hash TEXT NOT NULL, kind TEXT NOT NULL, item TEXT)"""
            )

    def add_report(self, item_key: str, market: str, price: int, reporter: str = "") -> None:
        row = {"item": item_key, "market": market, "price": int(price), "reporter": reporter, "ts": time.time()}
        if self.supabase:
            self._sb("POST", json_body=row)
            return
        with self._conn() as c:
            c.execute(
                "INSERT INTO reports (item, market, price, reporter, ts) VALUES (?,?,?,?,?)",
                (row["item"], row["market"], row["price"], row["reporter"], row["ts"]),
            )

    def latest_reports(self, item_key: str, max_age_days: int = 14) -> list[dict]:
        """One price per market for an item: the MIDDLE (median) of all agent reports sent within
        24 hours of that market's newest report, so one wrong post can't mislead. Cheapest first."""
        cutoff = time.time() - max_age_days * 86400
        if self.supabase:
            try:
                rows = self._sb("GET", params={
                    "select": "market,price,ts", "item": f"eq.{item_key}",
                    "ts": f"gte.{cutoff}", "order": "ts.desc", "limit": "500"}) or []
            except httpx.HTTPError:
                return []
        else:
            with self._conn() as c:
                rows = [{"market": m, "price": p, "ts": t} for m, p, t in c.execute(
                    "SELECT market, price, ts FROM reports WHERE item=? AND ts>=? ORDER BY ts DESC",
                    (item_key, cutoff)).fetchall()]
        by_market: dict[str, list[dict]] = {}
        for r in rows:
            by_market.setdefault(r["market"], []).append(r)
        out = []
        for market, rs in by_market.items():
            newest = rs[0]["ts"]
            recent = sorted(r["price"] for r in rs if newest - r["ts"] <= 86400)
            mid = recent[len(recent) // 2] if len(recent) % 2 else (recent[len(recent) // 2 - 1] + recent[len(recent) // 2]) // 2
            out.append({"market": market, "price": mid, "ts": newest, "reports": len(recent)})
        return sorted(out, key=lambda r: r["price"])

    def is_outlier(self, item_key: str, price: int) -> bool:
        """True when a posted price is far outside the reference range (likely a typo)."""
        ref = self.items[item_key].get("reference")
        return bool(ref) and (price < ref["low"] * 0.4 or price > ref["high"] * 2.5)

    def compare(self, key: str) -> str:
        """All markets side by side for one item, cheapest first, with the saving."""
        item = self.items[key]
        reports = self.latest_reports(key)
        ref = item.get("reference")
        if not reports:
            msg = f"⚖️ {item['name']} ({item['unit']}): no live market prices yet."
            if ref:
                msg += f"\nReference: N{ref['low']:,}-N{ref['high']:,} ({ref['source']})."
            return msg + "\nMarket agents post prices daily; check again soon."
        lines = [f"⚖️ {item['name']} ({item['unit']}), cheapest first:"]
        stalls = self._stalls(key)
        for i, r in enumerate(reports):
            age = int((time.time() - r["ts"]) // 86400)
            when = "today" if age == 0 else f"{age}d ago"
            tag = (" ✅ cheapest" if i == 0 else " 💰 pays most" if i == len(reports) - 1 else "") if len(reports) > 1 else ""
            lines.append(f"{i + 1}. {r['market']}: N{r['price']:,} ({when}){tag}")
            if r["market"] in stalls:
                lines.append(f"   🏪 Seller: {stalls[r['market']]}")
        if len(reports) > 1:
            gap = reports[-1]["price"] - reports[0]["price"]
            lines.append(f"\nBuying? {reports[0]['market']} is N{gap:,} cheaper than {reports[-1]['market']}."
                         f"\nSelling? {reports[-1]['market']} pays N{gap:,} more than {reports[0]['market']}.")
        missing = [m for m in self.markets if m not in {r['market'] for r in reports}]
        if missing:
            lines.append("No report yet: " + ", ".join(missing) + ".")
        return "\n".join(lines)

    def _stalls(self, key: str) -> dict[str, str]:
        try:
            return self.stall_lookup(key) if self.stall_lookup else {}
        except Exception:
            return {}  # a listing must never break a price answer

    def pool(self) -> str:
        """Price pool: cheapest market for every item that has live prices."""
        live, rest = [], []
        for key, item in self.items.items():
            reports = self.latest_reports(key)
            if reports:
                best = reports[0]
                spread = f" (up to N{reports[-1]['price']:,} at {reports[-1]['market']})" if len(reports) > 1 else ""
                live.append(f"• {item['name']}: N{best['price']:,} at {best['market']}{spread}")
            else:
                rest.append(item["name"])
        out = ["🧺 OjaSense price pool: cheapest market today"]
        out += live or ["No live market prices yet."]
        if rest:
            out.append("\nNo live price yet: " + ", ".join(rest) + ". Ask me for a reference range.")
        out.append("\nFor one item, every market: compare garri")
        return "\n".join(out)

    # ---- usage tracking (no message text, no phone numbers or usernames) ---
    def log_event(self, channel: str, user_hash: str, kind: str, item: str | None = None) -> None:
        row = {"ts": time.time(), "channel": channel, "user_hash": user_hash, "kind": kind, "item": item}
        try:
            if self.supabase:
                self._sb("POST", json_body=row, table="events")
                return
            with self._conn() as c:
                c.execute("INSERT INTO events (ts, channel, user_hash, kind, item) VALUES (?,?,?,?,?)",
                          (row["ts"], channel, user_hash, kind, item))
        except Exception:
            pass  # tracking must never break a reply

    def events_since(self, cutoff: float) -> list[dict]:
        if self.supabase:
            try:
                return self._sb("GET", params={"select": "ts,channel,user_hash,kind,item",
                                               "ts": f"gte.{cutoff}", "order": "ts.asc", "limit": "20000"},
                                table="events") or []
            except httpx.HTTPError:
                return []
        with self._conn() as c:
            rows = c.execute("SELECT ts, channel, user_hash, kind, item FROM events WHERE ts>=? ORDER BY ts",
                             (cutoff,)).fetchall()
        return [dict(zip(("ts", "channel", "user_hash", "kind", "item"), r)) for r in rows]

    # ---- quick views for bot commands ------------------------------------
    def board_line(self, key: str) -> str:
        item = self.items[key]
        reports = self.latest_reports(key)
        if reports:
            best = reports[0]
            price = f"N{best['price']:,} at {best['market']} (live, cheapest)" if len(reports) > 1 else f"N{best['price']:,} at {best['market']} (live)"
        elif item.get("reference"):
            ref = item["reference"]
            price = f"N{ref['low']:,}-N{ref['high']:,} (reference)"
        else:
            price = "no data yet"
        return f"• {item['name']} ({item['unit']}): {price}"

    def market_board(self, market: str) -> list[str]:
        lines = []
        for key, item in self.items.items():
            for r in self.latest_reports(key):
                if r["market"] == market:
                    lines.append(f"• {item['name']} ({item['unit']}): N{r['price']:,}")
        return lines

    # ---- lookup --------------------------------------------------------
    def find_items(self, text: str) -> list[str]:
        """Item keys mentioned in free text (longest alias match wins per item)."""
        t = f" {_norm(text)} "
        found = []
        for key, item in self.items.items():
            for alias in sorted(item["aliases"] + [item["name"]], key=len, reverse=True):
                if f" {_norm(alias)} " in t:
                    found.append(key)
                    break
        # "white garri" also matches plain "garri"; drop the generic duplicate
        if "garri-yellow" in found and "garri-white" in found and "white" not in t:
            found.remove("garri-white")
        return found

    def find_market(self, text: str) -> str | None:
        t = _norm(text).replace(" ", "")
        for m in self.markets:
            if _norm(m).replace(" ", "") in t:
                return m
        return None

    # ---- context for the model -----------------------------------------
    def item_summary(self, key: str) -> str:
        item = self.items[key]
        lines = [f"{item['name']} (per {item['unit']}):"]
        reports = self.latest_reports(key)
        if reports:
            stalls = self._stalls(key)
            for r in reports:
                age = int((time.time() - r["ts"]) // 86400)
                when = "today" if age == 0 else f"{age}d ago"
                stall = stalls.get(r["market"])
                lines.append(f"  - {r['market']}: N{r['price']:,} (reported {when})" + (f", seller: {stall}" if stall else ""))
            if len(reports) > 1:
                lines.append(f"  - Cheapest: {reports[0]['market']}, N{reports[-1]['price'] - reports[0]['price']:,} less than {reports[-1]['market']}")
        ref = item.get("reference")
        if ref:
            lines.append(f"  - Reference range: N{ref['low']:,}-N{ref['high']:,} ({ref['source']})")
        if not reports and not ref:
            lines.append("  - No price data yet.")
        lines.append(f"  - Storage: {item['storage']}")
        return "\n".join(lines)

    def context(self, item_keys: list[str] | None = None) -> str:
        keys = item_keys or list(self.items)
        parts = [self.item_summary(k) for k in keys]
        parts.append(f"Season: {self.seed['season_note']}")
        parts.append("PH markets tracked: " + ", ".join(self.markets))
        return "\n".join(parts)


PRICE_CMD = re.compile(r"^\s*price\s+(.+?)\s+(\d[\d,]*)\s*$", re.I)


def parse_price_command(text: str, book: PriceBook):
    """'PRICE garri Mile 1 26000' -> (item_key, market, 26000) or an error string."""
    m = PRICE_CMD.match(text)
    if not m:
        return None
    body, amount = m.group(1), int(m.group(2).replace(",", ""))
    items = book.find_items(body)
    market = book.find_market(body)
    if len(items) != 1:
        return "Format: PRICE <item> <market> <amount>  e.g. PRICE garri Mile 1 26000"
    if not market:
        return "Market not recognised. Use one of: " + ", ".join(book.markets)
    return items[0], market, amount
