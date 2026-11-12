import pytest

from hymnstring.nodes.pitch_contour import evaluate as evaluate_module
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.synth import random_hymn, random_settings


@pytest.mark.parametrize(
    "seed, rate, noise, echo",
    [
        (0, 44100, None, None),
        (4, 16000, None, 1.2),
        (1, 16000, 20.0, None),
        (5, 44100, 20.0, 1.2),
        (2, 16000, 10.0, None),
        (6, 16000, 10.0, 1.2),
        (3, 16000, 0.0, None),
        (7, 16000, 0.0, 1.2),
    ],
)
def test_conditions(seed, rate, noise, echo):
    settings = conditions(seed)
    assert settings.hop_s == 0.01
    assert settings.sample_rate_hz == rate
    assert settings.noise_snr_db == noise
    assert settings.echo_rt60_s == echo
    drawn = random_settings(seed, len(random_hymn(seed).string.phrases))
    same = {"hop_s", "sample_rate_hz", "noise_snr_db", "echo_rt60_s"}
    assert settings.model_dump(exclude=same) == drawn.model_dump(exclude=same)


def test_every_noise_level_is_heard_dry_and_echoed():
    cells = {(conditions(s).noise_snr_db, conditions(s).echo_rt60_s is not None) for s in range(8)}
    assert cells == {(noise, echo) for noise in (None, 20.0, 10.0, 0.0) for echo in (False, True)}


def _fake_rows(monkeypatch, median, found, false_alarms):
    from types import SimpleNamespace

    pitch = SimpleNamespace(frames=10, median_cents=median, p90_cents=1.0, voiced_recall=1.0, voiced_false_alarm=0.0)
    vib = SimpleNamespace(found=found, measurable=100, recall=found / 100, false_alarms=false_alarms,
                          reported=100, false_alarm_rate=false_alarms / 100)
    monkeypatch.setattr(evaluate_module, "_collect", lambda seeds: [(s, None, None) for s in seeds])
    monkeypatch.setattr(evaluate_module, "_pooled", lambda rows: pitch)
    monkeypatch.setattr(evaluate_module, "_pooled_vibrato", lambda rows: vib)


def test_cli_exit_code_follows_the_criteria(monkeypatch, capsys):
    _fake_rows(monkeypatch, 1.5, 97, 1)
    assert evaluate_module.main(["--count", "2"]) == 0
    _fake_rows(monkeypatch, 25.0, 97, 1)
    assert evaluate_module.main(["--count", "2"]) == 1
    _fake_rows(monkeypatch, 1.5, 50, 1)
    assert evaluate_module.main(["--count", "2"]) == 1
    _fake_rows(monkeypatch, 1.5, 97, 9)
    assert evaluate_module.main(["--count", "2"]) == 1
    assert "FAIL" in capsys.readouterr().out
