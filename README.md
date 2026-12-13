# Autonomous 24/7 Telegram Agent for `@tdsiitmbot`

Python-based autonomous Telegram **Userbot** (Telethon `StringSession`) that monitors `@tdsiitmbot` 24/7, sends `/test_agent` once on first startup, solves incoming text, image, PDF, URL, and data questions using Google Gemini (`google-genai`) with sandboxed Python/HTTP/GitHub tools, and replies safely under a strict **5 messages / 60s** rate limiter.

## Features
- **First-Time `/test_agent` Trigger**: Automatically sends `/test_agent` to `@tdsiitmbot` on first launch and saves state in `data/state.json` so container restarts do not repeat it.
- **Multimodal & Tool-Assisted Solving**: Handles text, inline buttons, replied-to messages, images, PDFs, CSV/JSON files, HTTP URLs (`fetch_url`), GitHub REST API (`github_api`), and deterministic Python calculations (`run_python`) before returning strict Pydantic `AgentDecision` output.
- **Anti-Ban Protection**: Sliding-window rate limiter (max 5 outgoing messages / 60s), 1.5s pre-send pause, `FloodWaitError` backoff, sequential `asyncio.Queue`, and duplicate message protection.
- **24/7 Resilience**: Auto-reconnect with exponential backoff, graceful `SIGINT`/`SIGTERM` shutdown, and built-in `/health` HTTP server on `$PORT` (default `8080`).

## 1. Local Setup & One-Time Auth (`TELEGRAM_SESSION`)

1. Install dependencies (with `uv` or `pip`):
   ```bash
   pip install -r requirements.txt
   # or: uv sync
   ```
2. Copy `.env.example` to `.env` and fill in:
   - `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from https://my.telegram.org
   - `GEMINI_API_KEY` from Google AI Studio
   - `TARGET_BOT=tdsiitmbot`
3. Run `auth.py` once locally (enter your phone number + OTP):
   ```bash
   python auth.py
   ```
4. Paste the printed `TELEGRAM_SESSION=...` string into `.env`.

## 2. Deploy 24/7 (Cloud / Linux VPS)

### Option A: Docker Compose (VPS)
```bash
git clone <your-repo-url>
cd telegram-bot
cp .env.example .env && nano .env   # fill in TELEGRAM_*, GEMINI_API_KEY, etc.
docker compose up -d --build
docker compose logs -f
```
Check health anytime at `http://<SERVER_IP>:8080/health` (or dashboard at `/`).

### Option B: Railway / Render / Fly.io / Koyeb
1. Push this repo (never `.env`) to GitHub.
2. Create a new service from the repo using the included `Dockerfile`.
3. Set environment variables in the platform dashboard (`TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION`, `TARGET_BOT=tdsiitmbot`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `RUN_TEST_AGENT_ON_FIRST_START=true`).
4. Deploy — on first boot it connects to Telegram, sends `/test_agent` to `@tdsiitmbot`, and monitors 24/7.

### Option C: Direct Linux (`systemd`)
```bash
sudo mkdir -p /opt/telegram-bot && sudo chown $USER:$USER /opt/telegram-bot
git clone <your-repo-url> /opt/telegram-bot
cd /opt/telegram-bot
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && nano .env
sudo cp telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now telegram-bot
sudo journalctl -u telegram-bot -f
```
