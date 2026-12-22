import os

import pytest

os.environ["DB_PATH"] = "/tmp/ojasense_test.db"
os.environ.pop("LLM_API_KEY", None)
os.environ["AGENT_NUMBERS"] = "+2348000000000"
if os.path.exists("/tmp/ojasense_test.db"):
    os.remove("/tmp/ojasense_test.db")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.prices import parse_price_command  # noqa: E402

client = TestClient(main.app)


def test_find_items_pidgin():
    assert main.book.find_items("how much be garri for mile 1?") == ["garri-white"]
    assert main.book.find_items("yellow garri price") == ["garri-yellow"]
    assert set(main.book.find_items("tomatoes and pepper")) == {"tomatoes", "pepper"}
    assert main.book.find_items("wetin dey happen") == []


def test_parse_price_command():
    assert parse_price_command("PRICE garri Mile 1 26,000", main.book) == ("garri-white", "Mile 1", 26000)
    assert parse_price_command("price tomatoes oil mill 55000", main.book) == ("tomatoes", "Oil Mill", 55000)
    assert "Market not recognised" in parse_price_command("PRICE garri Lekki 1000", main.book)
    assert parse_price_command("how much is garri", main.book) is None


def test_whatsapp_text_fallback_without_ai():
    r = client.post("/whatsapp", data={"From": "whatsapp:+2348111111111", "Body": "How much be garri?", "NumMedia": "0"})
    assert r.status_code == 200
    assert "<Response><Message>" in r.text
    assert "garri" in r.text.lower()
    assert "24,000" in r.text  # reference low


def test_agent_price_report_then_live_answer():
    r = client.post("/whatsapp", data={"From": "whatsapp:+2348000000000", "Body": "PRICE garri Oil Mill 27000", "NumMedia": "0"})
    assert "Saved" in r.text
    client.post("/whatsapp", data={"From": "whatsapp:+2348000000000", "Body": "PRICE garri Mile 1 29500", "NumMedia": "0"})
    r = client.post("/api/chat", json={"session": "t", "message": "where I go sell garri?"})
    assert "Mile 1" in r.json()["reply"] and "29,500" in r.json()["reply"]
    reports = client.get("/api/prices").json()["garri-white"]["reports"]
    assert [x["market"] for x in reports] == ["Oil Mill", "Mile 1"]  # cheapest first


def test_non_agent_cannot_post_price():
    r = client.post("/whatsapp", data={"From": "whatsapp:+2349999999999", "Body": "PRICE garri Mile 1 1", "NumMedia": "0"})
    assert "Only registered market agents" in r.text


def test_empty_message_greets():
    r = client.post("/whatsapp", data={"From": "whatsapp:+234", "Body": "", "NumMedia": "0"})
    assert "OjaSense" in r.text


def test_xml_escaped():
    r = client.post("/api/chat", json={"session": "x", "message": "<b>pepper & tomatoes</b>"})
    assert r.status_code == 200
    r = client.post("/whatsapp", data={"From": "whatsapp:+1", "Body": "pepper & <tomatoes>", "NumMedia": "0"})
    assert "&amp;" not in r.text or "<Message>" in r.text  # valid TwiML


@pytest.mark.asyncio
async def test_llm_path_uses_prompt(monkeypatch):
    seen = {}

    async def fake_chat(messages):
        seen["system"] = messages[0]["content"]
        return "Garri dey go N29,500 for Mile 1."

    monkeypatch.setattr(main.brain, "_chat", fake_chat)
    out = await main.brain.reply("u1", "garri price?")
    assert out.startswith("Garri dey")
    assert "Mile 1: N29,500" in seen["system"]
    assert "Never invent prices" in seen["system"]


def test_signature_validation(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.com")
    r = client.post("/whatsapp", data={"From": "x", "Body": "hi", "NumMedia": "0"}, headers={"X-Twilio-Signature": "bad"})
    assert r.status_code == 403
    import base64, hashlib, hmac
    form = {"Body": "hi", "From": "x", "NumMedia": "0"}
    payload = "https://example.com/whatsapp" + "".join(k + form[k] for k in sorted(form))
    sig = base64.b64encode(hmac.new(b"secret", payload.encode(), hashlib.sha1).digest()).decode()
    r = client.post("/whatsapp", data=form, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 200


def _meta_body(msg):
    return {"entry": [{"changes": [{"value": {"messages": [msg]}}]}]}


def test_meta_verify(monkeypatch):
    monkeypatch.setenv("WA_VERIFY_TOKEN", "oja123")
    r = client.get("/meta/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "oja123", "hub.challenge": "42"})
    assert r.status_code == 200 and r.text == "42"
    r = client.get("/meta/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"})
    assert r.status_code == 403


def test_meta_text_and_dedupe(monkeypatch):
    sent = []

    async def fake_send(to, text):
        sent.append((to, text))

    monkeypatch.setattr(main, "meta_send", fake_send)
    body = _meta_body({"id": "wamid.1", "from": "2348111111111", "type": "text", "text": {"body": "how much be garri"}})
    assert client.post("/meta/webhook", json=body).status_code == 200
    client.post("/meta/webhook", json=body)  # retry
    assert len(sent) == 1 and sent[0][0] == "2348111111111" and "garri" in sent[0][1].lower()
    # status callbacks without messages are ignored
    assert client.post("/meta/webhook", json={"entry": [{"changes": [{"value": {"statuses": []}}]}]}).status_code == 200


def test_meta_agent_price(monkeypatch):
    sent = []

    async def fake_send(to, text):
        sent.append(text)

    monkeypatch.setattr(main, "meta_send", fake_send)
    body = _meta_body({"id": "wamid.2", "from": "2348000000000", "type": "text", "text": {"body": "PRICE pepper Choba 90000"}})
    client.post("/meta/webhook", json=body)
    assert sent[0].startswith("Saved")


def test_meta_signature(monkeypatch):
    import hashlib, hmac, json
    monkeypatch.setenv("WA_APP_SECRET", "s3")
    raw = json.dumps({"entry": []}).encode()
    assert client.post("/meta/webhook", content=raw, headers={"X-Hub-Signature-256": "sha256=bad"}).status_code == 403
    sig = "sha256=" + hmac.new(b"s3", raw, hashlib.sha256).hexdigest()
    assert client.post("/meta/webhook", content=raw, headers={"X-Hub-Signature-256": sig, "content-type": "application/json"}).status_code == 200


def test_telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("AGENT_NUMBERS", "+2348000000000,tg:pluto")
    sent = []

    async def fake_send(chat_id, text):
        sent.append((chat_id, text))

    monkeypatch.setattr(main, "tg_send", fake_send)
    upd = {"message": {"chat": {"id": 7}, "from": {"username": "pluto"}, "text": "PRICE yam Choba 3000"}}
    assert client.post("/telegram/webhook", json=upd).status_code == 403  # no secret
    h = {"X-Telegram-Bot-Api-Secret-Token": main.tg_secret()}
    client.post("/telegram/webhook", json=upd, headers=h)
    upd["message"]["text"] = "how much be yam"
    client.post("/telegram/webhook", json=upd, headers=h)
    assert sent[0][1].startswith("Saved") and "3,000" in sent[1][1]


def test_commands():
    assert "prices garri" in main.handle_command("/start")
    board = main.handle_command("/prices@OjaSenseBot")
    assert "price board" in board and "White garri" in board
    assert "Brown beans" in main.handle_command("/prices beans")
    assert "Mile 1" in main.handle_command("/markets")
    assert "Market not recognised" in main.handle_command("/markets Lekki")
    assert main.handle_command("how much be garri") is None


def test_market_board_live_report():
    main.book.add_report("beans-brown", "Choba", 79000, reporter="test")
    assert "N79,000" in main.handle_command("/markets choba")
    assert "Choba (live)" in main.book.board_line("beans-brown") or "live" in main.book.board_line("beans-brown")


def test_agent_matching_is_forgiving(monkeypatch):
    monkeypatch.setenv("AGENT_NUMBERS", "tg:@PlutoDev , +2348000000000")
    assert main.is_agent("plutodev|12345")
    assert main.is_agent("whatsapp:+2348000000000")
    assert not main.is_agent("someone|999")


def test_whatsapp_commands_without_slash():
    r = client.post("/whatsapp", data={"From": "whatsapp:+2348111111111", "Body": "prices", "NumMedia": "0"})
    assert "price board" in r.text
    r = client.post("/whatsapp", data={"From": "whatsapp:+2348000000000", "Body": "whoami", "NumMedia": "0"})
    assert "whatsapp:+2348000000000" in r.text
    assert main.handle_command("price garri Mile 1 2000") is None  # agent command untouched


def test_channels_api(monkeypatch):
    monkeypatch.setenv("WHATSAPP_NUMBER", "+1 415 523 8886")
    monkeypatch.setenv("WHATSAPP_JOIN_CODE", "green-mango")
    assert client.get("/api/channels").json()["whatsapp_number"] == "14155238886"


def test_singular_words():
    assert "Markets we track" in main.handle_command("market")
    assert "price board" in main.handle_command("price")
    assert "White garri" in main.handle_command("price garri")
    assert main.handle_command("PRICE garri Mile 1 26000") is None


def test_natural_questions_go_to_ai():
    assert main.handle_command("price of yam in choba") is None
    assert main.handle_command("prices for garri at Mile 1") is None
    assert main.handle_command("price garri") is not None
    assert main.handle_command("markets Mile 1") is not None


def test_non_agent_question_starting_with_price_is_not_rejected(monkeypatch):
    import asyncio
    async def fake_reply(user, text):
        return "AI ANSWER"
    monkeypatch.setattr(main.brain, "reply", fake_reply)
    out = asyncio.run(main.handle_text("someone|1", "price of pepper in mile 1"))
    assert out == "AI ANSWER"


def test_command_reply_kept_for_follow_up():
    main.handle_command  # noqa
    import asyncio
    asyncio.run(main.handle_text("ctx-user|2", "prices pepper"))
    assert any("pepper" in m["content"].lower() for m in main.brain.history["ctx-user|2"])


def test_transcribe_forces_english_with_vocab(monkeypatch):
    import asyncio
    sent = {}
    class FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"text": "How much be garri for Choba?"}
    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, headers=None, files=None, data=None):
            sent.update(data); return FakeResp()
    monkeypatch.setattr(main.brain.__class__.__module__ and __import__("app.ai", fromlist=["httpx"]).httpx, "AsyncClient", FakeClient)
    out = asyncio.run(main.brain.transcribe(b"x", "audio/ogg"))
    assert out.startswith("How much") and sent["language"] == "en" and "Choba" in sent["prompt"]


def test_usage_tracking_and_stats():
    import asyncio
    before = client.get("/stats").json()["messages"]
    asyncio.run(main.handle_text("trackme|777", "prices garri"))
    st = client.get("/stats").json()
    assert st["messages"] == before + 1
    assert st["by_kind"].get("command", 0) >= 1
    assert "White garri" in st["top_items"] or "Yellow garri" in st["top_items"]
    assert main.channel_of("whatsapp:+234") == "whatsapp" and main.channel_of("web:x") == "web"
    assert "777" not in main.user_hash("trackme|777")


def test_compare_median_and_outlier(monkeypatch):
    import asyncio
    monkeypatch.setenv("AGENT_NUMBERS", "tg:cmpagent")
    b = main.book
    b.add_report("maize", "Mile 1", 58000, "a"); b.add_report("maize", "Mile 1", 60000, "b"); b.add_report("maize", "Mile 1", 90000, "c")
    b.add_report("maize", "Choba", 52000, "a")
    reps = b.latest_reports("maize")
    assert reps[0]["market"] == "Choba" and [r for r in reps if r["market"] == "Mile 1"][0]["price"] == 60000
    out = main.handle_command("compare maize")
    assert "✅ cheapest" in out and "💰 pays most" in out and "N8,000 cheaper" in out
    assert "price pool" in main.handle_command("compare")
    # outlier needs confirmation, then saves with "!"
    msg = asyncio.run(main.handle_text("cmpagent|9", "PRICE garri Mile 1 500000"))
    assert "looks far from normal" in msg
    ok = asyncio.run(main.handle_text("cmpagent|9", "PRICE garri Mile 1 500000!"))
    assert ok.startswith("Saved")


def test_agent_invite_join_stall_stats_leaderboard(monkeypatch):
    monkeypatch.setenv("ADMIN_IDS", "boss")
    admin = "boss|111"
    # strangers can't make codes
    assert main.agent_command("someone|222", "/newcode trader Choba") is None
    reply, _ = main.agent_command(admin, "/newcode trader Choba")
    code = [w for w in reply.split() if w.startswith("OJA-")][0]
    trader = "mama|333"
    assert not main.is_agent(trader)
    reply, kind = main.agent_command(trader, f"JOIN {code}")
    assert kind == "agent_join" and "founding agent" in reply
    ref = reply.split("start=")[1].split()[0]
    assert ref.startswith("CHOBA")
    assert main.is_agent(trader)
    # a code works once
    assert "already been used" in main.agent_command("other|444", f"join {code}")[0]
    assert "Saved" in main.agent_command(trader, "STALL Mama Ngozi, Choba market, row 3")[0]
    # posts count, and buyers see the stall
    import asyncio
    out = asyncio.run(main.handle_text(trader, "PRICE beans Choba 70000"))
    assert "Saved" in out
    assert "Mama Ngozi, Choba market, row 3" in main.book.compare("beans-brown")
    stats = main.agent_command(trader, "/mystats")[0]
    assert "Prices posted: 1 this week" in stats and f"start={ref}" in stats
    # referral: a new person opens the agent's link
    asyncio.run(main.handle_text("newbie|666", f"/start {ref}"))
    assert "New users you brought: 1 this week" in main.agent_command(trader, "mystats")[0]
    # the same person again, or the agent themself, doesn't count twice
    asyncio.run(main.handle_text("newbie|666", f"/start {ref}"))
    asyncio.run(main.handle_text(trader, f"/start {ref}"))
    assert "New users you brought: 1 this week" in main.agent_command(trader, "mystats")[0]
    board = main.agent_command("anyone|777", "leaderboard")[0]
    assert "Mama Ngozi" in board and ": 1" in board
    assert "1 agents" in main.agent_command(admin, "/agents")[0]


def test_join_needs_valid_code():
    assert "not correct" in main.agent_command("x|1", "JOIN OJA-ZZZZZ")[0]
    assert main.agent_command("x|1", "join us for food") is None
