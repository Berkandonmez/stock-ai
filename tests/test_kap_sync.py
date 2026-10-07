"""Offline concurrency/deadline/logging regressions; no live KAP or DB."""
import ast
import asyncio
import io
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]


def load_classes(file, **dependencies):
    tree = ast.parse((ROOT / "services" / file).read_text(encoding="utf-8-sig"))
    namespace = {"asyncio": asyncio, "datetime": datetime,
                 "timedelta": timedelta, "timezone": timezone, **dependencies}
    body = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    exec(compile(ast.Module(body=body, type_ignores=[]), file, "exec"), namespace)
    return namespace


types = load_classes("stock_async_service.py")
Sync = types["StockSyncService"]
Busy = types["SyncInProgressError"]
Deadline = types["SyncDeadlineError"]


class RequestError(Exception):
    pass


class ReadTimeout(RequestError):
    pass


class HTTPStatusError(Exception):
    pass


class Client:
    def __init__(self, get):
        self.get = get

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def make_kap(get):
    httpx = SimpleNamespace(Timeout=lambda **kwargs: kwargs, Response=object,
                            RequestError=RequestError, HTTPStatusError=HTTPStatusError,
                            AsyncClient=lambda **kwargs: Client(get))
    service = load_classes("kap_service.py", httpx=httpx)["KapService"]()
    service.minimum_request_interval = 0
    service.maximum_attempt_count = 1
    return service


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.output = io.StringIO()
        capture = redirect_stdout(self.output)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    async def test_duplicate_symbol_does_not_start_second_work(self):
        service = Sync()
        entered, release = asyncio.Event(), asyncio.Event()

        async def work(symbol, stage):
            entered.set()
            await release.wait()
            return {"fetch_count": 1, "new_count": 0}

        service._sync_symbol = AsyncMock(side_effect=work)
        first = asyncio.create_task(service.sync_symbol(" vbtyz "))
        await entered.wait()
        try:
            with self.assertRaises(Busy):
                await service.sync_symbol("VBTYZ")
        finally:
            release.set()
            await first
        service._sync_symbol.assert_awaited_once()
        self.assertFalse(service._active_symbols)

    async def test_deadline_cancels_work_and_releases_symbol(self):
        service = Sync()
        service.TOTAL_TIMEOUT_SECONDS = 0.02
        cancelled = asyncio.Event()

        async def work(symbol, stage):
            stage["name"] = "kap_fetch"
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        service._sync_symbol = AsyncMock(side_effect=work)
        with self.assertRaisesRegex(Deadline, "kap_fetch"):
            await service.sync_symbol("VBTYZ")
        self.assertTrue(cancelled.is_set())
        self.assertFalse(service._active_symbols)

    async def test_network_error_type_preserved(self):
        service = Sync()
        service._sync_symbol = AsyncMock(side_effect=ReadTimeout(""))
        with self.assertRaises(ReadTimeout):
            await service.sync_symbol("VBTYZ")
        self.assertIn("ReadTimeout", self.output.getvalue())
        self.assertFalse(service._active_symbols)

    async def test_inner_timeout_not_total_deadline(self):
        service = Sync()
        service._sync_symbol = AsyncMock(side_effect=TimeoutError("DB timeout"))
        with self.assertRaises(TimeoutError) as caught:
            await service.sync_symbol("VBTYZ")
        self.assertNotIsInstance(caught.exception, Deadline)
        self.assertFalse(service._active_symbols)

    async def test_success_response_unchanged(self):
        service = Sync()
        expected = {"fetch_count": 2, "new_count": 1, "new_disclosures": []}
        service._sync_symbol = AsyncMock(return_value=expected)
        self.assertEqual(await service.sync_symbol("VBTYZ"), expected)

    async def test_request_error_logs_address_type_attempt_and_time(self):
        kap = make_kap(AsyncMock(side_effect=ReadTimeout("")))
        with self.assertRaises(ReadTimeout):
            await kap.get_with_retry("https://www.kap.org.tr/test", {"member": "test-member"})
        for expected in ("https://www.kap.org.tr/test", "test-member", "ReadTimeout", "elapsed_seconds=", "attempt=1/1"):
            self.assertIn(expected, self.output.getvalue())

    async def test_queue_wait_is_included_in_deadline(self):
        get = AsyncMock()
        kap = make_kap(get)
        await kap.request_lock.acquire()
        sync = Sync()
        sync.TOTAL_TIMEOUT_SECONDS = 0.02

        async def work(symbol, stage):
            stage["name"] = "kap_fetch"
            await kap.get_with_retry("https://www.kap.org.tr/test")

        sync._sync_symbol = AsyncMock(side_effect=work)
        try:
            with self.assertRaises(Deadline):
                await sync.sync_symbol("VBTYZ")
        finally:
            kap.request_lock.release()
        get.assert_not_awaited()
        self.assertIn("phase=queue", self.output.getvalue())
        self.assertFalse(sync._active_symbols)

    async def test_cancellation_releases_symbol(self):
        sync = Sync()
        entered = asyncio.Event()

        async def work(symbol, stage):
            entered.set()
            await asyncio.Event().wait()

        sync._sync_symbol = AsyncMock(side_effect=work)
        task = asyncio.create_task(sync.sync_symbol("VBTYZ"))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(sync._active_symbols)

    async def test_empty_symbol_rejected(self):
        sync = Sync()
        with self.assertRaises(ValueError):
            await sync.sync_symbol(" ")
        self.assertFalse(sync._active_symbols)


class EndpointTests(unittest.TestCase):
    def test_busy_and_deadline_status_codes(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8-sig"))
        function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "sync_stock_kaps")
        handlers = {node.type.id: node for node in ast.walk(function)
                    if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name)}
        for error, status in (("SyncInProgressError", 409), ("SyncDeadlineError", 504)):
            self.assertIn(status, [node.value for node in ast.walk(handlers[error]) if isinstance(node, ast.Constant)])


if __name__ == "__main__":
    unittest.main()
