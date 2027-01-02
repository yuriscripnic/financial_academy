---
title: "Common Backtest Mistakes (Erros Comuns em Backtests)"
category: trading-strategies
---

## Explanation

A *backtest* (teste histórico) simulates a strategy on historical data. It
answers "what would have happened if..." and not "what will happen". Inflated
results almost always come from methodological mistakes, not from superior
strategies. The main ones are described below, each with an example.

### Look-ahead bias (viés de olhar para o futuro)

This occurs when the simulation uses information that was not available at the
time of the decision. Example: calculating an indicator with the close of bar
`t` and buying at that same close. Because the close is only known at the end
of the bar, this is impossible in practice and artificially improves the
result. The correct approach is to decide with data up to `t` and execute at
the open of `t+1` (or follow the chosen execution rule, always after the
information). Other cases: using financial statement results before their
release date, choosing stocks based on what is known today about the company's
future, or using the bar's high/low to decide before the price was known.

### Survivorship bias (viés de sobrevivência)

This occurs when testing only assets that exist **today**. Companies that went
bankrupt, were acquired or delisted are left out of the sample, but they were
available in the past. Example: testing a portfolio of current Ibovespa stocks
over the last 10 years and ignoring the companies that left the index due to
poor performance. The calculated historical average is biased upward. The fix
is to use the **point-in-time** universe (what existed at each date), including
delisted assets with their prices and events.

### Hidden costs

Ignoring brokerage fees (corretagem), exchange fees (emolumentos), taxes,
spread, slippage, income tax and custody makes high-frequency strategies look
profitable. Example: a strategy with 10 round-trip trades per year and a total
cost of 0.30% per trade has a drag of $10 \times 0.30\% = 3\%$ per year. A
gross return of 12% falls to $(1.12 \times 0.97 - 1) = 8.64\%$ net — a
difference of 3.36 percentage points. More generally:

$$
R_{\text{net}} = (1 + R_{\text{gross}}) \times (1 - c) - 1, \qquad
c = k \times c_{\text{trade}}
$$

where $k$ is the number of round trips and $c_{\text{trade}}$ is the cost per
round trip. In the project, costs are explicit in a model with source and
effective date (`backtest/costs.py`), and slippage is applied adversely to the
price.

### Overfitting and parameter sensitivity

Overfitting (sobreajuste) is calibrating parameters to the past until the result
looks optimal, capturing noise instead of a pattern. Example: testing 100
combinations of SMA periods and choosing the one that returned +40%; if
neighboring combinations (period ±1) return between −5% and +8% and in the
out-of-sample period the average gain is +2%, the chosen result is fragile. A
result surface is robust when nearby parameters have similar performance; not
when there is a single isolated peak. Separate training/calibration data from
validation data (*out-of-sample*), prefer fewer parameters and report the
distribution of results, not only the best one.

### Small sample

Few trades produce unstable statistics: a single trade or a single market
period can dominate the result. Example: five trades with returns `+50%`,
`−5%`, `−8%`, `−6%` and `−4%` have an average of `+5.4%` (`27 / 5`). Removing
the `+50%` trade, the average of the other four is `−5.75%` (`−23 / 4`): the
sign changes. Require a sufficient number of trades distributed across
different market regimes, and analyze dispersion, drawdown and concentration of
results. Also beware of parameter families and overlapping trades (correlation
between trades).

### Data snooping (data mining)

Data snooping is searching exhaustively for patterns in the data until finding
one that works. Example: testing 50 different strategies; even if none has real
skill, some will appear profitable by pure chance, and the "best" one will be
chosen and reported as a discovery. The more tests were performed, the higher
the chance of a false positive — and the stronger out-of-sample validation must
be. Avoid choosing the rule after looking at the result; define the hypothesis
beforehand and adjust the interpretation for multiple tests.

### Payouts and splits (proventos e desdobramentos)

Raw prices fall on ex-dividend, ex-JCP and on splits (desdobramentos) or
reverse splits (agrupamentos — inplits). Ignoring this creates false losses or
gains. Example of a 2:1 split: 100 shares at R$ 20.00 = R$ 2,000.00; after the
split, the price becomes R$ 10.00 and the quantity doubles to 200 shares,
keeping R$ 2,000.00. Without adjusting the quantity, the simulator would show
$100 \times 10.00 = \text{R\$ } 1{,}000.00$, a false loss of 50%. Dividend
example: 100 shares at R$ 20.00 pay R$ 1.00 per share and the ex-dividend price
falls to R$ 19.00; with the R$ 100.00 received, equity remains R$ 2,000.00
($100 \times 19 + 100$). Ignoring the dividend would show a −5% return. The
project applies corporate events to price/quantity and records dividends in
cash.

### Currency effects

Results of foreign assets depend on the reference currency. Example: an asset
rises 10% in dollars, but the real strengthens and the USD/BRL exchange rate
falls from R$ 5.00 to R$ 4.50. In reais, the return is:

$$
R_{\text{BRL}} = (1 + 0.10) \times \frac{4.50}{5.00} - 1 = 0.99 - 1 = -1\%
$$

Reporting the dollar gain as if it were in reais misleads the Brazilian
investor; the reverse also occurs (a falling asset can generate a gain in reais
if the dollar rises). The project records the currency conversion and the rate
used (PTAX/BCB or configured rate), considering the reference currency.

### Past performance does not guarantee future results

A backtest is a sample of a single historical path. Market regimes, interest
rates, inflation, regulation, liquidity and participants change; a strategy
that worked in a trend may fail in sideways markets or in a crisis. In
addition, the result depends on rare events (crises, gaps) that may not appear
in the sample. Therefore, also evaluate risk (volatility, maximum drawdown,
concentration), stability across periods and opportunity costs, and treat any
result as conditional evidence — never as a promise.

Drawdown (queda máxima) measures the decline from a running peak of an equity
curve $E_t$:

$$
DD_t = \frac{E_t}{\max_{s \le t} E_s} - 1, \qquad MDD = \min_t DD_t
$$

The sentence "past performance does not guarantee future results" is a standard
warning from regulators and is not a formality.

### Other frequent mistakes

- **Liquidity and position size:** assuming a large order executes at the screen
  price without impact or slippage.
- **Taxes:** ignoring income tax on gains, withholding tax (IRRF) and exemption
  rules; the net result is lower than the gross one.
- **Inadequate benchmark:** comparing a strategy in BRL with an index in USD
  without adjusting for exchange rate and risk; for fixed income (renda fixa)
  in Brazil, CDI is a common reference, and Tesouro IPCA+ serves real-return
  objectives.
- **Data quality:** mixing adjusted and unadjusted series, using duplicate or
  missing bars, closing prices outside the session schedule and wrong time
  zones.
- **Execution constraints:** ignoring session hours, trading limits and
  unavailability of *short*; in the project, short positions only exist for
  instruments marked as *shortable* and with borrow costs when modeled.
- **Changing the rule after seeing the result:** each adjustment made after
  observing the backtest consumes degrees of freedom and increases overfitting.

## Example

Hypothetical numerical panel showing, step by step, how each mistake distorts
the result. Consider an investment of R$ 2,000.00 in 100 shares at R$ 20.00.

1. **2:1 split without adjustment:** the price becomes R$ 10.00 and the correct
   quantity doubles to 200 shares. Correct value =
   $200 \times 10.00 = \text{R\$ } 2{,}000.00$ (0%). Without adjusting the
   quantity: $100 \times 10.00 = \text{R\$ } 1{,}000.00$ (−50% false).
2. **Ignored dividend:** after the split, each share pays R$ 1.00 and the
   ex-dividend price falls from R$ 10.00 to R$ 9.00. Cash received =
   $200 \times 1.00 = \text{R\$ } 200.00$; equity =
   $200 \times 9.00 + 200.00 = \text{R\$ } 2{,}000.00$ (0%). Looking only at
   the price ($200 \times 9.00 = \text{R\$ } 1{,}800.00$), the return would
   appear as −10%.
3. **Look-ahead:** a signal generated at the close of R$ 10.00 executes at the
   next open at R$ 10.30. Buying at the close of R$ 10.00 reduces the entry cost
   by 3% ($10.30 / 10.00 = 1.03$) unrealistically: it creates a fictitious
   advantage on every entry.
4. **Ignored costs:** gross return of 12% per year with 10 round-trip trades
   and a cost of 0.30% per trade → simple drag of $10 \times 0.30\% = 3.0\%$.
   Net = $1.12 \times (1 - 0.03) - 1 = 1.0864 - 1 = \mathbf{8.64\%}$ (loss of
   3.36 percentage points relative to gross).
5. **Survivorship bias:** universe of 11 companies, with 10 survivors averaging
   +10% return and 1 that went bankrupt with −100%. Correct equal-weighted
   average = $(10 \times 10\% + (-100\%)) / 11 = 0 / 11 = \mathbf{0\%}$. Using
   only the 10 survivors, the average would be **+10%** — an overestimate of
   10 percentage points.
6. **Overfitting:** 100 parameter combinations; the best returns +40% in the
   sample, but neighbors (period ±1) return from −5% to +8% and the
   out-of-sample average is +2%. The +40% is probably selected noise, not an
   edge.
7. **Small sample:** returns `+50%`, `−5%`, `−8%`, `−6%`, `−4%`. Average =
   $(50 - 5 - 8 - 6 - 4) / 5 = 27 / 5 = \mathbf{+5.4\%}$. Without the best
   trade: $(-5 - 8 - 6 - 4) / 4 = -23 / 4 = \mathbf{-5.75\%}$. A single trade
   flips the sign.
8. **Exchange rate:** an asset in USD rises 10%, but USD/BRL falls from
   R$ 5.00 to R$ 4.50. BRL return = $(1 + 0.10) \times (4.50 / 5.00) - 1 =
   0.99 - 1 = \mathbf{-1\%}$. The dollar gain is not the gain in reais.
9. **Data snooping:** testing 50 strategies with no real skill and adopting a
   5% significance level produces, on average, $50 \times 5\% = 2.5$ "positive
   results" by chance. The best backtest must be validated out of sample.

The chart below uses illustrative, hypothetical data — not real market data —
marking the drawdown (queda máxima) on an equity curve.

```marketlab-chart
drawdown_example
```

## Common mistakes

- **Confusing a backtest with a forecast.** A good historical result is a
  hypothesis to test, not a guarantee of future profit.
- **Choosing the best among many tests without correcting selection bias.** The
  more combinations, the higher the chance of finding an attractive result by
  chance (overfitting and data snooping).
- **Executing decisions with data from the same bar.** Any indicator calculated
  with the current close can only generate execution at the next open or later.
- **Testing only assets that survived.** Include delisted, acquired and
  bankrupt companies in the historical universe.
- **Ignoring costs, taxes and slippage.** High-turnover strategies are the most
  affected; costs must have explicit source and effective date.
- **Not handling splits (desdobramentos), bonuses, dividends (dividendos) and
  JCP.** Raw prices and quantities must be adjusted, and payouts must enter
  cash.
- **Deciding with a small sample or a single period.** Few trades or a single
  market regime make statistics fragile; one trade can dominate the average.
- **Looking only at return.** Ignoring volatility, maximum drawdown,
  concentration, number of trades and currency exposure distorts the risk
  assessment.
- **Mixing currencies without conversion.** Reporting a return in USD, BRL or
  another currency requires recording the exchange rate used and the date.
- **Ignoring liquidity and capacity.** Large positions may not be executed at
  the simulated price; orders can move the market.

## Exercises

1. A strategy uses the close of bar `t` to calculate the signal and buys at
   that same close. What bias does this represent and how to fix it?
   **Answer:** look-ahead bias. The close is only known at the end of the bar;
   the decision must be executed at the open of the next bar (or at a later
   price), never at the close that generated the signal.

2. A backtest shows a gross return of 15% per year with 20 round-trip trades
   and a cost of 0.25% per trade. What is the approximate net return?
   **Answer:** drag = $20 \times 0.25\% = 5\%$; net =
   $1.15 \times (1 - 0.05) - 1 = 1.0925 - 1 = \mathbf{9.25\%}$. The difference
   is 5.75 percentage points.

3. A foreign asset yields +8% in dollars and the USD/BRL exchange rate falls
   from R$ 5.20 to R$ 4.94. What is the return in reais?
   **Answer:** $(1.08) \times (4.94 / 5.20) - 1 = 1.08 \times 0.95 - 1 =
   1.026 - 1 = \mathbf{+2.60\%}$.

4. In a universe of 20 stocks, 19 returned +10% and one went bankrupt (−100%).
   What is the equal-weighted average and how much does survivorship bias
   overestimate the result?
   **Answer:** correct average =
   $(19 \times 10\% - 100\%) / 20 = (190\% - 100\%) / 20 = 90\% / 20 =
   \mathbf{4.5\%}$. Using only the 19 survivors, the average would be 10%, an
   overestimate of **5.5 percentage points**.

5. You bought 100 shares at R$ 30.00; a 3:1 split occurred (the price falls to
   R$ 10.00). What are the correct quantity and value after the split? What
   would a simulator without adjustment show?
   **Answer:** quantity = $100 \times 3 = 300$ shares; value =
   $300 \times 10.00 = \text{R\$ } 3{,}000.00$ (equal to the initial
   investment). Without adjustment: $100 \times 10.00 = \text{R\$ } 1{,}000.00$,
   a false loss of 66.67%.

6. Why do 5 trades with returns `+50%`, `−5%`, `−8%`, `−6%` and `−4%` not
   support the conclusion that the strategy is profitable?
   **Answer:** the average is +5.4% (27 / 5), but it depends entirely on the
   +50% trade; without it, the average is −5.75% (−23 / 4). The sample is small
   and sensitive to a single result; more trades and distinct regimes are
   needed, plus risk analysis.

## Sources

- Bailey, D. H., Borwein, J., López de Prado, M., & Zhu, Q. J. (2014).
  *Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest
  Overfitting on Out-of-Sample Performance*. Notices of the AMS, 61(5),
  458–471.
- López de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley.
- Elton, E. J., Gruber, M. J., Brown, S. J., & Goetzmann, W. N. *Modern
  Portfolio Theory and Investment Analysis*. Wiley (survivorship bias).
- U.S. Securities and Exchange Commission — Investor.gov, warning that past
  performance does not guarantee future results: https://www.investor.gov
- B3 — payouts and corporate events: https://www.b3.com.br
- Banco Central do Brasil — exchange rates (PTAX): https://www.bcb.gov.br
- Project documentation: `src/marketlab/backtest/costs.py` (explicit cost
  models), `src/marketlab/case_study/service.py` (treatment of payouts, splits
  and exchange rates) and
  `docs/superpowers/specs/2026-12-31-financial-market-lab-design.md` (known
  limitations and biases).

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
