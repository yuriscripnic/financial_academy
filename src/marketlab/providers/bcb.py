"""BCB SGS macro and PTAX FX provider adapters.

Consumes the public Banco Central do Brasil SGS API
(``/dados/serie/bcdata.sgs.{series_id}/dados``) through an injected
``httpx.Client`` so tests run without network access. There is no
authentication, no API key handling and no order execution.

Series ids
----------
The constants below are the BCB SGS series codes commonly used for Brazilian
macro data. They are the values requested by the product spec, but series
ids should be verified against the SGS metadata endpoint
(https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series_id}?formato=json)
before relying on them in production, since BCB can revise series codes.

* ``SERIES_CDI_DAILY`` ("12"): CDI diário
* ``SERIES_SELIC_TARGET`` ("432"): Meta Selic
* ``SERIES_IPCA`` ("433"): IPCA
* ``SERIES_PTAX_USD`` ("1"): PTAX USD/BRL venda

Decisions and limitations
-------------------------
* Values are returned as exact ``Decimal`` values: BCB sends Brazilian
  formatted decimal strings such as ``"4,8930"``, parsed by replacing the
  comma with a dot. Non-finite values are rejected.
* Dates use ``%d/%m/%Y`` and are calendar dates in ``America/Sao_Paulo``.
* Empty payloads, non-200 HTTP status, network errors, invalid JSON and
  non-list payloads raise :class:`DataUnavailableError`. Malformed rows
  (wrong shape, unparsable date, non-numeric or non-finite value) raise
  :class:`ProviderError` with row context; rows are never silently dropped.
* ``start`` after ``end`` raises :class:`ProviderError` before any request.
* Requests use a relative URL against the client's ``base_url`` (configure it
  as ``https://api.bcb.gov.br``). The injected client is shared and is never
  closed by this provider.
* ``BcbFxRateProvider`` supports USD/BRL only and reads PTAX sell (series 1):
  one US dollar is worth ``rate`` Brazilian reais. ``as_of`` must be
  timezone-aware (naive timestamps raise :class:`ProviderError`); it is
  converted to the ``America/Sao_Paulo`` calendar date and the last PTAX
  point on or before that date is returned, covering weekends and holidays.
  ``FxRate.as_of`` is that PTAX date at 00:00 Sao Paulo time, normalized to
  UTC. A missing or non-positive rate raises :class:`DataUnavailableError`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from marketlab.domain.market_data import (
    AdjustmentPolicy,
    DataProvenance,
    DelayStatus,
)
from marketlab.domain.money import FxRate
from marketlab.ports.market_data import (
    DataUnavailableError,
    MacroSeries,
    MacroSeriesPoint,
    ProviderError,
    UnsupportedInstrumentError,
)

SERIES_CDI_DAILY = "12"
SERIES_SELIC_TARGET = "432"
SERIES_IPCA = "433"
SERIES_PTAX_USD = "1"

_SERIES_NAMES: dict[str, str] = {
    SERIES_CDI_DAILY: "CDI diário",
    SERIES_SELIC_TARGET: "Meta Selic",
    SERIES_IPCA: "IPCA",
    SERIES_PTAX_USD: "PTAX USD/BRL venda",
}
_SAO_PAULO = ZoneInfo("America/Sao_Paulo")
_BCB_DATE_FORMAT = "%d/%m/%Y"
_PTAX_LOOKBACK_DAYS = 30


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _clock_utc(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ProviderError("BCB provider clock must return timezone-aware datetimes")
    return now.astimezone(UTC)


def _parse_date(value: Any, series_id: str) -> date:
    if not isinstance(value, str):
        raise ProviderError(f"BCB series {series_id} row has non-string date {value!r}")
    try:
        return datetime.strptime(value, _BCB_DATE_FORMAT).date()
    except ValueError as exc:
        raise ProviderError(f"BCB series {series_id} row has invalid date {value!r}") from exc


def _parse_value(value: Any, series_id: str) -> Decimal:
    if not isinstance(value, str):
        raise ProviderError(f"BCB series {series_id} row has non-string valor {value!r}")
    try:
        number = Decimal(value.replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise ProviderError(f"BCB series {series_id} row has invalid valor {value!r}") from exc
    if not number.is_finite():
        raise ProviderError(f"BCB series {series_id} row has non-finite valor {value!r}")
    return number


def _parse_point(raw: Any, series_id: str) -> MacroSeriesPoint:
    if not isinstance(raw, dict):
        raise ProviderError(f"BCB series {series_id} returned a malformed row: {raw!r}")
    if "data" not in raw or "valor" not in raw:
        raise ProviderError(f"BCB series {series_id} row is missing data/valor: {raw!r}")
    return MacroSeriesPoint(
        date=_parse_date(raw["data"], series_id),
        value=_parse_value(raw["valor"], series_id),
    )


def _midnight_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


class BcbSgsProvider:
    """BCB SGS implementation of the ``MacroDataProvider`` port."""

    provider_id = "bcb"

    def __init__(
        self, client: httpx.Client, clock: Callable[[], datetime] = _utc_now
    ) -> None:
        self._client = client
        self._clock = clock

    def _get_json(self, series_id: str, start: date, end: date) -> Any:
        path = f"/dados/serie/bcdata.sgs.{series_id}/dados"
        params = {
            "formato": "json",
            "dataInicial": start.strftime(_BCB_DATE_FORMAT),
            "dataFinal": end.strftime(_BCB_DATE_FORMAT),
        }
        try:
            response = self._client.get(path, params=params)
        except httpx.HTTPError as exc:
            raise DataUnavailableError(f"BCB request to {path} failed: {exc}") from exc
        if response.status_code != 200:
            raise DataUnavailableError(f"BCB {path} returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            raise DataUnavailableError(f"BCB {path} returned invalid JSON") from exc
        if not isinstance(payload, list):
            raise DataUnavailableError(f"BCB {path} payload must be a list")
        return payload

    def get_series(self, series_id: str, start: date, end: date) -> MacroSeries:
        if start > end:
            raise ProviderError("start must not be after end")
        payload = self._get_json(series_id, start, end)
        if not payload:
            raise DataUnavailableError(
                f"BCB returned no data for series {series_id!r} between {start} and {end}"
            )
        points = sorted(
            (_parse_point(raw, series_id) for raw in payload), key=lambda p: p.date
        )
        provenance = DataProvenance(
            provider_id=self.provider_id,
            fetched_at=_clock_utc(self._clock),
            requested_start=_midnight_utc(start),
            requested_end=_midnight_utc(end),
            actual_start=_midnight_utc(points[0].date),
            actual_end=_midnight_utc(points[-1].date),
            timezone="America/Sao_Paulo",
            delay_status=DelayStatus.END_OF_DAY,
            adjustment=AdjustmentPolicy.RAW,
        )
        return MacroSeries(
            series_id=series_id,
            name=_SERIES_NAMES.get(series_id, series_id),
            points=points,
            provenance=provenance,
        )


class BcbFxRateProvider:
    """BCB PTAX implementation of the ``FXRateProvider`` port (USD/BRL only)."""

    def __init__(self, client: httpx.Client, sgs: BcbSgsProvider) -> None:
        self._client = client
        self._sgs = sgs

    def supports_pair(self, base: str, quote: str) -> bool:
        return base == "USD" and quote == "BRL"

    def get_rate(self, base: str, quote: str, as_of: datetime) -> FxRate:
        if not self.supports_pair(base, quote):
            raise UnsupportedInstrumentError(
                f"BCB PTAX provider supports only USD/BRL, got {base}/{quote}"
            )
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ProviderError("BCB PTAX requires a timezone-aware as_of datetime")
        local_date = as_of.astimezone(_SAO_PAULO).date()
        series = self._sgs.get_series(
            SERIES_PTAX_USD, local_date - timedelta(days=_PTAX_LOOKBACK_DAYS), local_date
        )
        candidates = [p for p in series.points if p.date <= local_date]
        if not candidates:
            raise DataUnavailableError(
                f"BCB PTAX has no rate on or before {local_date.isoformat()}"
            )
        point = candidates[-1]
        if point.value <= 0:
            raise DataUnavailableError(
                f"BCB PTAX returned a non-positive rate for {point.date.isoformat()}"
            )
        stamp = datetime(
            point.date.year,
            point.date.month,
            point.date.day,
            0,
            0,
            tzinfo=_SAO_PAULO,
        ).astimezone(UTC)
        return FxRate(
            base="USD",
            quote="BRL",
            rate=point.value,
            as_of=stamp,
            source="bcb_ptax",
        )
