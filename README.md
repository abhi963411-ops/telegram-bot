# Telegram AI Question Assistant

A Python 3.11+ Telegram bot for authorized study and practice questions. It uses Gemini for
instruction analysis, solving, and verification, SQLite for message memory, and an asyncio
worker queue. It is not designed to submit restricted assessments or impersonate a student.

## Features

- Monitors one configured Telegram group and avoids duplicate message IDs.
- Classifies questions before solving and asks for missing information.
- Keeps short relevant context instead of sending the entire group history.
- Retries temporary Gemini failures with bounded exponential backoff.
- Checks Python answer blocks with `ast.parse`; code is never executed on the host.
- Stores questions, results, status, and errors in SQLite.
- Provides `/start`, `/status`, `/help`, `/ask`, `/explain`, `/retry`, `/history`, and `/settings`.
- Exposes a local health endpoint at `http://127.0.0.1:8765/health`.

## 1. Prerequisites

- Windows with Python 3.11 or newer.
- A Telegram bot token from [BotFather](https://t.me/BotFather).
- A Google Gemini API key.
- A Telegram group ID.

In PowerShell:

```powershell
cd C:\Users\acer\Documents\telegram-bot
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
copy .env.example .env
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## 2. Configure Telegram

1. Create or open a bot with BotFather and copy its token.
2. Add the bot to the existing group.
3. Make it an administrator only if the group setup requires it. It can usually read ordinary
   messages only when privacy mode is disabled.
4. Disable privacy mode with `/setprivacy` in BotFather if ordinary group messages should be
   visible. If the bot is not receiving messages, first remove and re-add the bot after changing
   privacy mode.
5. Grant only the needed permissions (for example, read messages and send messages).

Telegram privacy mode means a bot in a group may receive only commands, replies to the bot,
and some service messages unless privacy mode is disabled. Never assume message visibility
without confirming group and privacy settings.

### Obtain the numeric group ID

1. Add your assistant bot to the intended group. This project’s bot username is `@my234tbot`
   for the token currently configured locally.
2. In that group, send `/start@my234tbot` (or `/id@my234tbot`). The command works with privacy
   mode enabled. The bot must be a group member.
3. Stop any running instance of this assistant so it is not polling at the same time.
4. Open this URL privately in your browser, replacing the placeholder with your bot token:
   `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getUpdates`
5. In the JSON response, find the command update’s `message.chat.id` and confirm its `title`
   matches your intended group. Group IDs are numeric and normally negative; do not enter a
   username such as `@tdsiitmbot`.
6. Put that number in `TELEGRAM_GROUP_ID` in `.env`, then start the assistant again.

The URL contains your bot token: do not share it, paste it into public sites, or include it in
screenshots. If `getUpdates` reports a conflict, another polling process is running. If there is
no update, make sure the assistant bot is in the group and send the command again. Once running,
`/id` replies with the current chat ID and chat type.

This assistant can only monitor groups where its own bot is a member. It cannot read another
bot’s private chat (for example, a direct chat with `@tdsiitmbot`).

Do not publish the bot token or API key. The bot never includes secrets in Telegram responses.

## 3. Configure Gemini

Create or obtain a key in Google AI Studio. Set these values in `.env`:

```dotenv
GEMINI_API_KEY=your_real_key
GEMINI_MODEL=gemini-4-hydrogen
TELEGRAM_BOT_TOKEN=your_real_token
TELEGRAM_GROUP_ID=-1001234567890
DATABASE_PATH=./data/assistant.db
MAX_CONCURRENT_TASKS=3
AUTHORIZED_ADMIN_IDS=
```

`gemini-4-hydrogen` is the documented Gemini API model ID for Gemini 4 Hydrogen. Google’s current
pricing page lists its standard tier as free of charge for input and output tokens, subject to
free-tier quotas and availability for your account/region. The same page lists free-tier content
as potentially used to improve Google products; avoid sending sensitive or private group content
on the free tier. Check the current [model documentation](https://ai.google.dev/gemini-api/docs/models)
and [pricing and tier details](https://ai.google.dev/gemini-api/docs/pricing) before deployment,
since limits and availability can change.

The startup process checks that the configured model is listed for the API key and fails clearly
if it is unavailable. Override `GEMINI_MODEL` in `.env` if needed.

## 4. Run

Start the bot:

```powershell
python run.py
```

It will initialize SQLite, verify the configured Gemini model, start polling, and expose
`/health`. Check health with:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
```

Stop it with `Ctrl+C`.

## 5. Commands

- `/start` - Explain the bot.
- `/status` - Report operational status.
- `/id` - Show the numeric ID and type of the current chat.
- `/help` - List commands.
- `/ask <question>` - Ask directly.
- `/explain` - Ask for a simpler explanation.
- `/retry` - Reserved for retry workflow guidance.
- `/history` - Show recent processed questions.
- `/settings` - Show safe configuration information to authorized users.

Set `AUTHORIZED_ADMIN_IDS` to a comma-separated Telegram user ID list to restrict `/settings`.
An empty list currently allows all users to view safe settings.

## 6. Testing

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
```

Tests use temporary SQLite databases and mocks. No real Telegram or Gemini API call is made.

## 7. Troubleshooting

- **Unauthorized Telegram:** verify the token and that BotFather has not revoked it.
- **Bot sees no group messages:** disable privacy mode, remove/re-add the bot, and confirm admin
  or read-message permissions.
- **Wrong group:** use the negative chat ID, not the public username.
- **Gemini model unavailable:** set a model identifier returned for your account; verify API
  key and network access.
- **429 or temporary Gemini errors:** the client retries and applies bounded backoff.
- **Database locked:** stop other bot instances and let SQLite finish pending writes.
- **Health endpoint unavailable:** change `HEALTH_HOST` or `HEALTH_PORT`.
- **Python syntax is checked but code is not run:** this is intentional security behavior.
  Generated code should not execute arbitrary downloaded or Telegram-supplied content.

## 8. Security and operation

- Never commit `.env`.
- Restrict the `.env` file and VPS host.
- Incoming text and links are untrusted and cannot change system instructions.
- Downloaded files are not automatically executed.
- Use one bot instance for the configured database.
- Back up `data/assistant.db` and keep the bot process under a service manager.

## 9. 24/7 VPS deployment

The same project can run on a Linux VPS with Python 3.11+, but the local instructions above
apply to Windows. Example process management:

```bash
sudo apt update
sudo apt install python3 python3-venv
cd /opt/telegram-bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
```

Use systemd or Docker to restart the process after failure/reboot. Configure a firewall to
expose only SSH and the optional health port. For public health access, put it behind a
protected reverse proxy; do not expose Gemini or Telegram secrets.
