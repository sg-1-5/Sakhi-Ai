"""Keep private history query strings out of Uvicorn access records."""

import logging


class HistoryAccessLogRedaction(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            target = args[2]
            if isinstance(target, str) and target.startswith("/api/v1/cycles?"):
                redacted = list(args)
                redacted[2] = "/api/v1/cycles"
                record.args = tuple(redacted)
        return True


def install_history_access_log_redaction() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, HistoryAccessLogRedaction) for item in logger.filters):
        logger.addFilter(HistoryAccessLogRedaction())
