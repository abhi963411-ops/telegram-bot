import asyncio

import pytest

from app.ai.gemini_client import GeminiClient, GeminiError


def test_unavailable_model_error_lists_models(monkeypatch):
    client = GeminiClient("test-key", "unknown-model")
    monkeypatch.setattr(
        client,
        "_list_model_names",
        lambda: ["gemini-4-hydrogen"],
    )

    with pytest.raises(GeminiError, match="Available models include: gemini-4-hydrogen"):
        asyncio.run(client.verify_model())
