"""
Веб-сервисы StudMatch.
"""
from web.services.vacancy_ws import (
    VacancyChatConnectionManager,
    vacancy_chat_manager,
    vacancy_chat_websocket_endpoint,
    validate_ws_origin,
)

__all__ = [
    "VacancyChatConnectionManager",
    "vacancy_chat_manager",
    "vacancy_chat_websocket_endpoint",
    "validate_ws_origin",
]
