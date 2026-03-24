"""Project-specific exceptions."""


class BookToVaultError(Exception):
    """Base exception for the project."""


class ConfigError(BookToVaultError):
    """Raised when configuration is invalid."""


class VaultSafetyError(BookToVaultError):
    """Raised when a target path escapes the allowed vault roots."""


class MetadataError(BookToVaultError):
    """Raised when required metadata cannot be resolved."""


class PdfExtractionError(BookToVaultError):
    """Raised when the PDF pipeline cannot extract usable text."""


class ValidationError(BookToVaultError):
    """Raised when managed vault validation fails."""
