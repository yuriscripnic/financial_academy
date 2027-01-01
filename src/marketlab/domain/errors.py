"""Domain-level exceptions for Financial Market Lab."""


class DomainError(Exception):
    """Base class for violations of domain rules and invariants."""


class CurrencyMismatchError(DomainError):
    """Raised when an operation requires matching currencies but they differ."""


class MissingCostModelError(DomainError):
    """Raised when an instrument has no matching cost model or fallback."""


class InsufficientDataError(DomainError):
    """Raised when available market data cannot support the requested analysis."""


class DataQualityError(DomainError):
    """Raised when market data fails validation with error-level issues."""
