"""Keep health-record selectors out of Uvicorn access records."""

import logging


class HistoryAccessLogRedaction(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            target = args[2]
            replacement = None
            if isinstance(target, str) and target.startswith("/api/v1/cycles?"):
                replacement = "/api/v1/cycles"
            elif isinstance(target, str) and target.startswith("/api/v1/periods?"):
                replacement = "/api/v1/periods"
            elif isinstance(target, str) and target.startswith("/api/v1/periods/"):
                # Hide the identifier even when the path or query is malformed.
                path = target.split("?", 1)[0]
                suffix = "/end" if path.split("/")[5:] == ["end"] else ""
                replacement = f"/api/v1/periods/{{record}}{suffix}"
            elif isinstance(target, str) and target.startswith(
                ("/api/v1/symptoms", "/api/v1/bleeding")
            ):
                path = target.split("?", 1)[0]
                kind = "symptoms" if path.startswith("/api/v1/symptoms") else "bleeding"
                collection = f"/api/v1/{kind}"
                if path == collection:
                    replacement = collection
                elif path.startswith(collection + "/"):
                    replacement = collection + "/{record}"
            if replacement is not None:
                redacted = list(args)
                redacted[2] = replacement
                record.args = tuple(redacted)
        return True


def install_history_access_log_redaction() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, HistoryAccessLogRedaction) for item in logger.filters):
        logger.addFilter(HistoryAccessLogRedaction())
