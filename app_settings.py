"""Shared startup settings; invalid production configuration fails closed."""
import os
import re
from urllib.parse import urlsplit


APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
if APP_ENV not in {"development", "production"}:
    raise RuntimeError("APP_ENV development veya production olmalı.")

IS_PRODUCTION = APP_ENV == "production"


def read_list(name: str) -> list[str]:
    return [value.strip() for value in os.getenv(name, "").split(",")
            if value.strip()]


def valid_hostname(value: str) -> bool:
    return len(value) <= 253 and all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
        for label in value.split(".")
    )


CORS_ORIGINS = read_list("CORS_ORIGINS")
ALLOWED_HOSTS = read_list("ALLOWED_HOSTS")

if IS_PRODUCTION:
    if not CORS_ORIGINS or not ALLOWED_HOSTS:
        raise RuntimeError("Yayında CORS_ORIGINS ve ALLOWED_HOSTS zorunlu.")

    for origin in CORS_ORIGINS:
        try:
            parsed = urlsplit(origin)
            port = parsed.port
            valid = (
                parsed.scheme == "https"
                and bool(parsed.hostname)
                and valid_hostname(parsed.hostname)
                and not parsed.username
                and not parsed.password
                and not parsed.path
                and not parsed.query
                and not parsed.fragment
                and not any(char.isspace() for char in origin)
                and not any(char in origin for char in "*\\?#")
                and parsed.netloc == parsed.hostname + (
                    f":{port}" if port is not None else ""
                )
                and (port is None or 1 <= port <= 65535)
            )
        except ValueError:
            valid = False
        if not valid:
            raise RuntimeError(
                "CORS_ORIGINS geçerli HTTPS origin içermeli; sonunda / olmamalı."
            )

    if not all(valid_hostname(host) for host in ALLOWED_HOSTS):
        raise RuntimeError("ALLOWED_HOSTS yalnızca açık alan adlarını içermeli.")
else:
    CORS_ORIGINS = CORS_ORIGINS or [
        "http://localhost:8081",
        "http://127.0.0.1:8081",
    ]


def read_interval(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise RuntimeError(f"{name} tam sayı olmalı.") from None

    if not 1 <= value <= 86400:
        raise RuntimeError(f"{name} 1–86400 saniye arasında olmalı.")

    return value


KAP_MONITOR_INTERVAL_SECONDS = read_interval(
    "KAP_MONITOR_INTERVAL_SECONDS", 300
)

PUSH_QUEUE_IDLE_SECONDS = read_interval(
    "PUSH_QUEUE_IDLE_SECONDS", 5
)
