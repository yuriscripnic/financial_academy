import numpy as np
import pandas as pd
import pytest

from marketlab.analysis.indicators import (
    atr,
    bollinger_bands,
    ema,
    macd,
    obv,
    rsi,
    sma,
    vwap,
)
from marketlab.analysis.registry import INDICATORS


def test_sma_ema_exact_values():
    s = pd.Series([1, 2, 3, 4, 5], dtype=float)
    assert sma(s, 3).iloc[2:].tolist() == [2.0, 3.0, 4.0] and np.isnan(sma(s, 3).iloc[1])
    assert ema(s, 3).tolist() == pytest.approx([1.0, 1.5, 2.25, 3.125, 4.0625])


def test_rsi_wilder_and_atr():
    r = rsi(pd.Series([10, 11, 10.5, 11.5, 12], dtype=float), period=2)
    assert r.iloc[2] == pytest.approx(66.6667, rel=1e-4)
    assert r.iloc[3] == pytest.approx(85.7143, rel=1e-4)
    assert r.iloc[4] == pytest.approx(90.9091, rel=1e-4)
    high = pd.Series([10.0, 11.0, 12.0])
    low = pd.Series([9.0, 10.0, 11.0])
    close = pd.Series([9.5, 10.5, 11.5])
    a = atr(high, low, close, period=2)
    assert np.isnan(a.iloc[0]) and np.isnan(a.iloc[1]) and a.iloc[2] == pytest.approx(1.5)


def test_macd_bollinger_obv_vwap():
    close = pd.Series(np.linspace(10, 20, 60))
    m = macd(close)
    assert np.allclose((m.macd - m.signal).dropna(), m.hist.dropna())
    b = bollinger_bands(pd.Series([1.0, 2.0, 3.0]), period=3, num_std=2.0)
    assert b.middle.iloc[2] == 2.0 and b.upper.iloc[2] == pytest.approx(2 + 2 * np.sqrt(2 / 3))
    assert obv(pd.Series([10.0, 11.0, 10.0, 11.0]), pd.Series([100, 200, 300, 400])).tolist() == [
        0,
        200,
        -100,
        300,
    ]
    v = vwap(
        pd.Series([10.0, 12.0, 11.0]),
        pd.Series([8.0, 10.0, 9.0]),
        pd.Series([9.0, 11.0, 10.0]),
        pd.Series([100, 100, 100]),
        sessions=pd.Series(["s1", "s1", "s2"]),
    )
    assert v.tolist() == pytest.approx([9.0, 10.0, 10.0])


def test_registry_documents_every_indicator():
    assert set(INDICATORS) == {"sma", "ema", "rsi", "macd", "bollinger", "atr", "obv", "vwap"}
    assert all(i.formula.strip() and i.limitations.strip() for i in INDICATORS.values())


def test_period_and_parameter_validation():
    s = pd.Series([1.0, 2.0, 3.0])
    h, low, c = pd.Series([2.0, 3.0, 4.0]), pd.Series([0.0, 1.0, 2.0]), s
    for bad in (0, -1):
        with pytest.raises(ValueError):
            sma(s, bad)
        with pytest.raises(ValueError):
            ema(s, bad)
        with pytest.raises(ValueError):
            rsi(s, period=bad)
        with pytest.raises(ValueError):
            atr(h, low, c, period=bad)
        with pytest.raises(ValueError):
            bollinger_bands(s, period=bad)
        with pytest.raises(ValueError):
            macd(s, fast=bad)
        with pytest.raises(ValueError):
            macd(s, slow=bad)
        with pytest.raises(ValueError):
            macd(s, signal=bad)
    with pytest.raises(ValueError):
        bollinger_bands(s, period=3, num_std=0.0)
    with pytest.raises(ValueError):
        bollinger_bands(s, period=3, num_std=-2.0)
    with pytest.raises(ValueError):
        macd(s, fast=26, slow=12)


def test_short_input_yields_nan_and_preserves_index():
    idx = pd.Index([5, 6], name="bar")
    s = pd.Series([1.0, 2.0], index=idx)
    sma_short = sma(s, 5)
    assert sma_short.index.equals(idx)
    assert sma_short.isna().all()
    e = ema(s, 3)
    assert e.index.equals(idx)
    r = rsi(s, period=14)
    assert r.index.equals(idx) and r.isna().all()
    a = atr(s, s - 1, s, period=14)
    assert a.index.equals(idx) and a.isna().all()
    b = bollinger_bands(s, period=20)
    assert b.middle.index.equals(idx)
    assert b.middle.isna().all() and b.upper.isna().all() and b.lower.isna().all()


def test_rsi_flat_and_down_only_edge_cases():
    flat = rsi(pd.Series([10.0, 10.0, 10.0, 10.0]), period=2)
    assert flat.iloc[2] == 50.0 and flat.iloc[3] == 50.0
    down = rsi(pd.Series([10.0, 9.0, 8.0, 7.0]), period=2)
    assert down.iloc[2] == 0.0 and down.iloc[3] == 0.0


def test_macd_bollinger_result_types_and_fields():
    close = pd.Series(np.linspace(10, 20, 60))
    m = macd(close)
    assert list(m.macd.index) == list(close.index)
    assert m.macd.name == "macd" and m.signal.name == "signal" and m.hist.name == "hist"
    b = bollinger_bands(pd.Series([1.0, 2.0, 3.0]), period=3)
    assert b.middle.name == "middle" and b.upper.name == "upper" and b.lower.name == "lower"


def test_vwap_single_group_when_sessions_none():
    v = vwap(
        pd.Series([10.0, 12.0, 11.0]),
        pd.Series([8.0, 10.0, 9.0]),
        pd.Series([9.0, 11.0, 10.0]),
        pd.Series([100.0, 100.0, 100.0]),
    )
    assert v.tolist() == pytest.approx([9.0, 10.0, 10.0])


def test_registry_has_titles_params_and_portuguese_text():
    for key, info in INDICATORS.items():
        assert info.name == key
        assert info.title_pt.strip()
        assert info.formula.strip()
        assert info.limitations.strip()
        assert info.params and all(
            k.strip() and v.strip() for k, v in info.params.items()
        )
