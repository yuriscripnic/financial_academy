# ADR 0002 — Raw prices for execution with corporate-action accounting

- Date: 2027-01-01
- Status: Accepted

## Context

Market data providers can return prices adjusted for splits and dividends
("adjusted series") or unadjusted ("raw") prices. Adjusted series are useful
for return charts, but they do not represent prices that could actually have
been traded at a given time: a historical split retroactively scales every
earlier price, and dividend-adjusted series change without any tradable order
existing at the adjusted level. Mixing adjusted and raw series silently would
make fills, stops, P&L and cash flows inconsistent and could exaggerate
returns.

The design requires total-return accounting (dividends and splits) while
preventing hidden price manipulation, and forbids mixing adjustment policies.

## Decision

1. **Execution always uses RAW, unadjusted prices.** All providers are
   requested with `AdjustmentPolicy.RAW`. Backtest signals, fills, stops,
   take-profits, mark-to-market and case-study entry/exit prices are computed
   from raw bars. `YahooFinanceProvider` and `BinanceSpotProvider` reject
   non-RAW requests; the Parquet cache keys include the adjustment policy so
   raw and adjusted series can never be confused.
2. **Corporate actions are applied in accounting, not in prices.** For
   backtesting, the caller supplies `CorporateAction` records (Yahoo dividends
   and splits); the engine applies them on the bar whose venue-local date
   equals `ex_date`, splitting before dividends on the same date:
   - **Dividends** credit cash `quantity × value` (long receives; a short
     position pays because its quantity is negative). A dividend is not a
     trade and does not change average price. If the resulting cash would be
     negative (e.g. a short position with insufficient cash), the dividend
     raises `DomainError` (`insufficient_cash_for_dividend`) and leaves cash,
     position and trades unchanged.
   - **Splits** multiply quantity, divide average price and divide open
     stop-loss/take-profit levels by the split ratio, leaving equity unchanged.
3. **Case studies** apply splits to units and credit dividends as cash (never
   reinvested) for actions with `entry_date < ex_date <= exit_date`, with
   costs and FX conversions recorded explicitly.
4. **Never fabricate corporate actions.** Binance returns no actions (spot
   crypto has none); Yahoo actions come from its `Dividends`/`Stock Splits`
   columns. If the provider reports `supports_corporate_actions=False` or
   raises `DataUnavailableError`, backtests and case studies do not abort:
   actions are treated as empty and the methodology notes explicitly label the
   result as **price-return only / apenas de preço**, noting that dividends
   and splits may be missing (Strategy Lab also shows a warning). A normal
   empty actions list from a provider that supports corporate actions is not
   labeled as unavailable.
5. Strategies see raw bar history; no adjusted series is passed to execution
   or broker accounting.

## Consequences

Positive:

- Fill prices are auditable and correspond to quoted historical prices; cash,
  positions and equity are updated by explicit, testable rules.
- Adjusted and unadjusted data can never be mixed silently.
- Total return (price + dividends + splits) is modeled consistently across
  backtests and case studies.
- Behaviour is deterministic and testable with hand-computed fixtures (e.g.,
  split keeps equity constant; long dividend credits cash; short dividend
  debits cash).

Negative / limits:

- Indicators computed on RAW prices can show artificial jumps at split dates
  and omit dividend effects; educational material must explain this, and an
  adjusted view for research (never for fills) may be added later.
- Corporate actions are keyed only by `ex_date` from the provider; record-date
  modeling and withholding taxes are not implemented.
- Paper trading does not fetch/apply corporate actions in the MVP; paper
  positions therefore do not adjust for splits or credit dividends
  automatically.
- Provider action coverage varies (Yahoo only, cripto none); results for
  instruments with missing actions are price-return.
- Short positions with insufficient cash to pay a dividend raise
  `DomainError` (`insufficient_cash_for_dividend`) and stay unchanged rather
  than allowing negative cash.
- Splits are applied to the held net position; no separate lot-level tracking
  exists.

## Alternatives considered

- **Execute on adjusted prices**: simpler total-return math, but adjusted
  historical prices are not tradable levels, stops become restated
  retroactively, and this silently changes past fills — rejected.
- **Use raw prices only and ignore corporate actions (pure price return)**:
  would understate returns for dividend payers and fail to adjust quantities
  after splits (producing wrong position sizes/P&L) — rejected.
- **Hybrid (adjusted for signals, raw for fills)**: risks look-ahead and
  inconsistent signals/stops because adjusted and raw scales differ —
  rejected for the core; adjusted research views remain possible later.
- **Defer actions to a later phase**: would make MVP results misleading for
  B3 equities that pay dividends and split — rejected.
