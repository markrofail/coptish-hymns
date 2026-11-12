import hashlib
from dataclasses import replace

import pytest

from hymnstring import models
from hymnstring.models import ModelError, Weights

DATA = bytes(range(256)) * 40


@pytest.fixture
def weights(tmp_path, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_MODELS", str(tmp_path / "cache"))
    source = tmp_path / "source.bin"
    source.write_bytes(DATA)
    return Weights("toy", "toy/toy.bin", source.as_uri(), len(DATA), hashlib.sha256(DATA).hexdigest(), "test")


def _left_over(tmp_path):
    cache = tmp_path / "cache"
    return [p for p in cache.rglob("*") if p.is_file()] if cache.exists() else []


def test_fetch_then_weights_path(weights):
    path = models.fetch(weights)
    assert models.weights_path(weights) == path
    assert path.read_bytes() == DATA
    assert models.fetch(weights) == path


def test_models_root_default(monkeypatch):
    monkeypatch.delenv("HYMNSTRING_MODELS", raising=False)
    assert models.models_root().parts[-3:] == (".cache", "hymnstring", "models")


@pytest.mark.parametrize("change", [{"sha256": "0" * 64}, {"size": len(DATA) + 1}, {"url": "file:///nonexistent/x.bin"}])
def test_bad_fetch_leaves_nothing(weights, tmp_path, change):
    with pytest.raises(ModelError):
        models.fetch(replace(weights, **change))
    assert _left_over(tmp_path) == []


def test_weights_path_missing_and_truncated(weights):
    with pytest.raises(ModelError, match="python -m hymnstring.models fetch toy"):
        models.weights_path(weights)
    path = models.fetch(weights)
    path.write_bytes(DATA[:-1])
    with pytest.raises(ModelError, match="python -m hymnstring.models fetch"):
        models.weights_path(weights)


def test_verify_catches_changed_byte(weights):
    path = models.fetch(weights)
    assert models.verify(weights) == path
    path.write_bytes(bytes([DATA[0] ^ 1]) + DATA[1:])
    assert models.weights_path(weights) == path
    with pytest.raises(ModelError, match="SHA-256"):
        models.verify(weights)


def test_cli_check_missing(weights, capsys):
    assert models.main(["check", "rmvpe"]) == 2
    err = capsys.readouterr().err
    assert "python -m hymnstring.models fetch rmvpe" in err
    assert "Traceback" not in err


def test_mms_fa_is_known_and_check_says_how_to_fetch(weights, capsys):
    assert models.KNOWN["mms_fa"] is models.MMS_FA
    assert models.main(["check", "mms_fa"]) == 2
    err = capsys.readouterr().err
    assert "python -m hymnstring.models fetch mms_fa" in err
    assert "Traceback" not in err


def test_cli_unknown_name(weights, capsys):
    assert models.main(["fetch", "nosuch"]) == 2
    assert "rmvpe" in capsys.readouterr().err


def test_cli_fetch_and_check(weights, monkeypatch, capsys):
    monkeypatch.setitem(models.KNOWN, "toy", weights)
    assert models.main(["fetch", "toy"]) == 0
    assert models.main(["check", "toy"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].endswith("toy.bin")


def test_fetch_says_what_it_downloads(weights, capsys):
    models.fetch(weights)
    err = capsys.readouterr().err
    assert err.startswith("fetching toy (0 MB) from file://")
    models.fetch(weights)  # cached: nothing to download, nothing printed
    assert capsys.readouterr().err == ""
