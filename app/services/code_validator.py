import ast
import re
import tempfile
from pathlib import Path


class CodeValidationResult:
    def __init__(self, passed: bool, summary: str, checks: list[str]):
        self.passed = passed
        self.summary = summary
        self.checks = checks


def extract_python_blocks(text: str) -> list[str]:
    blocks = re.findall(r"```(?:python|py)\s*(.*?)```", text, flags=re.I | re.S)
    if blocks:
        return [block.strip() for block in blocks if block.strip()]
    if "\n" in text or text.strip().startswith(("import ", "from ", "def ", "class ", "print(")):
        return [text.strip()] if text.strip() else []
    return []


def validate_python_syntax(code: str) -> CodeValidationResult:
    if not code:
        return CodeValidationResult(True, "No Python code supplied.", ["No code checked"])
    try:
        ast.parse(code)
        with tempfile.TemporaryDirectory(prefix="assignment-check-") as directory:
            Path(directory, "answer.py").write_text(code, encoding="utf-8")
        return CodeValidationResult(
            True,
            "Python syntax parsed successfully. Code was not executed.",
            ["Python AST parse succeeded", "Execution skipped for safety"],
        )
    except SyntaxError as exc:
        return CodeValidationResult(
            False,
            f"Python syntax error at line {exc.lineno}: {exc.msg}",
            ["Python AST parse failed"],
        )
