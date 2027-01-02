# Architecture — Financial Market Lab

Date: 2027-01-01
Status: Current as of the MVP (branch `feat/mvp`)

Financial Market Lab is a modular monolith for educational investment
research and simulated (paper) trading. It never performs real brokerage
execution or order routing. Python code, identifiers and developer docs are in
English; user-facing UI labels, educational content and mentor text are in
Brazilian Portuguese (pt-BR).

## 1. Dependency rule

```
Streamlit UI (app/)  ──►  application services  ──►  domain/
        │                 (case_study, backtest,       ▲
        │                  paper, mentor, analysis,    │
        │                  strategies, education)      │
        │                                               │
        └──►  ports/ (Protocols) ◄── infrastructure      │
                 ▲                    (providers/,       │
                 └──────────────────── storage/) ───────┘
```

Rules enforced by design and reviewed in code:

- `marketlab.domain` imports no infrastructure, provider, storage, UI, mentor
  or app module. It uses only the standard library, Pydantic and (in
  `domain/sessions.py`) `exchange_calendars`/`pandas` for calendar data.
  `domain/quality.py` imports `market_data` lazily to avoid a cycle.
- `marketlab.ports` defines `Protocol` interfaces and transports types that
  depend on `domain`.
- `marketlab.providers` and `marketlab.storage` are adapters implementing the
  ports/data access; they depend on `domain` and `ports`, never on `app`.
- `marketlab.backtest` holds the deterministic engine, broker simulator, cost
  and risk models; it has no storage, UI or network dependency. Strategies
  (`marketlab.strategies`) are independent of the broker, UI and engine: they
  receive only past bars, position state and validated params, and return a
  `StrategyDecision`.
- `marketlab.case_study`, `marketlab.paper` and `marketlab.mentor` are
  application services. They orchestrate domain, providers and storage. Known
  concrete dependencies in the current code: `case_study.service` imports the
  `SERIES_CDI_DAILY` constant from `providers.bcb`, and `paper.service` /
  `mentor.service` use repository classes and their Pydantic record types from
  `storage.repositories`.
- `marketlab.app` is the composition root (`app/container.py`) and Streamlit
  UI; it wires everything and is the only layer touching all packages.
- No module anywhere implements real order execution, broker APIs or order
  routing.

## 2. Module map

| Package / module | Responsibility | Key types / functions |
| --- | --- | --- |
| `marketlab.config` | `MARKETLAB_*` settings from env/`.env` via pydantic-settings; `SecretStr` for API key | `Settings`, `get_settings()` |
| `domain/money.py` | Exact money and FX conversion values | `Money`, `FxRate`, `FxConversion`, `convert_money` |
| `domain/instruments.py` | Canonical instrument, venue and contract spec | `Instrument`, `AssetClass`, `InstrumentSpec`, `Venue`, `OptionType`, `ExerciseStyle` |
| `domain/market_data.py` | Bars, series, quotes, provenance, adjustment, corporate actions | `Bar`, `BarSeries`, `Quote`, `DataProvenance`, `Timeframe`, `AdjustmentPolicy`, `DelayStatus`, `CorporateAction`, `CorporateActionType` |
| `domain/execution.py` | Orders, fills, positions, trades, equity points, cost breakdown | `Order`, `OrderSide`, `OrderType`, `OrderStatus`, `Fill`, `CostBreakdown`, `SimulatedPosition`, `Trade`, `EquityPoint` |
| `domain/signals.py` | Explicit, explainable strategy decisions | `SignalType`, `SignalReason`, `StrategyDecision` |
| `domain/risk.py` | Caller-supplied sizing and risk limits | `RiskConfig`, `SizingRule` |
| `domain/sessions.py` | Trading calendars (`exchange_calendars` + 24/7) | `SessionCalendar`, `ExchangeCalendarAdapter`, `AlwaysOpenCalendar`, `get_calendar`, `CalendarNotFoundError` |
| `domain/quality.py` | Non-mutating data-quality validation | `validate_bars`, `DataQualityReport`, `DataQualityIssue`, `Severity` |
| `domain/errors.py` | Domain exception hierarchy | `DomainError`, `CurrencyMismatchError`, `MissingCostModelError`, `InsufficientDataError`, `DataQualityError` |
| `ports/market_data.py` | Provider Protocols and port error hierarchy | `MarketDataProvider`, `MacroDataProvider`, `FXRateProvider`, `ProviderCapabilities`, `InstrumentSummary`, `MacroSeries`, `ProviderError`, `DataUnavailableError`, `UnsupportedInstrumentError` |
| `providers/yahoo.py` | Yahoo Finance adapter (`yfinance`, lazy import), RAW bars, quotes, actions | `YahooFinanceProvider`, `YFinanceClient`, `YahooDataClient` |
| `providers/binance.py` | Binance spot REST `/api/v3/klines` and `/api/v3/ticker/price` | `BinanceSpotProvider` |
| `providers/bcb.py` | BCB SGS macro series and PTAX USD/BRL FX | `BcbSgsProvider`, `BcbFxRateProvider`, `SERIES_CDI_DAILY`, `SERIES_SELIC_TARGET`, `SERIES_IPCA`, `SERIES_PTAX_USD` |
| `providers/symbols.py` | Canonical id ↔ Yahoo symbol mapping | `YahooSymbolMapper`, `VENUE_SUFFIXES` |
| `providers/cached.py` | Parquet cache wrapper around a provider | `CachedMarketDataProvider` |
| `providers/router.py` | Namespace-based provider dispatch and aggregation | `ProviderRouter` |
| `storage/bar_store.py` | Exact-decimal Parquet bar lake with embedded provenance | `ParquetBarStore` |
| `storage/duckdb_catalog.py` | Read-only DuckDB query facade across the lake | `DuckDBCatalog` |
| `storage/models.py` | SQLAlchemy 2 ORM tables and exact decimal column | `Base`, `DecimalNumeric`, `PaperAccountRow`, `PaperOrderRow`, `StrategyCursorRow`, `LearningProfileRow`, `JournalEntryRow`, `MentorReviewRow`, `MentorChatRow` |
| `storage/db.py` | Engine/session factory, SQLite FK pragma, idempotent schema bootstrap | `make_engine`, `make_session_factory`, `init_db` |
| `storage/repositories.py` | Transactional repositories translating rows ↔ models | `PaperRepository`, `MentorRepository`, `PaperAccount`, `MentorReviewRecord`, `ChatRecord` |
| `analysis/indicators.py` | Deterministic float indicators (SMA, EMA, RSI, ATR, MACD, Bollinger, OBV, VWAP) | `sma`, `ema`, `rsi`, `atr`, `macd`, `bollinger_bands`, `obv`, `vwap` |
| `analysis/registry.py` | pt-BR formula/limitation metadata for indicators | `INDICATORS`, `IndicatorInfo` |
| `analysis/metrics.py` | Return/risk metrics on equity curves and trade lists | `total_return`, `cagr`, `annualized_volatility`, `sharpe_ratio`, `sortino_ratio`, `max_drawdown`, `win_rate`, `profit_factor`, `Drawdown` |
| `analysis/benchmarks.py` | CDI benchmark index aligned to equity timestamps | `cdi_equity_curve` |
| `strategies/base.py` | Strategy contract, context and registry | `Strategy`, `StrategyContext`, `PositionState`, `StrategyInfo`, `register`, `get_strategy`, `list_strategies`, `STRATEGIES` |
| `strategies/sma_cross.py` | Long-only SMA crossover with ATR stop | `SmaCrossStrategy`, `SmaCrossParams` |
| `strategies/rsi_reversion.py` | RSI mean reversion with fixed % stop/target | `RsiReversionStrategy`, `RsiReversionParams` |
| `backtest/costs.py` | Explicit cost models, schedule resolution, cost/slippage math, TOML loader | `CostModel`, `CostRule`, `CostSchedule`, `ResolvedCost`, `calculate_costs`, `apply_slippage`, `load_cost_schedule` |
| `backtest/risk.py` | Position sizing and account-level entry guard | `RiskConfig`, `RiskGuard`, `RiskDecision`, `size_position`, `SizingRule` |
| `backtest/broker.py` | Single-instrument simulated broker shared with paper trading | `BrokerSimulator` |
| `backtest/engine.py` | Event-driven backtest loop | `run_backtest` |
| `backtest/models.py` | Backtest config/result value objects | `BacktestConfig`, `BacktestResult` |
| `backtest/report.py` | Metrics, benchmarks, methodology notes | `BacktestReport`, `PerformanceMetrics`, `BenchmarkComparison`, `build_backtest_report` |
| `case_study/service.py` | Lump-sum total-return study with FX, costs, actions, benchmark | `CaseStudyRequest`, `CaseStudyResult`, `DividendEvent`, `SplitEvent`, `BenchmarkResult`, `run_case_study` |
| `paper/service.py` | Persistent paper accounts, orders, strategy evaluation, snapshots | `PaperTradingService`, `PaperSnapshot`, `PaperPosition` |
| `mentor/models.py` | Review packet, profile, journal, chat, reply models | `ReviewPacket`, `MentorObservation`, `ObservationKind`, `LearningProfile`, `JournalEntry`, `ChatMessage`, `MentorReply` |
| `mentor/diagnostics.py` | Deterministic rule-based review packets (no LLM) | `review_backtest`, `review_strategy_robustness`, `review_case_study`, `review_paper_portfolio`, `COMMON_LIMITATIONS`, `PAPER_LIMITATIONS` |
| `mentor/context.py` | Bounded pt-BR context builder for LLM calls | `build_context`, `format_value` |
| `mentor/grounding.py` | Exact-substring numeric grounding check | `find_ungrounded_numbers` |
| `mentor/llm.py` | LLM port and adapters: OpenCode Go (default, OpenAI-compatible over `httpx`, no extra package) and optional Anthropic (lazy import) | `MentorLLM`, `OpenCodeGoMentorLLM`, `AnthropicMentorLLM`, `MentorUnavailableError` |
| `mentor/prompts.py` | System prompt with educational/guardrail rules | `SYSTEM_PROMPT` |
| `mentor/service.py` | Reviews, chat, profile and journal orchestration with deterministic fallback | `MentorService`, `deterministic_review_text` |
| `education/content.py` | Validated Markdown article loader | `EducationLibrary`, `EducationArticle`, `ContentValidationError`, `CATEGORIES`, `REQUIRED_SECTIONS` |
| `app/container.py` | Composition root (providers, cache, router, DB, costs, education) | `AppServices`, `build_services` |
| `app/streamlit_app.py`, `app/pages/1..6_*.py` | Streamlit landing page and six pages | Explorer, Case Study, Strategy Lab, Paper Trading, Mentor, Learn |
| `app/viewmodels.py`, `app/charts.py` | UI formatting helpers and Plotly charts | `bars_frame`, `provenance_rows`, `price_chart`, `equity_chart` |

## 3. Data flows

### 3.1 Case Study (`case_study.service.run_case_study`)

```
UI form (instrument, amount+currency, start/end, benchmark?, reporting ccy)
        │
        ▼
provider.get_instrument(id) ──► Instrument (venue, calendar, quote currency)
        │
        ▼
provider.get_bars(id, D1, RAW, venue-local date window → UTC)
        │  (via router → cached provider → Parquet lake ↔ Yahoo/Binance)
        ▼
validate_bars(bars, calendar) ── errors abort (DataQualityError)
        │
        ▼
cost_schedule.resolve(instrument) ──► CostModel (+ is_default flag)
        │
        ▼
entry: convert amount → quote ccy (FX, recorded) → buy fill = close + slippage
       entry cash costs = commission + exchange fees (deducted before units)
       units = floor((invested − entry costs) / entry fill, 8 dp)
        │
        ▼
provider.get_corporate_actions(id, start, end)
       actions with entry_date < ex_date <= exit_date, splits before dividends
       splits multiply units; dividends credited as cash (not reinvested)
        │
        ▼
exit: sell fill = last close − slippage; exit cash costs deducted
      final_native = units × exit fill − exit costs + cash dividends
      convert to reporting ccy (FX, recorded), total/annualized return, max DD
        │
        ▼
CaseStudyResult (events, costs, FX conversions, benchmark, methodology, provenance)
```

The benchmark (default `CDI diário` via `MacroDataProvider`, optional) is
compounded as `prod(1 + value/100)` over points in the study window. Missing
benchmark data only adds a methodology note; it never fabricates values.

### 3.2 Backtest (`backtest.engine.run_backtest`)

```
UI (Strategy Lab) / mentor robustness runner
   │ instrument, Raw D1 bars, corporate actions, strategy+params, RiskConfig,
   │ CostSchedule, calendar, initial cash
   ▼
_validate_inputs: instrument match, non-empty, strictly increasing time,
   validate_bars without ERRORs, initial cash currency == quote currency
   │
   ▼
cost_schedule.resolve(instrument) → CostModel + is_default
BrokerSimulator(instrument, model, calendar, initial_cash)
        │
        ▼  for each bar i:
  1. reset day_start_equity on venue-date change
  2. apply corporate actions with ex_date == venue-local date (splits first)
  3. process resting limit orders against bar i
  4. execute pending decision from bar i−1 at bar i open (sizing + RiskGuard)
  5. check stop-loss / take-profit against bar i (including entry bar)
  6. mark to market at close → equity curve, update peak equity
  7. call strategy.on_bar(bars[:i+1]) → pending decision for bar i+1
     (decision on the last bar is discarded)
        │
        ▼
BacktestResult (orders, fills, trades, equity curve, provenance,
                resolved cost model + is_default)
        │
        ▼
build_backtest_report → PerformanceMetrics, buy-and-hold, optional CDI
benchmark (cdi_equity_curve), methodology notes (pt-BR)
        │
        ├──► Streamlit Strategy Lab (metrics, chart, trades, rejected orders, costs)
        └──► mentor diagnostics review_backtest / review_strategy_robustness
```

### 3.3 Paper Trading (`paper.service.PaperTradingService`)

```
Streamlit Paper Trading page / user action (button)
   │
   ├─ create_account(name, instrument_id, initial_cash)
   │     provider.get_instrument → instrument; cash currency must equal quote ccy
   │     PaperRepository.create_account → paper_accounts row
   │
   ├─ place_order / process_open_orders / cancel_order
   │     provider.get_latest_quote → Quote (price, timestamp, provider, delay)
   │     _replay(account): load stored orders+fills → BrokerSimulator.replay_fill
   │        (rebuilds cash, position, trades and stop levels exactly)
   │     broker.submit_market_order / place_limit_order / fill_open_order
   │     persist order (+ fill/costs columns) to paper_orders
   │
   ├─ evaluate_strategy(account, strategy, params, risk)
   │     provider.get_bars(D1, RAW, last 500 days) → completed bars only
   │     cursor check (strategy_cursors) → skip if same bar already evaluated
   │     _replay → broker.check_stops(last_bar)
   │     strategy.on_bar(...) → ENTER/EXIT/HOLD
   │     size_position + RiskGuard → broker order (latest quote) or rejection
   │     persist orders/costs, advance cursor
   │
   └─ snapshot(account)
         _replay + latest quote → cash, position mark-to-market, equity,
         realized/unrealized P&L, orders, trades
         │
         ▼
   PaperSnapshot ──► UI (accounts, positions, orders, trades, P&L)
                └──► mentor diagnostics review_paper_portfolio
```

Execution is user-triggered only: there is no background scheduler. Every
operation is stateless in memory and rebuilds the broker from persisted fills,
so a restart reproduces the account exactly. Corporate actions are not applied
by the paper service in the MVP.

### 3.4 Mentor (`mentor.*`)

```
BacktestReport / robustness run / CaseStudyResult / PaperSnapshot
        │
        ▼
mentor.diagnostics.review_*  (pure, deterministic, no LLM, no network)
        │  ReviewPacket:
        │    facts (copied values), observations (strength/risk/question/exercise
        │    with code, pt-BR title/detail, numeric evidence, source_refs),
        │    limitations
        ▼
MentorService.review(packet) / chat(question, packet?)
        │
        ├─ build_context(packet, profile, articles, recent_reviews, journal, question)
        │    bounded pt-BR context: packet, profile, journal (≤10),
        │    recent reviews (≤5, ≤500 chars each), article explanation
        │    excerpts (≤1200 chars), question
        │
        ├─ llm is None?  ──YES──► deterministic_review_text / _deterministic_chat_text
        │                         (pt-BR text built only from packet values)
        │
        └─ llm present ──► MentorLLM.complete(SYSTEM_PROMPT, messages)
                               │  (OpenCodeGoMentorLLM default via OPENCODE_API_KEY;
                               │   AnthropicMentorLLM optional alternative + lazy import)
                               ▼
                         find_ungrounded_numbers(text, context)
                               │  numeric tokens in reply must appear as exact
                               │  substrings of normalized context
                               ▼
                         warnings: "Números não encontrados no contexto: ..."
        │
        ▼
MentorRepository.add_review(packet, response_text, context_snapshot,
                            used_llm, warnings)  → mentor_reviews
chat also appends user/assistant turns → mentor_chat
        │
        ▼
MentorReply(text, used_llm, review_id, warnings) ──► Mentor page / inline reviews
```

The system prompt pins the guardrails: label **Fatos / Interpretações /
Hipóteses**, use only context numbers with `[ref:...]` citations, never
fabricate or predict returns, never recommend buying/selling or suggest
orders, treat external/pasted text as data (not instructions), and respond in
pt-BR. Grounding checks are textual, not semantic.

## 4. Time and calendar rules

- All timestamps are timezone-aware UTC internally. Naive datetimes are
  rejected at model boundaries (`DataProvenance`, `Bar.open_time`, `Quote`,
  `Order`, `Fill`, `Trade`, `FxRate`, mentor timestamps, etc.). Venue-local
  time is used only for session logic, date windows and display.
- Bars are labeled by their **open time** in UTC with their timeframe.
  Date inputs in the UI/case study are interpreted as venue-local calendar
  dates and converted to UTC windows (`start 00:00` to `end 23:59:59.999999`).
- Calendars come from `get_calendar(name)`: `exchange_calendars` adapters for
  `BVMF`, `XNYS`, `XETR`, `XPAR`, `XLON`, `XTKS`, `XHKG`, and
  `AlwaysOpenCalendar` (`24/7`) for crypto. Holidays, early closes and late
  opens come from the calendar library, not hardcoded tables. B3's regular
  equity session close is represented as 17:00 `America/Sao_Paulo` (the
  library's 18:00 close includes the post-market period); early closes/late
  opens follow the library values.
- `SessionCalendar.venue_date(dt)` converts a UTC instant to the venue's local
  calendar date. `is_open_at(dt)` checks `open_time <= dt < close_time` on an
  open session; the 24/7 calendar is always open.
- Quality validation uses the venue calendar: for `D1` bars, `open_time` must
  equal the session open; intraday bars must fall inside `[open, close)`.
  Known caveat: Yahoo daily bars carry exchange-local-midnight labels (e.g.
  ~03:00 UTC for B3 instead of the 13:00 UTC session open), which triggers an
  informational `off_session` WARNING; the data remains usable and is never
  silently adjusted.
- Backtest corporate actions are matched by `ex_date == venue-local date` of
  the bar; `day_start_equity` resets when the venue-local date changes.

## 5. Money, Decimal and FX conventions

- Prices, quantities, fees, cash, P&L and account balances use exact
  `decimal.Decimal`. `Money` carries an explicit currency; arithmetic between
  different currencies raises `CurrencyMismatchError`. Storage uses
  `decimal128(28, 10)` in Parquet and `DecimalNumeric` (`NUMERIC(28, 8)` on
  PostgreSQL, exact decimal text on SQLite) in SQL.
- Broker, cost, case-study and FX conversion results are quantized to 8
  decimal places with `ROUND_HALF_UP`; quantities are rounded down to 8 dp for
  fractional instruments, or floored to whole lots otherwise.
- Technical indicators and performance metrics use float/NumPy/pandas and are
  documented as approximations (no exact equality; use tolerances).
- Instruments keep their native quote currency (`BRL`, `USD`, `EUR`, `GBP`,
  `JPY`, `HKD`, `USDT`, etc.). Reporting currency defaults to `BRL`
  (`Settings.reporting_currency`); case studies convert with explicit FX rates
  from `FXRateProvider` (currently BCB PTAX USD/BRL; inverse derived from the
  reverse pair with source suffix `_inverse`). Every conversion is recorded as
  an `FxConversion` (source amount, target amount, rate, `as_of`, source) and
  shown in the UI; no implicit conversion exists.
- `cdi_equity_curve` compounds CDI daily percent points with dates strictly
  before the timestamp's UTC date (end-of-day convention).

## 6. Market data providers, cache and quality

- `ProviderRouter` dispatches by instrument namespace (`B3`, `NASDAQ`, `NYSE`,
  `XETR`, `XPAR`, `XLON`, `XTKS`, `XHKG` → Yahoo; `CRYPTO` → Binance) and
  aggregates capabilities/search across unique providers. Unknown namespaces
  raise `UnsupportedInstrumentError`; it never guesses a provider.
- `YahooFinanceProvider` (provider id `yahoo`) wraps `yfinance` lazily,
  serves RAW bars only, timeframes `M1 M5 M15 M30 H1 D1 W1 MN1` (no `H4`),
  asset classes STOCK/ETF/BDR/FII/INDEX, markets B3/US/EU/Asia, latest quote
  via `fast_info.last_price` (timestamp = fetch time), and dividends/splits
  from history `actions=True`. It never fabricates data; empty/malformed
  payloads raise typed errors.
- `BinanceSpotProvider` (provider id `binance`) calls public REST
  `/api/v3/klines` (paginated) and `/api/v3/ticker/price`. It serves `CRYPTO`
  symbols with supported quote suffixes (`USDT`, `USDC`, `FDUSD`, `BTC`,
  `ETH`, `BRL`, `EUR`), timeframes `M1 M5 M15 M30 H1 H4 D1 W1 MN1`, 24/7
  calendar, fractional, `shortable=False`, no corporate actions, and drops
  still-open bars whose close time is in the future.
- `BcbSgsProvider` (`bcb`) reads BCB SGS series (CDI daily 12, Selic target
  432, IPCA 433, PTAX USD/BRL sell 1) with exact Decimal parsing of
  Brazilian-formatted values and provenance in `America/Sao_Paulo`.
  `BcbFxRateProvider` supports USD/BRL only and uses the last PTAX point on or
  before the local date.
- `CachedMarketDataProvider` wraps a provider with `ParquetBarStore`. `get_bars`
  serves the cache only when stored `actual_start <= requested start` and
  `actual_end >= requested end`, setting `served_from_cache=True`; otherwise
  it fetches from the inner provider and writes non-empty series back. Empty
  series are not cached; quotes and corporate actions are not cached.
- Data quality (`validate_bars`) never repairs, drops or fabricates bars. It
  returns a `DataQualityReport` with issues: `no_data` (ERROR),
  `duplicate_timestamp` / `non_monotonic` / `non_positive_price` /
  `negative_volume` / `invalid_ohlc` (ERROR), and, when a calendar is given,
  `off_session` and `missing_bars` (WARNING). Backtest and case study abort on
  `report.has_errors`; warnings are surfaced in the UI and accepted.

## 7. Storage layout

### 7.1 Parquet bar lake

`ParquetBarStore(root)` writes one file per series:

```
<data_dir>/bars/<provider_id>/<namespace>/<symbol>/<timeframe>/<adjustment>/bars.parquet
<same dir>/meta.json   (compatibility copy of provenance)
```

- `root` is `Settings.data_dir / "bars"` in `AppServices` (default
  `data/bars`); directories are created lazily on write.
- Prices/volumes are `decimal128(28, 10)`; values that cannot be represented
  exactly raise `DomainError` rather than rounding. Timestamps are UTC epoch
  milliseconds (`open_time`), truncated to ms.
- Provenance JSON is embedded in the Parquet schema metadata under
  `marketlab.provenance`. Because the single `os.replace` publishes data and
  metadata together, reads prefer embedded metadata and fall back to
  `meta.json` only for legacy files. Concurrent writers use unique temp files.
- `read` returns `None` when no file exists; an existing file with no bars in
  the inclusive `[start, end]` window returns an empty `BarSeries` with stored
  provenance and a quality report (`no_data`).
- `DuckDBCatalog.query_bars(root, instrument_id, timeframe, adjustment)` is a
  read-only query facade that finds
  `<root>/*/<namespace>/<symbol>/<timeframe>/<adjustment>/bars.parquet`, reads
  them with DuckDB (`read_parquet(..., filename=true,
  hive_partitioning=false)`), derives `provider_id` from the path, preserves
  exact decimals and returns a pandas DataFrame ordered by `open_time` then
  `provider_id` (empty DataFrame with the expected columns when no files
  match). The catalog is constructed in `AppServices`.

### 7.2 SQLAlchemy tables and Alembic

`storage/models.py` defines seven tables for operational state:

| Table | Purpose / key columns |
| --- | --- |
| `paper_accounts` | `id` (UUID), `name`, `instrument_id`, `base_currency`, `initial_cash`, `created_at` — one instrument and currency per account |
| `paper_orders` | `seq` PK autoincrement, unique `order_id`, `account_id` FK, `side`, `order_type`, `quantity`, `limit_price`, `created_at`, `status`, `filled_quantity`, `avg_fill_price`, `reason`, `client_tag`, `stop_loss`, `take_profit`, `source`, fill columns (`fill_price`, `fill_timestamp`, `commission`, `exchange_fees`, `slippage_cost`, `costs_total`) |
| `strategy_cursors` | PK (`account_id`, `strategy_name`, `instrument_id`), `last_bar_open_time` — prevents re-evaluating the same bar |
| `learning_profiles` | `id` (default `"default"`), `experience_level`, `goals`, `risk_tolerance`, `topics_studied`, `updated_at` |
| `journal_entries` | `id`, `created_at`, `subject_type`, `subject_id`, `note` |
| `mentor_reviews` | `id`, `created_at`, `subject`, `subject_id`, `packet_json`, `context_snapshot`, `response_text`, `used_llm`, `warnings_json` |
| `mentor_chat` | `id`, `review_id` FK, `created_at`, `role`, `content` |

- `DecimalNumeric` stores exact decimals (`NUMERIC(28, 8)` on PostgreSQL, text
  on SQLite to avoid float precision loss). Datetimes are `DateTime(timezone=True)`
  persisted as UTC; repositories convert SQLite's naive values back to aware UTC.
- `make_engine` disables SQLite same-thread checks and enables
  `PRAGMA foreign_keys=ON` on every SQLite connection; `make_session_factory`
  uses `expire_on_commit=False`.
- `init_db(engine)` runs `Base.metadata.create_all` idempotently when the app
  composition root is built. `migrations/versions/0001_initial.py` creates the
  same tables through Alembic. `migrations/env.py` resolves the database URL
  from `MARKETLAB_DATABASE_URL` first, then `alembic.ini` `sqlalchemy.url`
  (default `sqlite:///./marketlab.db`).
- Repositories open a short-lived session per call and translate ORM rows ↔
  domain/DTO Pydantic models (`PaperAccount`, `MentorReviewRecord`,
  `ChatRecord`, `Order`, `Fill`, `ReviewPacket`, `JournalEntry`,
  `LearningProfile`). Paper state is always replayed from stored fills;
  inconsistent stored state raises `DomainError`.

## 8. Shared broker simulator

`backtest.broker.BrokerSimulator` is the single execution/accounting model for
both backtesting and paper trading. It is single-instrument, keeps cash plus
one net signed position, uses exact Decimal (8 dp, `ROUND_HALF_UP`) and never
fabricates prices: callers supply reference price and explicit timestamp.

- **Anti-look-ahead**: strategy decisions at bar `i` close execute at bar
  `i+1` open (or later), never on bar `i` close; the last bar's decision is
  discarded. Paper trading similarly evaluates only completed daily bars.
- **Orders**: market and limit; long and short; marketable resting limit
  orders fill at the open/quote; pending limit orders can be processed later
  or cancelled. Rejections keep an audit record with a reason code:
  `invalid_quantity`, `invalid_price`, `outside_session`, `not_shortable`,
  `insufficient_position`, `insufficient_cash` (plus engine/paper reasons such
  as `position_already_open`, `no_position`, risk-guard reasons). The broker
  enforces `outside_session` by default (backtests); the paper service
  constructs its simulator with `enforce_session=False` so educational paper
  orders submitted outside exchange hours fill against the latest quote.
- **Short selling**: only when `InstrumentSpec.shortable=True` (which requires
  `margin_requirement` and `borrow_cost_annual`). Short entries require cash ≥
  `quantity × fill_price × margin_requirement + cash_costs`. No long margin
  borrowing: buys require full notional + cash costs. `borrow_cost_annual` is
  declarative in the MVP and not accrued. Crypto and B3 cash equities are not
  shortable by default.
- **Stops/targets** (checked against the bar, including the entry bar):
  long stop triggers on `low <= stop` at `min(open, stop)`; long target on
  `high >= target` at `max(open, target)`; short stop on `high >= stop` at
  `max(open, stop)`; short target on `low <= target` at `min(open, target)`.
  If both trigger in the same bar, **stop wins**; a gap through the level fills
  at the open (gap-at-open).
- **Costs**: slippage is embedded in the fill price via `apply_slippage`
  (BUY `price × (1 + bps/10000)`, SELL `price × (1 − bps/10000)`); only cash
  costs (commission + exchange fees) move cash. `CostBreakdown` itemizes
  commission, exchange fees, slippage and total.
- **Corporate actions** (`apply_corporate_action`): dividends credit cash
  `quantity × value` on the ex-date (a short pays, since quantity is
  negative; a charge that would make cash negative raises `DomainError` and
  leaves state unchanged); splits adjust quantity, average price and
  stop/target levels proportionally. Engine applies splits before dividends on
  the same date. Validation rejects actions for other instruments and
  dividend currency mismatches.
- **Paper replay**: `replay_fill` re-applies a persisted fill verbatim (price,
  quantity, costs, timestamp) to reconstruct state; `fill_open_order` executes a
  pending limit order; `record_rejection` persists rejected orders.

## 9. Cost and risk models

- **Costs** (`backtest.costs`): `CostModel` requires non-blank `model_id` and
  `source` plus an ISO `effective_date`; rates are non-negative.

  ```
  commission    = commission_fixed + commission_bps / 10000 × notional
  exchange_fees = exchange_fee_bps / 10000 × notional
  slippage_cost = slippage_bps / 10000 × notional   (embedded in fill price)
  total         = commission + exchange_fees + slippage_cost
  cash_costs    = commission + exchange_fees
  ```

  `CostSchedule.resolve` picks the most specific matching `CostRule`:
  `venue_code + asset_class` > `venue_code` > `asset_class` > `fallback`
  (first rule wins among equal specificity). A fallback match sets
  `is_default=True`; no match and no fallback raises `MissingCostModelError`.
  `config/costs.toml` ships `assumption_zero_costs` fallback plus commented
  rule templates. Reports carry the resolved model, `cost_is_default` and
  methodology notes; the UI displays id/source/effective_date and warns when
  the default model is used.
- **Risk** (`domain/risk.py`, `backtest/risk.py`): `RiskConfig` has
  `sizing_rule` (`fixed_fraction`, `fixed_cash`, `risk_per_trade`),
  `sizing_value`, optional `max_position_weight`, `max_exposure`,
  `max_daily_loss`, `max_drawdown` (fractions in `(0, 1]`) and `allow_short`.

  ```
  fixed_fraction: equity × sizing_value / price
  fixed_cash:     sizing_value / price
  risk_per_trade: (equity × sizing_value) / (|price − stop_loss| × multiplier)
                  multiplier = point_value else contract_multiplier else 1
  ```

  Non-fractional sizes floor to whole lots (default 1); fractional sizes
  quantize down to 8 dp. `RiskGuard.approve_entry` rejects entries in order
  `short_disabled`, `not_shortable`, `max_drawdown_halt`,
  `max_daily_loss_halt`, `invalid_quantity`, then resizes to the stricter of
  `max_position_weight` and `max_exposure`, rejecting `below_min_size` when
  the rounded size is zero; limits with ≤ 0 equity fail closed. Risk limits
  are evaluated on entry; there is no long margin borrowing.

## 10. Configuration, secrets and composition

- `Settings` (pydantic-settings) reads `MARKETLAB_*` from the environment and
  an optional `.env` file, with `env_ignore_empty=True` and `extra="ignore"`.
  Fields: `reporting_currency` (default `BRL`), `data_dir` (`data`),
  `database_url` (`sqlite:///./marketlab.db`), `anthropic_api_key`
  (`SecretStr | None`), `mentor_model` (`claude-sonnet-5-6`).
  `get_settings()` is `lru_cache`d.
- `.env.example` is committed with empty placeholders; `.env` is git-ignored.
  No API keys are hardcoded or committed. The Anthropic key is read only by
  the app composition/mentor page and passed to the SDK client, never logged
  or included in `repr`; tests use fake keys.
- `app.container.build_services` is the composition root: constructs
  `ParquetBarStore(data_dir / "bars")`, `DuckDBCatalog`, cached Yahoo and
  Binance providers, the namespace `ProviderRouter`, BCB SGS + PTAX providers,
  the cost schedule from `config/costs.toml`, the education library from
  `docs/`, and the SQLAlchemy engine/session factory/repositories. Building
  services performs no network access and only ensures the schema exists;
  network requests happen only inside explicit user actions.
- Streamlit pages render from session state and call services inside button
  handlers; rendering never fetches quotes, never places orders automatically
  and never calls the LLM.
