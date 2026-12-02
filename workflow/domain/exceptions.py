"""Доменные исключения приложения workflow (не зависят от DRF)."""

from __future__ import annotations

from typing import Any


class WorkflowError(Exception):
    """Базовое доменное исключение приложения workflow."""


class WorkflowNotFoundError(WorkflowError):
    """Запрашиваемый объект не найден."""

    def __init__(self, message: str = "Объект не найден.") -> None:
        super().__init__(message)
        self.message = message


class WorkflowPermissionError(WorkflowError):
    """Недостаточно прав для выполнения операции."""

    def __init__(self, message: str = "Недостаточно прав.") -> None:
        super().__init__(message)
        self.message = message


class WorkflowValidationError(WorkflowError):
    """Ошибка бизнес-валидации с поддержкой ошибок по полям."""

    def __init__(self, errors: dict[str, Any] | str) -> None:
        if isinstance(errors, str):
            self.errors: dict[str, Any] | list[str] = [errors]
            message = errors
        else:
            self.errors = errors
            message = "; ".join(f"{k}: {v}" for k, v in errors.items())
        super().__init__(message)
