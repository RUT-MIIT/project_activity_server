PLANNED_STATUS_ID = 1
STARTER_STATUSES = (
    (PLANNED_STATUS_ID, "Запланировано"),
    (2, "В работе"),
    (3, "Выполнено"),
    (4, "В архиве"),
)
COMMENT_MAX_LENGTH = 2000
SUBTASK_TEXT_MAX_LENGTH = 500

ARTIFACT_TITLE_MAX_LENGTH = 255
ARTIFACT_URL_MAX_LENGTH = 2048
ARTIFACT_MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024
ARTIFACT_ALLOWED_EXTENSIONS = frozenset(
    {
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "odt",
        "ods",
        "odp",
        "rtf",
        "txt",
        "md",
        "csv",
        "png",
        "jpg",
        "jpeg",
        "webp",
        "gif",
        "zip",
        "rar",
        "7z",
    }
)
ARTIFACT_INLINE_EXTENSIONS = frozenset({"pdf", "png", "jpg", "jpeg", "webp", "gif"})
