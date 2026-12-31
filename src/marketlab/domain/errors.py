"""Domain-level exceptions for Financial Market Lab."""


class DomainError(Exception):
    """Base class for violations of domain rules and invariants."""


class CurrencyMismatchError(DomainError):
    """Raised when an operation requires matching currencies but they differ."""
