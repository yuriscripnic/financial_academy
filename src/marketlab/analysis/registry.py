"""Documentation registry for the technical indicators.

Each entry describes one indicator in English (with Brazilian Portuguese terms
in parentheses where helpful): a human-readable title, the exact formula with
parameters and units, the calculation limitations (warm-up, approximation,
session assumptions) and the meaning of each parameter. This registry is the
single source of truth for educational notes and UI labels; it does not compute
anything.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class IndicatorInfo(BaseModel):
    """Descriptive metadata for a technical indicator."""

    model_config = ConfigDict(frozen=True)

    name: str
    title_pt: str
    formula: str
    limitations: str
    params: dict[str, str]


INDICATORS: dict[str, IndicatorInfo] = {
    "sma": IndicatorInfo(
        name="sma",
        title_pt="Simple Moving Average — SMA (Média Móvel Simples)",
        formula=(
            "SMA_t = (1/N) × Σ_{i=0}^{N-1} P_{t-i}, where P is the closing price "
            "and N = period (number of bars); unit: same as price."
        ),
        limitations=(
            "Requires at least N bars; the first N-1 bars stay empty (NaN). "
            "It reacts with a lag and suffers from the edge effect (an old bar "
            "leaving the window can change the value). Simple arithmetic mean "
            "without weights; it is a floating-point approximation and is not a "
            "buy or sell signal."
        ),
        params={
            "close": "Closing price series (float).",
            "period": "Number of bars in the window (integer >= 1).",
        },
    ),
    "ema": IndicatorInfo(
        name="ema",
        title_pt="Exponential Moving Average — EMA (Média Móvel Exponencial)",
        formula=(
            "EMA_t = α × P_t + (1 - α) × EMA_{t-1}, with α = 2 / (N + 1), "
            "N = period (bars) and EMA_0 = P_0 (seed at the first value); "
            "unit: same as price."
        ),
        limitations=(
            "The seed is the first price, so there are no empty bars and the "
            "first values depend on the start of the series, differing from "
            "implementations that use an SMA as seed. Exponential smoothing "
            "with floating-point approximation; it reacts with a lag to price."
        ),
        params={
            "close": "Closing price series (float).",
            "period": "Number of bars in the span (integer >= 1; α = 2/(N+1)).",
        },
    ),
    "rsi": IndicatorInfo(
        name="rsi",
        title_pt="Relative Strength Index — RSI (Índice de Força Relativa)",
        formula=(
            "RSI_t = 100 - 100 / (1 + RS_t), RS_t = GA_t / PA_t; "
            "GA_t = [(N-1)×GA_{t-1} + max(Δ_t, 0)] / N and "
            "PA_t = [(N-1)×PA_{t-1} + max(-Δ_t, 0)] / N (Wilder smoothing), "
            "Δ_t = P_t - P_{t-1}; seed at t=N with simple averages of Δ_1..Δ_N; "
            "unit: dimensionless index from 0 to 100."
        ),
        limitations=(
            "The first N bars stay empty; the first value appears at index N. "
            "If PA = 0, the RSI is 100 when GA > 0 and 50 when both are zero. "
            "Wilder smoothing (α = 1/N) differs from the simple-average RSI and "
            "short periods generate more noise. Floating-point approximation."
        ),
        params={
            "close": "Closing price series (float).",
            "period": "Number of bars in the lookback (integer >= 1; default 14).",
        },
    ),
    "macd": IndicatorInfo(
        name="macd",
        title_pt="MACD (Moving Average Convergence Divergence)",
        formula=(
            "MACD_t = EMA(P_t, fast) - EMA(P_t, slow); "
            "signal_t = EMA(MACD_t, signal); histogram_t = MACD_t - signal_t, "
            "with spans in bars (default fast=12, slow=26, signal=9); "
            "unit: same as price."
        ),
        limitations=(
            "All EMAs use adjust=False with a seed at the first value, so there "
            "are no empty bars and the first values differ from libraries that "
            "warm up with an SMA. Requires fast < slow. The signal lags price "
            "and the calculation is a floating-point approximation."
        ),
        params={
            "close": "Closing price series (float).",
            "fast": "Fast EMA span in bars (integer >= 1, less than slow; default 12).",
            "slow": "Slow EMA span in bars (integer >= 1, greater than fast; default 26).",
            "signal": "EMA span of the MACD line in bars (integer >= 1; default 9).",
        },
    ),
    "bollinger": IndicatorInfo(
        name="bollinger",
        title_pt="Bollinger Bands (Bandas de Bollinger)",
        formula=(
            "MB_t = SMA(P_t, period); σ_t = population standard deviation of P "
            "over period bars (ddof=0); upper band = MB_t + num_std × σ_t; "
            "lower band = MB_t - num_std × σ_t; unit: same as price."
        ),
        limitations=(
            "The first period-1 bars stay empty. Uses population standard "
            "deviation (ddof=0), different from ddof=1. The bands widen with "
            "volatility and prices outside the bands are not automatically a "
            "buy or sell signal. Floating-point approximation."
        ),
        params={
            "close": "Closing price series (float).",
            "period": "Number of bars in the window (integer >= 1; default 20).",
            "num_std": "Number of standard deviations for the bands (float > 0; default 2.0).",
        },
    ),
    "atr": IndicatorInfo(
        name="atr",
        title_pt="Average True Range — ATR",
        formula=(
            "TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|) for t >= 1 "
            "(TR_0 = NaN); ATR_N = average of TR_1..TR_N; "
            "ATR_t = [(N-1)×ATR_{t-1} + TR_t] / N; unit: same as price."
        ),
        limitations=(
            "The first bar is excluded because true range needs the previous "
            "close; the first valid ATR is at index N and N+1 bars are needed. "
            "It measures volatility, not direction. Floating-point approximation."
        ),
        params={
            "high": "High price series (float).",
            "low": "Low price series (float).",
            "close": "Closing price series (float).",
            "period": "Number of bars in the Wilder smoothing (integer >= 1; default 14).",
        },
    ),
    "obv": IndicatorInfo(
        name="obv",
        title_pt="On-Balance Volume — OBV",
        formula=(
            "OBV_0 = 0; OBV_t = OBV_{t-1} + V_t if C_t > C_{t-1}; "
            "OBV_{t-1} - V_t if C_t < C_{t-1}; OBV_{t-1} if C_t = C_{t-1}; "
            "unit: accumulated volume (same unit as volume)."
        ),
        limitations=(
            "Starts at zero and has no warm-up. The absolute value depends on "
            "the included history and on the available volume; bars with no "
            "price change do not change the OBV. Volumes supplied by providers "
            "may be approximate or missing in some markets. Floating-point "
            "approximation."
        ),
        params={
            "close": "Closing price series (float).",
            "volume": "Per-bar volume series (float, same unit as the asset).",
        },
    ),
    "vwap": IndicatorInfo(
        name="vwap",
        title_pt="VWAP (Volume-Weighted Average Price / Preço Médio Ponderado por Volume)",
        formula=(
            "TP_t = (H_t + L_t + C_t) / 3; "
            "VWAP_t = Σ(TP_i × V_i) / Σ V_i within the session "
            "(cumulative sums since the start of the group/session); unit: price."
        ),
        limitations=(
            "Depends on the session definition: without sessions, it "
            "accumulates from the first bar of the whole series, which is only "
            "valid for a single session. Sessions must be aligned with the "
            "price index. The typical price (H+L+C)/3 approximates the "
            "intraday average price; zero accumulated volume produces NaN and "
            "unreliable volume invalidates the reading. Floating-point "
            "approximation."
        ),
        params={
            "high": "High price series (float).",
            "low": "Low price series (float).",
            "close": "Closing price series (float).",
            "volume": "Per-bar volume series (float, same unit as the asset).",
            "sessions": "Optional series with the session identifier per bar; "
            "when absent, all bars form a single group.",
        },
    ),
}
