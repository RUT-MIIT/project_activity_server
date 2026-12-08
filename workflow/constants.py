PLANNED_STATUS_ID = 1
IN_PROGRESS_STATUS_ID = 2
IN_REVIEW_STATUS_ID = 3
DONE_STATUS_ID = 4
ARCHIVED_STATUS_ID = 5
CREATE_ALLOWED_STATUS_IDS = (PLANNED_STATUS_ID, IN_PROGRESS_STATUS_ID)
NO_ASSIGNEE_ALLOWED_STATUS_IDS = (PLANNED_STATUS_ID, ARCHIVED_STATUS_ID)
STARTER_STATUSES = (
    (PLANNED_STATUS_ID, "Запланирована"),
    (IN_PROGRESS_STATUS_ID, "В работе"),
    (IN_REVIEW_STATUS_ID, "На проверке"),
    (DONE_STATUS_ID, "Выполнено"),
    (ARCHIVED_STATUS_ID, "В архиве"),
)
COMMENT_MAX_LENGTH = 2000
SUBTASK_TEXT_MAX_LENGTH = 500

ARTIFACT_TITLE_MAX_LENGTH = 255
ARTIFACT_URL_MAX_LENGTH = 2048
ARTIFACT_MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024
RECENT_ARTIFACTS_DEFAULT_LIMIT = 5
RECENT_ARTIFACTS_MAX_LIMIT = 20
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
