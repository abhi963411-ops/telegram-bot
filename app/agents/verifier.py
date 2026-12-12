from app.ai.gemini_client import GeminiClient
from app.ai.prompts import VERIFIER_SYSTEM
from app.database.models import Analysis, Solution, Verification
from app.services.code_validator import extract_python_blocks, validate_python_syntax


class Verifier:
    def __init__(self, gemini: GeminiClient):
        self.gemini = gemini

    async def verify(self, analysis: Analysis, solution: Solution) -> Verification:
        code_result = None
        blocks = extract_python_blocks(solution.code)
        if blocks:
            code_result = validate_python_syntax("\n\n".join(blocks))

        prompt = (
            f"ORIGINAL ANALYSIS:\n{analysis.model_dump_json(indent=2)}\n\n"
            f"SOLUTION:\n{solution.model_dump_json(indent=2)}\n\n"
            f"LOCAL CODE CHECK:\n"
            f"{code_result.summary if code_result else 'No code supplied'}"
        )
        response = await self.gemini.generate(VERIFIER_SYSTEM, prompt)
        data = self.gemini.parse_json(response, {})
        try:
            result = Verification.model_validate(data)
        except Exception:
            result = Verification(
                passed=False,
                summary="The verifier returned an unstructured result.",
                checks_performed=["Gemini completeness review"],
                issues=["Structured verification was unavailable"],
            )

        if code_result:
            result.checks_performed.extend(code_result.checks)
            if not code_result.passed:
                result.passed = False
                result.issues.append(code_result.summary)
        return result
