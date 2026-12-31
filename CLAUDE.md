
# Project: Financial Market Lab

## Mission

Build a Python application for financial education, market research,
technical analysis, strategy development, historical backtesting,
and paper trading.

The primary market focus is Brazil (B3), but the architecture must
support international financial markets and cryptocurrencies.

The application is an educational and research platform.
It must not execute real financial transactions.

## Core objectives

1. Teach financial products accessible to Brazilian investors.
2. Explain financial markets and their mechanisms.
3. Provide historical and daily market analysis.
4. Teach technical analysis using real market data.
5. Allow users to develop trading strategies.
6. Backtest strategies against historical data.
7. Provide live or delayed paper trading.
8. Analyze trading performance and risk.
9. Integrate AI as a research and educational assistant.

## Target markets

- Brazilian stocks
- BDRs
- ETFs
- FIIs
- Brazilian futures (WIN, WDO, IND, DOL)
- Options
- Fixed income
- Government bonds
- International stocks
- International ETFs
- Cryptocurrencies
- Cryptocurrency derivatives
- Forex and commodities

Do not assume that all products are available through the same
brokerage or data provider.

## Technical stack

- Python 3.12+
- pandas
- Polars
- NumPy
- SciPy
- Plotly
- Streamlit
- PostgreSQL
- DuckDB
- Parquet
- Pydantic
- pytest
- Ruff
- mypy

Use additional dependencies only when justified.

## Architectural principles

1. Modular monolith.
2. Domain-driven organization.
3. Strong separation between domain logic and infrastructure.
4. Provider-independent market data interfaces.
5. Reusable technical indicators.
6. Strategy logic independent of the UI.
7. Deterministic financial calculations.
8. Comprehensive automated testing.
9. Type hints and explicit data models.
10. Configuration through environment variables.

Avoid premature microservices.

## Core domains

### Financial education
Maintain structured educational material about:
- Financial instruments
- Market mechanisms
- Trading concepts
- Technical analysis
- Risk management
- Brazilian taxation

Each subject should include explanations, examples, calculations,
common mistakes and exercises.

### Market data
Implement provider adapters.

Support:
- Historical OHLCV
- Multiple timeframes
- Latest quotes
- Instrument metadata
- Market sessions
- Data quality validation

Track data source, timestamp, timezone and delay status.

Never fabricate market data.

### Technical analysis
Implement reusable indicators and analysis tools:
- SMA and EMA
- RSI
- MACD
- Bollinger Bands
- ATR
- VWAP
- ADX
- OBV
- Support and resistance
- Price action patterns
- Trend analysis
- Volume analysis

Document indicator calculations and limitations.

### Strategy engine
Define a common interface for strategies.

Strategies must:
- Receive historical or streaming market data.
- Generate explicit signals.
- Define entry and exit conditions.
- Define stop-loss and take-profit.
- Support configurable parameters.
- Produce explainable results.

### Backtesting
Implement an event-driven simulation engine.

Support:
- Historical replay
- Market and limit orders
- Position management
- Fees and slippage
- Long and short positions
- Stop-loss and take-profit
- Trading sessions
- Performance metrics

Prevent look-ahead bias and unrealistic order execution.

### Paper trading
Use the same domain models and execution logic as
backtesting whenever possible.

Support virtual accounts, orders, positions, P&L and trade history.

Real brokerage execution must not be implemented.

### Risk management
Support:
- Position sizing
- Maximum exposure
- Maximum daily loss
- Drawdown
- Risk/reward
- Leverage and margin simulation
- Instrument-specific contract specifications

### Market intelligence
Generate structured daily market reports using sourced data.

Separate factual observations from interpretations.

### AI assistant
AI can explain data and summarize research.
AI must not replace deterministic financial calculations.

Every generated analysis must identify its underlying data
and distinguish facts, interpretations and hypotheses.

## Important constraints

- No fabricated prices or historical results.
- No future data leakage.
- No hidden assumptions about trading costs.
- No hardcoded tax rules without effective dates and sources.
- No real order execution.
- No API keys committed to Git.
- No claims that historical profitability guarantees future results.

## Development workflow

Work incrementally.

Before implementing features:
1. Inspect the repository.
2. Read existing documentation.
3. Propose the implementation plan.
4. Identify domain models and dependencies.
5. Define acceptance criteria.

Implement one vertical slice at a time.

For each feature:
- Write tests.
- Implement domain logic.
- Integrate infrastructure.
- Add the UI.
- Update documentation.
- Run the complete relevant test suite.

Do not generate large amounts of code without validation.

Maintain:
- docs/architecture.md
- docs/roadmap.md
- docs/decisions/
- docs/financial-products/
- docs/technical-analysis/
- docs/trading-strategies/

## First task

Do not implement the entire application.

Start by:
1. Analyzing this specification.
2. Proposing the detailed architecture.
3. Identifying potential technical problems.
4. Designing the financial instrument domain model.
5. Designing the market data provider interfaces.
6. Proposing the MVP scope.
7. Creating an incremental implementation plan.

Wait for approval before implementing the MVP.
