# ADR 0003 — Configurable cost models with no hidden assumptions

- Date: 2027-01-01
- Status: Accepted

## Context

Trading costs (broker commission, exchange/clearing fees, taxes, slippage)
materially change strategy results. Hardcoding unverified fee numbers would
violate the project's no-fabrication and no-hidden-costs constraints, while
assuming zero costs silently would make every backtest and case study
unrealistically optimistic. Regulatory and broker schedules change over time
and differ by venue, asset class and broker, so they must carry a source and
an effective date and be replaceable without code changes.

## Decision

1. **Explicit `CostModel` domain object** (`backtest/costs.py`): fields
   `model_id`, `commission_fixed`, `commission_bps`, `exchange_fee_bps`,
   `slippage_bps`, `source` (required non-blank text) and `effective_date`
   (required ISO date). Rates must be finite and non-negative.
2. **Configurable schedule in `config/costs.toml`**, loaded with
   `load_cost_schedule`. Optional `[fallback]` plus `[[rules]]` tables with
   optional `venue_code` and/or `asset_class` matchers (at least one
   required). Resolution specificity is:
   `venue_code + asset_class` > `venue_code` > `asset_class` > `fallback`
   (first matching rule wins within equal specificity). A fallback match
   returns `ResolvedCost(is_default=True)`; no match and no fallback raises
   `MissingCostModelError` rather than silently using zero.
3. **The shipped default is an explicitly labeled placeholder**:
   `assumption_zero_costs` (all rates zero, `effective_date = 2026-12-31`,
   `source` stating it is NOT a verified schedule). The file includes
   commented rule templates (B3 equities, B3 FII/ETF/BDR, Binance spot,
   international equities) with `REPLACE_WITH_VERIFIED_VALUE` markers and
   source placeholders. No invented regulatory or broker numbers are stored.
4. **Cost arithmetic** (all Decimal, quantized to 8 dp `ROUND_HALF_UP`):
   - `commission = commission_fixed + commission_bps / 10000 × notional`
   - `exchange_fees = exchange_fee_bps / 10000 × notional`
   - `slippage_cost = slippage_bps / 10000 × notional`
   - `total = commission + exchange_fees + slippage_cost`
   - **Slippage is embedded in the fill price** via `apply_slippage` (BUY
     pays `price × (1 + bps/10000)`, SELL receives
     `price × (1 − bps/10000)`), while **cash costs = commission + exchange
     fees** actually move cash. `CostBreakdown` itemizes all components.
5. **Disclosure everywhere**: `BacktestResult` stores the resolved
   `cost_model` and `cost_is_default`; methodology notes state model id,
   source, effective date, rates and warn when the default fallback was used.
   Case-study methodology notes include the same disclosure. The Strategy Lab
   UI shows a cost-model table and a warning when the default model is used;
   the Case Study page reports explicit costs. Reports are never presented
   without their cost assumptions.

## Consequences

Positive:

- No trading cost is hidden or fabricated; every result can be traced to a
  sourced, dated model.
- Users can add verified B3/Binance/broker rules by editing TOML only.
- Missing configuration fails loudly (`MissingCostModelError`) instead of
  defaulting to free trading.
- Slippage in the fill price and cash costs in `CostBreakdown` keep broker
  accounting consistent between backtest, paper and case study (slippage not
  double-counted in cash).

Negative / limits:

- Out of the box, backtests and case studies use zero costs (labeled), so
  novice users may see optimistic results until they configure verified
  rules; the UI warning mitigates this.
- The model is linear in notional (fixed + bps) and a single slippage bps;
  it does not model minimum brokerage tickets, tiered fees, spread-at-touch,
  market impact or tax (IR/IOF) — future extensions.
- `config/costs.toml` has no rule-versioning or automatic effective-date
  switching: the current rule applies regardless of the backtest date.
- Cost data is global to the deployment, not per-account/per-broker.

## Alternatives considered

- **Hardcode B3 emolumentos, liquidity fees and Binance fees**: rejected — no
  verified, sourced numbers with effective dates were available; values would
  be fabricated and go stale.
- **Silent zero-cost default**: rejected — hides costs and biases every
  result; instead zero costs are an explicitly labeled fallback.
- **Require a cost model before any run**: safer, but would block quick
  educational exploration and fail on every new venue; the labeled fallback
  plus warnings was chosen.
- **Dynamic cost provider (broker/venue API) or spread-based slippage from
  quote depth**: desirable later, but requires paid/authenticated feeds and
  order-book data outside the MVP's key-free sources.
