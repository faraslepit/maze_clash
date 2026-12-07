import logging
import re
from typing import Any

import structlog

SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "password_confirm",
        "pwd",
        "token",
        "access_token",
        "jwt",
        "secret",
        "jwt_secret_key",
        "authorization",
    }
)

_TOKEN_QUERY_RE = re.compile(r"([?&])token=[^&\s\"']+", re.IGNORECASE)


def _scrub_string(text: str) -> str:
    if "token=" in text.lower():
        return _TOKEN_QUERY_RE.sub(r"\1redacted=***", text)
    return text


def _scrub_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("***" if str(k).lower() in SENSITIVE_KEYS else _scrub_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def mask_sensitive_data(
    logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Mask sensitive fields (passwords, tokens, secrets) before log serialization."""
    return _scrub_value(event_dict)


class RedactTokenFilter(logging.Filter):
    """Drop /ws access logs containing query strings and redact token= in stdlib logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except (TypeError, ValueError):
            rendered = str(record.msg)

        if record.name == "uvicorn.access" and ("/ws" in rendered or "?token=" in rendered.lower()):
            return False

        if _TOKEN_QUERY_RE.search(rendered):
            record.msg = _TOKEN_QUERY_RE.sub(r"\1redacted=***", rendered)
            record.args = ()
        return True


_TOKEN_FILTER = RedactTokenFilter()


def _attach_token_filter(target_logger: logging.Logger) -> None:
    if _TOKEN_FILTER not in target_logger.filters:
        target_logger.addFilter(_TOKEN_FILTER)


def configure_logging(log_level: str = "INFO") -> None:
    """Configure structlog JSON logging with sensitive-field masking and WS token filtering."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(message)s")

    for logger_name in ("", "uvicorn", "uvicorn.access", "uvicorn.error"):
        _attach_token_filter(logging.getLogger(logger_name))

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            mask_sensitive_data,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
