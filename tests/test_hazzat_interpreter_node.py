import pytest

from hymnstring.harness import ContractError, run_node
from hymnstring.nodes.hazzat_interpreter import NODE, store
from tests.interpreter_helpers import given


def test_store_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path))
    assert store() == tmp_path


def test_node_without_recordings_is_a_contract_error(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path))
    monkeypatch.delenv("HYMNSTRING_LLM", raising=False)
    data = given(["ⲁ:2 ^ ⲉ:2"]).model_dump(mode="json")
    with pytest.raises(ContractError) as error:
        run_node(NODE, data)
    assert "hazzat_interpreter" in str(error.value) and "HYMNSTRING_LLM=record" in str(error.value)
