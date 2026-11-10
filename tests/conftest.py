import anthropic
import pytest


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    """Tests replay only: HYMNSTRING_LLM is replay and anthropic.Anthropic can't be built."""
    monkeypatch.setenv("HYMNSTRING_LLM", "replay")

    def refuse(*args, **kwargs):
        pytest.fail("a test constructed anthropic.Anthropic; tests must never call the API")

    monkeypatch.setattr(anthropic, "Anthropic", refuse)
