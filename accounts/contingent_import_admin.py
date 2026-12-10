"""Django Admin endpoint for uploading and confirming a contingent import."""

import hashlib
import json

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, OperationalError
from django.http import HttpResponseNotAllowed
from django.template.response import TemplateResponse

from accounts.domain.contingent_import import (
    MAX_FILE_SIZE,
    ContingentImportError,
    read_contingent,
)
from accounts.services.contingent_import_service import apply_import, prepare_import

TEMPLATE = "admin/accounts/preregisteredstudent/contingent_import"
SIGNING_SALT = "accounts.admin.contingent-import.preview"


def _selection(request):
    try:
        selected = json.loads(request.POST.get("groups", "[]"))
        if isinstance(selected, list) and all(
            isinstance(item, str) for item in selected
        ):
            return set(selected)
    except ValueError:
        pass
    raise ContingentImportError("Не удалось прочитать список выбранных групп.")


def _file_signature(file):
    digest = hashlib.sha256()
    for chunk in file.chunks():
        digest.update(chunk)
    file.seek(0)
    return digest.hexdigest()


def contingent_import_view(model_admin, request):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method == "GET":
        return TemplateResponse(
            request,
            TEMPLATE + ".html",
            {
                **model_admin.admin_site.each_context(request),
                "opts": model_admin.model._meta,
                "title": "Импорт студентов",
            },
        )
    if request.method != "POST":
        return HttpResponseNotAllowed(["GET", "POST"])

    try:
        operation = request.POST.get("operation")
        if operation not in {"preview", "apply"}:
            raise ContingentImportError("Выберите предпросмотр или применение.")
        file = request.FILES.get("file")
        if file is None:
            raise ContingentImportError("Выберите файл Excel.")
        if file.size > MAX_FILE_SIZE:
            raise ContingentImportError("Размер файла превышает 64 МБ.")
        file_signature = _file_signature(file)
        if operation == "apply":
            preview = signing.loads(
                request.POST.get("preview", ""), salt=SIGNING_SALT, max_age=3600
            )
            if preview["user"] != request.user.pk or preview["file"] != file_signature:
                raise ContingentImportError(
                    "Файл изменился. Сформируйте предпросмотр заново."
                )
            selected = _selection(request)
            result = apply_import(read_contingent(file), selected, preview["plan"])
            context = {"result": result}
        else:
            plan = prepare_import(read_contingent(file))
            token = signing.dumps(
                {
                    "user": request.user.pk,
                    "file": file_signature,
                    "plan": plan.signature(),
                },
                salt=SIGNING_SALT,
            )
            context = {"plan": plan, "token": token}
        status = 200
    except signing.BadSignature:
        context = {"error": "Предпросмотр недействителен. Сформируйте его заново."}
        status = 400
    except ContingentImportError as exc:
        context = {"error": str(exc)}
        status = 400
    except (IntegrityError, OperationalError):
        context = {
            "error": "База данных не приняла импорт. Сформируйте предпросмотр заново."
        }
        status = 409
    return TemplateResponse(request, TEMPLATE + "_result.html", context, status=status)
