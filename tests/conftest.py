import anthropic
import pytest

import hymnstring.llm.client


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    """Tests replay only: HYMNSTRING_LLM is replay; anthropic.Anthropic and the claude program can't be run."""
    monkeypatch.setenv("HYMNSTRING_LLM", "replay")

    def refuse(*args, **kwargs):
        pytest.fail("a test constructed anthropic.Anthropic; tests must never call the API")

    monkeypatch.setattr(anthropic, "Anthropic", refuse)

    def refuse_claude(*args, **kwargs):
        pytest.fail("a test ran Claude Code; tests must never call Claude")

    monkeypatch.setattr(hymnstring.llm.client, "_run", refuse_claude)


@pytest.fixture(scope="session")
def rmvpe_weights():
    """The path to the RMVPE weights, or a skip that names the fetch command."""
    from hymnstring.models import RMVPE, ModelError, weights_path

    try:
        return weights_path(RMVPE)
    except ModelError as error:
        pytest.skip(str(error))


@pytest.fixture(scope="session")
def mms_weights():
    """The path to the MMS aligner weights, or a skip that names the fetch command."""
    from hymnstring.models import MMS_FA, ModelError, weights_path

    try:
        return weights_path(MMS_FA)
    except ModelError as error:
        pytest.skip(str(error))
