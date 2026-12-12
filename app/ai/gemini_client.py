import asyncio
import json
import logging
import re
from typing import Any

from google import genai

logger = logging.getLogger(__name__)


class GeminiError(RuntimeError):
    pass


class GeminiClient:
    def __init__(self, api_key: str, model: str, timeout: float = 60.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.client = genai.Client(api_key=api_key)

    async def verify_model(self) -> None:
        try:
            models = await asyncio.wait_for(
                asyncio.to_thread(self._list_model_names),
                timeout=self.timeout,
            )
            configured = self.model.lower()
            if configured not in models:
                raise GeminiError(
                    f"Gemini model '{self.model}' is unavailable. "
                    f"Available models include: {', '.join(models[:12])}"
                )
        except GeminiError:
            raise
        except Exception as exc:
            raise GeminiError(
                f"Could not verify Gemini model '{self.model}'. Check GEMINI_API_KEY and network access."
            ) from exc

    def _list_model_names(self) -> list[str]:
        names: list[str] = []
        for model in self.client.models.list():
            name = getattr(model, "name", "")
            names.append(name.lower())
            names.append(name.lower().split("/", 1)[-1])
        return list(dict.fromkeys(names))

    async def generate(self, system: str, prompt: str) -> str:
        last_error: Exception | None = None
        for attempt in range(4):
            try:
                response = await asyncio.wait_for(
                    self.client.aio.models.generate_content(
                        model=self.model,
                        contents=f"{system}\n\n{prompt}",
                    ),
                    timeout=self.timeout,
                )
                return response.text or ""
            except Exception as exc:
                last_error = exc
                text = str(exc).lower()
                if "api key" in text or "unauthenticated" in text or "permission" in text:
                    raise GeminiError("Gemini authentication or permission failed") from exc
                if "model" in text and ("not found" in text or "unsupported" in text):
                    raise GeminiError(f"Gemini model '{self.model}' is unavailable") from exc
                await asyncio.sleep(min(2 ** attempt, 8))
        raise GeminiError("Gemini request failed after retries") from last_error

    @staticmethod
    def parse_json(text: str, fallback: Any) -> Any:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start >= 0 and end > start:
                try:
                    return json.loads(cleaned[start:end + 1])
                except json.JSONDecodeError:
                    pass
        return fallback
