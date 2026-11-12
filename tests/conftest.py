import anthropic
import pytest


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    """Tests replay only: HYMNSTRING_LLM is replay and anthropic.Anthropic can't be built."""
    monkeypatch.setenv("HYMNSTRING_LLM", "replay")

    def refuse(*args, **kwargs):
        pytest.fail("a test constructed anthropic.Anthropic; tests must never call the API")

    monkeypatch.setattr(anthropic, "Anthropic", refuse)


@pytest.fixture(scope="session")
def rmvpe_weights():
    """The path to the RMVPE weights, or a skip that names the fetch command."""
    from hymnstring.models import RMVPE, ModelError, weights_path

    try:
        return weights_path(RMVPE)
    except ModelError as error:
        pytest.skip(str(error))
