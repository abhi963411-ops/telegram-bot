from app.ai.gemini_client import GeminiClient
from app.ai.prompts import SOLVER_SYSTEM
from app.database.models import Analysis, Solution, Verification


class Solver:
    def __init__(self, gemini: GeminiClient):
        self.gemini = gemini

    async def solve(
        self,
        analysis: Analysis,
        context: list[dict],
        previous_solution: Solution | None = None,
        verification: Verification | None = None,
    ) -> Solution:
        context_text = "\n".join(
            f"- {item.get('original_text', '')[:500]}"
            for item in context[-3:]
        )
        prompt = (
            f"Recent relevant context:\n{context_text or '(none)'}\n\n"
            f"Structured question analysis:\n{analysis.model_dump_json(indent=2)}"
        )
        if previous_solution is not None and verification is not None:
            prompt += (
                "\n\nRevise your previous attempt to address these verifier findings. "
                "Keep the original instructions and constraints unchanged.\n"
                f"Previous attempt:\n{previous_solution.model_dump_json(indent=2)}\n"
                f"Verifier findings:\n{verification.model_dump_json(indent=2)}"
            )
        response = await self.gemini.generate(SOLVER_SYSTEM, prompt)
        data = self.gemini.parse_json(response, {})
        try:
            return Solution.model_validate(data)
        except Exception:
            return Solution(
                work=response,
                final_answer="Review the unstructured solution below.",
                explanation="The model returned a response that did not match the structured format.",
            )
