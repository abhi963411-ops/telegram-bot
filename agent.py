import asyncio
import html
import json
import logging
import mimetypes
import os
import shutil
import signal
import sys
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("tdsiitmbot-agent")

DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", "./workspace")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = DATA_DIR / "state.json"

GEMINI_MULTIMODAL_MIMES = (
    "image/",
    "audio/",
    "video/",
    "application/pdf",
)


# -------------------------
# Configuration & State
# -------------------------


@dataclass
class Settings:
    api_id: int
    api_hash: str
    session_str: str
    targets: list[str]
    primary_target: str
    gemini_api_key: str
    gemini_model: str
    github_token: str
    run_test_agent_on_first_start: bool
    force_test_agent: bool
    port: int
    max_tool_turns: int


def parse_targets(raw: str) -> list[str]:
    items = []
    for part in raw.split(","):
        cleaned = part.strip().lstrip("@")
        if cleaned and cleaned not in items:
            items.append(cleaned)
    return items or ["tdsiitmbot"]


def load_settings() -> Settings:
    api_id_raw = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    session_str = os.getenv("TELEGRAM_SESSION", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()

    missing = []
    if not api_id_raw.isdigit() or api_id_raw == "12345678":
        missing.append("TELEGRAM_API_ID")
    if not api_hash or api_hash == "your_api_hash_here":
        missing.append("TELEGRAM_API_HASH")
    if not session_str or session_str == "your_generated_string_session_here":
        missing.append("TELEGRAM_SESSION (run `python auth.py` locally first)")
    if not gemini_api_key or gemini_api_key == "your_gemini_api_key_here":
        missing.append("GEMINI_API_KEY")

    if missing:
        raise RuntimeError("Missing or placeholder env vars: " + ", ".join(missing))

    targets = parse_targets(os.getenv("TARGET_BOT", "tdsiitmbot"))
    return Settings(
        api_id=int(api_id_raw),
        api_hash=api_hash,
        session_str=session_str,
        targets=targets,
        primary_target=targets[0],
        gemini_api_key=gemini_api_key,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        run_test_agent_on_first_start=os.getenv(
            "RUN_TEST_AGENT_ON_FIRST_START", "true"
        ).strip().lower()
        in ("1", "true", "yes"),
        force_test_agent=os.getenv("FORCE_TEST_AGENT", "false").strip().lower()
        in ("1", "true", "yes"),
        port=int(os.getenv("PORT", "8080")),
        max_tool_turns=int(os.getenv("MAX_TOOL_TURNS", "6")),
    )


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("test_agent_sent", False)
                data.setdefault("processed_ids", [])
                data.setdefault("answered_count", 0)
                return data
        except Exception:
            pass
    return {"test_agent_sent": False, "processed_ids": [], "answered_count": 0}


def save_state(state: dict[str, Any]) -> None:
    # Keep processed_ids bounded
    if len(state.get("processed_ids", [])) > 500:
        state["processed_ids"] = state["processed_ids"][-500:]
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


# -------------------------
# Structured Output Schema
# -------------------------


class AgentDecision(BaseModel):
    is_question: bool = Field(
        description=(
            "True ONLY if the message is a question, challenge, or task expecting a reply. "
            "False for acknowledgments, greetings, 'Correct!', 'Wrong!', scores, or status notices."
        )
    )
    reasoning: str = Field(
        description="Concise step-by-step reasoning and verification of instructions."
    )
    answer: str = Field(
        description=(
            "Exact final answer formatted strictly according to the question's instructions "
            "(no markdown fencing or extra chatter unless requested). Empty string if is_question is False."
        )
    )


SYSTEM_PROMPT = """
You are an autonomous 24/7 agent solving questions from @tdsiitmbot (IIT Madras Tools in Data Science).

Core rules:
1. Carefully determine whether the incoming message is an actual question or task expecting an answer.
   - Set is_question=False for acknowledgments, welcome banners, "Correct!", "Incorrect", score updates, or status notices.
2. Follow EVERY instruction in the question strictly:
   - Obey exact output formats (JSON, CSV, single number, exact rounding/decimal places, URL, code, lowercase/uppercase, etc.).
   - If the message asks you to reply with a command prefix (such as `/test_agent <answer>`), you MUST include that exact command prefix in `answer`.
   - Never add extra commentary like "The answer is:" unless the instructions ask for an explanation.
3. Use your tools whenever accuracy depends on calculation, parsing, attached files, URLs, or GitHub:
   - Call `run_python` for math, statistics, dates, hashes, base64, JSON/CSV/SQL/regex, or parsing downloaded attachments in the message workspace.
   - Call `fetch_url` if the question gives a URL to inspect or download data from.
   - Call `github_api` if the question requires inspecting or interacting with GitHub via GITHUB_TOKEN.
4. Put ONLY the exact final submission string in `answer`.
""".strip()


# -------------------------
# Rate Limiter & Runtime Status
# -------------------------


class SlidingWindowRateLimiter:
    """Strictly limits outgoing messages to at most `max_calls` per `window_seconds`."""

    def __init__(self, max_calls: int = 5, window_seconds: float = 60.0):
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            while self._timestamps and (now - self._timestamps[0]) >= self.window_seconds:
                self._timestamps.popleft()

            if len(self._timestamps) >= self.max_calls:
                wait_time = self.window_seconds - (now - self._timestamps[0]) + 1.0
                log.warning(
                    f"Rate limit ({self.max_calls}/{int(self.window_seconds)}s) reached. "
                    f"Sleeping {wait_time:.1f}s..."
                )
                await asyncio.sleep(wait_time)
                now = time.monotonic()
                while self._timestamps and (now - self._timestamps[0]) >= self.window_seconds:
                    self._timestamps.popleft()

            self._timestamps.append(time.monotonic())


recent_events: list[str] = []
runtime_status: dict[str, Any] = {
    "started_at": datetime.now(timezone.utc).isoformat(),
    "connected": False,
    "account": None,
    "targets": [],
    "test_agent_sent": False,
    "processed_count": 0,
    "answered_count": 0,
    "last_message_at": None,
}


def record_event(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    recent_events.append(f"[{ts}] {msg}")
    if len(recent_events) > 100:
        recent_events.pop(0)


# -------------------------
# Solver Tools (Python, URL, GitHub)
# -------------------------


async def tool_run_python(code: str, msg_dir: Path) -> str:
    script = msg_dir / "_solve.py"
    script.write_text(code, encoding="utf-8")
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(script),
            cwd=str(msg_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
        out = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        return f"EXIT CODE: {proc.returncode}\nSTDOUT:\n{out}\nSTDERR:\n{err}"[:8000]
    except asyncio.TimeoutError:
        return "ERROR: Python execution timed out after 30s."
    except Exception as e:
        return f"ERROR running Python: {e}"


async def tool_fetch_url(
    url: str,
    msg_dir: Path,
    method: str = "GET",
    save_as: str | None = None,
) -> str:
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20) as http:
            resp = await http.request(method.upper(), url)
            if save_as:
                safe_name = Path(save_as).name
                dest = msg_dir / safe_name
                dest.write_bytes(resp.content)
                return (
                    f"HTTP {resp.status_code} ({resp.headers.get('content-type', '')}), "
                    f"saved {len(resp.content)} bytes to ./{safe_name}"
                )
            ct = resp.headers.get("content-type", "")
            text = resp.text
            return f"HTTP {resp.status_code} ({ct})\n{text[:10000]}"
    except Exception as e:
        return f"ERROR fetching URL: {e}"


async def tool_github_api(
    endpoint: str,
    github_token: str,
    method: str = "GET",
    body_json: str = "",
) -> str:
    if not github_token or github_token == "ghp_your_github_token_here":
        return "ERROR: GITHUB_TOKEN is not configured."
    url = (
        endpoint
        if endpoint.startswith("https://")
        else f"https://api.github.com/{endpoint.lstrip('/')}"
    )
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        payload = json.loads(body_json) if body_json.strip() else None
        async with httpx.AsyncClient(headers=headers, timeout=20) as http:
            resp = await http.request(method.upper(), url, json=payload)
            return f"HTTP {resp.status_code}\n{resp.text[:10000]}"
    except Exception as e:
        return f"ERROR calling GitHub API: {e}"


TOOL_DECLARATIONS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="run_python",
            description="Execute Python 3 code in the message workspace (which contains any downloaded attachments) and return stdout/stderr.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "code": types.Schema(type=types.Type.STRING, description="Python code to execute.")
                },
                required=["code"],
            ),
        ),
        types.FunctionDeclaration(
            name="fetch_url",
            description="Fetch an HTTP/HTTPS URL (optionally saving binary/large payloads to a local file in workspace for run_python).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "url": types.Schema(type=types.Type.STRING),
                    "method": types.Schema(type=types.Type.STRING),
                    "save_as": types.Schema(type=types.Type.STRING),
                },
                required=["url"],
            ),
        ),
        types.FunctionDeclaration(
            name="github_api",
            description="Call GitHub REST API endpoint (e.g. 'user', 'repos/owner/repo/contents/path') using configured GITHUB_TOKEN.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "endpoint": types.Schema(type=types.Type.STRING),
                    "method": types.Schema(type=types.Type.STRING),
                    "body_json": types.Schema(type=types.Type.STRING),
                },
                required=["endpoint"],
            ),
        ),
    ]
)


# -------------------------
# Gemini Multimodal + Tool Solver
# -------------------------


def _guess_mime(event: events.NewMessage.Event, raw_bytes: bytes) -> str:
    if getattr(event, "file", None) and event.file.mime_type:
        return event.file.mime_type
    if getattr(event, "file", None) and event.file.name:
        guessed, _ = mimetypes.guess_type(event.file.name)
        if guessed:
            return guessed
    if raw_bytes.startswith(b"%PDF"):
        return "application/pdf"
    if raw_bytes.startswith(b"\x89PNG"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return "application/octet-stream"


async def build_message_parts(
    event: events.NewMessage.Event, msg_dir: Path
) -> list[Any]:
    sections: list[str] = []

    if event.is_reply:
        try:
            replied = await event.get_reply_message()
            if replied and replied.raw_text:
                sections.append(f"--- REPLIED-TO MESSAGE ---\n{replied.raw_text}")
        except Exception:
            pass

    if event.raw_text:
        sections.append(f"--- MESSAGE TEXT ---\n{event.raw_text}")

    # Capture inline keyboard button labels/URLs if the bot includes them
    if getattr(event.message, "reply_markup", None) and getattr(
        event.message.reply_markup, "rows", None
    ):
        btn_lines = []
        for row in event.message.reply_markup.rows:
            for btn in getattr(row, "buttons", []):
                label = getattr(btn, "text", "")
                url = getattr(btn, "url", "")
                btn_lines.append(f"- {label}" + (f" ({url})" if url else ""))
        if btn_lines:
            sections.append("--- INLINE BUTTONS ---\n" + "\n".join(btn_lines))

    parts: list[Any] = []
    if event.media:
        try:
            raw_bytes = await event.download_media(bytes)
            if isinstance(raw_bytes, (bytes, bytearray)) and len(raw_bytes) > 0:
                data = bytes(raw_bytes)
                mime = _guess_mime(event, data)
                orig_name = (
                    Path(event.file.name).name
                    if getattr(event, "file", None) and event.file.name
                    else f"attachment{mimetypes.guess_extension(mime) or '.bin'}"
                )
                saved_path = msg_dir / orig_name
                saved_path.write_bytes(data)
                sections.append(
                    f"--- ATTACHMENT ---\nSaved in workspace as `./{orig_name}` "
                    f"({len(data)} bytes, mime={mime})"
                )

                if mime.startswith(GEMINI_MULTIMODAL_MIMES):
                    parts.append(types.Part.from_bytes(data=data, mime_type=mime))
                elif mime.startswith("text/") or orig_name.endswith(
                    (".csv", ".json", ".txt", ".md", ".py", ".sql", ".xml", ".yaml", ".yml")
                ):
                    preview = data.decode("utf-8", errors="replace")[:8000]
                    sections.append(f"--- ATTACHMENT CONTENT PREVIEW ({orig_name}) ---\n{preview}")
        except Exception as e:
            sections.append(f"--- ATTACHMENT DOWNLOAD ERROR ---\n{e}")

    prompt_text = "\n\n".join(sections) if sections else "(Empty message)"
    return [prompt_text, *parts]


async def generate_with_retry(
    gemini_client: genai.Client,
    primary_model: str,
    contents: list[Any],
    config: types.GenerateContentConfig,
    max_attempts: int = 6,
):
    """Call Gemini generate_content with exponential backoff on 503/429 transient errors."""
    fallback_raw = os.getenv("GEMINI_FALLBACK_MODELS", "")
    models = [primary_model] + [m.strip() for m in fallback_raw.split(",") if m.strip()]
    last_err: Exception | None = None

    for attempt in range(max_attempts):
        model = models[min(attempt, len(models) - 1)]
        try:
            return await gemini_client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as e:
            last_err = e
            err_txt = str(e).upper()
            if any(k in err_txt for k in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "500")):
                delay = min(30, 2 ** (attempt + 1))
                log.warning(
                    f"Gemini transient error ({model}, attempt {attempt + 1}/{max_attempts}); "
                    f"retrying in {delay}s: {str(e)[:120]}"
                )
                await asyncio.sleep(delay)
                continue
            raise
    raise last_err  # type: ignore[misc]


async def solve_message(
    gemini_client: genai.Client,
    settings: Settings,
    event: events.NewMessage.Event,
) -> AgentDecision:
    msg_dir = WORKSPACE_DIR / f"msg_{event.chat_id}_{event.id}"
    msg_dir.mkdir(parents=True, exist_ok=True)

    try:
        initial_parts = await build_message_parts(event, msg_dir)
        contents: list[Any] = [
            types.Content(
                role="user",
                parts=[
                    p if isinstance(p, types.Part) else types.Part.from_text(text=str(p))
                    for p in initial_parts
                ],
            )
        ]

        # Stage 1: Allow tool calls (Python, HTTP fetch, GitHub API) to solve accurately
        for turn in range(settings.max_tool_turns):
            resp = await generate_with_retry(
                gemini_client,
                settings.gemini_model,
                contents,
                types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    tools=[TOOL_DECLARATIONS],
                    temperature=0.1,
                ),
            )
            if not resp.candidates:
                break

            candidate_content = resp.candidates[0].content
            if candidate_content:
                contents.append(candidate_content)

            fn_calls = resp.function_calls or []
            if not fn_calls:
                break

            fn_responses: list[types.Part] = []
            for fc in fn_calls:
                args = fc.args or {}
                log.info(f"Tool call (turn {turn + 1}): {fc.name}({list(args.keys())})")
                if fc.name == "run_python":
                    res = await tool_run_python(str(args.get("code", "")), msg_dir)
                elif fc.name == "fetch_url":
                    res = await tool_fetch_url(
                        str(args.get("url", "")),
                        msg_dir,
                        method=str(args.get("method", "GET")),
                        save_as=args.get("save_as"),
                    )
                elif fc.name == "github_api":
                    res = await tool_github_api(
                        str(args.get("endpoint", "")),
                        settings.github_token,
                        method=str(args.get("method", "GET")),
                        body_json=str(args.get("body_json", "")),
                    )
                else:
                    res = f"Unknown tool: {fc.name}"

                log.info(f"Tool result ({fc.name}): {res[:180]}")
                fn_responses.append(
                    types.Part.from_function_response(
                        name=fc.name,
                        response={"result": res},
                    )
                )

            contents.append(types.Content(role="user", parts=fn_responses))

        # Stage 2: Extract final strict Pydantic AgentDecision
        contents.append(
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text="Now output the final AgentDecision JSON with is_question, reasoning, and exact answer."
                    )
                ],
            )
        )
        final_resp = await generate_with_retry(
            gemini_client,
            settings.gemini_model,
            contents,
            types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=AgentDecision,
                temperature=0.0,
            ),
        )
        return AgentDecision.model_validate_json(final_resp.text)
    finally:
        shutil.rmtree(msg_dir, ignore_errors=True)


# -------------------------
# Telegram Sending & Worker
# -------------------------


async def send_safely(
    tg_client: TelegramClient,
    rate_limiter: SlidingWindowRateLimiter,
    entity: Any,
    text: str,
    reply_to: int | None = None,
) -> None:
    await rate_limiter.acquire()
    await asyncio.sleep(1.5)
    try:
        await tg_client.send_message(entity, text, reply_to=reply_to)
        log.info(f"Sent message: {text[:120]}")
        record_event(f"SENT: {text[:120]}")
    except FloodWaitError as e:
        log.error(f"Telegram FloodWaitError: sleeping {e.seconds + 2}s")
        await asyncio.sleep(e.seconds + 2)
        await tg_client.send_message(entity, text, reply_to=reply_to)
        log.info(f"Sent message after FloodWait: {text[:120]}")


async def worker(
    tg_client: TelegramClient,
    gemini_client: genai.Client,
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
    queue: asyncio.Queue[events.NewMessage.Event],
    state: dict[str, Any],
) -> None:
    while True:
        event = await queue.get()
        try:
            msg_key = f"{event.chat_id}:{event.id}"
            if msg_key in state["processed_ids"]:
                continue

            msg_text = (event.raw_text or "").strip()
            if not msg_text and not event.media:
                continue

            preview = msg_text[:120] if msg_text else "<media attachment>"
            log.info(f"Incoming [{msg_key}]: {preview}")
            record_event(f"INCOMING [{msg_key}]: {preview}")
            runtime_status["last_message_at"] = datetime.now(timezone.utc).isoformat()

            decision = await solve_message(gemini_client, settings, event)
            log.info(
                f"Decision | is_question={decision.is_question} | answer={decision.answer[:100]}"
            )
            record_event(
                f"DECISION is_question={decision.is_question} answer={decision.answer[:100]}"
            )

            state["processed_ids"].append(msg_key)
            runtime_status["processed_count"] += 1

            if decision.is_question and decision.answer.strip():
                await send_safely(
                    tg_client,
                    rate_limiter,
                    event.chat_id,
                    decision.answer.strip(),
                )
                state["answered_count"] = int(state.get("answered_count", 0)) + 1
                runtime_status["answered_count"] = state["answered_count"]
            else:
                log.info("Ignored non-question message.")

            save_state(state)
        except Exception as e:
            log.exception(f"Error processing message: {e}")
            record_event(f"ERROR: {e}")
        finally:
            queue.task_done()


# -------------------------
# Built-in Health HTTP Server
# -------------------------


def _http_response(status: int, content_type: str, body: str) -> bytes:
    encoded = body.encode("utf-8")
    reason = "OK" if status == 200 else "Not Found"
    return (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}; charset=utf-8\r\n"
        f"Content-Length: {len(encoded)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii") + encoded


async def handle_http_client(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    try:
        raw = await asyncio.wait_for(reader.read(8192), timeout=5)
        if not raw:
            return
        req_line = raw.decode("utf-8", errors="replace").split("\r\n")[0].split(" ")
        path = req_line[1] if len(req_line) >= 2 else "/"

        if path.startswith("/health"):
            writer.write(
                _http_response(200, "application/json", json.dumps(runtime_status))
            )
            await writer.drain()
            return

        if path == "/":
            events_html = html.escape("\n".join(recent_events[-40:]))
            body = (
                "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                "<meta http-equiv='refresh' content='15'>"
                "<title>tdsiitmbot 24/7 Agent</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:850px;margin:2rem auto;"
                "padding:0 1rem;background:#0f172a;color:#e2e8f0}"
                "pre{background:#1e293b;padding:1rem;border-radius:8px;overflow:auto}</style>"
                "</head><body>"
                "<h1>@tdsiitmbot Autonomous 24/7 Agent</h1>"
                f"<p><strong>Connected:</strong> {runtime_status['connected']} | "
                f"<strong>Targets:</strong> {html.escape(', '.join(runtime_status['targets']))} | "
                f"<strong>/test_agent sent:</strong> {runtime_status['test_agent_sent']} | "
                f"<strong>Answered:</strong> {runtime_status['answered_count']}</p>"
                f"<h2>Recent Activity</h2><pre>{events_html or 'Waiting for messages...'}</pre>"
                "</body></html>"
            )
            writer.write(_http_response(200, "text/html", body))
            await writer.drain()
            return

        writer.write(_http_response(404, "text/plain", "Not Found"))
        await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def start_health_server(port: int) -> asyncio.AbstractServer | None:
    if port <= 0:
        return None
    srv = await asyncio.start_server(handle_http_client, "0.0.0.0", port)
    log.info(f"Health/status server listening on http://0.0.0.0:{port}/health")
    return srv


# -------------------------
# 24/7 Main Loop & Reconnect
# -------------------------


async def run_agent() -> None:
    settings = load_settings()
    state = load_state()
    runtime_status["targets"] = settings.targets
    runtime_status["test_agent_sent"] = bool(state.get("test_agent_sent"))
    runtime_status["answered_count"] = int(state.get("answered_count", 0))

    gemini_client = genai.Client(api_key=settings.gemini_api_key)
    rate_limiter = SlidingWindowRateLimiter(max_calls=5, window_seconds=60.0)
    queue: asyncio.Queue[events.NewMessage.Event] = asyncio.Queue()
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    health_server = await start_health_server(settings.port)
    backoff = 5

    try:
        while not stop_event.is_set():
            tg_client = TelegramClient(
                StringSession(settings.session_str),
                settings.api_id,
                settings.api_hash,
            )
            worker_task: asyncio.Task[None] | None = None
            try:
                await tg_client.start()
                me = await tg_client.get_me()
                runtime_status["connected"] = True
                runtime_status["account"] = getattr(me, "username", None) or getattr(
                    me, "first_name", "user"
                )
                log.info(
                    f"Logged in as {me.first_name} (@{me.username}). "
                    f"Listening to {['@' + t for t in settings.targets]}..."
                )
                record_event(f"Connected as @{me.username}; listening to {settings.targets}")

                @tg_client.on(events.NewMessage(chats=settings.targets, incoming=True))
                async def on_new_message(event: events.NewMessage.Event) -> None:
                    if not event.out:
                        await queue.put(event)

                worker_task = asyncio.create_task(
                    worker(tg_client, gemini_client, settings, rate_limiter, queue, state)
                )

                # First-time /test_agent command
                should_test = settings.force_test_agent or (
                    settings.run_test_agent_on_first_start
                    and not state.get("test_agent_sent", False)
                )
                if should_test:
                    log.info(
                        f"First-time startup check: sending /test_agent to @{settings.primary_target}..."
                    )
                    entity = await tg_client.get_input_entity(settings.primary_target)
                    await send_safely(tg_client, rate_limiter, entity, "/test_agent")
                    state["test_agent_sent"] = True
                    state["test_agent_sent_at"] = datetime.now(timezone.utc).isoformat()
                    save_state(state)
                    runtime_status["test_agent_sent"] = True

                backoff = 5
                disconnect_task = asyncio.create_task(tg_client.run_until_disconnected())
                stop_wait_task = asyncio.create_task(stop_event.wait())
                done, pending = await asyncio.wait(
                    [disconnect_task, stop_wait_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()

            except asyncio.CancelledError:
                break
            except Exception as e:
                runtime_status["connected"] = False
                log.exception(f"Connection error, reconnecting in {backoff}s: {e}")
                record_event(f"Reconnect scheduled in {backoff}s: {e}")
            finally:
                runtime_status["connected"] = False
                if worker_task:
                    worker_task.cancel()
                try:
                    await tg_client.disconnect()
                except Exception:
                    pass

            if not stop_event.is_set():
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(60, backoff * 2)
    finally:
        if health_server:
            health_server.close()
            await health_server.wait_closed()
        log.info("Agent stopped cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(run_agent())
    except KeyboardInterrupt:
        pass
