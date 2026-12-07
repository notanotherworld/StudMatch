"""
Доменные сервисы StudMatch.
"""
from services.vacancy_matching import (
    AlreadySwipedError,
    ForbiddenError,
    HRContext,
    HRContextAmbiguousError,
    InvalidCredentialsError,
    InviteInvalidError,
    NotFoundError,
    QuotaExceededError,
    VacancyDomainError,
    ValidationError,
)

__all__ = [
    "AlreadySwipedError",
    "ForbiddenError",
    "HRContext",
    "HRContextAmbiguousError",
    "InvalidCredentialsError",
    "InviteInvalidError",
    "NotFoundError",
    "QuotaExceededError",
    "VacancyDomainError",
    "ValidationError",
]
