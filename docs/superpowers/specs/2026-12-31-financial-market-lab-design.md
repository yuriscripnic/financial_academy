# Financial Market Lab — Design

Date: 2026-12-31
Status: Approved (2026-12-31)

## 1. Intent and why

The user wants a research and education platform to:

1. **Understand real investment opportunities** — study real instruments, real historical
   behavior, and real strategy outcomes, explained clearly (how a decision would have
   been reached, what it earned or lost, what risks were taken, why).
2. **Simulate a paper-trade strategy for a given situation** — define a strategy, run it
   on real historical data or on live/delayed quotes with a virtual account, and read an
   explainable report.

There is no real-money execution anywhere in the system. Market data is real and sourced.
The platform is aimed at a Brazilian investor's vocabulary and reality (B3, CDI as a
reference rate, BRL reporting) while covering other markets:

- B3: stocks, BDRs, ETFs, FIIs, futures (WIN, WDO, IND, DOL), options — introduced in phases
- International equities and ETFs: US, Europe, Asia
- Cryptocurrencies (spot first)
- Later: fixed income, government bonds, crypto derivatives, forex, commodities

The project begins as a greenfield repository (only `CLAUDE.md` exists at design time).

## 2. Goals

- One modular monolith, domain-driven, with strict separation between domain logic and
  infrastructure (providers, storage, UI, AI).
- Provider-independent market data: adding or replacing a provider does not touch domain
  or strategy code.
- Deterministic, testable financial calculations: indicators, order execution, P&L,
  performance metrics.
- Every piece of market data carries provenance: source, fetch time, timestamp timezone,
  delay status, adjustment state.
- Strategies are UI-independent, parameterized, and produce explainable signals.
- One execution model shared by backtesting and paper trading.
- Educational material lives in the repo as structured documents and is surfaced in the
  application next to the real data it explains.
- Multi-market from day one in the model: currencies, time zones, sessions, trading
  calendars, tick sizes, lot sizes, contract multipliers, and cost models are per
  instrument/venue, never assumed to be B3 or 24/7.

## 3. Non-goals (whole project)

- No real brokerage execution, no real order routing, no API keys to brokers.
- No fabricated prices, no synthetic "example" data presented as real.
- No claims that historical performance predicts future results.
- No tax calculation engine or advice (tax material is educational documentation with
  effective dates and sources, not computed liabilities).
- No multi-user accounts, authentication, or social features.
- No live streaming infrastructure in the MVP (polling of latest quotes is sufficient for
  paper trading initially).

## 4. Anti-goals (what would make this a failure even if it "works")

- A chart that looks nice but whose numbers cannot be reproduced by tests.
- A backtest with look-ahead bias or hidden costs that makes strategies look profitable.
- A provider leak: a Yahoo (or Binance, or BCB) quirk reaching into strategies or domain.
- An AI assistant that invents prices, indicators, or conclusions not grounded in data the
  deterministic layer computed.
- Mixing adjusted and unadjusted prices silently, or mixing currencies without recording
  the conversion rate used.

## 5. Constraints

- Python 3.12+, pandas, Polars, NumPy, SciPy, Plotly, Streamlit, PostgreSQL, DuckDB,
  Parquet, Pydantic, pytest, Ruff, mypy. Extra dependencies only when justified.
- Configuration via environment variables; no secrets in Git.
- User constraint: open-source tools and libraries may be used as-is or as a base.
- Data sources must be free / key-free where possible. The first providers are:
  - **Yahoo Finance** (via `yfinance`): global equities, ETFs, B3 tickers (`.SA`), some
    crypto, indices. Unofficial, delayed, subject to change — acceptable for research;
    isolated behind an adapter.
  - **Binance public REST** (`/api/v3/klines`, no key): spot crypto OHLCV. Reliable and
    documented; used for crypto rather than Yahoo where available.
  - **BCB SGS API** (Banco Central do Brasil, no key): Selic, CDI, IPCA, PTAX exchange
    rates — Brazilian benchmarks and BRL FX conversion.
  - Further adapters (paid, official, or other sources) can be added later without
    architecture change.

## 6. Approaches considered

**A. Thin domain core in-house, proven OSS at the edges (chosen).**
Own Pydantic domain models and a small event-driven execution engine shared by backtest
and paper trading; own indicators and metrics with tests; OSS for math (pandas/NumPy),
charts (Plotly), UI (Streamlit), storage (Parquet/DuckDB/PostgreSQL), calendars
(`exchange_calendars`). Trade-off: we write and maintain the core (~2–3k lines for the
MVP), in exchange for full transparency, teachability, B3-specific contract handling, and
no framework lock-in.

**B. Build on `backtrader` or `nautilus_trader`.**
Mature event-driven engines with built-in simulation. Rejected: framework-owned domain
models, B3 specifics and Brazilian costs fight the framework, `backtrader` is largely in
maintenance mode, `nautilus_trader` is heavy (Rust core) for an educational platform.

**C. Vectorized backtesting core (`vectorbt` or custom).**
Great for scanning many instruments quickly, weak at realistic execution (intrabar
stops, sessions) and cannot share logic with paper trading. Rejected as the foundation;
may be added later as an opportunity screener feeding the same indicator library.

## 7. Architecture

Modular monolith, ports-and-adapters around a pure domain core. Dependency direction:
UI / AI / scripts → application services → domain; infrastructure (providers, storage)
implements ports defined by the domain/application layer. Domain imports no
infrastructure.

```
src/marketlab/
  domain/
    money.py          Money (Decimal amount + currency), FX conversion values
    instruments.py    Instrument, AssetClass, InstrumentSpec, Venue, TradingCalendar ref
    market_data.py    Bar, Timeframe, Quote, DataProvenance, DataQualityIssue
    orders.py         Order, OrderSide, OrderType, TimeInForce, OrderStatus
    execution.py      Fill, Costs, Position, Trade, Portfolio
    signals.py        Signal, SignalReason, StrategyDecision
    risk.py           RiskLimits, SizingRule
    sessions.py       SessionCalendar protocol, MarketSession
  ports/              Protocols: MarketDataProvider, MacroDataProvider, FXRateProvider,
                      InstrumentCatalog, BarsRepository, PaperAccountRepository
  providers/          Adapters: yfinance, binance, bcb; symbol mappers per venue
  analysis/           Indicators, indicators registry, price/volume stats, metrics
  strategies/         Strategy protocol, parameter schemas, built-in examples
  backtest/           Event-driven engine, broker simulator, cost/slippage models, report
  paper/              Paper trading service reusing broker simulator + live quotes
  storage/            Parquet data lake + DuckDB query layer; PostgreSQL via SQLAlchemy
                      + Alembic for operational state
  intelligence/       Daily report builder (facts vs interpretations, sourced)
  mentor/             Deterministic review packets, learning profile/journal, LLM port,
                      grounded context builder, guardrails
  education/          Loader for structured educational content in docs/
  app/                Streamlit UI (pages)
  config.py           Env-based settings (Pydantic Settings)
tests/
docs/
```

### 7.1 Money, currency, and FX

- Monetary amounts (`Money`) use `Decimal` and an explicit ISO-4217 currency (or quote
  asset such as `USDT` handled as an asset). Prices, fees, P&L, and cash balances use
  `Decimal`; indicators use float/NumPy and are documented as approximate.
- Instruments keep their native quote currency. Portfolios and reports use a configurable
  reporting currency (default BRL). Any conversion records the FX rate, its source, and
  its timestamp on the result — no implicit conversions.
- FX rates come from a provider port: BCB PTAX for BRL pairs, Yahoo for other pairs.

### 7.2 Time and calendars

- All timestamps are timezone-aware UTC internally; exchange-local time only for session
  logic and display.
- Each venue has a `SessionCalendar` (via `exchange_calendars` for stock exchanges, e.g.
  BVMF, XNYS, XETR/XPAR/XLON, XTKS/XHKG; a 24/7 calendar for crypto). Holidays, early
  closes and sessions come from the calendar, never hardcoded.
- Bars are labeled by their **open time** in UTC, with the timeframe. Bar-building and
  validation enforce alignment to the calendar/session where applicable.

### 7.3 Instrument domain model

`Instrument` is an immutable Pydantic model:

- `id` — canonical identifier (e.g. `B3:PETR4`, `NASDAQ:AAPL`, `CRYPTO:BTCUSDT`),
  namespace + venue + symbol.
- `asset_class` — enum: `STOCK`, `BDR`, `ETF`, `FII`, `FUTURE`, `OPTION`,
  `FIXED_INCOME`, `GOVERNMENT_BOND`, `CRYPTO`, `CRYPTO_DERIVATIVE`, `FOREX`,
  `COMMODITY`, `INDEX`, `FX_RATE`.
- `venue` — exchange/venue with MIC code where applicable, timezone, calendar name.
- `symbol`, `name`, `quote_currency`, `underlying_id` (for derivatives/BDRs/ETFs).
- `spec` — `InstrumentSpec`, fields optional by asset class:
  - `tick_size`, `lot_size`, `contract_multiplier`, `point_value`
  - `expiry`, `option_type`, `strike`, `exercise_style` (for derivatives)
  - `is_fractional`, `settlement_currency`
  - `margin_requirement` (for simulated leverage)
  - `shortable` (default `False`) and, when true, `borrow_cost_annual` with its source
- Data availability metadata: which providers can serve it, adjustment semantics.

**Short selling (call):** a short is only allowed when the instrument is explicitly
marked `shortable` with a configured borrow cost. Cash equities on B3 and spot crypto
default to not shortable in the MVP; simplified generic margin shorts are not offered
because they would overstate achievable returns. Futures (intrinsically short-capable)
arrive with derivatives mechanics in a later phase.

Futures/options/fixed income are fully representable in the model, but their trading
mechanics (rollover, exercise, accrual) are scheduled for later phases (Section 11).

### 7.4 Market data port

```python
class MarketDataProvider(Protocol):
    provider_id: str
    def capabilities(self) -> ProviderCapabilities: ...
    def search_instruments(self, query: str) -> list[InstrumentSummary]: ...
    def get_instrument(self, instrument_id: str) -> Instrument | None: ...
    def get_bars(self, instrument_id: str, timeframe: Timeframe,
                 start: datetime, end: datetime,
                 adjustment: AdjustmentPolicy) -> BarSeries: ...
    def get_latest_quote(self, instrument_id: str) -> Quote: ...
```

- `BarSeries` bundles bars with `DataProvenance` (provider, fetch time, requested range,
  actual range, timezone, delay status, adjustment policy).
- `Quote` carries timestamp, price, source, and delay status.
- `MacroDataProvider` serves benchmark series (CDI, Selic, IPCA) with provenance.
- **Data quality validation** runs on every fetch: duplicate timestamps, missing bars vs
  calendar, OHLC consistency (`high >= max(open, close)`, `low <= min(...)`), non-positive
  prices, zero/negative volume, stale quotes, timezone/session anomalies. Issues are
  returned in a report; rules decide whether to warn or reject.
- Caching: normalized bars are stored in a Parquet lake partitioned by
  `provider/venue/symbol/timeframe/adjustment`. Fetching checks cache validity; raw and
  adjusted series are never mixed.

### 7.5 Technical analysis

- Indicator library with a common interface: pure functions over a pandas Series/DataFrame
  returning a typed result, with documented formula, parameters, warm-up period, and
  limitations.
- MVP indicators: SMA, EMA, RSI, MACD, Bollinger Bands, ATR, VWAP, OBV, volume analysis.
  Later: ADX, support/resistance, price-action patterns, trend analysis.
- Reference-value tests against hand-computed and widely known values; no look-ahead
  (indicator at bar t uses data up to t only).

### 7.6 Strategy engine

- `Strategy` interface: declared `parameters` (Pydantic schema with defaults and ranges),
  `required_indicators`, `on_bar(context)` producing `StrategyDecision` — explicitly
  `enter_long/enter_short/exit/hold` with `SignalReason`s (human-readable, data-backed).
- Strategies may define entry conditions, exit conditions, stop-loss and take-profit
  (absolute, percentage, or ATR-based).
- Strategies never place orders directly and never see future data; they return intentions
  that the engine/risk layer converts to orders.
- Built-in MVP strategies (educational): SMA crossover trend following with ATR stop;
  RSI mean-reversion with fixed targets. Both are simple, explainable examples.

### 7.7 Backtesting engine (event-driven)

- Replays bars one at a time through the same broker simulator used by paper trading.
- **Anti-look-ahead rules**: a signal computed on bar *t* close can only execute at bar
  *t+1* open or later. Stops/targets are checked intrabar with an explicit, documented
  policy (conservative: if both stop and target are touched in the same bar, stop wins;
  gap through stop fills at open).
- Orders: market, limit; long and short; session-aware; rejected orders (insufficient
  cash/margin, outside session) produce explicit records.
- **Costs are never hidden**: per-venue `CostModel` (commission, exchange fees, slippage
  as fixed/percentage/spread-based). Defaults are configuration data with cited sources
  and effective dates, and are always displayed in reports. When an instrument's costs are
  unknown, the report says so and uses the configured default explicitly labeled.
- Position sizing and risk limits applied before order creation.
- **Total-return accounting (call):** execution always uses raw (unadjusted) prices from
  the provider. Corporate actions from provider data are applied in the simulator:
  dividends/interest are credited as cash on the ex-date (with the action's source
  recorded), splits/bonuses adjust position quantity and average cost. If corporate-action
  data is unavailable for an instrument, the report explicitly labels the result as
  price-return only. Adjusted-price series are never used as fill prices.
- **Survivorship bias (call):** the MVP universe is limited to instruments listed today;
  free sources do not supply delisted history. Reports that cover multiple instruments
  carry an explicit survivorship-bias limitation and never present "best strategy"
  rankings as unbiased.
- Report: equity curve, trade list with entry/exit reasons, costs, P&L, cash, positions,
  and metrics (total return, CAGR, volatility, Sharpe, Sortino, max drawdown and duration,
  win rate, profit factor, average win/loss, exposure, turnover), with benchmark
  comparison (e.g. CDI, buy-and-hold). Methodology notes accompany the report.

### 7.8 Paper trading

- A virtual account (configurable starting cash in a reporting currency and native
  currencies), watchlists, manual orders and strategy-generated orders.
- Uses the **same broker simulator** and domain order/position/trade models as
  backtesting. Differences limited to: quote source is latest/delayed real quotes rather
  than historical bars, and state is persisted across restarts (PostgreSQL, or SQLite via
  the same repository interfaces for local development/test).
- Orders fill against latest quote with explicit slippage/cost assumptions, timestamped;
  rejections are recorded with reasons.
- **Strategy evaluation is user-triggered in the MVP (call):** the user runs a strategy
  against the latest completed quotes/bars from the app; each strategy remembers the last
  bar it evaluated so re-running does not double-fire a signal. Unattended scheduled
  execution (worker/scheduler, downtime gap handling) is deferred to a later phase.
- No broker integration exists; no code path can send real orders.

### 7.9 Risk management

- Position sizing rules: fixed fraction of equity, fixed cash amount, risk-per-trade
  based on stop distance and contract spec (`point_value`, `contract_multiplier`).
- Account limits: max exposure, max single-position weight, max daily loss, max drawdown
  stop (halt new entries and flag the account), leverage/margin simulation using
  instrument margin requirements.
- Deterministic checks return accepted/rejected decisions with reasons shown to the user.

### 7.10 Market intelligence

- Daily report builder from sourced data: market moves, volumes, indicator states,
  benchmark comparison (CDI, indices), upcoming sessions/events from calendars.
- Strict separation of **facts** (computed from data, with source and timestamp) from
  **interpretations** (explicitly labeled, attributed to rules or AI) and **hypotheses**
  (explicitly labeled). No fabrication: a missing data point is reported as missing.

### 7.11 Mentoring AI agent

Purpose: teach the user investing and give evidence-based feedback on the strengths and
weaknesses of the user's own approaches (strategies, backtest setups, paper trades,
portfolio risk, interpretations of case studies). It is a mentor, not a signal service.

Two layers, deterministic first:

1. **Deterministic diagnostic layer** (always runs, tested, no LLM): builds a structured
   *review packet* from the platform's own facts — strategy rules and parameters
   (including overfitting/robustness checks such as parameter sensitivity and
   in-sample/out-of-sample split), backtest metrics, cost impact, comparison to
   benchmark, trade statistics, position sizing vs. risk limits, concentration,
   drawdown behavior, trade frequency, paper-trade log vs. strategy rules, and the
   user's own journal reasoning. It outputs labeled observations: strengths, risks,
   open questions, and suggested exercises. Without an LLM key the mentor still produces
   this written review.
2. **LLM mentoring layer** (optional, enabled by env key): turns the packet plus relevant
   educational docs and prior mentor notes into a conversational, Socratic explanation.
   It receives only deterministic outputs and education excerpts, with citations back to
   them and their data provenance. It never computes prices/P&L, never predicts returns,
   and never gives personalized buy/sell recommendations — it explains trade-offs, asks
   questions, names concepts, and points to exercises.

Mentorship state (PostgreSQL, local SQLite fallback): user learning profile (experience
level, goals, self-declared risk tolerance, topics studied), journal entries where the
user writes why they chose a strategy or trade, and mentor reviews/notes over time so the
mentor can reference earlier feedback ("last time we discussed position sizing...").

Guardrails: educational-purpose disclaimer; every response labels facts / interpretations
/ hypotheses and states data sources and delay; input snapshots and outputs are logged for
reproducibility; prompt injection from fetched market/news text is treated as data;
refuses requests for hot tips or guarantees. Surfaced as a "Mentor" page plus "Ask the
mentor" actions on strategy, backtest, case-study and paper-trading reports.

### 7.11a Case study ("real case") flow

- Input: one or more instruments, a lump-sum amount and currency, a start and end date.
- Deterministic computation reusing the shared portfolio accounting, FX and cost models:
  buys at the first tradable bar on/after the start date (explicit fill-price rule),
  credits dividends as cash, adjusts for splits, converts to the reporting currency with
  recorded FX rates, and applies configured costs visibly.
- Output: final value, total and annualized return, dividends received, costs, max
  drawdown, and comparison against a chosen benchmark (e.g. CDI, and optional
  side-by-side instruments), with data provenance and methodology notes.
- MVP supports lump-sum only; recurring contributions are deferred.

### 7.12 Education content

- Structured Markdown in `docs/financial-products/`, `docs/technical-analysis/`,
  `docs/trading-strategies/`, each with explanation, worked examples/calculations,
  common mistakes, exercises, and sources.
- App pages render these next to live charts and backtest results from the same concepts.
- Language: code, docs and identifiers in English; user-facing educational content and UI
  labels in Brazilian Portuguese (pt-BR), since the target audience is Brazilian
  investors. (Call; easy to revise.)

## 8. Configuration and secrets

- `pydantic-settings` reading `.env` / environment: reporting currency, default provider
  order, storage paths, database URL, AI provider key (optional), logging level.
- `.env.example` committed; `.env` git-ignored. No keys in source or Git history.

## 9. Testing strategy

- `pytest`; deterministic unit tests for money/FX, instruments, indicators (reference
  values), cost models, order lifecycle, broker simulator (look-ahead and gap scenarios),
  sizing/risk rules, metrics, data-quality validators, symbol mappers.
- Contract-style tests for provider adapters using recorded fixtures (no live network in
  default tests); optional live smoke tests behind an env flag.
- Golden-scenario backtest tests with hand-verifiable trades.
- mypy strict-ish on domain, Ruff lint/format.
- Coverage target for domain/analysis/backtest core: high; UI tested lightly.

## 10. MVP scope (first vertical slice and what surrounds it)

Goal: pick a real instrument from any supported market, view its real history and
indicators, attach a strategy, run a backtest and a paper-trade session, and read an
explainable report.

In scope:

1. Domain core: Instrument/Money/Bar/Order/Position/Trade/Signal/Provenance, calendars.
2. Providers: Yahoo (B3, US, EU, Asia equities/ETFs), Binance (crypto spot), BCB (CDI
   macro benchmark, PTAX FX); normalized caching in Parquet, DuckDB query layer.
3. Indicators: SMA, EMA, RSI, MACD, Bollinger, ATR, VWAP, OBV.
4. Two example strategies with parameter schemas.
5. Event-driven backtester with cost models, slippage, long/short, stops/targets,
   metrics, benchmark comparison, methodology notes.
6. Paper trading account with manual and strategy orders on latest quotes, persisted
   state (SQLite for local, PostgreSQL target).
7. Case Study ("real case") flow: lump-sum buy-and-hold from a date to today, dividends
   and splits included, costs shown, BRL reporting with FX provenance, benchmark
   comparison (CDI) — Section 7.11a.
8. Mentoring AI agent: deterministic diagnostic layer and review packets for backtests,
   strategies, paper trades and case studies (works without an API key); optional
   LLM conversation layer with guardrails, learning profile, journal and review history
   — Section 7.11.
9. Streamlit UI: Instrument Explorer (chart + indicators + data provenance), Case Study,
   Strategy Lab (parameters, backtest report), Paper Trading (account, orders, positions,
   history), Mentor, Learn (educational pages from docs).
10. Baseline documentation (`docs/architecture.md`, `docs/roadmap.md`,
    `docs/decisions/`), tests, sample educational content.

Explicitly deferred: futures/options mechanics and rollover, fixed income/bonds,
crypto derivatives, forex/commodities, recurring-contribution case studies, real-time
websockets, automated daily report scheduling, unattended strategy scheduling,
vectorized screener, tax rules.

## 11. Roadmap outline

- Phase 0: Domain core, config, storage, providers (Yahoo, Binance, BCB), data quality.
- Phase 1: Technical indicators + educational content + Instrument Explorer UI.
- Phase 2: Strategy engine + backtester + metrics + Case Study flow + Strategy Lab UI;
  deterministic mentor diagnostics for backtests and case studies.
- Phase 3: Paper trading (shared execution simulator) + persistence + UI; mentor journal
  and LLM conversation layer with guardrails.
- Phase 4: Market intelligence daily reports; more assets (B3 futures/options specs and
  mechanics, fixed income, international breadth); unattended strategy scheduling.
- Phase 5: Screener, pattern recognition, streaming quotes, advanced risk analytics.

## 12. Left to the builder

- Exact package/module naming details, database schema, UI page layout, Streamlit state
  handling, caching invalidation details, provider fixture capture workflow, precise
  default cost model values (must be researched and cited, never guessed silently),
  logging format, CI setup.
