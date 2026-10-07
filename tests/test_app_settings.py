"""Offline production configuration and middleware checks, no DB or workers."""
import ast
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def settings(**env):
    with patch.dict(os.environ, env, clear=True):
        return runpy.run_path(str(ROOT / "app_settings.py"))


def production(**overrides):
    env = dict(APP_ENV="production", CORS_ORIGINS="https://app.example.com",
               ALLOWED_HOSTS="api.example.com")
    env.update(overrides)
    return settings(**env)


def app_from_main(config):
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8-sig"))
    start = next(i for i, node in enumerate(tree.body)
                 if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "app"
                         for t in node.targets))
    end = next(i for i in range(start, len(tree.body))
               if isinstance(tree.body[i], ast.ClassDef))
    nodes = [node for node in tree.body[start:end]
             if not (isinstance(node, ast.Expr)
                     and isinstance(node.value, ast.Call)
                     and isinstance(node.value.func, ast.Attribute)
                     and node.value.func.attr == "include_router")]
    namespace = dict(config, FastAPI=FastAPI, CORSMiddleware=CORSMiddleware,
                     TrustedHostMiddleware=TrustedHostMiddleware, lifespan=None)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "main-settings", "exec"),
         namespace)
    app = namespace["app"]

    @app.get("/probe")
    def probe():
        return {"ok": True}

    return app


class AppSettingsTests(unittest.TestCase):
    def test_background_interval_defaults(self):
        config = settings()
        self.assertEqual(config["KAP_MONITOR_INTERVAL_SECONDS"], 300)
        self.assertEqual(config["PUSH_QUEUE_IDLE_SECONDS"], 5)

    def test_background_interval_overrides(self):
        config = production(KAP_MONITOR_INTERVAL_SECONDS="900",
                            PUSH_QUEUE_IDLE_SECONDS="900")
        self.assertEqual(config["KAP_MONITOR_INTERVAL_SECONDS"], 900)
        self.assertEqual(config["PUSH_QUEUE_IDLE_SECONDS"], 900)

    def test_invalid_background_intervals_rejected(self):
        for name in ("KAP_MONITOR_INTERVAL_SECONDS", "PUSH_QUEUE_IDLE_SECONDS"):
            for value in ("", "abc", "1.5", "0", "-1", "86401"):
                with self.subTest(name=name, value=value), self.assertRaises(RuntimeError):
                    settings(**{name: value})
            for value in ("1", "86400"):
                with self.subTest(name=name, value=value):
                    self.assertEqual(settings(**{name: value})[name], int(value))

    def test_development_defaults(self):
        config = settings()
        self.assertFalse(config["IS_PRODUCTION"])
        self.assertIn("http://localhost:8081", config["CORS_ORIGINS"])
        client = TestClient(app_from_main(config))
        self.assertEqual(client.get("/docs").status_code, 200)
        self.assertEqual(client.get("/probe", headers={"host": "192.168.1.10"})
                         .status_code, 200)

    def test_production_requires_explicit_settings(self):
        for overrides in ({"CORS_ORIGINS": ""}, {"ALLOWED_HOSTS": ""}):
            with self.subTest(overrides=overrides), self.assertRaises(RuntimeError):
                production(**overrides)
        with self.assertRaises(RuntimeError):
            settings(APP_ENV="prodution")

    def test_invalid_origins_rejected(self):
        for origin in ["*", "http://app.example.com", "https://*.example.com",
                       "https://app.example.com/", "https://user@app.example.com",
                       "https://app.example.com?", "https://app.example.com#",
                       "https://app.example.com:bad", "https://app.example.com:0",
                       "https://app.example.com:65536", "https://app.example.com:",
                       "https://app.exa mple.com", "https://app.example.com\\evil",
                       "https://app..example.com"]:
            with self.subTest(origin=origin), self.assertRaises(RuntimeError):
                production(CORS_ORIGINS=origin)

    def test_invalid_hosts_rejected(self):
        for host in ["*", "*.example.com", "https://api.example.com",
                     "api.example.com/path", "api.example.com:443",
                     "api..example.com", "-api.example.com", "api example.com"]:
            with self.subTest(host=host), self.assertRaises(RuntimeError):
                production(ALLOWED_HOSTS=host)

    def test_multiple_origins_and_hosts(self):
        config = production(CORS_ORIGINS="https://app.example.com, https://other.example.com:8443",
                            ALLOWED_HOSTS="api.example.com,other.example.com")
        self.assertEqual(len(config["CORS_ORIGINS"]), 2)
        self.assertEqual(len(config["ALLOWED_HOSTS"]), 2)

    def test_production_middleware_and_docs(self):
        client = TestClient(app_from_main(production()), base_url="https://api.example.com")
        for path in ["/docs", "/redoc", "/openapi.json"]:
            self.assertEqual(client.get(path).status_code, 404)
        self.assertEqual(client.get("/probe").status_code, 200)
        self.assertEqual(client.get("/probe", headers={"host": "evil.example.com"})
                         .status_code, 400)
        allowed = client.options("/probe", headers={
            "origin": "https://app.example.com", "access-control-request-method": "POST",
            "access-control-request-headers": "authorization,content-type"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers["access-control-allow-origin"], "https://app.example.com")
        denied = client.options("/probe", headers={
            "origin": "https://evil.example.com", "access-control-request-method": "POST"})
        self.assertEqual(denied.status_code, 400)
        self.assertNotIn("access-control-allow-origin", denied.headers)
        self.assertNotIn("access-control-allow-origin", client.get("/probe", headers={
            "origin": "https://evil.example.com"}).headers)
