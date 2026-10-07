import asyncio

import firebase_admin 

from firebase_admin import messaging


class FirebaseService:

    def __init__(self):

        self.app = self.initialize_app()

    def initialize_app(self):

        try:
            return firebase_admin.get_app()

        except ValueError:
            return firebase_admin.initialize_app()

    async def send_notification(
        self,
        token: str,
        title: str,
        body: str,
        symbol: str,
        disclosure_index: int | None = None
    ) -> str:

        data = {
            "type": "kap_disclosure",
            "symbol": symbol
        }

        if type(disclosure_index) is int and disclosure_index > 0:
            data["disclosure_index"] = str(disclosure_index)

        message = messaging.Message(
            notification=messaging.Notification(
                title=title,
                body=body
            ),
            data=data,
            token=token
        )

        response = await asyncio.to_thread(
            messaging.send,
            message,
            False,
            self.app
        )

        return response


firebase_service = FirebaseService()
