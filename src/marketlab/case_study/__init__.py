"""Case study services: deterministic what-if analysis over historical data."""

from marketlab.case_study.service import (
    BenchmarkResult,
    CaseStudyRequest,
    CaseStudyResult,
    DividendEvent,
    SplitEvent,
    run_case_study,
)

__all__ = [
    "BenchmarkResult",
    "CaseStudyRequest",
    "CaseStudyResult",
    "DividendEvent",
    "SplitEvent",
    "run_case_study",
]
