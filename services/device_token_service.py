from sqlalchemy.ext.asyncio import AsyncSession

from repositories.device_token_repository import device_token_repository


class DeviceTokenService:
    async def register_token(
            self,
            session: AsyncSession,
            user_id: int,
            token: str
    ):
        existing_token = await device_token_repository.get_by_token(
            session=session,
            token=token
        )

        if existing_token is not None:
            if existing_token.user_id != user_id:
                raise ValueError("Cihaz kaydı başka hesaba bağlı. Bildirim kaydını yenile.")
            return{
                "registered": False,
                "token_id" : existing_token.id
            }

        device_token = await device_token_repository.create_token(
            session=session,
            user_id=user_id,
            token=token
        )

        await session.commit()

        return{
            "registered": True,
            "token_id": device_token.id
        }

    async def unregister_token(self, session: AsyncSession,
                               user_id: int, token: str):
        removed = await device_token_repository.remove_owned_token(
            session, user_id, token
        )
        await session.commit()
        return {"removed": removed}


device_token_service = DeviceTokenService()
