"""Общие вспомогательные сериализаторы DTO приложения workflow."""

from __future__ import annotations

from typing import Any


def serialize_workflow_author(author: Any) -> dict[str, Any]:
    """Сериализует автора сущности workflow (комментарий, артефакт и др.)."""
    return {
        "id": author.pk,
        "first_name": author.first_name,
        "last_name": author.last_name,
        "full_name": author.get_full_name() or f"Пользователь №{author.pk}",
    }
