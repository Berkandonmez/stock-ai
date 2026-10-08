"""Browser cookie/CSRF tests with fake services; no live database or accounts."""
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient

from tests.test_auth import FakeSession, load_offline_module, service_module
from routers.web_session import WEB_SESSION_COOKIE


class WebSessionTests(unittest.TestCase):
    def setUp(self):
        self.token = secrets.token_urlsafe(32)
        self.expiry = datetime.now(timezone.utc) + timedelta(days=30)
        self.context = service_module.AuthContext(
            5, 2, "person@example.com", self.expiry
        )
        result = {"access_token": self.token, "token_type": "bearer",
                  "user": {"id": 2, "email": self.context.email},
                  "expires_at": self.expiry}
        self.service = SimpleNamespace(
            login=AsyncMock(return_value=result), register=AsyncMock(return_value=result),
            authenticate=AsyncMock(return_value=self.context), logout=AsyncMock(),
        )
        module = load_offline_module(
            "offline_web_auth", "routers/auth.py",
            {"database.connection", "services.auth_service", "repositories.request_limit_repository"},
            SessionLocal=FakeSession, auth_service=self.service,
            AuthContext=service_module.AuthContext,
            InvalidCredentials=service_module.InvalidCredentials,
            RegistrationConflict=service_module.RegistrationConflict,
            request_limit_repository=SimpleNamespace(consume=AsyncMock(return_value=0)),
        )
        app = FastAPI()
        app.include_router(module.router)

        @app.post("/private")
        async def private(context=Depends(module.require_auth)):
            return {"user_id": context.user_id}

        @app.get("/users/{user_id}")
        async def owner(context=Depends(module.require_user_owner)):
            return {"user_id": context.user_id}

        self.client = TestClient(app, base_url="https://localhost")
        self.headers = {"Origin": "http://localhost:8081", "X-Stock-Web": "1"}
        self.body = {"email": "person@example.com", "password": "strong-passphrase-2026"}

    def login(self):
        return self.client.post("/auth/web/login", json=self.body, headers=self.headers)

    def test_login_sets_persistent_secure_cookie_without_exposing_token(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("access_token", response.json())
        self.assertNotIn(self.token, response.text)
        cookie = response.headers["set-cookie"]
        for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=", "expires="):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain=", cookie)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_login_and_register_reject_missing_foreign_null_origin_and_missing_header(self):
        for endpoint in ("login", "register"):
            for headers in ({}, {"Origin": "https://evil.example", "X-Stock-Web": "1"},
                            {"Origin": "null", "X-Stock-Web": "1"},
                            {"Origin": "http://localhost:8081"}):
                with self.subTest(endpoint=endpoint, headers=headers):
                    self.assertEqual(self.client.post(
                        f"/auth/web/{endpoint}", json=self.body, headers=headers
                    ).status_code, 403)
        self.service.login.assert_not_awaited()
        self.service.register.assert_not_awaited()

    def test_registration_also_hides_token(self):
        response = self.client.post("/auth/web/register", json=self.body, headers=self.headers)
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("access_token", response.json())
        self.assertIn("HttpOnly", response.headers["set-cookie"])

    def test_cookie_restores_session_without_bearer_header(self):
        self.login()
        response = self.client.get("/auth/web/session")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["id"], 2)
        self.assertNotIn("access_token", response.json())
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.service.authenticate.assert_awaited_with(self.token)

    def test_cookie_mutations_require_csrf_checks_and_keep_owner_checks(self):
        self.login()
        self.assertEqual(self.client.post("/private").status_code, 403)
        self.assertEqual(self.client.post("/private", headers={
            **self.headers, "Origin": "https://evil.example"
        }).status_code, 403)
        self.assertEqual(self.client.post("/private", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/users/1").status_code, 403)
        self.assertEqual(self.client.get("/users/2").status_code, 200)

    def test_logout_revokes_session_and_expires_cookie(self):
        self.login()
        self.assertEqual(self.client.post("/auth/web/logout").status_code, 403)
        response = self.client.post("/auth/web/logout", headers=self.headers)
        self.assertEqual(response.status_code, 204)
        self.service.logout.assert_awaited_once_with(self.context)
        self.assertIn("Max-Age=0", response.headers["set-cookie"])
        self.assertNotIn(WEB_SESSION_COOKIE, self.client.cookies)

    def test_expired_cookie_is_rejected_and_can_be_cleared(self):
        self.login()
        self.service.authenticate.side_effect = service_module.InvalidCredentials()
        self.assertEqual(self.client.get("/auth/web/session").status_code, 401)
        response = self.client.post("/auth/web/logout", headers=self.headers)
        self.assertEqual(response.status_code, 204)
        self.assertIn("Max-Age=0", response.headers["set-cookie"])
        self.service.logout.assert_not_awaited()

    def test_native_bearer_login_remains_compatible(self):
        response = self.client.post("/auth/login", json=self.body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["access_token"], self.token)
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.client.post("/private", headers={
            "Authorization": "Bearer " + self.token
        }).status_code, 200)
