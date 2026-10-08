from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User, UserSession


class AuthRepository:
    async def lock_registration(self, session: AsyncSession, lock_key: int):
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": lock_key},
        )

    async def find_users(self, session: AsyncSession, email: str):
        result = await session.execute(
            select(User).where(func.lower(User.email) == email).limit(2)
        )
        return list(result.scalars())

    async def create_user(self, session: AsyncSession, email: str, password_hash: str):
        user = User(email=email, password_hash=password_hash, is_active=True)
        session.add(user)
        await session.flush()
        return user

    async def create_session(self, session: AsyncSession, user_id: int,
                             token_hash: str, expires_at):
        row = UserSession(
            user_id=user_id, token_hash=token_hash, expires_at=expires_at
        )
        session.add(row)
        await session.flush()
        return row

    async def find_active_session(self, session: AsyncSession, token_hash: str):
        result = await session.execute(
            select(UserSession.id, User.id, User.email, UserSession.expires_at)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.token_hash == token_hash,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > func.now(),
                User.is_active.is_(True),
            )
        )
        return result.one_or_none()

    async def revoke_session(self, session: AsyncSession, session_id: int,
                              user_id: int):
        await session.execute(
            update(UserSession)
            .where(
                UserSession.id == session_id,
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )


auth_repository = AuthRepository()
