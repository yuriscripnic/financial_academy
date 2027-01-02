---
title: "Simple Moving Average — SMA (Média Móvel Simples)"
category: technical-analysis
---

## Explanation

The Simple Moving Average (SMA — Média Móvel Simples) calculates the
arithmetic mean of the last `N` closing prices. It smooths short-term noise
and helps visualize the prevailing price direction.

The formula, with $P$ representing the closing price and $N$ the `period`
parameter (number of bars), is:

$$
\text{SMA}_t = \frac{1}{N} \sum_{k=0}^{N-1} P_{t-k}
$$

Practical properties:

- **Warm-up:** the average only exists once there are `N` observations. The
  first `N-1` bars stay empty (`NaN`). With `N = 3`, the first valid value is
  on the third bar (index 2, starting from zero).
- **Unit:** the result has the same unit as the price (for example, BRL).
- **Equal weight:** all bars in the window have the same weight; an old price
  only stops counting when it leaves the window.
- **Edge effect:** a bar entering or leaving the window can change the average
  even if the current price does not change.
- **Lag:** because it is an average of past prices, the SMA reacts late to
  reversals and breakouts.

In the project, the function `sma(close, period)` in
`src/marketlab/analysis/indicators.py` uses a rolling window of exactly
`period` bars (`min_periods=period`), preserves the series index and returns a
floating-point approximation. It is documented in the registry
`INDICATORS["sma"]`.

### Reading in trends and in sideways markets

In an **uptrend**, prices usually stay above an SMA that rises; in a
downtrend, they stay below an SMA that falls. In **sideways markets**
(lateralidade), the price crosses the average frequently and the SMA does not
indicate direction: this generates false signals (whipsaw). The SMA is a lagging
indicator and does not, by itself, constitute a buy or sell signal.

## Example

Consider the closing prices `10`, `11`, `12`, `11`, `13` and `period = 3`.

| Index | Close | 3-bar window | SMA |
|---:|---:|---|---:|
| 0 | 10 | — (not enough bars) | NaN |
| 1 | 11 | — (not enough bars) | NaN |
| 2 | 12 | 10, 11, 12 | $(10 + 11 + 12) / 3 = \mathbf{11.00}$ |
| 3 | 11 | 11, 12, 11 | $(11 + 12 + 11) / 3 = 34 / 3 = \mathbf{11.3333}$ |
| 4 | 13 | 12, 11, 13 | $(12 + 11 + 13) / 3 = 36 / 3 = \mathbf{12.00}$ |

Step by step for index 3: the window drops the close of 10 at index 0 and
includes the close of 11 at index 3, resulting in `34 / 3 = 11.333333...`. At
index 4, the window becomes `12, 11, 13`, with an average of `12.00`. Note the
lag: the price rose from 11 to 13, but the SMA is still at 12.

The chart below uses illustrative, hypothetical data — not real market data:
eight closes `[10, 11, 12, 11, 13, 14, 13, 15]` with an SMA(3) overlay.

```marketlab-chart
sma_example
```

## Common mistakes

- **Using the SMA before warm-up.** With `period = 3`, indices 0 and 1 are
  `NaN`; filling those values with zero or with the first price creates
  artificial signals. The correct approach is to wait for `N` bars.
- **Treating the average as a forecast.** The SMA summarizes the past; it does
  not project the future price.
- **Ignoring sideways markets.** In trendless markets, frequent crossings of
  the average generate whipsaw and transaction costs.
- **Forgetting the edge effect.** A high (or low) price leaving the window can
  pull the average down (or up) with no new price movement.
- **Choosing the period by looking at past results.** Different periods
  produce different curves; tuning `N` to history is a form of overfitting
  (sobreajuste).
- **Mixing misaligned series.** Price and average must share the same index,
  timeframe and treatment of payouts/splits (proventos/desdobramentos).
- **Ignoring rounding.** The calculation is a floating-point approximation and
  displayed values may differ slightly in the last decimal place.

## Exercises

1. Calculate SMA(3) for the closes `4, 6, 5, 7, 8`.
   **Answer:** index 0 = NaN; index 1 = NaN; index 2 = $(4 + 6 + 5) / 3 =
   5.00$; index 3 = $(6 + 5 + 7) / 3 = 6.00$; index 4 = $(5 + 7 + 8) / 3 =
   20 / 3 \approx 6.6667$.

2. Why does `sma(close, 10)` return an all-`NaN` series when `close` has only
   6 bars?
   **Answer:** because the window requires 10 bars (`min_periods=10`); the
   first valid value only appears at the 10th bar. With 6 bars, no complete
   window exists.

3. For the series `10, 11, 12, 11, 20` with `period = 3`, calculate the SMA at
   indices 3 and 4 and explain the edge effect.
   **Answer:** index 3 = $(11 + 12 + 11) / 3 = 11.3333$; index 4 =
   $(12 + 11 + 20) / 3 = 43 / 3 = 14.3333$. The jump from 11.3333 to 14.3333
   comes from the entry of 20 and the exit of 11 from the window
   (11, 12, 11 → 12, 11, 20).

4. A price closes at 100, 101, 102, 101, 100 and then stays at 100 for many
   bars with `period = 3`. Describe what happens to the SMA and why this
   illustrates the indicator's lag.
   **Answer:** the SMA rises to reflect the 102 and then gradually falls back
   to 100 as the high bars leave the window; it reacts after the price, not in
   advance.

5. In what situation do a short SMA and a long SMA produce many false signals?
   Explain the term whipsaw.
   **Answer:** in sideways markets, when the price oscillates around the
   averages and causes repeated crossings. Whipsaw is the sequence of quick
   entries and exits with small gains or losses, usually worsened by costs and
   slippage.

## Sources

- Internal indicator documentation: `src/marketlab/analysis/indicators.py` and
  `src/marketlab/analysis/registry.py` (`INDICATORS["sma"]`).
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
