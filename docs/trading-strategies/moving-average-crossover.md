---
title: "Moving Average Crossover with ATR Stop (Cruzamento de Médias com Stop ATR)"
category: trading-strategies
---

## Explanation

The **moving average crossover** (cruzamento de médias móveis) strategy buys
when a short average crosses above a long average (*golden cross*) and sells
when the short average crosses below (*death cross*). It is a trend-following
strategy, applied only on the long side (comprada) in this course.

The strategy implemented in the project is `SmaCrossStrategy` (registry name
`sma_cross`, title "Cruzamento de médias com stop ATR"), with parameters:

- `fast_period` (default 20): period of the fast SMA;
- `slow_period` (default 50): period of the slow SMA, with
  `fast_period < slow_period`;
- `atr_period` (default 14): period of the Average True Range (ATR);
- `atr_stop_multiple` (default 2.0): ATR multiple used in the stop.

`fast_period`, `slow_period` and `atr_period` must be positive integers
(`>= 1`); `atr_stop_multiple` must be a positive number (`>= 1`, for example
2.0). In addition, `fast_period` must be strictly less than `slow_period`.

### ATR (Average True Range) formula

The True Range (TR) of bar $t$ uses the high $H_t$, low $L_t$ and the previous
close $C_{t-1}$:

$$
TR_t = \max\left(H_t - L_t,\ \left|H_t - C_{t-1}\right|,\ \left|L_t - C_{t-1}\right|\right)
$$

The ATR uses Wilder smoothing with period $n$ (seeded by the simple average of
the first $n$ true ranges):

$$
ATR_t = \frac{(n - 1)\,ATR_{t-1} + TR_t}{n}
$$

The stop level is defined at the signal bar from the close $C_t$:

$$
\text{stop}_{\text{loss}} = C_t - m \times ATR_t
$$

where $m$ is `atr_stop_multiple`. For a long position, the risk per unit is
therefore approximately $m \times ATR_t$.

### Signal rules

Decisions are made with the data available up to bar `t` (index `-1`),
according to `strategy.on_bar(ctx)`, and use the last two bars:

1. **Insufficient history:** if `len(bars) <= slow_period + atr_period`,
   return `HOLD` with reason `insufficient_history` — the slow SMA and the ATR
   do not yet have a reliable warm-up.
2. **Bullish crossover (flat position):** if `fast[-2] <= slow[-2]` and
   `fast[-1] > slow[-1]`, return `ENTER_LONG` with reason `sma_cross_up` and
   `stop_loss = close − atr_stop_multiple × ATR[-1]` (rounded to 8 decimal
   places).
3. **Bearish crossover (long position):** if `fast[-2] >= slow[-2]` and
   `fast[-1] < slow[-1]`, return `EXIT` with reason `sma_cross_down`.
4. Otherwise, `HOLD` with reason `no_signal`.

The strategy does not open short positions and does not define a take-profit
(alvo de lucro); the exit occurs on a bearish crossover or on the stop.

### Execution on the next bar

The signal is generated at the close of bar `t`, when the closing price and the
indicators are already known. The simulator executes the decision at the
**open of bar `t+1`** — never at the close of bar `t` itself. This avoids
**look-ahead bias** (using information that did not yet exist at the time of
the decision). Practical consequences:

- The execution price is the next open, which may be worse (or better) than
  the signal close; gaps are possible.
- The position size is calculated at the open of the execution bar, with equity
  marked to market at that moment, using the configured sizing rule and
  `RiskGuard`.
- Decisions generated on the last bar are discarded, since there is no next bar
  to execute them.

### ATR stop and costs

The stop is a price level calculated at the signal: `close − atr_stop_multiple
× ATR`. The ATR (Wilder smoothing) measures recent volatility; a stop 2 ATRs
away tends not to be triggered by ordinary noise. In the project simulator, the
stop is checked within the bar (`low <= stop_loss`); if the bar opens below the
stop, the execution reference is the lower of the open and the stop (that is,
the open), which models gap risk. There is no trailing stop in this strategy.

Costs cannot be hidden: the project requires an explicit cost model, with a
source and effective date, and results must declare which model was used. The
`config/costs.toml` file provides a default *fallback* that is a zero-cost
placeholder (`assumption_zero_costs`), documented as a configurable assumption
and not as a verified broker/exchange table; it must be replaced by a
documented table and declared in any result, because brokerage fee (corretagem),
exchange fees (emolumentos/taxas da bolsa) and slippage apply to each entry and
exit in practice. When the model defines costs, the simulator applies slippage
to the reference price (buy pays `price × (1 + slippage_bps/10000)`; sell
receives `price × (1 − slippage_bps/10000)`) and calculates commission and fees
on the notional value. The example below uses hypothetical costs only to
illustrate the effect. In sideways markets, the moving average crossover
generates **whipsaw**: repeated entries and exits with a small gross gain that
costs turn into a loss.

## Example

Consider hypothetical daily bars, `fast_period = 2`, `slow_period = 3`,
`atr_period = 2` and `atr_stop_multiple = 2.0`.

| i | Open | High | Low | Close | SMA(2) | SMA(3) | ATR(2) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 10.0 | 10.2 | 9.8 | 10.0 | — | — | — |
| 1 | 10.2 | 10.3 | 9.9 | 10.2 | 10.10 | — | — |
| 2 | 10.1 | 10.4 | 10.0 | 10.1 | 10.15 | 10.1000 | 0.40 |
| 3 | 10.2 | 10.3 | 9.9 | 10.2 | 10.15 | 10.1667 | 0.40 |
| 4 | 10.1 | 10.4 | 10.0 | 10.1 | 10.15 | 10.1333 | 0.40 |
| 5 | 10.2 | 10.4 | 10.0 | 10.2 | 10.15 | 10.1667 | 0.40 |
| 6 | 10.5 | 10.8 | 10.1 | 10.5 | 10.35 | 10.2667 | 0.55 |
| 7 | 11.0 | 11.3 | 10.5 | 11.0 | 10.75 | 10.5667 | 0.6750 |
| 8 | 11.4 | 11.7 | 10.9 | 11.4 | 11.20 | 10.9667 | 0.7375 |
| 9 | 11.1 | 11.5 | 11.0 | 11.1 | 11.25 | 11.1667 | 0.6188 |
| 10 | 10.8 | 11.2 | 10.7 | 10.8 | 10.95 | 11.1000 | 0.5594 |
| 11 | 10.5 | 10.9 | 10.4 | 10.5 | 10.65 | 10.8000 | 0.5297 |

**ATR(2) calculation at index 6:** the first valid ATR is at index 2, with the
average of the first two true ranges: $TR_1 = TR_2 = 0.40$, so $ATR_2 = 0.40$.
At index 6, $TR_6 = \max(10.8 - 10.1;\ |10.8 - 10.2|;\ |10.1 - 10.2|) = 0.70$;
with Wilder smoothing, $ATR_6 = (0.40 \times 1 + 0.70) / 2 = 0.55$.

**Sequence of decisions:**

- At index 4 there is a bullish crossover on paper: at 3,
  `fast = 10.15 <= slow = 10.1667`; at 4, `fast = 10.15 > slow = 10.1333`.
  However, the history has 5 bars and `slow + atr = 5`; since `5 <= 5`, the
  strategy returns `HOLD` with reason `insufficient_history`. The signal is
  ignored.
- At index 6, with 7 bars of history (`7 > 5`), bar 5 had
  `fast = 10.15 <= slow = 10.1667` and bar 6 has
  `fast = 10.35 > slow = 10.2667`: **ENTER_LONG (`sma_cross_up`)**.
- **Stop:** $10.50 - 2.0 \times 0.55 = 10.50 - 1.10 = 9.40$ (the simulator
  rounds to 8 decimal places: `9.40000000`).
- **Entry:** execution at the open of bar 7, at **11.00**. The stop of 9.40 is
  below the entry. The lows of bars 7 to 10 (10.5; 10.9; 11.0; 10.7) do not
  reach 9.40, so the stop is not triggered.
- At index 10, bar 9 had `fast = 11.25 >= slow = 11.1667` and bar 10 has
  `fast = 10.95 < slow = 11.10`: **EXIT (`sma_cross_down`)**.
- **Exit:** execution at the open of bar 11, at **10.50**.

**Result with hypothetical costs** (100 units; commission 10 bps + fees 3 bps
on the notional; slippage 5 bps on the price, per side):

$$
\text{Buy price} = 11.00 \times (1 + 0.0005) = 11.0055
$$

$$
\text{Buy notional} = 100 \times 11.0055 = 1{,}100.55, \qquad
\text{costs} = 0.0013 \times 1{,}100.55 = 1.430715
$$

$$
\text{Total debit} = 1{,}101.980715
$$

$$
\text{Sell price} = 10.50 \times (1 - 0.0005) = 10.49475
$$

$$
\text{Sell notional} = 100 \times 10.49475 = 1{,}049.475, \qquad
\text{costs} = 0.0013 \times 1{,}049.475 = 1.3643175
$$

$$
\text{Net credit} = 1{,}048.1106825
$$

Gross result $= (10.49475 - 11.0055) \times 100 = -\text{R\$ } 51.075$.
Net result $= -51.075 - 1.430715 - 1.3643175 = -\text{R\$ } 53.8700325$
($\approx \mathbf{-\text{R\$ } 53.87}$), or **−4.89%** on the entry notional
(R\$ 1,100.55). Without costs, the drop from 11.00 to 10.50 would be −4.55%;
the costs (R\$ 2.80 in total) add approximately 0.34 percentage point. Note
that buying at the signal close (10.50) and selling at the exit signal close
(10.80) would look like a profit ($10.80 / 10.50 - 1 = +2.86\%$), but those
prices were not available for execution at the moment of the signal: counting
them would be look-ahead bias.

The chart below uses illustrative, hypothetical prices — not real market data —
showing a price series with fast and slow SMA crossovers.

```marketlab-chart
crossover_example
```

## Common mistakes

- **Executing at the close of the signal bar.** The close is only known at the
  end of the bar; realistic execution happens at the next open (or later).
  Using the close of the same bar creates look-ahead and artificially improves
  the result, as in the example (+2.86% versus −4.55%).
- **Ignoring costs and slippage (or using the zero-cost fallback without
  declaring it).** Each crossover generates two orders; spread, brokerage fee,
  fees and slippage turn small oscillations into a loss. Costs are an explicit
  assumption: declare the model used (including the zero-cost placeholder) and
  prefer a documented table with source and validity. In the example, the
  hypothetical costs totaled R\$ 2.80 and widened the loss.
- **Forgetting whipsaw.** In sideways markets the averages cross repeatedly;
  without a filter or risk management, the strategy accumulates small and
  frequent losses.
- **Using insufficient history.** The rule requires
  `len(bars) > slow_period + atr_period`; signals before that are discarded
  (`insufficient_history`). Ignoring this uses indicators without warm-up
  (`NaN` or unstable).
- **Choosing periods by the best backtest.** Many combinations of
  `fast_period`, `slow_period` and `atr_stop_multiple` produce different
  results; choosing the best on history is overfitting (sobreajuste). Test on
  out-of-sample data and prefer robust parameters, not optimal ones.
- **Thinking the stop guarantees the exact price.** If the bar opens below the
  stop (gap), execution happens at the open, worse than the stop level; and the
  stop can also be triggered by an intraday move followed by a reversal.
- **Confusing a fixed stop with a trailing stop.** In this strategy the stop is
  calculated at the entry signal and does not follow the price.
- **Forgetting that the strategy is long-only.** Bearish crossovers serve to
  exit long positions, not to open shorts; implementing shorts requires
  simulator support and margin rules.
- **Ignoring market regime.** Trend strategies usually suffer in sideways
  markets and sharp reversals; evaluate the context and the drawdown (queda
  máxima).

## Exercises

1. Calculate the ATR stop for a close of 20.00, ATR = 0.80 and
   `atr_stop_multiple = 2.0`.
   **Answer:** $20.00 - 2.0 \times 0.80 = 20.00 - 1.60 = 18.40$.

2. On a bar, the previous fast SMA was 10.15 and the slow one 10.17; on the
   current bar, the fast one is 10.35 and the slow one 10.27. The position is
   flat and there is enough history. What is the decision?
   **Answer:** since `10.15 <= 10.17` and `10.35 > 10.27`, there was a bullish
   crossover: `ENTER_LONG` (`sma_cross_up`), with the stop calculated from the
   current bar's close minus the ATR multiple; execution occurs at the open of
   the next bar.

3. Why does the engine execute the signal at the open of the next bar and not
   at the close of the bar that generated the signal?
   **Answer:** because the close and the indicators of the bar are only known
   when the bar ends. Executing at the same close would use information
   unavailable at the moment of the decision (look-ahead bias) and would not be
   reproducible in practice; the next open is the first tradable price.

4. A strategy makes 40 round-trip trades per year, with a total round-trip cost
   of 0.30% per trade. What is the approximate annual cost drag? If the gross
   return is 12%, what is the approximate net return?
   **Answer:** approximate drag = $40 \times 0.30\% = \mathbf{12\%}$ per year
   in simple terms; applied to the gross return:
   $1.12 \times (1 - 0.12) - 1 = 1.12 \times 0.88 - 1 = 0.9856 - 1 \approx
   \mathbf{-1.44\%}$ (or about 0% in simple arithmetic: 12% − 12%). The example
   shows how high turnover destroys returns.

5. What happens if, on the day after the signal, the bar opens below the stop
   of a long position? And if the bar's low touches the stop and then the price
   closes above it?
   **Answer:** if it opens below the stop, the execution reference is the open
   (worse than the stop), modeling gap risk. If the low touches the stop during
   the bar, the stop is executed even if the close is later higher — it is not
   possible to know the intraday path from OHLC alone.

## Sources

- Internal strategy and engine documentation:
  `src/marketlab/analysis/indicators.py` (`sma`, `atr`),
  `src/marketlab/analysis/registry.py` (`INDICATORS["sma"]`,
  `INDICATORS["atr"]`), MVP plan
  `docs/superpowers/plans/2026-12-31-financial-market-lab-mvp.md` (Tasks 16
  and 17), `src/marketlab/backtest/costs.py` and `config/costs.toml`
  (`assumption_zero_costs` fallback, configurable placeholder).
- Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*. Trend
  Research.
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
