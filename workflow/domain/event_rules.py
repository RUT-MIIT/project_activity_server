"""Доменные правила дат и статусов мероприятий workflow."""

from __future__ import annotations

from datetime import date, datetime

from django.utils import timezone

from workflow.domain.exceptions import WorkflowValidationError
from workflow.models import WorkflowEvent


def is_event_past(
    *,
    date_type: str,
    starts_at: datetime | None,
    end_date: date | None,
    now: datetime | None = None,
) -> bool:
    """Определяет, завершилось ли мероприятие по текущему времени/дате."""
    current_now = now or timezone.now()
    if date_type == WorkflowEvent.DateType.DATETIME:
        return starts_at is not None and starts_at <= current_now
    if date_type == WorkflowEvent.DateType.DATE_RANGE:
        return end_date is not None and timezone.localdate(current_now) > end_date
    return False


def compute_event_status(
    event: WorkflowEvent,
    *,
    now: datetime | None = None,
) -> str:
    """Вычисляет актуальный статус мероприятия (planned / cancelled / completed)."""
    if event.is_cancelled:
        return WorkflowEvent.Status.CANCELLED
    if is_event_past(
        date_type=event.date_type,
        starts_at=event.starts_at,
        end_date=event.end_date,
        now=now,
    ):
        return WorkflowEvent.Status.COMPLETED
    return WorkflowEvent.Status.PLANNED


def validate_event_dates(
    *,
    date_type: str,
    starts_at: datetime | None,
    start_date: date | None,
    end_date: date | None,
    require_not_past: bool = False,
    now: datetime | None = None,
) -> None:
    """Валидирует сочетание полей даты для выбранного date_type."""
    current_now = now or timezone.now()

    if date_type == WorkflowEvent.DateType.DATETIME:
        if starts_at is None:
            raise WorkflowValidationError(
                {"starts_at": "Для типа даты 'datetime' необходимо указать дату и время начала."}
            )
        if timezone.is_naive(starts_at):
            raise WorkflowValidationError(
                {"starts_at": "Дата и время мероприятия должны содержать часовой пояс."}
            )
        if start_date is not None or end_date is not None:
            raise WorkflowValidationError(
                {
                    "date_type": (
                        "Для типа даты 'datetime' поля start_date и end_date не допускаются."
                    )
                }
            )
        if require_not_past and starts_at <= current_now:
            raise WorkflowValidationError(
                {"starts_at": "Дата и время мероприятия должны быть в будущем."}
            )
        return

    if date_type == WorkflowEvent.DateType.DATE_RANGE:
        if starts_at is not None:
            raise WorkflowValidationError(
                {"starts_at": "Для типа даты 'date_range' поле starts_at не допускается."}
            )
        if start_date is None or end_date is None:
            raise WorkflowValidationError(
                {
                    "date_type": (
                        "Для типа даты 'date_range' необходимо указать start_date и end_date."
                    )
                }
            )
        if end_date < start_date:
            raise WorkflowValidationError(
                {"end_date": "Дата окончания периода должна быть не раньше даты начала."}
            )
        if require_not_past and end_date < timezone.localdate(current_now):
            raise WorkflowValidationError(
                {"end_date": "Дата окончания периода не может быть в прошлом."}
            )
        return

    raise WorkflowValidationError(
        {"date_type": "Укажите допустимый тип даты: 'datetime' или 'date_range'."}
    )
