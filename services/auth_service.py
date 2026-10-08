import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError

from database.connection import SessionLocal
from repositories.auth_repository import auth_repository


class InvalidCredentials(Exception):
    pass


class RegistrationConflict(Exception):
    pass


@dataclass(frozen=True)
class AuthContext:
    session_id: int
    user_id: int
    email: str
    expires_at: datetime | None = None


class AuthService:
    SESSION_LIFETIME = timedelta(days=30)

    def __init__(self):
        self.password_hash = PasswordHash.recommended()
        self.password_workers = asyncio.Semaphore(4)
        # Unknown emails still perform password verification.
        self.dummy_hash = self.password_hash.hash(secrets.token_urlsafe(32))

    async def hash_password(self, password: str):
        async with self.password_workers:
            return await asyncio.to_thread(self.password_hash.hash, password)

    async def verify_password(self, password: str, stored_hash: str):
        async with self.password_workers:
            return await asyncio.to_thread(
                self.password_hash.verify, password, stored_hash
            )

    @staticmethod
    def token_hash(token: str):
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    async def issue_session(self, session, user):
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + self.SESSION_LIFETIME
        await auth_repository.create_session(
            session, user.id, self.token_hash(token), expires_at
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_at": expires_at,
            "user": {"id": user.id, "email": user.email},
        }

    async def register(self, email: str, password: str):
        email = email.strip().lower()
        if not 12 <= len(password) <= 128:
            raise ValueError("Şifre 12–128 karakter olmalı.")
        hashed = await self.hash_password(password)
        lock_key = int.from_bytes(
            hashlib.sha256(email.encode("utf-8")).digest()[:8],
            "big", signed=True,
        )
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    # Serialize registrations for the normalized email.
                    await auth_repository.lock_registration(session, lock_key)
                    if await auth_repository.find_users(session, email):
                        raise RegistrationConflict()
                    user = await auth_repository.create_user(session, email, hashed)
                    result = await self.issue_session(session, user)
            return result
        except IntegrityError as error:
            raise RegistrationConflict() from error

    async def login(self, email: str, password: str):
        email = email.strip().lower()
        if not 1 <= len(password) <= 128:
            raise InvalidCredentials()
        async with SessionLocal() as session:
            users = await auth_repository.find_users(session, email)
        user = users[0] if len(users) == 1 else None
        eligible = bool(user and user.is_active and user.password_hash)
        stored_hash = user.password_hash if eligible else self.dummy_hash
        valid = await self.verify_password(password, stored_hash)
        if not eligible or not valid:
            raise InvalidCredentials()
        async with SessionLocal() as session:
            async with session.begin():
                # Re-check after password verification, before issuing a session.
                users = await auth_repository.find_users(session, email)
                if len(users) != 1:
                    raise InvalidCredentials()
                current = users[0]
                if (not current.is_active or current.id != user.id
                        or current.password_hash != stored_hash):
                    raise InvalidCredentials()
                result = await self.issue_session(session, current)
        return result

    async def authenticate(self, token: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise InvalidCredentials()
        async with SessionLocal() as session:
            row = await auth_repository.find_active_session(
                session, self.token_hash(token)
            )
        if row is None:
            raise InvalidCredentials()
        session_id, user_id, email, expires_at = row
        return AuthContext(
            session_id=session_id, user_id=user_id, email=email,
            expires_at=expires_at,
        )

    async def logout(self, context: AuthContext):
        async with SessionLocal() as session:
            async with session.begin():
                await auth_repository.revoke_session(
                    session, context.session_id, context.user_id
                )


auth_service = AuthService()
