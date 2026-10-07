import os
import ssl
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
)
from sqlalchemy.pool import NullPool


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL bulunamadı.")

database_url = make_url(DATABASE_URL)

if database_url.drivername == "postgresql":
    database_url = database_url.set(
        drivername="postgresql+asyncpg"
    )

is_neon = bool(
    database_url.host
    and database_url.host.endswith(".neon.tech")
)

engine_options = {"echo": False}

if is_neon:
    # asyncpg bağlantısında TLS ayrı yapılandırılır.
    database_url = database_url.set(
        query={
            key: value
            for key, value in database_url.query.items()
            if key not in {"sslmode", "channel_binding"}
        }
    )

    engine_options.update(
        poolclass=NullPool,
        connect_args={
            "ssl": ssl.create_default_context(),
            "timeout": 15,
        },
    )

engine = create_async_engine(
    database_url,
    **engine_options,
)

SessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
)


