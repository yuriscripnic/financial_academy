from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from marketlab.domain.market_data import AdjustmentPolicy, DelayStatus
from marketlab.ports.market_data import (
    DataUnavailableError,
    FXRateProvider,
    MacroDataProvider,
    ProviderError,
    UnsupportedInstrumentError,
)
from marketlab.providers.bcb import (
    SERIES_CDI_DAILY,
    SERIES_IPCA,
    SERIES_PTAX_USD,
    SERIES_SELIC_TARGET,
    BcbFxRateProvider,
    BcbSgsProvider,
)

_SAO_PAULO = ZoneInfo("America/Sao_Paulo")
_FIXED_NOW = datetime(2024, 1, 7, 15, 30, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Brief tests (verbatim apart from timezone.utc -> UTC for ruff UP017)
# ---------------------------------------------------------------------------


def _sgs_client(payload):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)),
                        base_url="https://api.bcb.gov.br")


def test_sgs_series_parses_brazilian_numbers():
    c = _sgs_client([{"data": "02/01/2024", "valor": "0,05"}, {"data": "03/01/2024", "valor": "0,05"}])
    s = BcbSgsProvider(c).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))
    assert [p.date for p in s.points] == [date(2024, 1, 2), date(2024, 1, 3)]
    assert s.points[0].value == Decimal("0.05") and s.provenance.provider_id == "bcb"


def test_ptax_uses_previous_business_day_and_rejects_other_pairs():
    c = _sgs_client([{"data": "02/01/2024", "valor": "4,8523"}, {"data": "03/01/2024", "valor": "4,8930"}])
    sgs = BcbSgsProvider(c)
    fx = BcbFxRateProvider(c, sgs)
    r = fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 6, tzinfo=UTC))  # Saturday
    assert r.rate == Decimal("4.8930") and r.as_of.date() == date(2024, 1, 3) and r.base == "USD"
    with pytest.raises(UnsupportedInstrumentError):
        fx.get_rate("EUR", "BRL", as_of=datetime(2024, 1, 6, tzinfo=UTC))


# ---------------------------------------------------------------------------
# Additional coverage: constants and ports
# ---------------------------------------------------------------------------


def test_constants_and_provider_id():
    assert (SERIES_CDI_DAILY, SERIES_SELIC_TARGET, SERIES_IPCA, SERIES_PTAX_USD) == (
        "12",
        "432",
        "433",
        "1",
    )
    assert BcbSgsProvider.provider_id == "bcb"


def test_providers_implement_ports():
    c = _sgs_client([])
    sgs = BcbSgsProvider(c)
    fx = BcbFxRateProvider(c, sgs)
    assert isinstance(sgs, MacroDataProvider)
    assert isinstance(fx, FXRateProvider)


# ---------------------------------------------------------------------------
# SGS series
# ---------------------------------------------------------------------------


def test_sgs_request_path_and_params():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"data": "02/01/2024", "valor": "0,05"}])

    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.bcb.gov.br"
    )
    BcbSgsProvider(client, clock=lambda: _FIXED_NOW).get_series(
        SERIES_IPCA, date(2024, 1, 1), date(2024, 1, 5)
    )
    assert len(seen) == 1
    req = seen[0]
    assert req.url.path == "/dados/serie/bcdata.sgs.433/dados"
    assert req.url.params["formato"] == "json"
    assert req.url.params["dataInicial"] == "01/01/2024"
    assert req.url.params["dataFinal"] == "05/01/2024"


def test_sgs_provenance_fields():
    c = _sgs_client([{"data": "02/01/2024", "valor": "0,05"}])
    s = BcbSgsProvider(c, clock=lambda: _FIXED_NOW).get_series(
        SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5)
    )
    p = s.provenance
    assert p.provider_id == "bcb"
    assert p.fetched_at == _FIXED_NOW
    assert p.requested_start == datetime(2024, 1, 1, tzinfo=UTC)
    assert p.requested_end == datetime(2024, 1, 5, tzinfo=UTC)
    assert p.actual_start == datetime(2024, 1, 2, tzinfo=UTC)
    assert p.actual_end == datetime(2024, 1, 2, tzinfo=UTC)
    assert p.timezone == "America/Sao_Paulo"
    assert p.delay_status == DelayStatus.END_OF_DAY
    assert p.adjustment == AdjustmentPolicy.RAW


def test_sgs_known_and_unknown_series_names():
    c = _sgs_client([{"data": "02/01/2024", "valor": "0,05"}])
    provider = BcbSgsProvider(c)
    assert provider.get_series("12", date(2024, 1, 1), date(2024, 1, 5)).name == "CDI diário"
    assert provider.get_series("432", date(2024, 1, 1), date(2024, 1, 5)).name == "Meta Selic"
    assert provider.get_series("433", date(2024, 1, 1), date(2024, 1, 5)).name == "IPCA"
    assert (
        provider.get_series("1", date(2024, 1, 1), date(2024, 1, 5)).name
        == "PTAX USD/BRL venda"
    )
    s = provider.get_series("9999", date(2024, 1, 1), date(2024, 1, 5))
    assert s.name == "9999" and s.series_id == "9999"


def test_sgs_points_are_sorted_by_date():
    c = _sgs_client(
        [
            {"data": "04/01/2024", "valor": "0,06"},
            {"data": "02/01/2024", "valor": "0,05"},
            {"data": "03/01/2024", "valor": "0,055"},
        ]
    )
    s = BcbSgsProvider(c).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))
    assert [p.date for p in s.points] == [
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
    ]
    assert s.provenance.actual_start == datetime(2024, 1, 2, tzinfo=UTC)
    assert s.provenance.actual_end == datetime(2024, 1, 4, tzinfo=UTC)


def test_sgs_start_after_end_raises_provider_error():
    c = _sgs_client([])
    with pytest.raises(ProviderError):
        BcbSgsProvider(c).get_series(SERIES_CDI_DAILY, date(2024, 1, 5), date(2024, 1, 1))


def test_sgs_empty_list_raises_data_unavailable():
    c = _sgs_client([])
    with pytest.raises(DataUnavailableError):
        BcbSgsProvider(c).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))


@pytest.mark.parametrize("status", [400, 404, 500, 503])
def test_sgs_non_200_raises_data_unavailable(status):
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(status)),
        base_url="https://api.bcb.gov.br",
    )
    with pytest.raises(DataUnavailableError):
        BcbSgsProvider(client).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))


def test_sgs_network_error_raises_data_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.bcb.gov.br"
    )
    with pytest.raises(DataUnavailableError):
        BcbSgsProvider(client).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))


def test_sgs_invalid_json_raises_data_unavailable():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="not json")),
        base_url="https://api.bcb.gov.br",
    )
    with pytest.raises(DataUnavailableError):
        BcbSgsProvider(client).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))


def test_sgs_non_list_payload_raises_data_unavailable():
    for payload in ({"error": "x"}, "text", 42, None):
        client = httpx.Client(
            transport=httpx.MockTransport(lambda r, p=payload: httpx.Response(200, json=p)),
            base_url="https://api.bcb.gov.br",
        )
        with pytest.raises(DataUnavailableError):
            BcbSgsProvider(client).get_series(
                SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5)
            )


@pytest.mark.parametrize(
    "row",
    [
        {"data": "bad-date", "valor": "0,05"},
        {"data": "02/01/2024", "valor": "not-a-number"},
        {"data": "02/01/2024", "valor": "NaN"},
        {"data": "02/01/2024", "valor": "Infinity"},
        {"data": "02/01/2024"},
        {"valor": "0,05"},
        {"data": 20240102, "valor": "0,05"},
        {"data": "02/01/2024", "valor": 0.05},
        "not-a-dict",
    ],
)
def test_sgs_invalid_row_raises_provider_error(row):
    c = _sgs_client([row])
    with pytest.raises(ProviderError) as excinfo:
        BcbSgsProvider(c).get_series(SERIES_CDI_DAILY, date(2024, 1, 1), date(2024, 1, 5))
    assert not isinstance(excinfo.value, DataUnavailableError)


def test_sgs_parses_negative_and_large_decimals():
    c = _sgs_client([{"data": "02/01/2024", "valor": "-1,2345"}])
    s = BcbSgsProvider(c).get_series(SERIES_IPCA, date(2024, 1, 1), date(2024, 1, 5))
    assert s.points[0].value == Decimal("-1.2345")


# ---------------------------------------------------------------------------
# PTAX FX
# ---------------------------------------------------------------------------


def test_fx_supports_pair_only_usd_brl():
    c = _sgs_client([])
    fx = BcbFxRateProvider(c, BcbSgsProvider(c))
    assert fx.supports_pair("USD", "BRL") is True
    assert fx.supports_pair("EUR", "BRL") is False
    assert fx.supports_pair("BRL", "USD") is False
    assert fx.supports_pair("USD", "USD") is False
    assert fx.supports_pair("usd", "brl") is False
    assert fx.supports_pair("USD", "EUR") is False


def test_fx_rate_fields_and_source():
    c = _sgs_client([{"data": "03/01/2024", "valor": "4,8930"}])
    fx = BcbFxRateProvider(c, BcbSgsProvider(c))
    r = fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))
    assert r.base == "USD" and r.quote == "BRL"
    assert r.rate == Decimal("4.8930")
    assert r.source == "bcb_ptax"
    assert r.as_of == datetime(2024, 1, 3, tzinfo=_SAO_PAULO).astimezone(UTC)


def test_fx_queries_window_of_30_days_and_reads_ptax_series():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"data": "03/01/2024", "valor": "4,8930"}])

    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.bcb.gov.br"
    )
    fx = BcbFxRateProvider(client, BcbSgsProvider(client))
    fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))
    assert len(seen) == 1
    assert seen[0].url.path == "/dados/serie/bcdata.sgs.1/dados"
    local_date = date(2024, 1, 4)
    assert seen[0].url.params["dataInicial"] == (local_date - timedelta(days=30)).strftime(
        "%d/%m/%Y"
    )
    assert seen[0].url.params["dataFinal"] == "04/01/2024"


def test_fx_uses_sao_paulo_local_date():
    # 2024-01-04 01:00 UTC is 2024-01-03 22:00 in Sao Paulo.
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=[
                {"data": "02/01/2024", "valor": "4,85"},
                {"data": "03/01/2024", "valor": "4,89"},
            ],
        )

    client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.bcb.gov.br"
    )
    fx = BcbFxRateProvider(client, BcbSgsProvider(client))
    r = fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 1, 0, tzinfo=UTC))
    assert seen[0].url.params["dataFinal"] == "03/01/2024"
    assert r.rate == Decimal("4.89")
    assert r.as_of.date() == date(2024, 1, 3)


def test_fx_rejects_naive_as_of():
    c = _sgs_client([{"data": "03/01/2024", "valor": "4,8930"}])
    fx = BcbFxRateProvider(c, BcbSgsProvider(c))
    with pytest.raises(ProviderError):
        fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0))


def test_fx_no_point_on_or_before_local_date_raises_data_unavailable():
    c = _sgs_client([{"data": "10/01/2024", "valor": "4,8930"}])
    fx = BcbFxRateProvider(c, BcbSgsProvider(c))
    with pytest.raises(DataUnavailableError):
        fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))


def test_fx_non_positive_rate_raises_data_unavailable():
    for value in ("0,0000", "-4,8930"):
        c = _sgs_client([{"data": "03/01/2024", "valor": value}])
        fx = BcbFxRateProvider(c, BcbSgsProvider(c))
        with pytest.raises(DataUnavailableError):
            fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))


def test_fx_propagates_sgs_unavailable():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(503)),
        base_url="https://api.bcb.gov.br",
    )
    fx = BcbFxRateProvider(client, BcbSgsProvider(client))
    with pytest.raises(DataUnavailableError):
        fx.get_rate("USD", "BRL", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))


def test_fx_get_rate_rejects_unsupported_pair():
    c = _sgs_client([{"data": "03/01/2024", "valor": "4,8930"}])
    fx = BcbFxRateProvider(c, BcbSgsProvider(c))
    with pytest.raises(UnsupportedInstrumentError):
        fx.get_rate("USD", "EUR", as_of=datetime(2024, 1, 4, 12, 0, tzinfo=UTC))
