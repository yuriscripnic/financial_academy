# ADR 0001 — Modular monolith with an own domain core

- Date: 2027-01-01
- Status: Accepted

## Context

Financial Market Lab is a greenfield educational investment-research and
paper-trading platform. It must model B3 instruments and conditions alongside
US, European, Asian and crypto markets, share one execution model between
backtesting and paper trading, keep every financial calculation deterministic
and testable, and never execute real orders.

The design (`docs/superpowers/specs/2026-12-31-financial-market-lab-design.md`,
Section 6) compared three foundations:

- **A.** A thin in-house domain core with proven open-source libraries at the
  edges.
- **B.** Building on an existing event-driven backtesting framework
  (`backtrader`, `nautilus_trader`).
- **C.** A vectorized backtesting core (`vectorbt` or custom).

## Decision

We build a **modular monolith** with our own Pydantic v2 domain core and a
ports-and-adapters boundary:

- Domain value objects live in `src/marketlab/domain/` (`Money`, `Instrument`,
  `Bar`, `Order`, `Fill`, `Trade`, `StrategyDecision`, calendars, data-quality
  validation); application services live in `backtest/`, `case_study/`,
  `paper/`, `mentor/`, `analysis/`, `strategies/` and `education/`.
- External interfaces are `Protocol` ports (`ports/market_data.py`:
  `MarketDataProvider`, `MacroDataProvider`, `FXRateProvider`), implemented by
  adapters in `providers/` (Yahoo Finance, Binance spot, BCB) and `storage/`
  (Parquet lake, DuckDB catalog, SQLAlchemy repositories).
- Backtesting and paper trading share one `BrokerSimulator` and the same
  domain order/position/trade models.
- Indicators, metrics, cost models and reports are implemented in-house with
  tests. Open-source libraries are used at the edges: pandas/NumPy for
  analytics, Plotly for charts, Streamlit for UI, DuckDB/Parquet for the data
  lake, SQLAlchemy/PostgreSQL/SQLite for operational state, Alembic for
  migrations, `exchange_calendars` for trading calendars, `yfinance` and
  `httpx` for providers, and an optional `anthropic` extra for the mentor LLM.
- The UI (`app/`) is a composition root plus Streamlit pages; the domain
  imports no infrastructure.

## Consequences

Positive:

- Full control and transparency over accounting, anti-look-ahead rules, RAW
  price execution, corporate-action handling, cost resolution and risk
  guards — all directly teachable and covered by deterministic tests.
- No framework-owned domain models or lock-in; B3 calendars and future
  contract specs can be modeled without fighting an engine.
- The same execution code paths serve backtests, paper trading and mentor
  diagnostics, so results agree across surfaces.
- Adding or replacing a data provider touches only `providers/`, `ports/` and
  the composition root.

Negative / costs:

- We own and maintain the core (about 10k lines across `src/marketlab` for the
  MVP), including bug surface for broker accounting and indicators.
- No framework features out of the box (e.g., advanced order types, portfolio
  optimization); those must be built incrementally.
- The dependency rule is enforced by code review, structure and mypy/ruff, not
  by separate packages or build boundaries; `ports` are runtime-checkable
  `Protocol`s rather than a separate distribution.
- Single-process monolith: no horizontal scaling of computations in the MVP.

## Alternatives considered

- **`backtrader` / `nautilus_trader` (approach B)**: mature event-driven
  engines, but framework-owned domain models conflict with our Pydantic domain
  and B3/cost specifics; `backtrader` is largely in maintenance mode and
  `nautilus_trader` is heavy (Rust core) for an educational platform.
- **Vectorized core with `vectorbt` or custom (approach C)**: fast for
  scanning many instruments, but weak at realistic execution (intrabar
  stops/targets, sessions, next-bar-open) and cannot share execution logic
  with paper trading. It was rejected as the foundation; a vectorized screener
  may later reuse the indicator library.
- **Microservices**: explicitly avoided as premature for a single-user
  educational platform.
