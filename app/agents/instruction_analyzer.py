from app.ai.gemini_client import GeminiClient
from app.ai.prompts import ANALYZER_SYSTEM
from app.database.models import Analysis


class InstructionAnalyzer:
    def __init__(self, gemini: GeminiClient):
        self.gemini = gemini

    async def analyze(self, text: str, context: list[dict]) -> Analysis:
        context_text = "\n".join(
            f"- {item.get('original_text', '')[:500]}"
            for item in context[-5:]
        )
        prompt = (
            f"Recent relevant context:\n{context_text or '(none)'}\n\n"
            f"Incoming message:\n{text[:12000]}"
        )
        response = await self.gemini.generate(ANALYZER_SYSTEM, prompt)
        data = self.gemini.parse_json(response, {})
        try:
            return Analysis.model_validate(data)
        except Exception:
            lower = text.lower()
            looks_like_question = "?" in text or any(
                word in lower for word in ("solve", "calculate", "explain", "what ", "how ", "why ")
            )
            return Analysis(
                is_question=looks_like_question,
                question=text,
                task="Unclear from the incoming message",
                missing_information=["The message could not be structurally classified."]
                if looks_like_question else [],
                confidence=0.2,
            )
