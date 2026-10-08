"""Offline device-token ownership tests; no database or Firebase calls."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests.test_auth import load_offline_module

module = load_offline_module(
    "offline_device_service", "services/device_token_service.py",
    {"repositories.device_token_repository"},
    device_token_repository=SimpleNamespace(),
)


class DeviceTokenTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = SimpleNamespace(commit=AsyncMock())
        self.repo = SimpleNamespace(
            get_by_token=AsyncMock(return_value=None),
            create_token=AsyncMock(return_value=SimpleNamespace(id=9)),
            remove_owned_token=AsyncMock(return_value=True),
        )
        module.device_token_repository = self.repo
        self.service = module.DeviceTokenService()

    async def test_register_new(self):
        result = await self.service.register_token(self.session, 2, "device-token")
        self.assertTrue(result["registered"])
        self.session.commit.assert_awaited_once()

    async def test_same_owner_is_idempotent(self):
        self.repo.get_by_token.return_value = SimpleNamespace(id=9, user_id=2)
        result = await self.service.register_token(self.session, 2, "device-token")
        self.assertFalse(result["registered"])
        self.repo.create_token.assert_not_awaited()

    async def test_cannot_claim_another_users_device(self):
        self.repo.get_by_token.return_value = SimpleNamespace(id=9, user_id=3)
        with self.assertRaises(ValueError):
            await self.service.register_token(self.session, 2, "device-token")
        self.repo.create_token.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    async def test_unregister_passes_owner_and_token(self):
        result = await self.service.unregister_token(self.session, 2, "device-token")
        self.assertTrue(result["removed"])
        self.repo.remove_owned_token.assert_awaited_once_with(self.session, 2, "device-token")
        self.session.commit.assert_awaited_once()

    async def test_unregister_missing_is_idempotent(self):
        self.repo.remove_owned_token.return_value = False
        self.assertEqual(await self.service.unregister_token(self.session, 2, "device-token"), {"removed": False})
