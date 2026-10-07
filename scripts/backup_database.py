"""Create a private local PostgreSQL archive; never restore into the live DB."""
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs
from uuid import uuid4

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(r"C:\Program Files\PostgreSQL\17\bin")
BACKUPS = Path.home() / "Documents" / "stock-ai-backups"


def main():
    raw_url = os.getenv("DATABASE_URL") or dotenv_values(
        ROOT / ".env"
    ).get("DATABASE_URL")
    if not raw_url:
        raise RuntimeError("DATABASE_URL bulunamadı.")
    try:
        url = urlsplit(raw_url.replace("postgresql+asyncpg://", "postgresql://", 1))
        port = url.port or 5432
        query = parse_qs(url.query, keep_blank_values=True)
    except ValueError:
        raise RuntimeError("Veritabanı bağlantı biçimi desteklenmiyor.") from None
    if (url.scheme != "postgresql" or not url.hostname or not url.username
            or not url.path.lstrip("/") or url.fragment):
        raise RuntimeError("Veritabanı bağlantı biçimi desteklenmiyor.")
    if set(query) - {"sslmode"}:
        raise RuntimeError("Ek bağlantı ayarları ayrıca incelenmeli.")
    if "sslmode" in query and (
        len(query["sslmode"]) != 1 or query["sslmode"][0] not in {
            "disable", "allow", "prefer", "require", "verify-ca", "verify-full"
        }
    ):
        raise RuntimeError("SSL bağlantı ayarı geçersiz.")
    env = os.environ.copy()
    env.update(
        PGHOST=url.hostname,
        PGPORT=str(port),
        PGUSER=unquote(url.username),
        PGPASSWORD=unquote(url.password or ""),
        PGDATABASE=unquote(url.path.lstrip("/")),
        PGCONNECT_TIMEOUT="10",
    )
    if "sslmode" in query:
        env["PGSSLMODE"] = query["sslmode"][0]
    for executable in ("pg_dump.exe", "pg_restore.exe"):
        if not (TOOLS / executable).is_file():
            raise RuntimeError("PostgreSQL yedekleme araçları bulunamadı.")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = BACKUPS / f"stock-ai-{stamp}-{uuid4().hex[:8]}.dump"
    partial = target.with_suffix(".partial")
    with partial.open("xb") as output:
        result = subprocess.run(
            [
                str(TOOLS / "pg_dump.exe"), "--no-password", "--format=custom",
                "--no-owner", "--no-privileges", "--lock-wait-timeout=10s",
            ],
            env=env, stdout=output, stderr=subprocess.PIPE,
        )
    if result.returncode:
        raise RuntimeError(
            "Yedekleme başarısız. .partial dosyası geçerli yedek değildir."
        )
    check = subprocess.run(
        [str(TOOLS / "pg_restore.exe"), "--list", str(partial)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    if check.returncode:
        raise RuntimeError("Yedek arşivi okunamadı; dosya .partial kaldı.")
    partial.rename(target)
    print(f"Yedek oluşturuldu: {target}")


if __name__ == "__main__":
    main()
