"""Offline auth tests: real hashing/API validation, fake database, no push."""
import ast
import asyncio
import hashlib
import re
import secrets
import sys
import types
import unittest
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parents[1]


def load_offline_module(name, path, excluded_imports, **dependencies):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8-sig"))
    tree.body = [
        node for node in tree.body
        if not (isinstance(node, ast.ImportFrom)
                and node.module in excluded_imports)
    ]
    module = types.ModuleType(name)
    module.__dict__.update(dependencies)
    sys.modules[name] = module
    exec(compile(tree, str(path), "exec"), module.__dict__)
    return module


class FakeSession:
    def __init__(self):
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @asynccontextmanager
    async def begin(self):
        try:
            yield self
        except BaseException:
            self.rolled_back = True
            raise
        else:
            self.committed = True


initial_repository = SimpleNamespace()
service_module = load_offline_module(
    "offline_auth_service", "services/auth_service.py",
    {"database.connection", "repositories.auth_repository"},
    SessionLocal=FakeSession, auth_repository=initial_repository,
)


class AuthServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = service_module.AuthService()
        self.user = SimpleNamespace(
            id=2, email="person@example.com", is_active=True,
            password_hash=self.service.password_hash.hash("strong-passphrase-2026"),
        )
        self.repo = SimpleNamespace(
            lock_registration=AsyncMock(), find_users=AsyncMock(return_value=[]),
            create_user=AsyncMock(return_value=self.user),
            create_session=AsyncMock(), find_active_session=AsyncMock(),
            revoke_session=AsyncMock(),
        )
        self.sessions = []

        def factory():
            session = FakeSession()
            self.sessions.append(session)
            return session

        service_module.auth_repository = self.repo
        service_module.SessionLocal = factory

    async def test_real_argon2_password_verification(self):
        hashed = await self.service.hash_password("strong-passphrase-2026")
        self.assertTrue(hashed.startswith("$argon2id$"))
        self.assertTrue(await self.service.verify_password("strong-passphrase-2026", hashed))
        self.assertFalse(await self.service.verify_password("wrong-password", hashed))

    async def test_register_normalizes_email_and_stores_only_token_digest(self):
        result = await self.service.register(" PERSON@EXAMPLE.COM ", "strong-passphrase-2026")
        self.repo.find_users.assert_awaited_once_with(self.sessions[0], "person@example.com")
        self.repo.lock_registration.assert_awaited_once()
        token = result["access_token"]
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        args = self.repo.create_session.await_args.args
        self.assertEqual(args[1], 2)
        self.assertEqual(args[2], hashlib.sha256(token.encode("ascii")).hexdigest())
        self.assertNotEqual(args[2], token)
        self.assertEqual(args[3], result["expires_at"])
        self.assertEqual(args[3].tzinfo, timezone.utc)
        self.assertTrue(self.sessions[0].committed)

    async def test_existing_passwordless_user_cannot_be_claimed(self):
        self.user.password_hash = None
        self.repo.find_users.return_value = [self.user]
        with self.assertRaises(service_module.RegistrationConflict):
            await self.service.register(self.user.email, "strong-passphrase-2026")
        self.repo.create_user.assert_not_awaited()
        self.repo.create_session.assert_not_awaited()
        self.assertTrue(self.sessions[0].rolled_back)

    async def test_unique_conflict_rolls_back_without_session(self):
        self.repo.create_user.side_effect = IntegrityError("insert", {}, Exception("duplicate"))
        with self.assertRaises(service_module.RegistrationConflict):
            await self.service.register(self.user.email, "strong-passphrase-2026")
        self.repo.create_session.assert_not_awaited()
        self.assertTrue(self.sessions[0].rolled_back)

    async def test_failed_session_creation_rolls_back_registration(self):
        self.repo.create_session.side_effect = RuntimeError("write failed")
        with self.assertRaises(RuntimeError):
            await self.service.register(self.user.email, "strong-passphrase-2026")
        self.assertTrue(self.sessions[0].rolled_back)
        self.assertFalse(self.sessions[0].committed)

    async def test_registration_password_bounds(self):
        for password in ("short", "a" * 129):
            with self.assertRaises(ValueError):
                await self.service.register(self.user.email, password)
        self.repo.create_user.assert_not_awaited()

    async def test_login_success(self):
        self.repo.find_users.return_value = [self.user]
        result = await self.service.login("PERSON@EXAMPLE.COM", "strong-passphrase-2026")
        self.assertEqual(result["user"]["id"], 2)
        self.assertEqual(self.repo.find_users.await_count, 2)
        self.assertTrue(self.sessions[-1].committed)

    async def test_login_wrong_password(self):
        self.repo.find_users.return_value = [self.user]
        with self.assertRaises(service_module.InvalidCredentials):
            await self.service.login(self.user.email, "incorrect-password")
        self.repo.create_session.assert_not_awaited()

    async def test_missing_user_uses_dummy_hash(self):
        self.service.verify_password = AsyncMock(return_value=False)
        with self.assertRaises(service_module.InvalidCredentials):
            await self.service.login(self.user.email, "strong-passphrase-2026")
        self.service.verify_password.assert_awaited_once_with(
            "strong-passphrase-2026", self.service.dummy_hash
        )
        self.repo.create_session.assert_not_awaited()

    async def test_inactive_and_passwordless_and_duplicate_users_rejected(self):
        cases = [(False, self.user.password_hash, 1), (True, None, 1),
                 (True, self.user.password_hash, 2)]
        for active, hashed, count in cases:
            self.user.is_active, self.user.password_hash = active, hashed
            self.repo.find_users.return_value = [self.user] * count
            with self.assertRaises(service_module.InvalidCredentials):
                await self.service.login(self.user.email, "strong-passphrase-2026")
        self.repo.create_session.assert_not_awaited()

    async def test_login_rechecks_account_before_issuing(self):
        changed = SimpleNamespace(id=2, email=self.user.email, is_active=False,
                                  password_hash=self.user.password_hash)
        self.repo.find_users.side_effect = [[self.user], [changed]]
        with self.assertRaises(service_module.InvalidCredentials):
            await self.service.login(self.user.email, "strong-passphrase-2026")
        self.repo.create_session.assert_not_awaited()

    async def test_invalid_token_format_does_not_query_database(self):
        for token in ("", "a" * 42, "a" * 44, "ü" * 43, "a" * 42 + " "):
            with self.assertRaises(service_module.InvalidCredentials):
                await self.service.authenticate(token)
        self.repo.find_active_session.assert_not_awaited()

    async def test_unknown_or_expired_or_revoked_session_is_rejected(self):
        # Repository only returns active sessions; no row means rejection.
        self.repo.find_active_session.return_value = None
        with self.assertRaises(service_module.InvalidCredentials):
            await self.service.authenticate(secrets.token_urlsafe(32))

    async def test_authenticated_context_contains_verified_identity(self):
        self.repo.find_active_session.return_value = (
            5, 2, self.user.email, datetime.now(timezone.utc) + timedelta(days=1)
        )
        context = await self.service.authenticate(secrets.token_urlsafe(32))
        self.assertEqual((context.session_id, context.user_id), (5, 2))

    async def test_logout_revokes_only_current_user_session(self):
        context = service_module.AuthContext(5, 2, self.user.email)
        await self.service.logout(context)
        self.repo.revoke_session.assert_awaited_once_with(self.sessions[0], 5, 2)
        self.assertTrue(self.sessions[0].committed)


class AuthApiTests(unittest.TestCase):
    def setUp(self):
        self.context = service_module.AuthContext(5, 2, "person@example.com")
        self.service = SimpleNamespace(
            authenticate=AsyncMock(return_value=self.context),
            register=AsyncMock(return_value={"access_token": "opaque", "token_type": "bearer"}),
            login=AsyncMock(return_value={"access_token": "opaque", "token_type": "bearer"}),
            logout=AsyncMock(),
        )
        module = load_offline_module(
            "offline_auth_router", "routers/auth.py",
            {"services.auth_service", "database.connection",
             "repositories.request_limit_repository"},
            AuthContext=service_module.AuthContext,
            InvalidCredentials=service_module.InvalidCredentials,
            RegistrationConflict=service_module.RegistrationConflict,
            auth_service=self.service,
            SessionLocal=FakeSession,
            request_limit_repository=SimpleNamespace(
                consume=AsyncMock(return_value=0),
            ),
        )
        self.app = FastAPI()
        self.app.include_router(module.router)
        import fastapi
        import pydantic
        namespace = {
            "app": self.app, "Depends": fastapi.Depends,
            "HTTPException": fastapi.HTTPException, "Query": fastapi.Query,
            "BaseModel": pydantic.BaseModel, "require_user_owner": module.require_user_owner,
            "Field": pydantic.Field,
            "device_token_service": SimpleNamespace(
                register_token=AsyncMock(return_value={"registered": True}),
                unregister_token=AsyncMock(return_value={"removed": True}),
            ),
            "SessionLocal": FakeSession,
            "watchlist_service": SimpleNamespace(get_user_watchlist=AsyncMock(return_value=[])),
        }
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8-sig"))
        names = {"UserCreate", "WatchlistAdd", "DeviceTokenCreate", "create_user",
                 "add_to_watchlist", "get_watchlist", "remove_from_watchlist",
                 "register_device_token", "unregister_device_token", "get_notifications", "read_notification",
                 "test_notification"}
        selected = [node for node in tree.body if isinstance(
            node, (ast.ClassDef, ast.AsyncFunctionDef)
        ) and node.name in names]
        exec(compile(ast.Module(body=selected, type_ignores=[]), "main.py", "exec"), namespace)
        self.client = TestClient(self.app)
        self.headers = {"Authorization": "Bearer " + secrets.token_urlsafe(32)}

    def test_missing_authentication_on_all_six_user_routes(self):
        routes = [
            ("POST", "/users/2/watchlist", {"symbol": "ASELS"}),
            ("GET", "/users/2/watchlist", None),
            ("DELETE", "/users/2/watchlist/ASELS", None),
            ("POST", "/users/2/device-tokens", {"token": "offline-token"}),
            ("DELETE", "/users/2/device-tokens", {"token": "offline-token"}),
            ("GET", "/users/2/notifications", None),
            ("PATCH", "/users/2/notifications/1/read", None),
        ]
        for method, path, body in routes:
            with self.subTest(path=path, method=method):
                response = self.client.request(method, path, json=body)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_cross_user_access_on_all_six_routes(self):
        routes = [
            ("POST", "/users/1/watchlist", {"symbol": "ASELS"}),
            ("GET", "/users/1/watchlist", None),
            ("DELETE", "/users/1/watchlist/ASELS", None),
            ("POST", "/users/1/device-tokens", {"token": "offline-token"}),
            ("DELETE", "/users/1/device-tokens", {"token": "offline-token"}),
            ("GET", "/users/1/notifications", None),
            ("PATCH", "/users/1/notifications/1/read", None),
        ]
        for method, path, body in routes:
            with self.subTest(path=path, method=method):
                self.assertEqual(self.client.request(
                    method, path, json=body, headers=self.headers
                ).status_code, 403)

    def test_own_watchlist_is_allowed(self):
        response = self.client.get("/users/2/watchlist", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user_id"], 2)

    def test_owned_device_unregister_is_allowed(self):
        response = self.client.request("DELETE", "/users/2/device-tokens",
            json={"token": "offline-token"}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["removed"])

    def test_device_token_length_validation(self):
        for token in ("", "x" * 4097):
            self.assertEqual(self.client.post("/users/2/device-tokens",
                json={"token": token}, headers=self.headers).status_code, 422)

    def test_legacy_registration_and_push_test_are_closed(self):
        self.assertEqual(self.client.post("/users", json={
            "email": "person@example.com"
        }).status_code, 410)
        self.assertEqual(self.client.post("/test/notification/ASELS").status_code, 410)

    def test_register_validates_password_and_email_and_extra_fields(self):
        cases = [
            {"email": "person@example.com", "password": "short"},
            {"email": "invalid", "password": "strong-passphrase-2026"},
            {"email": "person@example.com", "password": "a" * 129},
            {"email": "person@example.com", "password": "strong-passphrase-2026", "user_id": 1},
        ]
        for body in cases:
            self.assertEqual(self.client.post("/auth/register", json=body).status_code, 422)
        self.service.register.assert_not_awaited()

    def test_register_and_login_do_not_cache_token_responses(self):
        for route, expected in (("register", 201), ("login", 200)):
            response = self.client.post("/auth/" + route, json={
                "email": "person@example.com", "password": "strong-passphrase-2026"
            })
            self.assertEqual(response.status_code, expected)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_login_failure_is_generic(self):
        self.service.login.side_effect = service_module.InvalidCredentials()
        response = self.client.post("/auth/login", json={
            "email": "person@example.com", "password": "wrong-password"
        })
        self.assertEqual(response.status_code, 401)

    def test_existing_registration_is_conflict(self):
        self.service.register.side_effect = service_module.RegistrationConflict()
        response = self.client.post("/auth/register", json={
            "email": "person@example.com", "password": "strong-passphrase-2026"
        })
        self.assertEqual(response.status_code, 409)

    def test_me_uses_verified_context(self):
        response = self.client.get("/auth/me", headers=self.headers)
        self.assertEqual(response.json(), {"id": 2, "email": "person@example.com"})

    def test_logout_requires_auth_and_calls_revoke(self):
        self.assertEqual(self.client.post("/auth/logout").status_code, 401)
        self.service.logout.assert_not_awaited()
        response = self.client.post("/auth/logout", headers=self.headers)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.service.logout.assert_awaited_once_with(self.context)

    def test_invalid_session_is_401(self):
        self.service.authenticate.side_effect = service_module.InvalidCredentials()
        self.assertEqual(self.client.get("/auth/me", headers=self.headers).status_code, 401)


class AuthRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_session_query_checks_revocation_expiry_and_active_user(self):
        from database.models import User, UserSession
        module = load_offline_module(
            "offline_auth_repository", "repositories/auth_repository.py",
            {"database.models"}, User=User, UserSession=UserSession,
        )
        result = SimpleNamespace(one_or_none=lambda: None)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))
        self.assertIsNone(await module.auth_repository.find_active_session(session, "digest"))
        sql = str(session.execute.await_args.args[0])
        self.assertIn("user_sessions.revoked_at IS NULL", sql)
        self.assertIn("user_sessions.expires_at > now()", sql)
        self.assertIn("users.is_active IS true", sql)

    async def test_registration_lock_is_bound_transaction_lock(self):
        from database.models import User, UserSession
        module = load_offline_module(
            "offline_auth_repository_lock", "repositories/auth_repository.py",
            {"database.models"}, User=User, UserSession=UserSession,
        )
        session = SimpleNamespace(execute=AsyncMock())
        await module.auth_repository.lock_registration(session, 42)
        statement, parameters = session.execute.await_args.args
        self.assertEqual(str(statement), "SELECT pg_advisory_xact_lock(:lock_key)")
        self.assertEqual(parameters, {"lock_key": 42})


if __name__ == "__main__":
    unittest.main()
