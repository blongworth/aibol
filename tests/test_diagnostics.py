"""History diagnostics: variance components and leg-to-leg correlation."""

import random
import statistics

import pytest

from aibol.model.diagnostics import icc, lag1, var_components


def test_recovers_known_variance_components():
    rng = random.Random(1)
    groups, effects = [], []
    for _ in range(300):
        b = rng.gauss(0, 0.3)
        effects.append(b)
        groups.append([b + rng.gauss(0, 0.5) for _ in range(rng.randint(5, 25))])
    vb, vw, k, n = var_components(groups)
    assert k == 300 and n == sum(map(len, groups))
    assert vb == pytest.approx(statistics.variance(effects), rel=0.1)  # the effects drawn
    assert vw == pytest.approx(0.25, rel=0.05)
    assert icc(vb, vw) == pytest.approx(vb / (vb + 0.25), rel=0.05)


def test_no_group_effect_gives_near_zero_icc():
    rng = random.Random(2)
    vb, vw, _, _ = var_components([[rng.gauss(0, 1) for _ in range(20)] for _ in range(100)])
    assert icc(vb, vw) < 0.03


def test_lag1_sees_runs():
    rng = random.Random(3)
    seqs = []
    for _ in range(50):
        x, seq = 0.0, []
        for _ in range(30):
            x = 0.8 * x + rng.gauss(0, 1)
            seq.append(x)
        seqs.append(seq)
    assert lag1(seqs) > 0.6
    assert lag1([[1.0, 2.0]]) is None  # too short


def test_model_diagnostics_command(tmp_path, capsys):
    from test_evaluate import fixture_cache

    from aibol.cli import main

    toml = fixture_cache(tmp_path)
    assert main(["--config", str(toml), "model-diagnostics"]) == 0
    out = capsys.readouterr().out
    assert "2 past cruises" in out and "transit log speed" in out and "ICC" in out
