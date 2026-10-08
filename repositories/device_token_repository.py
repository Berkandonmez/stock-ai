from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import DeviceToken



class DeviceTokenRepository:
    async def remove_owned_token(self, session: AsyncSession,
                                 user_id: int, token: str) -> bool:
        result = await session.execute(
            delete(DeviceToken).where(
                DeviceToken.user_id == user_id,
                DeviceToken.token == token,
            ).returning(DeviceToken.id)
        )
        return result.scalar_one_or_none() is not None

    async def delete_invalid_token(
        self,
        session: AsyncSession,
        token_id: int,
        user_id: int,
        expected_token: str
    ) -> bool:
        # Do not delete a registration that changed while Firebase was called.
        result = await session.execute(
            delete(DeviceToken)
            .where(
                DeviceToken.id == token_id,
                DeviceToken.user_id == user_id,
                DeviceToken.token == expected_token
            )
            .returning(DeviceToken.id)
        )
        return result.scalar_one_or_none() is not None

    async def get_by_token(
            self,
            session: AsyncSession,
            token: str
    ):
        statement = select(DeviceToken).where(
            DeviceToken.token == token
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none()

    async def create_token(
            self,
            session:AsyncSession,
            user_id:int,
            token:str
    )->DeviceToken:

        device_token = DeviceToken(
            user_id = user_id,
            token=token
        )

        session.add(device_token)

        await session.flush()

        return device_token

    async def get_tokens_by_user_ids(
            self,
            session:AsyncSession,
            user_ids: list[int]
    ):
        statement= select(DeviceToken).where(
            DeviceToken.user_id.in_(user_ids)
        )

        result = await session.execute(statement)

        return result.scalars().all()

    

device_token_repository = DeviceTokenRepository()
