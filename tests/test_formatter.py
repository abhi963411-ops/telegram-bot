from app.telegram.formatter import format_response, split_message


def test_response_contains_real_line_breaks():
    response = format_response(
        "Q?",
        "Task: solve",
        "work",
        "why",
        "42",
        "Passed",
        [],
    )
    assert "Question:\nQ?" in response
    assert r"\n" not in response
    assert "*Question:*" not in response


def test_long_message_is_split():
    chunks = split_message("x" * 5000)
    assert len(chunks) == 2
    assert all(len(chunk) <= 3900 for chunk in chunks)
