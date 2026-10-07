from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User


class UserRepository:

    async def get_by_email(
            self,
            session: AsyncSession,
            email:str
    ):
        statement = select(User).where(
            User.email == email
        )

        result = await session.execute(statement)
        return result.scalar_one_or_none()

    async def create_user(
            self,
            session:AsyncSession,
            email: str
    ) -> User:

        user = User(
            email= email
        )

        session.add(user)

        await session.flush()

        return user


user_repository = UserRepository()

