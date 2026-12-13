"""2.4.0 (#142): EGAIN is per the camera's own ADU; a 12- or 14-bit camera scaled to 16 bits has EGAIN / step
electrons per stored ADU (as SHOBS-FLUX 1.3.0, commit 88dac7c)."""
import numpy as np
import pytest

import photometry_core as core
import onsky_log
import transit_ui as tu


def _raw(step, seed=1):
    rng = np.random.default_rng(seed)
    return (rng.integers(20, 4000, size=(80, 80)) * step).astype(np.float32)


@pytest.mark.parametrize("step", [1, 4, 16])
def test_adu_step_found(step):
    assert core.adu_step(_raw(step)) == step


def test_adu_step_calibrated_and_odd():
    assert core.adu_step(_raw(16) + 0.37) == 1          # calibrated: not whole numbers
    assert core.adu_step(_raw(3)) == 1                  # not a power of two
    assert core.adu_step(np.full((20, 20), 32.0)) == 1  # too few distinct values to tell
    assert core.native_bits(16) == 12 and core.native_bits(4) == 14 and core.native_bits(1) == 16


@pytest.mark.parametrize("step", [1, 4, 16])
def test_egain_divided_by_step(step):
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=step)
    assert pn["source"] == "EGAIN"
    assert pn["e_per_adu"] == pytest.approx(0.243 / step)
    assert pn["k_median"] == pytest.approx(0.243 / step)
    assert pn["e_per_adu_header"] == pytest.approx(0.243)
    assert pn["adu_step"] == step
    assert ("divided by" in pn["note"]) == (step > 1)


def test_error_bars_scale():
    # 12-bit: photon variance in electrons per stored ADU 16x lower -> the error bar 4x the old one
    old = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono")
    new = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=16)
    flux = 1e6
    sig_old = np.sqrt(flux / old["k_median"])
    sig_new = np.sqrt(flux / new["k_median"])
    assert sig_new / sig_old == pytest.approx(4.0)


def test_precalibrated_and_bad_step_ignored():
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", precalibrated=True, adu_step=16)
    assert pn["source"] != "EGAIN"
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=3)
    assert pn["e_per_adu"] == pytest.approx(0.243)
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=None)
    assert pn["e_per_adu"] == pytest.approx(0.243)


def test_flux_gain_not_divided():
    fx = {"e_per_adu": 0.0152, "camera_id": "x", "source": "FLUX"}
    pn = core.photon_noise_setup({}, 1, "MONO", "mono", flux_gain=fx, adu_step=16)
    assert pn["source"] == "FLUX" and pn["e_per_adu"] == pytest.approx(0.0152)


def test_onsky_log_carries_step():
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=16)
    sc = onsky_log.electron_scale(pn)
    assert sc["adu_step"] == 16 and sc["median"] == pytest.approx(0.243 / 16, rel=1e-3)
    assert onsky_log.electron_scale({"source": "assumed"})["adu_step"] == 1


def test_gain_note_words():
    pn = core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono", adu_step=16)
    words = tu.gain_note(pn)
    assert "(header EGAIN)" in words and "/ 16" in words and "0.0152" in words
    assert tu.gain_note(core.photon_noise_setup({"EGAIN": 0.243}, 1, "MONO", "mono")) == \
        "Gain 0.243 e-/ADU (header EGAIN)"
