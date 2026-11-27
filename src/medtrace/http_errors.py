"""One place that maps domain errors to HTTP status codes."""

from fastapi import status

from medtrace.domain.errors import (
    ConflictError,
    DomainError,
    ExpiredError,
    InvalidTransitionError,
    NotFoundError,
    RecalledError,
    SignatureError,
    ValidationError,
)

_STATUS_BY_ERROR: dict[type[DomainError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ValidationError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    SignatureError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    InvalidTransitionError: status.HTTP_409_CONFLICT,
    RecalledError: status.HTTP_409_CONFLICT,
    ExpiredError: status.HTTP_409_CONFLICT,
    ConflictError: status.HTTP_409_CONFLICT,
}


def status_for(error: DomainError) -> int:
    for error_type, code in _STATUS_BY_ERROR.items():
        if isinstance(error, error_type):
            return code
    return status.HTTP_400_BAD_REQUEST
