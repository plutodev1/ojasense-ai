<p align="center"><img src="static/logo.png" width="120" alt="OjaSense logo"></p>

# OjaSense AI

**A market-price assistant for smallholder farmers, market traders and food vendors in Port Harcourt. Live on Telegram today, built ready for WhatsApp.** Ask in Pidgin or English, by text or voice note, and get today's price per market, where to sell, and how to store produce so it doesn't spoil.

- **Try the bot:** [@OjaSenseBot](https://t.me/OjaSenseBot) on Telegram
- **Website and live demo:** [ojasense-ai.vercel.app](https://ojasense-ai.vercel.app)
- **Built for:** Calabar Build Hackathon 2026 (Tech Conference Calabar). Theme: Solve local problems with global solutions.

## The problem

- **Farmers sell blind.** They don't know what Mile 1 or Oil Mill is paying today, so middlemen set the price.
- **Produce rots after harvest.** Tomatoes, pepper and cassava spoil within days without basic storage know-how.
- **Existing tools don't fit.** Most market tools are English-only apps. Our users chat on their phones, often in Pidgin, often by voice note.

## What it does

| User sends | OjaSense replies |
|---|---|
| "How much be garri for market now?" | Latest price per market from local agents, or a clearly labelled reference range if no agent has reported yet |
| Voice note: "I get 3 basket tomatoes, where I go sell am fast?" | Transcribes the voice note, names the market paying most, adds a storage tip |
| "Pepper don dey spoil for me" | Practical fix (shade, airflow, sun-dry and sell as dried pepper) |
| `prices` / `prices garri` | Price board for every item, or one item across all markets |
| `markets` / `markets Mile 1` | Markets tracked, or live agent prices at one market |
| Market agent: `PRICE garri Mile 1 26000` | Saves a live price report that every user sees |

Prices come from **market agents**: traders or volunteers at Mile 1, Oil Mill, Rumuokoro, Creek Road and Choba who post prices from their phones. Until a market has a report, the bot uses a reference range (Lagos wholesale survey, Nov 2026) and says so. The AI is instructed never to invent prices.

## Why Telegram first, and the path to WhatsApp

OjaSense was designed for WhatsApp, because that is where Port Harcourt's farmers and traders already are. During the build we researched what an official WhatsApp bot takes and found two blockers for a bootstrapped project:

- **It costs money per message.** Since October 2026, Meta charges for chatbot replies, including replies inside the 24-hour customer service window.
- **It needs a verified Meta business account**, which we did not have in place for the sprint.

So we launched on **Telegram, which is free**, and kept the product **WhatsApp-ready**. The Meta Cloud API and Twilio webhooks are already in the code, and every command works the same way on both. Moving to WhatsApp is a configuration change, not a rebuild.

**If OjaSense wins, the prize money funds the WhatsApp launch.** Concretely:

1. Register OjaSense as a business and complete Meta business verification.
2. Get a dedicated OjaSense WhatsApp number and connect it to the existing webhook.
3. Cover the first months of WhatsApp messaging costs, so farmers and traders pay nothing to use it.
4. Pay a small daily stipend to market agents at Mile 1, Oil Mill, Rumuokoro, Creek Road and Choba, so prices are reported every day.

## Roadmap

| When | Milestone |
|---|---|
| Now | Live on Telegram, web demo, agent price reporting, voice notes in Pidgin and English |
| After the hackathon | WhatsApp launch (funded by prize money), first paid market agents in Port Harcourt |
| Next | Price trends and alerts for traders, more markets in Rivers and Cross River State |
| Later | Paid price data for restaurants, caterers and bulk buyers to keep the service free for farmers |

## How it works

```
Telegram ─┐
WhatsApp ─┼──> FastAPI on Vercel ──> voice note? ──> Whisper large-v3 (speech to text, Groq)
Web demo ─┘          │
                     ├──> command (prices, markets, whoami)? ──> price book
                     ├──> PRICE post from a registered agent? ──> Supabase (Postgres)
                     └──> question ──> gpt-oss-120b (Groq) + live prices + storage tips ──> reply in Pidgin/English
```

- `app/main.py`: Telegram, WhatsApp (Twilio and Meta) and web endpoints, commands, health checks
- `app/ai.py`: speech-to-text, LLM prompt, and a no-AI fallback so the bot never goes silent
- `app/prices.py`: price book (reference data + live agent reports in Supabase, SQLite locally)
- `data/prices.json`: 15 crops, units, reference prices, storage tips
- `static/index.html`: landing page with live demo chat and price board
- `supabase/schema.sql`: database table for agent price reports
- `tests/test_app.py`: automated tests (`pytest -q`)

Health checks: `/health` (overall), `/health/ai` (AI key and model), `/health/db` (database connection).

Any OpenAI-compatible API works. To use io.intelligence or OpenAI instead of Groq, change `LLM_BASE_URL`, `LLM_MODEL` and the key.

## Hackathon sprint contributions

The sprint started on **Monday 14 December 2026, 4:00 PM WAT**. Git history shows exact dates for every change.

**Built during the sprint (from 14 Dec, 4 PM WAT):**

- README rewritten for submission: problem, architecture, WhatsApp launch plan, roadmap, sprint log, team and AI disclosure
- Permanent storage went live: agent price reports now save to Supabase (Postgres) instead of temporary server storage, with a `/health/db` check that shows whether the database key is set up correctly
- Website updated: logo in the header and browser tab, clear "live on Telegram, WhatsApp coming soon" messaging
- Smarter chat handling from live user testing: natural questions like "price of yam in Choba" now go to the AI (which uses the market named), follow-ups like "in Mile 1" keep the earlier context, and buyers asking "price of pepper in Mile 1" are no longer mistaken for agent price posts
- Voice notes fixed from live testing: speech-to-text is now locked to English/Pidgin with a vocabulary hint (crops, Pidgin phrases, PH market names). Before, a 2-second note saying "Choba" came back as Turkish. Empty or unclear voice notes now get "I no hear am well, abeg talk again" instead of the welcome message

**Built before the sprint (5–14 Dec 2026, before kickoff):**

- Core assistant: price book, Pidgin/English AI replies, voice notes, no-AI fallback
- Telegram bot with command menu, `prices` / `markets` / `help` / `whoami` commands
- Market agent price posting with forgiving agent IDs
- Supabase storage option, WhatsApp (Meta and Twilio) webhooks, landing page and logo
- Health checks for AI and database, switch to gpt-oss-120b after Groq retired Llama 3.3

## After the sprint (17 Dec 2026 onward, not part of the judged sprint work)

- Market comparison: `compare garri` lists every market cheapest first, with the saving for buyers and the extra for sellers; `compare` gives a price pool across all items
- Several agents at one market: the bot uses the middle (median) price from the last 24 hours, so one wrong post can't mislead
- Odd-price check: a post far outside the normal range must be confirmed with `!`
- Reference prices for pepper, eggs, foreign rice and onions now come from a Port Harcourt survey (Mile One Market, Nov 2026)
- Anonymous usage tracking and a `/stats` page (no message text, names or numbers stored)
- Market agents without a code change (22 Dec 2026):
  - The admin sends `/newcode trader Choba` (or `/newcode student Mile 1 5` for five codes) and gets one-time codes like `OJA-7KQ2M`
  - A trader or student sends `JOIN OJA-7KQ2M` and can post prices at once; no Vercel setting or redeploy needed
  - `STALL Mama Ngozi, Choba market, row 3` lists their stall, and `compare` shows it to buyers next to that market's price
  - Each agent gets an invite link (`t.me/OjaSenseBot?start=CHOBA123`); new users who open it are counted for that agent, once each
  - `/mystats` shows an agent's prices and new users this week; `/leaderboard` shows the top agents; `/agents` gives the admin an overview
  - Admins are set with `ADMIN_IDS` (Telegram usernames, comma-separated; default `plutodev2`). Tables are in `supabase/schema.sql`

## Team and AI disclosure

**Team:** Favour Ekeleme ([PlutoDev](https://pluto-portfolio.vercel.app)), solo entry. Port Harcourt, Nigeria. Agricultural Economics graduate, University of Port Harcourt.

**AI tools used:**

| Tool | Purpose |
|---|---|
| Claude (Anthropic) | AI coding assistant: wrote and reviewed code, tests, website and docs with the founder |
| gpt-oss-120b via Groq | In the product: answers user questions using live prices and storage tips |
| Whisper large-v3 via Groq | In the product: turns voice notes into text |

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env        # add your Groq key
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload
# open http://localhost:8000
```

Tests: `pip install pytest pytest-asyncio && pytest -q`

## Telegram (no Meta or Twilio account needed)

1. In Telegram, message @BotFather > `/newbot` > pick a name (e.g. OjaSense AI) and a username ending in `bot`. Copy the token it gives you.
2. Vercel > Settings > Environment Variables: add `TELEGRAM_BOT_TOKEN` = that token. Redeploy.
3. Open `https://<your-app>.vercel.app/telegram/setup` once in a browser. It should say `"ok": true`.
4. Open your bot in Telegram and send "How much be garri?" or a voice note.

`/telegram/setup` also sets the bot's command menu, About text and description, so nothing else needs typing into BotFather.

To let yourself post prices from Telegram, add `tg:<your_telegram_username>` to `AGENT_NUMBERS`.

### Bot commands

| Command | What it does |
|---|---|
| `/prices` | Price board for every item |
| `/prices garri` | One item across all markets, plus storage tip |
| `/markets` | Markets tracked |
| `/markets Mile 1` | Live agent prices at one market |
| `/compare garri` | Every market side by side: cheapest for buyers, highest for sellers |
| `/compare` | Price pool: cheapest market for every item with live prices |
| `/help` | How to use the bot |
| `PRICE garri Mile 1 26000` | Agents only: post a live price |

### Permanent price storage (Supabase)

On Vercel the SQLite file is temporary, so agent reports can disappear. To keep them:

1. Create a free project at supabase.com.
2. SQL Editor > paste `supabase/schema.sql` > Run.
3. Project Settings > API: copy the Project URL and the `service_role` key.
4. Vercel > Environment Variables: add `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`. Redeploy.
5. `https://<your-app>.vercel.app/health` should show `"storage": "supabase"`.

## WhatsApp via Meta Cloud API

1. developers.facebook.com > My Apps > Create App > Business type > add the **WhatsApp** product.
2. WhatsApp > API Setup: note the **Phone number ID** and generate a **temporary access token**. Add your own number under "To" and verify it (test numbers can message up to 5 verified numbers).
3. In Vercel > Settings > Environment Variables add `WA_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_VERIFY_TOKEN` (any word you choose, e.g. `ojasense2026`), and optionally `WA_APP_SECRET` (App settings > Basic). Redeploy.
4. WhatsApp > Configuration > Webhook: Callback URL `https://<your-app>.vercel.app/meta/webhook`, Verify token = your `WA_VERIFY_TOKEN`. Verify, then subscribe to the **messages** field.
5. Message the test number from WhatsApp.

Temporary tokens expire after about 24 hours; for the demo, create a System User token in Business Settings so it doesn't expire.

## WhatsApp via Twilio (no Facebook account needed)

The app is already on Vercel, so only Twilio needs setting up.

1. Sign up at twilio.com (free trial). Console > Messaging > Try it out > **Send a WhatsApp message**.
2. Note the sandbox number (e.g. `+1 415 523 8886`) and your join code (e.g. `join green-mango`). Send that join message from your WhatsApp.
3. **Sandbox settings** > "When a message comes in": `https://ojasense-ai.vercel.app/whatsapp`, method **POST**. Save.
4. Vercel > Environment Variables:
   - `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` (Console home, Account Info) — needed for voice notes and signature checks
   - `PUBLIC_BASE_URL` = `https://ojasense-ai.vercel.app`
   - `WHATSAPP_NUMBER` = the sandbox number, `WHATSAPP_JOIN_CODE` = the two words after "join" (shows a WhatsApp button on the website)
   - add your WhatsApp number to `AGENT_NUMBERS` (e.g. `tg:plutodev2, +2348012345678`) to post prices from WhatsApp
5. Redeploy. Send `prices` on WhatsApp.

Sandbox limits: each person sends the join message once, and the sandbox session lasts 72 hours after their last message (they re-send the join message after that). For a public launch, register a WhatsApp sender in Twilio.

On WhatsApp the commands work without a slash: `prices`, `prices garri`, `markets`, `markets Mile 1`, `help`, `whoami`.
