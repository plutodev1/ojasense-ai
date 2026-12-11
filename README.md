# OjaSense AI

**A Telegram market assistant for smallholder farmers and market traders in Port Harcourt.** Bot: [@OjaSenseBot](https://t.me/OjaSenseBot)
Send a voice note or text in Pidgin or English and get market prices, where to sell, and how to store produce so it doesn't spoil.

Built for the Calabar Build with AI Hackathon 2026 (Tech Conference Calabar). Challenge: Solve Local Problems with AI.

## The problem

- Farmers sell blind. They don't know what Mile 1 or Oil Mill is paying today, so middlemen set the price.
- A lot of produce is lost after harvest. Tomatoes, pepper and cassava rot within days.
- Most market tools are apps in English. Our users are on WhatsApp, often speaking Pidgin, often preferring voice.

## What it does

| User sends | OjaSense replies |
|---|---|
| "How much be garri for market now?" | Latest price per market, or a reference range if no local report yet |
| Voice note: "I get 3 basket tomatoes, where I go sell am fast?" | Transcribes, names the market paying most, adds a storage tip |
| "Pepper don dey spoil for me" | Practical fix (shade, airflow, sun-dry and sell as dried pepper) |
| Market agent: `PRICE garri Mile 1 26000` | Saves a live price report that every user sees |

Prices come from **market agents** (traders or volunteers at Mile 1, Oil Mill, Rumuokoro, Creek Road, Choba) who post prices on WhatsApp. Until a market has a report, the bot uses a reference range (Lagos wholesale survey, Nov 2026) and says so. The AI is told never to invent prices.

## How it works

```
WhatsApp (Twilio) ──> /whatsapp webhook ──> voice note? ──> Whisper (speech to text)
                                    │
                                    └──> PRICE command from agent? ──> SQLite price reports
                                    │
                                    └──> LLM (Llama 3.3 on Groq) + price data + storage tips ──> reply in Pidgin/English
```

- `app/main.py`: WhatsApp webhook, web demo API, price board API
- `app/ai.py`: speech-to-text, LLM prompt, no-AI fallback so the bot never goes silent
- `app/prices.py`: price book (seed data + live agent reports)
- `data/prices.json`: crops, units, reference prices, storage tips
- `static/index.html`: web demo (WhatsApp-style chat + live price board) for judges

Any OpenAI-compatible API works. To use io.intelligence or OpenAI instead of Groq, change `LLM_BASE_URL`, `LLM_MODEL` and the key.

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

## Deploy with Twilio instead (about 20 minutes)

1. **Groq key:** sign up at console.groq.com, create an API key (free tier).
2. **Push to GitHub** (new repo, upload this folder).
3. **Render:** render.com > New > Blueprint > pick the repo. It reads `render.yaml`. Fill in `LLM_API_KEY`. You get a URL like `https://ojasense.onrender.com`. Open it: the web demo should work.
4. **Twilio WhatsApp sandbox:** console.twilio.com > Messaging > Try it out > Send a WhatsApp message. Join the sandbox from your phone (send the join code). In *Sandbox settings*, set "When a message comes in" to `https://<your-render-url>/whatsapp` (POST).
5. Back in Render, add `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `PUBLIC_BASE_URL` (your Render URL) and `AGENT_NUMBERS` (your number, e.g. `+2348012345678`).
6. From WhatsApp: send `PRICE garri Mile 1 26000`, then ask "how much be garri?".

Notes: Render's free plan sleeps after inactivity (first message can take ~50s; open the URL before demoing) and its disk resets on redeploy, so agent reports are wiped then. For production, move reports to Postgres.

## Roadmap

- Price alerts ("tell me when tomatoes pass N60k for Mile 1")
- Buyer matching: connect farmers with restaurants and caterers
- More languages (Ikwerre, Kalabari, Efik for Calabar)
- Agent rewards for consistent price reporting
