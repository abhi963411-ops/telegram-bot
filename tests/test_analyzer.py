import asyncio

from app.agents.instruction_analyzer import InstructionAnalyzer
from app.database.models import Analysis


class FakeGemini:
    def parse_json(self, text, fallback):
        return {
            "is_question": True,
            "question": "Calculate accuracy",
            "task": "Calculate accuracy",
            "missing_information": ["labels", "predictions"],
        }

    async def generate(self, system, prompt):
        return "{}"


def test_analyzer_extracts_missing_information():
    analyzer = InstructionAnalyzer(FakeGemini())
    result = asyncio.run(analyzer.analyze("Calculate accuracy", []))
    assert isinstance(result, Analysis)
    assert result.is_question
    assert "labels" in result.missing_information
