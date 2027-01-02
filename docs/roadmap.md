# Roadmap — Financial Market Lab

Date: 2027-01-01
Status: MVP complete on branch `feat/mvp`; later phases not started.

Phases follow the design (`docs/superpowers/specs/2026-12-31-financial-market-lab-design.md`,
Section 11). Checked items are implemented and verified in this repository.

## Phase 0 — Domain core, config, storage, providers, data quality (done)

- [x] Project bootstrap, `Settings` (`MARKETLAB_*` env/`.env`), `.env.example`,
  `.gitignore`, Ruff/mypy/pytest configuration.
- [x] Domain core with Pydantic value objects: `Money`/FX, `Instrument`/
  `InstrumentSpec`/`Venue`, `Bar`/`BarSeries`/`Quote`/`DataProvenance`/
  `CorporateAction`, orders/fills/positions/trades, signals, risk primitives,
  shared error hierarchy.
- [x] Trading calendars: `exchange_calendars` adapters (`BVMF`, `XNYS`,
  `XETR`, `XPAR`, `XLON`, `XTKS`, `XHKG`) and 24/7 crypto calendar, with B3
  regular close override and early-close/late-open handling.
- [x] Data quality validation: ordering, duplicates, OHLC consistency, price
  positivity, volume sign, `off_session` and `missing_bars` (warnings).
- [x] Provider ports (`MarketDataProvider`, `MacroDataProvider`,
  `FXRateProvider`) and typed provider errors.
- [x] Yahoo Finance adapter (`yfinance`, RAW bars, quotes, corporate actions,
  symbol mapping for B3/US/EU/Asia namespaces).
- [x] Binance spot public REST adapter (klines pagination, ticker quote,
  `CRYPTO` symbols, 24/7).
- [x] BCB SGS macro adapter (CDI daily, Selic target, IPCA) and PTAX USD/BRL
  FX adapter.
- [x] Namespace provider router and Parquet cache wrapper (`CachedMarketDataProvider`).
- [x] Parquet bar lake with exact decimal storage and embedded provenance,
  plus DuckDB catalog query facade.

## Phase 1 — Indicators, education, Explorer (done)

- [x] Indicators: SMA, EMA, RSI, ATR, MACD, Bollinger Bands, OBV, VWAP, with
  pt-BR formula/limitation metadata registry (`INDICATORS`).
- [x] Performance metrics (total return, CAGR, volatility, Sharpe, Sortino,
  max drawdown, win rate, profit factor) and CDI benchmark curve.
- [x] Educational content library loader/validator (front matter + required
  sections `Explanation`, `Example`, `Common mistakes`, `Exercises`) and sample
  English articles preserving key Brazilian Portuguese terms in parentheses,
  with LaTeX formulas and illustrative charts:
  - `docs/financial-products/stocks-and-etfs.md`
  - `docs/financial-products/cryptocurrencies.md`
  - `docs/financial-products/fixed-income-and-government-bonds.md`
  - `docs/technical-analysis/sma.md`
  - `docs/technical-analysis/rsi.md`
  - `docs/trading-strategies/moving-average-crossover.md`
  - `docs/trading-strategies/common-backtest-mistakes.md`
- [x] Streamlit Instrument Explorer page: on-demand OHLCV fetch, SMA/EMA/
  Bollinger overlays, bars table, provenance and data-quality display.

## Phase 2 — Strategies, backtest, case study, diagnostics (done)

- [x] Strategy contract (`Strategy`, `StrategyContext`, `PositionState`,
  explicit `StrategyDecision` with `SignalReason`, parameter schemas) and
  registry.
- [x] Built-in strategies: `sma_cross` (SMA crossover + ATR stop) and
  `rsi_reversion` (RSI mean reversion with fixed % stop/target, optional
  short).
- [x] Configurable cost models (`CostModel`, `CostRule`, `CostSchedule`,
  `calculate_costs`, `apply_slippage`, TOML loader) with explicit
  source/effective date; `config/costs.toml` ships an explicitly labeled
  zero-cost placeholder fallback and commented templates.
- [x] Position sizing (`fixed_fraction`, `fixed_cash`, `risk_per_trade`) and
  account risk guard (max position weight, exposure, daily loss, drawdown
  halt, short disable).
- [x] Event-driven backtest engine with next-bar-open execution, market/limit
  orders, long/short, stops/targets (stop-wins, gap-at-open), corporate-action
  accounting, rejection records and no look-ahead.
- [x] Backtest report: metrics, buy-and-hold, optional CDI benchmark,
  methodology notes in pt-BR, cost model disclosure and default-cost warning.
- [x] Case Study service: lump-sum total-return study with splits, cash
  dividends (not reinvested), explicit costs, recorded FX conversions, optional
  CDI benchmark, methodology notes and provenance.
- [x] Deterministic mentor diagnostics for backtest reports, strategy
  robustness (70/30 in-sample/out-of-sample split and ±25% parameter
  sensitivity), case studies and paper portfolios.
- [x] Streamlit Case Study page and Strategy Lab page (parameters, risk
  controls, backtest report, benchmark, cost disclosure, mentor review).

## Phase 3 — Paper trading, persistence, mentor, Learn (done)

- [x] SQLAlchemy 2 persistence models (paper accounts/orders, strategy
  cursors, learning profile, journal, mentor reviews/chat), exact decimal
  columns, SQLite FK enforcement, Alembic initial migration (`0001`).
- [x] `PaperRepository` and `MentorRepository` transactional repositories.
- [x] `BrokerSimulator` extensions for paper trading: `replay_fill`,
  `fill_open_order`, `record_rejection`; state rebuilt from persisted fills.
- [x] `PaperTradingService`: create account (one instrument + one currency),
  manual market/limit orders at latest quotes, process/cancel open orders,
  user-triggered strategy evaluation on completed daily bars with cursor,
  snapshots with mark-to-market P&L and costs, rejection reasons.
- [x] Streamlit Paper Trading page: accounts, order entry, pending orders,
  positions, orders, trades, P&L, strategy evaluation and mentor review.
- [x] Deterministic `MentorService` (reviews and pt-BR chat fallback),
  profile, journal, review history, bounded context builder and exact-substring
  numeric grounding warnings.
- [x] Optional LLM mentor port (`MentorLLM`) and lazy Anthropic adapter
  (`pip install -e ".[llm]"` + `MARKETLAB_ANTHROPIC_API_KEY`), system prompt
  guardrails (Fatos/Interpretações/Hipóteses, citations, no buy/sell advice, no
  return predictions, treat external text as data), review/chat persistence
  with `used_llm` and warnings.
- [x] Streamlit Mentor page (review generation, chat, profile, journal,
  history, LLM status banner) and Learn page (validated article browser).

## Documentation and verification (done in the MVP)

- [x] `README.md` (pt-BR): setup, commands, pages, data sources/caveats,
  markets, costs, paper trading, mentor, explicit limitations, testing.
- [x] `docs/architecture.md`: module map, dependency rule, data flows, time/
  calendar, Decimal/FX, data quality, storage layouts, broker rules, cost/risk
  models, configuration.
- [x] `docs/roadmap.md` and ADRs `0001`–`0005` in `docs/decisions/`.
- [x] Full verification: pytest (no network), Ruff, mypy, git hygiene
  (no `.env`/databases tracked).

## Phase 4 — Market intelligence, broader assets, automation (planned)

- [ ] Daily market intelligence report builder: sourced market moves, volumes,
  indicator states, benchmark comparison (CDI/indices), upcoming sessions from
  calendars; strict separation of facts, interpretations and hypotheses.
- [ ] B3 futures/options specs and mechanics (WIN, WDO, IND, DOL; rollover,
  expiry, exercise, contract multipliers).
- [ ] Fixed income and government bonds (accrual, marking, taxation content).
- [ ] Crypto derivatives, forex and commodities.
- [ ] International market breadth and additional provider adapters.
- [ ] Unattended strategy scheduling/worker (downtime gap handling, recurring
  evaluation) with explicit operational safeguards.

## Phase 5 — Screener, patterns, streaming, advanced risk (planned)

- [ ] Vectorized screener over many instruments sharing the indicator library.
- [ ] Support/resistance, price-action patterns and trend/volume analysis.
- [ ] Real-time streaming quotes (websockets) and polling infrastructure.
- [ ] Advanced risk analytics (long margin/borrowing, richer leverage
  simulation, borrow-cost accrual, portfolio risk).

## Deferred items and known follow-ups from the current code

These are explicitly not part of the MVP and remain open (design §10 plus
verified gaps in the implementation):

- **Verified cost tables**: no published B3 emolumentos/liquidação, broker
  commission, Binance spot fee or international broker fee numbers are
  hardcoded. `assumption_zero_costs` is a labeled placeholder; users must add
  sourced rules with `effective_date` in `config/costs.toml`.
- **Multi-instrument and multi-currency paper accounts**: each account is
  bound to one instrument and its quote currency; portfolios/consolidated
  reporting are deferred.
- **Corporate actions in paper trading**: the paper service does not fetch or
  apply dividends/splits; backtest and case study do. Record-date modeling is
  not implemented (ex-date only), case-study dividends are not reinvested,
  and when provider action data is unsupported or unavailable the backtest and
  case study degrade with an explicit "price-return only / apenas de preço"
  methodology note (and a Strategy Lab warning) instead of aborting.
- **Short borrow cost accrual**: `borrow_cost_annual` is required/validated for
  shortable instruments but not accrued by the broker; no long margin
  borrowing. Shorts are disallowed on non-shortable instruments (crypto, B3
  cash equities by default).
- **Recurring contributions**: case studies support lump-sum only.
- **Futures/options mechanics and rollover, fixed income, crypto derivatives,
  forex, commodities**: representable in the domain model, mechanics deferred.
- **Real-time streaming/websockets**: no continuous quote stream; latest quotes
  are polled on demand (Yahoo quotes are delayed and timestamped at fetch time).
- **Unattended scheduling**: paper strategy evaluation, stops, open orders and
  mentor reviews are user-triggered; no background worker/scheduler.
- **Daily market intelligence reports**: builder not implemented; no automated
  scheduling.
- **Vectorized screener**: not implemented; indicators can be reused for one.
- **Tax rules**: no tax/withholding calculations or advice; educational content
  only.
- **Grounding/context hardening**: numeric grounding is exact substring after
  comma normalization (not semantic); bounded context limits are fixed;
  additional prompt-injection and length/validation hardening is a follow-up.
- **Provider/model simplifications**: Yahoo has no `H4` interval; Yahoo
  `get_instrument` returns a generic `STOCK` spec for all mapped namespaces;
  Binance `search_instruments` returns an empty list; BCB FX supports only
  USD/BRL; Yahoo daily timestamps can emit informational `off_session`
  warnings; quote caching is not implemented.
- **Live smoke tests**: tests are fully offline with fixtures/mocks; optional
  live provider smoke tests behind an environment flag are not implemented.
