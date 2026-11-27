"""Domain errors. Services raise these; the web and API layers map them to responses."""


class DomainError(Exception):
    """Base class. ``code`` is a stable machine-readable identifier."""

    code = "domain_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    code = "not_found"


class ValidationError(DomainError):
    code = "validation_error"


class InvalidTransitionError(DomainError):
    code = "invalid_transition"


class RecalledError(DomainError):
    code = "pack_recalled"


class ExpiredError(DomainError):
    code = "pack_expired"


class SignatureError(DomainError):
    code = "invalid_signature"


class ConflictError(DomainError):
    code = "conflict"
