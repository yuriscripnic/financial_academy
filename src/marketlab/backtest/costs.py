"""Deterministic transaction-cost models and cost arithmetic.

Formulas use basis points (bps) where ``1 bps = 1 / 10000``:

* ``commission = commission_fixed + commission_bps / 10000 * notional``
* ``exchange_fees = exchange_fee_bps / 10000 * notional``
* ``slippage_cost = slippage_bps / 10000 * notional``
* ``total = commission + exchange_fees + slippage_cost``

All monetary and price results are quantized to 8 decimal places using
``ROUND_HALF_UP``. Cost models carry an explicit source and effective date so
no trading-cost assumption is hidden.
"""

import re
import tomllib
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from marketlab.domain.errors import MissingCostModelError
from marketlab.domain.execution import CostBreakdown, OrderSide
from marketlab.domain.instruments import AssetClass, Instrument
from marketlab.domain.money import Money

_BPS_DIVISOR = Decimal("10000")
_QUANTUM = Decimal("0.00000001")
_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MODEL_KEYS = frozenset(
    {
        "model_id",
        "commission_fixed",
        "commission_bps",
        "exchange_fee_bps",
        "slippage_bps",
        "source",
        "effective_date",
    }
)
_RULE_KEYS = _MODEL_KEYS | {"venue_code", "asset_class"}


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


class CostModel(BaseModel):
    """An explicit, sourced schedule of commission, fees and slippage."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    commission_fixed: Decimal = Decimal("0")
    commission_bps: Decimal = Decimal("0")
    exchange_fee_bps: Decimal = Decimal("0")
    slippage_bps: Decimal = Decimal("0")
    source: str
    effective_date: date

    @field_validator("model_id", "source")
    @classmethod
    def _check_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("commission_fixed", "commission_bps", "exchange_fee_bps", "slippage_bps")
    @classmethod
    def _check_rate(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0:
            raise ValueError(f"must be finite and non-negative, got {value!r}")
        return value


class CostRule(BaseModel):
    """A cost model selected by venue code and/or asset class.

    At least one matcher must be set. A rule with both matchers set requires
    both to match; a rule with only one set matches that dimension alone.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    venue_code: str | None = None
    asset_class: AssetClass | None = None
    model: CostModel

    @field_validator("venue_code")
    @classmethod
    def _check_venue_code(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("venue_code must not be blank")
        return value

    @model_validator(mode="after")
    def _check_has_matcher(self) -> Self:
        if self.venue_code is None and self.asset_class is None:
            raise ValueError("cost rule requires venue_code, asset_class, or both")
        return self


class ResolvedCost(BaseModel):
    """The cost model chosen for an instrument and whether it is the fallback."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: CostModel
    is_default: bool


class CostSchedule(BaseModel):
    """Ordered cost rules with optional fallback.

    Resolution specificity: venue+asset > venue only > asset only > fallback.
    Among rules with the same specificity, the first matching rule in
    ``rules`` wins.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rules: list[CostRule] = Field(default_factory=list)
    fallback: CostModel | None = None

    def resolve(self, instrument: Instrument) -> ResolvedCost:
        best: CostRule | None = None
        best_specificity = 0
        for rule in self.rules:
            if rule.venue_code is not None and rule.venue_code != instrument.venue.code:
                continue
            if rule.asset_class is not None and rule.asset_class != instrument.asset_class:
                continue
            specificity = (2 if rule.venue_code is not None else 0) + (
                1 if rule.asset_class is not None else 0
            )
            if specificity > best_specificity:
                best = rule
                best_specificity = specificity
        if best is not None:
            return ResolvedCost(model=best.model, is_default=False)
        if self.fallback is not None:
            return ResolvedCost(model=self.fallback, is_default=True)
        raise MissingCostModelError(
            f"no cost model matches instrument {instrument.id} "
            f"(venue={instrument.venue.code!r}, asset_class={instrument.asset_class.value!r}) "
            "and no fallback is configured"
        )


def calculate_costs(notional: Money, model: CostModel) -> CostBreakdown:
    """Compute itemized costs for a non-negative ``notional`` amount."""
    if not notional.amount.is_finite() or notional.amount < 0:
        raise ValueError(f"notional must be finite and non-negative, got {notional.amount!r}")
    currency = notional.currency
    commission = _quantize(
        model.commission_fixed
        + (model.commission_bps / _BPS_DIVISOR) * notional.amount
    )
    exchange_fees = _quantize((model.exchange_fee_bps / _BPS_DIVISOR) * notional.amount)
    slippage_cost = _quantize((model.slippage_bps / _BPS_DIVISOR) * notional.amount)
    commission_money = Money(commission, currency)
    fees_money = Money(exchange_fees, currency)
    slippage_money = Money(slippage_cost, currency)
    total = commission_money + fees_money + slippage_money
    return CostBreakdown(
        commission=commission_money,
        exchange_fees=fees_money,
        slippage_cost=slippage_money,
        total=total,
    )


def apply_slippage(price: Decimal, side: OrderSide, model: CostModel) -> Decimal:
    """Apply adverse slippage to a positive reference price.

    BUY pays ``price * (1 + slippage_bps / 10000)``; SELL receives
    ``price * (1 - slippage_bps / 10000)``. The result must stay positive.
    """
    if not price.is_finite() or price <= 0:
        raise ValueError(f"price must be finite and positive, got {price!r}")
    factor = model.slippage_bps / _BPS_DIVISOR
    if side == OrderSide.BUY:
        adjusted = price * (Decimal("1") + factor)
    elif side == OrderSide.SELL:
        adjusted = price * (Decimal("1") - factor)
    else:
        raise ValueError(f"unsupported order side {side!r}")
    result = _quantize(adjusted)
    if result <= 0:
        raise ValueError(
            f"slippage of {model.slippage_bps} bps yields non-positive price {result} for {side}"
        )
    return result


def _check_keys(table: dict[str, Any], allowed: frozenset[str], context: str) -> None:
    unexpected = sorted(set(table) - allowed)
    if unexpected:
        raise ValueError(f"{context}: unexpected keys: {', '.join(unexpected)}")


def _parse_decimal_field(table: dict[str, Any], key: str, context: str) -> Decimal:
    raw = table.get(key, "0")
    if isinstance(raw, bool) or not isinstance(raw, str | int | float):
        raise ValueError(f"{context}: {key} must be a decimal string or number, got {raw!r}")
    try:
        value = Decimal(str(raw))
    except InvalidOperation as exc:
        raise ValueError(f"{context}: invalid decimal for {key}: {raw!r}") from exc
    if not value.is_finite():
        raise ValueError(f"{context}: {key} must be finite, got {raw!r}")
    return value


def _require_str(table: dict[str, Any], key: str, context: str) -> str:
    raw = table.get(key)
    if not isinstance(raw, str):
        raise ValueError(f"{context}: {key} is required and must be a string")
    return raw


def _parse_date(table: dict[str, Any], context: str) -> date:
    raw = _require_str(table, "effective_date", context)
    if _ISO_DATE_PATTERN.fullmatch(raw) is None:
        raise ValueError(f"{context}: effective_date must use ISO format YYYY-MM-DD, got {raw!r}")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{context}: invalid effective_date {raw!r}") from exc


def _parse_model(table: dict[str, Any], default_id: str, context: str) -> CostModel:
    model_id = table.get("model_id", default_id)
    if not isinstance(model_id, str):
        raise ValueError(f"{context}: model_id must be a string")
    return CostModel(
        model_id=model_id,
        commission_fixed=_parse_decimal_field(table, "commission_fixed", context),
        commission_bps=_parse_decimal_field(table, "commission_bps", context),
        exchange_fee_bps=_parse_decimal_field(table, "exchange_fee_bps", context),
        slippage_bps=_parse_decimal_field(table, "slippage_bps", context),
        source=_require_str(table, "source", context),
        effective_date=_parse_date(table, context),
    )


def _parse_rule(raw: Any, index: int) -> CostRule:
    context = f"rules[{index}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{context}: each rule must be a table")
    table: dict[str, Any] = raw
    _check_keys(table, _RULE_KEYS, context)
    venue_code = table.get("venue_code")
    if venue_code is not None and not isinstance(venue_code, str):
        raise ValueError(f"{context}: venue_code must be a string")
    asset_raw = table.get("asset_class")
    asset_class: AssetClass | None = None
    if asset_raw is not None:
        if not isinstance(asset_raw, str):
            raise ValueError(f"{context}: asset_class must be a string")
        try:
            asset_class = AssetClass(asset_raw)
        except ValueError as exc:
            valid = ", ".join(member.value for member in AssetClass)
            raise ValueError(
                f"{context}: unknown asset_class {asset_raw!r}; expected one of: {valid}"
            ) from exc
    model = _parse_model(table, f"rule_{index}", context)
    return CostRule(venue_code=venue_code, asset_class=asset_class, model=model)


def load_cost_schedule(path: Path) -> CostSchedule:
    """Load a cost schedule from a TOML file.

    The file may contain an optional ``[fallback]`` table and a ``[[rules]]``
    array. Missing files raise ``FileNotFoundError``; invalid TOML or schema
    violations raise ``ValueError`` (including Pydantic ``ValidationError``).
    Decimal amounts may be given as strings (preferred) or TOML numbers.
    """
    with Path(path).open("rb") as handle:
        data = tomllib.load(handle)
    _check_keys(data, frozenset({"rules", "fallback"}), "cost schedule")

    rules_raw = data.get("rules", [])
    if not isinstance(rules_raw, list):
        raise ValueError("'rules' must be an array of tables ([[rules]])")
    rules = [_parse_rule(item, index) for index, item in enumerate(rules_raw)]

    fallback: CostModel | None = None
    fallback_raw = data.get("fallback")
    if fallback_raw is not None:
        if not isinstance(fallback_raw, dict):
            raise ValueError("'fallback' must be a table ([fallback])")
        fallback_table: dict[str, Any] = fallback_raw
        _check_keys(fallback_table, _MODEL_KEYS, "fallback")
        fallback = _parse_model(fallback_table, "fallback", "fallback")
    return CostSchedule(rules=rules, fallback=fallback)
