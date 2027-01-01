"""Application composition root: wires providers, storage, costs and education.

Building the services performs no network access and does not create bar data
directories; it only ensures the configured database schema exists (idempotent)
and wires the paper-trading and mentor repositories. Network calls only happen
when a page explicitly requests data through the router or macro/FX providers
on user action.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx
from sqlalchemy.orm import Session, sessionmaker

from marketlab.backtest.costs import CostSchedule, load_cost_schedule
from marketlab.config import Settings, get_settings
from marketlab.education.content import EducationLibrary
from marketlab.ports.market_data import (
    FXRateProvider,
    MacroDataProvider,
    MarketDataProvider,
)
from marketlab.providers.bcb import BcbFxRateProvider, BcbSgsProvider
from marketlab.providers.binance import BinanceSpotProvider
from marketlab.providers.cached import CachedMarketDataProvider
from marketlab.providers.router import ProviderRouter
from marketlab.providers.yahoo import YahooFinanceProvider
from marketlab.storage.bar_store import ParquetBarStore
from marketlab.storage.db import init_db, make_engine, make_session_factory
from marketlab.storage.duckdb_catalog import DuckDBCatalog
from marketlab.storage.repositories import MentorRepository, PaperRepository

_YAHOO_NAMESPACES: tuple[str, ...] = (
    "B3",
    "NASDAQ",
    "NYSE",
    "XETR",
    "XPAR",
    "XLON",
    "XTKS",
    "XHKG",
)
_BINANCE_BASE_URL = "https://api.binance.com"
_BCB_BASE_URL = "https://api.bcb.gov.br"
_COSTS_PATH = Path("config/costs.toml")
_DOCS_PATH = Path("docs")


@dataclass(frozen=True)
class AppServices:
    """Shared application services consumed by Streamlit pages."""

    settings: Settings
    store: ParquetBarStore
    catalog: DuckDBCatalog
    router: ProviderRouter
    macro: MacroDataProvider
    fx: FXRateProvider
    costs: CostSchedule
    education: EducationLibrary
    session_factory: sessionmaker[Session]
    paper_repository: PaperRepository
    mentor_repository: MentorRepository


def build_services(settings: Settings | None = None) -> AppServices:
    """Construct the application service graph without touching the network."""
    resolved_settings = settings if settings is not None else get_settings()
    store = ParquetBarStore(resolved_settings.data_dir / "bars")
    catalog = DuckDBCatalog()

    yahoo = CachedMarketDataProvider(YahooFinanceProvider(), store)
    binance = CachedMarketDataProvider(
        BinanceSpotProvider(httpx.Client(base_url=_BINANCE_BASE_URL)), store
    )
    by_namespace: dict[str, MarketDataProvider] = {
        namespace: cast(MarketDataProvider, yahoo)
        for namespace in _YAHOO_NAMESPACES
    }
    by_namespace["CRYPTO"] = cast(MarketDataProvider, binance)
    router = ProviderRouter(by_namespace)

    bcb_client = httpx.Client(base_url=_BCB_BASE_URL)
    sgs = BcbSgsProvider(bcb_client)
    fx = BcbFxRateProvider(bcb_client, sgs)

    costs = load_cost_schedule(_COSTS_PATH)
    education = EducationLibrary(_DOCS_PATH)
    engine = make_engine(resolved_settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    paper_repository = PaperRepository(session_factory)
    mentor_repository = MentorRepository(session_factory)
    return AppServices(
        settings=resolved_settings,
        store=store,
        catalog=catalog,
        router=router,
        macro=sgs,
        fx=fx,
        costs=costs,
        education=education,
        session_factory=session_factory,
        paper_repository=paper_repository,
        mentor_repository=mentor_repository,
    )
