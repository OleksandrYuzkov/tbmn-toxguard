import numpy as np

from api.app.drift import drift_report, psi


def test_psi_zero_for_same_distribution():
    rng = np.random.default_rng(0)
    ref = rng.beta(0.5, 5, 5000)
    assert psi(ref, rng.beta(0.5, 5, 2000)) < 0.05


def test_psi_alert_for_shifted_distribution():
    rng = np.random.default_rng(0)
    r = drift_report(rng.beta(0.5, 5, 5000), rng.beta(5, 1, 100), window=50)
    assert r["level"] == "alert" and r["psi"] > 0.2 and r["series"]


def test_drift_insufficient_data():
    assert drift_report([0.1] * 100, [0.1] * 5)["level"] == "insufficient"
