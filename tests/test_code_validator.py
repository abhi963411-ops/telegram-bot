from app.services.code_validator import validate_python_syntax


def test_valid_python_syntax():
    result = validate_python_syntax("def add(a, b):\n    return a + b\n")
    assert result.passed
    assert "not executed" in result.summary


def test_invalid_python_syntax():
    result = validate_python_syntax("def broken(:\n    pass")
    assert not result.passed
