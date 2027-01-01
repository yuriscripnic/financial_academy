# ADR 0004 — Paper trading accounts bound to one instrument and one currency

- Date: 2027-01-01
- Status: Accepted

## Context

The MVP paper-trading goal is to simulate manual and strategy orders against
real latest quotes using the same execution logic as backtesting, with
restart-safe persistence, without inventing prices or adding portfolio
accounting complexity prematurely.

`BrokerSimulator` is a single-instrument simulator: it holds cash in the
instrument's quote currency and one net signed position, with exact Decimal
accounting, stops/targets and explicit costs. A multi-instrument,
multi-currency account would require a portfolio ledger, per-instrument
positions, cross-currency valuation and FX conversion at every mark, base
currency cash management, and coordinated risk limits across positions.
Free data sources and the MVP's user-triggered workflow make that a
significant scope jump.

## Decision

1. **One paper account = one instrument + one currency** (the instrument's
   quote currency). `PaperTradingService.create_account` resolves the
   instrument through the provider and rejects an initial cash currency that
   differs from `instrument.quote_currency` with `CurrencyMismatchError`.
   Users create separate accounts per instrument/currency (the UI explains
   this and lists account instrument/currency).
2. **Shared broker and persistence**: every operation rebuilds a
   `BrokerSimulator` from the account's persisted orders/fills via
   `BrokerSimulator.replay_fill` — stored fills (price, quantity, costs,
   timestamp) are re-applied verbatim. State is never held in memory between
   calls, so restarts and concurrent page reloads reproduce cash, position,
   trades and stop levels exactly. Persistence uses SQLAlchemy tables
   (`paper_accounts`, `paper_orders`, `strategy_cursors`) on SQLite by default
   or PostgreSQL via `MARKETLAB_DATABASE_URL`.
3. **Execution model**: manual market orders fill at the latest provider
   quote with configured slippage and costs; limit orders rest as `PENDING`
   unless immediately marketable and can be processed or cancelled later;
   fills are full-only (no partial fills, no order book). Rejections are
   persisted with reason codes. Orders are simulated only — no real order
   routing exists.
4. **User-triggered strategy evaluation**: `evaluate_strategy` runs on
   completed daily bars (500-day window), checks stops first, then evaluates
   the strategy and sizes/guards entries. `strategy_cursors` stores the last
   evaluated bar per account/strategy/instrument so re-running does not
   double-fire the same bar. There is no unattended scheduler or downtime gap
   recovery in the MVP.
5. **One-account-per-instrument rationale**: an account represents a
   self-contained "funded" sleeve with its own capital, currency, risk limits
   and cost model, which keeps P&L and costs additive and auditable. It is
   deliberately not a brokerage account abstraction.

## Consequences

Positive:

- Reuses the tested backtest broker end to end; paper and backtest fill/
  stop/cost rules cannot drift apart.
- Exact Decimal accounting in the instrument's native currency, with no
  implicit FX conversion or valuation approximation.
- Restart reproducibility via fill replay and an explicit consistency check
  (`filled orders == fills`, matching order ids).
- Simple, explainable scope for an educational MVP.

Negative / limits:

- No consolidated portfolio across accounts; comparing or aggregating equity
  across accounts/currencies must be done manually or in a future feature.
- Users must create one account per instrument/currency; rebalancing capital
  between accounts is not modeled.
- No corporate actions are applied to paper positions (no dividend credits or
  split adjustments) in the MVP; this is a known follow-up.
- Limits to execution realism: latest quote snapshots, full fills only, no
  partial fills, no order-book depth/liquidity, no borrow-cost accrual, and
  no automatic scheduling.
- Stored data is single-user with no authentication (consistent with
  non-goals).

## Alternatives considered

- **Full multi-instrument, multi-currency paper portfolio in the MVP**:
  rejected — requires a new portfolio accounting layer, FX-at-mark policy,
  cross-position risk limits and more complex persistence; deferred.
- **One account with per-instrument sub-ledgers and a base currency**:
  rejected for now — introduces implicit FX conversions and allocation rules
  that the MVP deliberately avoids; would complicate auditability.
- **Keep paper state in memory (or session state)**: rejected — state would
  be lost on restart and not shareable across pages/processes; persistence
  via repositories was required.
- **Scheduled background evaluation**: rejected for the MVP — requires a
  worker, locking, downtime/gap handling and operational safeguards; manual
  evaluation with a cursor is deterministic and sufficient.
