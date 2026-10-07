"""Offline recent KAP query tests; no KAP, database or push requests."""
import ast
import asyncio
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = datetime(2026, 10, 6, 12, tzinfo=timezone.utc)


def load(file, **dependencies):
    tree = ast.parse((ROOT / "services" / file).read_text(encoding="utf-8-sig"))
    env = {"asyncio": asyncio, "json": json, "re": re, "datetime": datetime,
           "timedelta": timedelta, "timezone": timezone,
           "httpx": SimpleNamespace(Response=object), **dependencies}
    exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n, ast.ClassDef)],
                            type_ignores=[]), file, "exec"), env)
    return env


classes = load("kap_service.py")
Kap, DataError = classes["KapService"], classes["KapDataError"]


def row(index=1, **changes):
    return {"disclosureIndex": index, "publishDate": "06.10.2026 09:15:33",
            "stockCodes": "ABC", "relatedStocks": None, "kapTitle": "Company",
            "subject": "Contract", "summary": "Summary", **changes}


def service(rows, symbols=frozenset({"ABC"})):
    kap = Kap.__new__(Kap)
    kap.base_url = "https://www.kap.org.tr"
    kap.resolve_member_oid = AsyncMock(return_value="dynamic-oid")
    kap.get_company_symbols = AsyncMock(return_value=symbols)
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: rows)
    kap.get_with_retry = AsyncMock(return_value=response)
    return kap


class RecentTests(unittest.IsolatedAsyncioTestCase):
    async def test_thirty_days_and_mapping(self):
        kap = service([row()])
        items = await kap.get_recent_disclosures(" abc ", "member", REFERENCE)
        body = kap.get_with_retry.await_args.kwargs["json_body"]
        self.assertEqual((body["fromDate"], body["toDate"]), ("2026-09-07", "2026-10-06"))
        self.assertEqual(body["mkkMemberOidList"], ["dynamic-oid"])
        self.assertEqual((items[0]["source_type"], items[0]["title"]), ("company", "Contract"))

    async def test_midnight_and_year_boundary(self):
        for now, start, end in [
            (datetime(2026, 10, 6, 21, 1, tzinfo=timezone.utc), "2026-09-08", "2026-10-07"),
            (datetime(2026, 1, 1, 12, tzinfo=timezone.utc), "2025-12-03", "2026-01-01")
        ]:
            kap = service([])
            await kap.get_recent_disclosures("ABC", "member", now)
            body = kap.get_with_retry.await_args.kwargs["json_body"]
            self.assertEqual((body["fromDate"], body["toDate"]), (start, end))

    async def test_empty_result_is_valid(self):
        self.assertEqual(await service([]).get_recent_disclosures("ABC", "member", REFERENCE), [])

    async def test_invalid_inputs_before_network(self):
        kap = service([])
        for symbol, now in [(" ", REFERENCE), ("ABC", datetime(2026, 10, 6))]:
            with self.assertRaises(ValueError):
                await kap.get_recent_disclosures(symbol, "member", now)
        kap.get_with_retry.assert_not_awaited()

    async def test_malformed_responses(self):
        for rows in [{"error": "test"}, [None], [row(True)], [row(0)], [row("bad")],
                     [row(publishDate=None)], [row(stockCodes=12)], [row(relatedStocks=[None])]]:
            with self.subTest(rows=rows), self.assertRaises(DataError):
                await service(rows).get_recent_disclosures("ABC", "member", REFERENCE)

    async def test_invalid_json(self):
        kap = service([])
        kap.get_with_retry.return_value.json = lambda: (_ for _ in ()).throw(ValueError())
        with self.assertRaises(DataError):
            await kap.get_recent_disclosures("ABC", "member", REFERENCE)

    async def test_inclusive_range_and_reject_outside(self):
        rows = [row(1, publishDate="07.09.2026 00:00:00"), row(2, publishDate="06.10.2026 23:59:59")]
        self.assertEqual(len(await service(rows).get_recent_disclosures("ABC", "member", REFERENCE)), 2)
        for date in ["06.09.2026 23:59:59", "07.10.2026 00:00:00"]:
            with self.assertRaises(DataError):
                await service([row(publishDate=date)]).get_recent_disclosures("ABC", "member", REFERENCE)

    async def test_dynamic_alias_related_and_deduplication(self):
        rows = [row("1", stockCodes="ALIAS"), row(2, stockCodes=None, relatedStocks=["ABC, OTHER"]),
                row(3, stockCodes="OTHER"), row(2)]
        items = await service(rows, frozenset({"ABC", "ALIAS"})).get_recent_disclosures("ABC", "member", REFERENCE)
        self.assertEqual([i["disclosure_index"] for i in items], [1, 2])
        self.assertEqual([i["source_type"] for i in items], ["company", "company"])


class Context:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_sync_uses_recent_query_and_preserves_save(self):
        kap = SimpleNamespace(get_recent_disclosures=AsyncMock(return_value=[]))
        stock = SimpleNamespace(company=SimpleNamespace(kap_member_id="dynamic-member"))
        repo = SimpleNamespace(get_by_symbol=AsyncMock(return_value=stock))
        saved = {"new_count": 0, "new_disclosures": [], "notification_created_count": 0,
                 "notification_tracking_status": "active", "push_queued_count": 0}
        saver = SimpleNamespace(save_disclosures=AsyncMock(return_value=saved))
        Sync = load("stock_async_service.py", SessionLocal=Context, stock_repository=repo,
                    kap_service=kap, disclosure_service=saver)["StockSyncService"]
        result = await Sync()._sync_symbol("ABC", {"name": "test"})
        self.assertEqual(kap.get_recent_disclosures.await_args.kwargs["reference_time"],
                         saver.save_disclosures.await_args.kwargs["sync_started_at"])
        self.assertEqual(result["fetch_count"], 0)
        saver.save_disclosures.assert_awaited_once()

    async def test_post_uses_shared_transport(self):
        get, post = AsyncMock(), AsyncMock(return_value=SimpleNamespace(status_code=200))

        class Client(Context):
            async def get(self, *args, **kwargs):
                return await get(*args, **kwargs)

            async def post(self, *args, **kwargs):
                return await post(*args, **kwargs)

        httpx = SimpleNamespace(Response=object, AsyncClient=lambda **kwargs: Client())
        ActualKap = load("kap_service.py", httpx=httpx)["KapService"]
        kap = ActualKap.__new__(ActualKap)
        kap.request_lock = asyncio.Lock()
        kap.minimum_request_interval = kap.last_request_time = 0
        kap.maximum_attempt_count = 1
        kap.timeout, kap.headers = None, {}
        with redirect_stdout(io.StringIO()):
            await kap.get_with_retry("https://test.invalid/query", json_body={"fromDate": "2026-09-07"})
        get.assert_not_awaited()
        self.assertEqual(post.await_args.kwargs["json"], {"fromDate": "2026-09-07"})


if __name__ == "__main__":
    unittest.main()
