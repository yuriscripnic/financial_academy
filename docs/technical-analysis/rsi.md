---
title: "Relative Strength Index — RSI (Índice de Força Relativa)"
category: technical-analysis
---

## Explanation

The Relative Strength Index (RSI — Índice de Força Relativa) is an oscillator
between 0 and 100 that compares the average magnitude of gains with the
average magnitude of losses over a window of `N` bars. The default `period`
parameter is 14.

### Formula (Wilder smoothing)

Let $P_t$ be the closing price and $\Delta_t = P_t - P_{t-1}$ the change on
bar $t$. The gain and loss for the bar are defined as:

$$
G_t = \max(\Delta_t, 0), \qquad L_t = \max(-\Delta_t, 0)
$$

The seed, at index $t = N$, is the simple average of the first $N$ changes
($\Delta_1$ to $\Delta_N$):

$$
GA_N = \frac{G_1 + \dots + G_N}{N}, \qquad PA_N = \frac{L_1 + \dots + L_N}{N}
$$

For $t > N$, Wilder smoothing is used (equivalent to an EMA with
$\alpha = 1/N$):

$$
GA_t = \frac{(N - 1)\,GA_{t-1} + G_t}{N}, \qquad PA_t = \frac{(N - 1)\,PA_{t-1} + L_t}{N}
$$

$$
RS_t = \frac{GA_t}{PA_t}, \qquad RSI_t = 100 - \frac{100}{1 + RS_t}
$$

### Edge cases and warm-up

- **Warm-up:** the first `N` bars stay empty (`NaN`); the first value appears
  at index `N` (from the `(N+1)`-th bar onward). `N + 1` bars are required.
- **Zero losses:** if $PA = 0$ and $GA > 0$, the RSI is 100 (no division by
  zero).
- **Zero gains and zero losses:** if $GA = 0$ and $PA = 0$ (constant prices),
  the RSI is 50.
- **Unit:** dimensionless index from 0 to 100.

These rules are exactly those implemented in `rsi(close, period=14)` in the
module `src/marketlab/analysis/indicators.py` and documented in
`INDICATORS["rsi"]`.

### Overbought and oversold

Conventionally, readings above 70 suggest "overbought" (sobrecomprado) and
below 30, "oversold" (sobrevendido). These thresholds are heuristics and are
**not** automatic signals: in strong trends, the RSI can remain above 70 (or
below 30) for many bars while the price keeps rising (or falling). The RSI
measures the relative speed of movements; it does not measure trend or predict
reversals.

### Limitations

- Wilder smoothing differs from an RSI calculated with a simple average; the
  values are not identical.
- Short periods generate more noise and extreme oscillations; long periods
  react with more lag.
- The calculation is a floating-point approximation.
- Divergences and thresholds depend on market context and do not constitute
  advice.

## Example

Consider `period = 2` and the closes `10`, `11`, `10.5`, `11.5`, `12`. The
changes are: $\Delta_1 = +1.0$, $\Delta_2 = -0.5$, $\Delta_3 = +1.0$,
$\Delta_4 = +0.5$. Gains: `1.0; 0; 1.0; 0.5`. Losses: `0; 0.5; 0; 0`.

**Seed at index 2** (average of the first two changes):

$$
GA_2 = \frac{1.0 + 0}{2} = 0.50, \qquad PA_2 = \frac{0 + 0.5}{2} = 0.25
$$

$$
RS_2 = \frac{0.50}{0.25} = 2.00, \qquad RSI_2 = 100 - \frac{100}{1 + 2} = 66.6667 \approx 66.67
$$

**Index 3** ($\Delta_3 = +1.0$, Wilder smoothing):

$$
GA_3 = \frac{(2 - 1) \times 0.50 + 1.0}{2} = 0.75, \qquad PA_3 = \frac{(2 - 1) \times 0.25 + 0.0}{2} = 0.125
$$

$$
RS_3 = \frac{0.75}{0.125} = 6.00, \qquad RSI_3 = 100 - \frac{100}{1 + 6} = 85.7143 \approx 85.71
$$

**Index 4** ($\Delta_4 = +0.5$):

$$
GA_4 = \frac{1 \times 0.75 + 0.50}{2} = 0.625, \qquad PA_4 = \frac{1 \times 0.125 + 0.0}{2} = 0.0625
$$

$$
RS_4 = \frac{0.625}{0.0625} = 10.00, \qquad RSI_4 = 100 - \frac{100}{1 + 10} = 90.9091 \approx 90.91
$$

Indices 0 and 1 remain `NaN`. The values `66.67`, `85.71` and `90.91` correspond
to the project's tests for this series.

The chart below uses illustrative, hypothetical RSI values — not real market
data — with the conventional 30 (oversold — sobrevendido) and 70 (overbought —
sobrecomprado) reference bands.

```marketlab-chart
rsi_example
```

## Common mistakes

- **Automatically selling with RSI > 70 or buying with RSI < 30.** In strong
  trends the indicator can stay extreme for long periods; the price can keep
  moving in the same direction.
- **Using the RSI before warm-up.** With `period = 14`, the first 14 bars are
  `NaN`; the first valid value is at index 14 (15th bar).
- **Confusing Wilder smoothing with a simple average.** The two variants
  produce different values; compare only with the same definition.
- **Using too short a period.** `period = 2` reacts quickly but generates noise
  and frequent extreme readings, as in the example above.
- **Thinking an RSI of 100 is a calculation error.** It is the expected case of
  $PA = 0$ with $GA > 0$; if both are zero, the result is 50, not 100.
- **Ignoring context.** The RSI does not replace trend analysis, liquidity,
  costs or risk management, and is not a buy or sell signal by itself.
- **Comparing misaligned series.** Use the same timeframe, index and treatment
  of payouts/splits (proventos/desdobramentos); the result is a floating-point
  approximation.

## Exercises

1. Calculate RSI(2) for the closes `10`, `10.5`, `10.0`.
   **Answer:** $\Delta_1 = +0.5$ and $\Delta_2 = -0.5$; seed at index 2:
   $GA = (0.5 + 0) / 2 = 0.25$; $PA = (0 + 0.5) / 2 = 0.25$; $RS = 1$;
   $RSI = 100 - 100 / 2 = 50.00$.

2. Calculate RSI(2) for `10`, `11`, `12`.
   **Answer:** $\Delta_1 = \Delta_2 = +1.0$; $GA = 1.0$; $PA = 0$; since
   $PA = 0$ and $GA > 0$, the RSI is **100**.

3. Calculate RSI(2) for `10`, `10`, `10`.
   **Answer:** $GA = PA = 0$; by the edge-case rule, the RSI is **50**.

4. How many bars are needed to obtain the first RSI(14) value and which values
   are `NaN`?
   **Answer:** 15 bars are needed; indices 0 to 13 (the first 14 bars) are
   `NaN` and the first valid value is at index 14.

5. Explain why "RSI > 70" is not synonymous with "sell now".
   **Answer:** the RSI measures the recent proportion of gains versus losses;
   in strong uptrends it can remain above 70 while the price keeps rising. The
   threshold is heuristic, depends on the period and on the market regime, and
   does not constitute advice.

## Sources

- Internal documentation: `src/marketlab/analysis/indicators.py` (`rsi`) and
  `src/marketlab/analysis/registry.py` (`INDICATORS["rsi"]`).
- Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*. Trend
  Research.
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
