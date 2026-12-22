"""Market agents: invite codes, stall listings, referral links, weekly stats and a leaderboard.

Agents earn no cash yet. What they get: their stall named to buyers, early market
intelligence, a founding-agent badge, and (students) a certificate and data.
Stored in Supabase tables `agents`, `invites`, `referrals` (see supabase/schema.sql),
or SQLite locally, through the PriceBook's storage helpers.
"""
from __future__ import annotations

import os
import re
import secrets
import time

import httpx

from .prices import PriceBook

WEEK = 7 * 86400
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


def user_key(user_id: str) -> str:
    """Stable id for a person: Telegram numeric id, or the phone number on WhatsApp."""
    return user_id.split("|")[-1].strip().lower().replace("whatsapp:", "").lstrip("+")


def bot_username() -> str:
    return os.getenv("TELEGRAM_BOT_USERNAME", "OjaSenseBot")


def admin_ids() -> set[str]:
    raw = os.getenv("ADMIN_IDS", "plutodev2")
    return {a.strip().lower().lstrip("@").replace("tg:", "") for a in raw.split(",") if a.strip()}


def is_admin(user_id: str) -> bool:
    parts = {p.strip().lower().lstrip("@") for p in user_id.split("|")}
    return bool(parts & admin_ids())


class Agents:
    def __init__(self, book: PriceBook):
        self.book = book
        self._cache: tuple[float, list[dict]] | None = None
        if not book.supabase:
            with book._conn() as c:
                c.execute("""CREATE TABLE IF NOT EXISTS agents (
                    user_key TEXT PRIMARY KEY, username TEXT, name TEXT, kind TEXT, market TEXT,
                    stall TEXT, ref_code TEXT UNIQUE, joined_ts REAL)""")
                c.execute("""CREATE TABLE IF NOT EXISTS invites (
                    code TEXT PRIMARY KEY, kind TEXT, market TEXT, created_ts REAL,
                    used_by TEXT, used_ts REAL)""")
                c.execute("""CREATE TABLE IF NOT EXISTS referrals (
                    user_hash TEXT PRIMARY KEY, ref_code TEXT NOT NULL, ts REAL)""")

    # ---- storage ---------------------------------------------------------
    def _select(self, table: str, params: dict) -> list[dict]:
        if self.book.supabase:
            try:
                return self.book._sb("GET", params=params, table=table) or []
            except httpx.HTTPError:
                return []
        where, args = [], []
        for k, v in params.items():
            if k in ("select", "order", "limit"):
                continue
            op, _, val = v.partition(".")
            where.append(f"{k} {'>=' if op == 'gte' else '='} ?")
            args.append(float(val) if op == "gte" else val)
        sql = f"SELECT * FROM {table}" + (" WHERE " + " AND ".join(where) if where else "")
        with self.book._conn() as c:
            c.row_factory = __import__("sqlite3").Row
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def _insert(self, table: str, row: dict) -> None:
        if self.book.supabase:
            self.book._sb("POST", json_body=row, table=table)
            return
        cols = ",".join(row)
        with self.book._conn() as c:
            c.execute(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))

    def _update(self, table: str, match: dict, values: dict) -> None:
        if self.book.supabase:
            self.book._sb("PATCH", params={k: f"eq.{v}" for k, v in match.items()}, json_body=values, table=table)
            return
        sets = ",".join(f"{k}=?" for k in values)
        where = " AND ".join(f"{k}=?" for k in match)
        with self.book._conn() as c:
            c.execute(f"UPDATE {table} SET {sets} WHERE {where}", (*values.values(), *match.values()))

    # ---- agents ----------------------------------------------------------
    def all(self) -> list[dict]:
        if self._cache and time.time() - self._cache[0] < 30:
            return self._cache[1]
        rows = self._select("agents", {"select": "*"})
        self._cache = (time.time(), rows)
        return rows

    def get(self, user_id: str) -> dict | None:
        key = user_key(user_id)
        return next((a for a in self.all() if a["user_key"] == key), None)

    def by_reporter(self, reporter: str) -> dict | None:
        return self.get(reporter) if reporter else None

    def new_invite(self, kind: str, market: str | None) -> str:
        code = "OJA-" + "".join(secrets.choice(ALPHABET) for _ in range(5))
        self._insert("invites", {"code": code, "kind": kind, "market": market, "created_ts": time.time(),
                                 "used_by": None, "used_ts": None})
        return code

    def _ref_code(self, market: str | None) -> str:
        prefix = re.sub(r"[^A-Z]", "", (market or "OJA").upper())[:5] or "OJA"
        taken = {a.get("ref_code") for a in self.all()}
        while True:
            code = prefix + "".join(secrets.choice("23456789") for _ in range(3))
            if code not in taken:
                return code

    def join(self, user_id: str, username: str, code: str) -> str:
        if self.get(user_id):
            return "You are already an OjaSense agent ✅ Send /mystats to see your week."
        rows = self._select("invites", {"select": "*", "code": f"eq.{code.strip().upper()}"})
        if not rows:
            return "That agent code is not correct. Check it and try again, or ask Favour for a new one."
        inv = rows[0]
        if inv.get("used_by"):
            return "That agent code has already been used. Ask Favour for a new one."
        key = user_key(user_id)
        ref = self._ref_code(inv.get("market"))
        self._insert("agents", {"user_key": key, "username": username or None, "name": None,
                                "kind": inv.get("kind") or "trader", "market": inv.get("market"),
                                "stall": None, "ref_code": ref, "joined_ts": time.time()})
        self._update("invites", {"code": inv["code"]}, {"used_by": key, "used_ts": time.time()})
        self._cache = None
        market = inv.get("market")
        lines = [f"Welcome, founding agent! 🎉 You can now post prices{' for ' + market if market else ''}.",
                 "", "Post like this: PRICE garri Choba 26000"]
        if (inv.get("kind") or "trader") == "trader":
            lines += ["", "Add your stall so buyers can find you:",
                      "STALL Mama Ngozi, Choba market, row 3"]
        lines += ["", f"Your invite link (share it, every new user counts for you):",
                  f"t.me/{bot_username()}?start={ref}", "", "Send /mystats any time to see your week."]
        return "\n".join(lines)

    def set_stall(self, user_id: str, stall: str) -> str:
        agent = self.get(user_id)
        if not agent:
            return "Only agents can add a stall. Got an agent code? Send: JOIN OJA-XXXXX"
        stall = " ".join(stall.split())[:80]
        if len(stall) < 3:
            return "Tell me your stall like this: STALL Mama Ngozi, Choba market, row 3"
        self._update("agents", {"user_key": agent["user_key"]}, {"stall": stall})
        self._cache = None
        return f"Saved ✅ Buyers will see: {stall}"

    # ---- referrals -------------------------------------------------------
    def record_referral(self, ref_code: str, user_hash: str, user_id: str) -> None:
        ref_code = ref_code.strip().upper()
        agent = next((a for a in self.all() if (a.get("ref_code") or "").upper() == ref_code), None)
        if not agent or agent["user_key"] == user_key(user_id):
            return
        if self._select("referrals", {"select": "user_hash", "user_hash": f"eq.{user_hash}"}):
            return  # each person counts once, for the first agent who brought them
        if any(e["user_hash"] == user_hash for e in self.book.events_since(time.time() - 365 * 86400)):
            return  # already used OjaSense before the link
        try:
            self._insert("referrals", {"user_hash": user_hash, "ref_code": ref_code, "ts": time.time()})
        except Exception:
            pass

    # ---- stats -----------------------------------------------------------
    def _reports_since(self, cutoff: float) -> list[dict]:
        if self.book.supabase:
            try:
                return self.book._sb("GET", params={"select": "item,market,price,reporter,ts",
                                                    "ts": f"gte.{cutoff}", "limit": "5000"}) or []
            except httpx.HTTPError:
                return []
        with self.book._conn() as c:
            rows = c.execute("SELECT item, market, price, reporter, ts FROM reports WHERE ts>=?", (cutoff,)).fetchall()
        return [dict(zip(("item", "market", "price", "reporter", "ts"), r)) for r in rows]

    def stats_for(self, agent: dict) -> dict:
        week = [r for r in self._reports_since(time.time() - WEEK) if user_key(r.get("reporter") or "") == agent["user_key"]]
        total = [r for r in self._reports_since(0) if user_key(r.get("reporter") or "") == agent["user_key"]]
        refs = self._select("referrals", {"select": "*", "ref_code": f"eq.{agent.get('ref_code')}"})
        return {"week": len(week), "total": len(total), "markets": sorted({r["market"] for r in week}),
                "referrals_week": sum(1 for r in refs if r.get("ts", 0) >= time.time() - WEEK),
                "referrals": len(refs)}

    def mystats(self, user_id: str) -> str:
        agent = self.get(user_id)
        if not agent:
            return "You are not an agent yet. Got an agent code? Send: JOIN OJA-XXXXX"
        s = self.stats_for(agent)
        lines = ["📈 Your OjaSense week",
                 f"Prices posted: {s['week']} this week ({s['total']} in total)",
                 f"New users you brought: {s['referrals_week']} this week ({s['referrals']} in total)"]
        if s["markets"]:
            lines.append("Markets: " + ", ".join(s["markets"]))
        lines.append("Stall: " + (agent.get("stall") or "not set yet. Send: STALL <your stall>"))
        lines += ["", f"Your invite link: t.me/{bot_username()}?start={agent.get('ref_code')}",
                  "Tip: post 3+ prices a day to stay on the leaderboard (/leaderboard)."]
        return "\n".join(lines)

    def display_name(self, agent: dict) -> str:
        if agent.get("stall"):
            return agent["stall"].split(",")[0]
        if agent.get("username"):
            return "@" + agent["username"]
        return f"Agent {agent.get('ref_code')}"

    def leaderboard(self) -> str:
        agents = {a["user_key"]: a for a in self.all()}
        counts: dict[str, int] = {}
        for r in self._reports_since(time.time() - WEEK):
            k = user_key(r.get("reporter") or "")
            if k in agents:
                counts[k] = counts.get(k, 0) + 1
        if not counts:
            return "🏆 OjaSense agents this week\n\nNo prices posted yet this week. Agents: be the first! PRICE garri Choba 26000"
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
        medals = ["🥇", "🥈", "🥉"]
        lines = ["🏆 OjaSense agents this week (prices posted)", ""]
        for i, (k, n) in enumerate(top):
            a = agents[k]
            where = f" · {a['market']}" if a.get("market") else ""
            lines.append(f"{medals[i] if i < 3 else str(i + 1) + '.'} {self.display_name(a)}{where}: {n}")
        return "\n".join(lines)

    def admin_list(self) -> str:
        agents = self.all()
        if not agents:
            return "No agents yet. Make a code: /newcode trader Choba"
        lines = [f"👥 {len(agents)} agents"]
        for a in sorted(agents, key=lambda a: a.get("joined_ts") or 0):
            s = self.stats_for(a)
            lines.append(f"• {self.display_name(a)} ({a.get('kind')}, {a.get('market') or 'any market'}): "
                         f"{s['week']} prices, {s['referrals_week']} referrals this week")
        return "\n".join(lines)

    def stalls_for(self, item_key: str) -> dict[str, str]:
        """Per market: stall of the agent who most recently posted this item there (shown to buyers)."""
        if not any(a.get("stall") for a in self.all()):
            return {}
        out: dict[str, str] = {}
        rows = [r for r in self._reports_since(time.time() - 14 * 86400) if r["item"] == item_key]
        for r in sorted(rows, key=lambda r: -r["ts"]):
            if r["market"] in out:
                continue
            agent = self.by_reporter(r.get("reporter") or "")
            if agent and agent.get("stall"):
                out[r["market"]] = agent["stall"]
        return out
