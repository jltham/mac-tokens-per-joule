import math
import plistlib

import pytest

from mtpj.energy import battery_moved, integrate_instantaneous, integrate_interval_avg
from mtpj.samplers.battery import parse_ioreg
from mtpj.samplers.powermetrics import parse_sample, split_stream
from mtpj.samplers.shelly import parse_status


def test_constant_power_integrates_exactly():
    s = [{"t": float(t), "w": 20.0} for t in range(0, 11)]
    e = integrate_instantaneous(s, "w", 2.5, 7.5)
    assert e.joules == pytest.approx(100.0)
    assert e.mean_watts == pytest.approx(20.0)


def test_ramp_with_window_edges_between_samples():
    s = [{"t": float(t), "w": 10.0 * t} for t in range(0, 11)]  # P = 10t
    e = integrate_instantaneous(s, "w", 0.5, 2.5)  # ∫10t dt = 5(t^2) -> 5*(6.25-0.25)
    assert e.joules == pytest.approx(30.0)


def test_window_not_covered_raises():
    s = [{"t": 1.0, "w": 5}, {"t": 2.0, "w": 5}]
    with pytest.raises(ValueError):
        integrate_instantaneous(s, "w", 0.0, 2.0)


def test_powermetrics_interval_overlap():
    # 4 samples of 0.5 s at 2000 mW, covering (0, 2]
    s = [{"t": 0.5 * (i + 1), "elapsed_ns": 5e8, "gpu_mw": 2000} for i in range(4)]
    e = integrate_interval_avg(s, "gpu_mw", 0.25, 1.75)
    assert e.joules == pytest.approx(3.0)


def test_battery_exclusion_rule():
    ok = [{"t": 1.0, "is_charging": False, "external_connected": True, "instant_ma": 3}]
    assert not battery_moved(ok, 0, 2)
    assert battery_moved([{**ok[0], "is_charging": True}], 0, 2)
    assert battery_moved([{**ok[0], "instant_ma": -400}], 0, 2)
    assert battery_moved([{**ok[0], "external_connected": False}], 0, 2)


def test_parse_ioreg_signed_amperage():
    txt = '''
      "IsCharging" = No
      "ExternalConnected" = Yes
      "InstantAmperage" = 18446744073709551316
      "CurrentCapacity" = 80
    '''
    r = parse_ioreg(txt)
    assert r == {"is_charging": False, "external_connected": True, "instant_ma": -300, "charge_pct": 80}


def test_parse_powermetrics_stream():
    doc = plistlib.dumps({"elapsed_ns": 200_000_000, "thermal_pressure": "Nominal",
                          "processor": {"cpu_power": 900.0, "gpu_power": 12000.0,
                                        "ane_power": 0.0, "combined_power": 12900.0}})
    docs, rest = split_stream(doc + b"\0" + doc + b"\0" + doc[:20])
    assert len(docs) == 2 and rest == doc[:20]
    r = parse_sample(docs[0])
    assert r["gpu_mw"] == 12000.0 and r["thermal_pressure"] == "Nominal"


def test_parse_shelly():
    r = parse_status({"id": 0, "apower": 23.4, "voltage": 231.2, "current": 0.15,
                      "aenergy": {"total": 1234.5, "by_minute": [1, 2, 3]}})
    assert r["watts"] == 23.4 and r["energy_wh_total"] == 1234.5


def test_prefill_decode_split_recovers_known_costs():
    from mtpj.report import split_prefill_decode
    a, b, c = 2.0, 0.01, 0.2  # J fixed, J/input token, J/output token
    pts = [(128, 256), (512, 256), (2048, 256), (8192, 256), (512, 64), (512, 1024)]
    rows = [{"concurrency": 1, "excluded": "", "isl": i, "osl": o, "j_per_request_wall": a + b * i + c * o}
            for i, o in pts]
    s = split_prefill_decode(rows)
    assert s["input_tokens_per_j"] == pytest.approx(100.0)
    assert s["output_tokens_per_j"] == pytest.approx(5.0)
    assert s["max_abs_resid_pct"] < 1e-6
