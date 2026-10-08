"""KAP -> follower history -> durable queue -> Firebase contract, all offline.

No live KAP requests, Neon writes, credentials or real-device messages.
"""
import asyncio
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert
from database.models import DeviceToken, Disclosure, PushDelivery, Stock, User, Watchlist

from tests.test_kap_sync import load_classes


class Session:
    active = 0

    def __init__(self):
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def __aenter__(self):
        Session.active += 1
        return self

    async def __aexit__(self, *args):
        Session.active -= 1

    @asynccontextmanager
    async def begin(self):
        yield self


class UnregisteredError(Exception):
    pass


class UnavailableError(Exception):
    pass


class InternalError(Exception):
    pass


class DeadlineExceededError(Exception):
    pass


class ResourceExhaustedError(Exception):
    pass


def make_sender(repo=None, firebase=None):
    repo = repo or SimpleNamespace(claim=AsyncMock(return_value=[]),
        get_payload=AsyncMock(), finish=AsyncMock(return_value=True))
    firebase = firebase or SimpleNamespace(send_notification=AsyncMock(return_value="test-message-id"))
    namespace = load_classes("notification_service.py",
        SessionLocal=Session, PUSH_QUEUE_IDLE_SECONDS=0.02,
        push_delivery_repository=repo, firebase_service=firebase,
        messaging=SimpleNamespace(UnregisteredError=UnregisteredError),
        firebase_errors=SimpleNamespace(UnavailableError=UnavailableError,
            InternalError=InternalError, DeadlineExceededError=DeadlineExceededError,
            ResourceExhaustedError=ResourceExhaustedError),
    )
    return namespace["NotificationService"](), repo, firebase


class SaveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.stock = SimpleNamespace(id=1, notification_tracking_started_at=self.now - timedelta(hours=1))
        self.rows = {}
        self.links = set()

        async def create(**values):
            row = SimpleNamespace(id=len(self.rows) + 1, **values)
            self.rows[values["disclosure_index"]] = row
            return row

        async def update(**values):
            row = values.pop("disclosure")
            for key, value in values.items():
                setattr(row, key, value)
            return row

        async def link(**values):
            self.links.add((values["disclosure_id"], values["stock_id"]))

        self.disclosures = SimpleNamespace(
            get_company_by_symbol=AsyncMock(return_value=SimpleNamespace(id=5)),
            get_stock_by_symbol=AsyncMock(return_value=self.stock),
            get_disclosure_by_index=AsyncMock(side_effect=lambda **k: self.rows.get(k["disclosure_index"])),
            create_disclosure=AsyncMock(side_effect=create),
            update_disclosure_metadata=AsyncMock(side_effect=update),
            get_disclosure_stock_link=AsyncMock(side_effect=lambda **k:
                SimpleNamespace(source_type="company") if (k["disclosure_id"], k["stock_id"]) in self.links else None),
            create_disclosure_stock_link=AsyncMock(side_effect=link),
        )
        self.history = SimpleNamespace(
            get_tracking_stock=AsyncMock(return_value=self.stock),
            create_for_followers=AsyncMock(return_value=[2, 3]),
        )
        self.queue = SimpleNamespace(enqueue=AsyncMock(return_value=3))
        self.sender = SimpleNamespace(wake_delivery_queue=Mock())
        namespace = load_classes("disclosure_service.py", AsyncSession=object,
            disclosure_repository=self.disclosures, notification_repository=self.history,
            push_delivery_repository=self.queue, notification_service=self.sender)
        self.saver = namespace["DisclosureService"]()
        self.session = Session()

    def item(self, index=123, source="company", hours_ago=0):
        published = self.now - timedelta(hours=hours_ago)
        return {"disclosure_index": index, "publish_date":
            published.astimezone(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M:%S"),
            "stock_code": "ASELS", "title": "Yeni sözleşme", "summary": "Şirket yeni sözleşme imzaladı.",
            "source_type": source, "company_title": "Test company"}

    async def save(self, items):
        return await self.saver.save_disclosures(self.session, "ASELS", "test-member",
            items, sync_checked_at=self.now, sync_started_at=self.now)

    async def test_new_kap_creates_follower_history_and_all_device_jobs(self):
        def wake():
            self.session.commit.assert_awaited_once()
        self.sender.wake_delivery_queue.side_effect = wake
        result = await self.save([self.item()])
        self.assertEqual(result["notification_created_count"], 2)
        self.assertEqual(result["push_queued_count"], 3)  # two devices + another follower
        self.assertEqual(self.queue.enqueue.await_args.kwargs["recipient_user_ids"], [2, 3])
        self.assertGreater(self.queue.enqueue.await_args.kwargs["expires_at"], self.now)
        self.sender.wake_delivery_queue.assert_called_once()

    async def test_repeated_scan_does_not_notify_twice(self):
        await self.save([self.item()])
        self.history.create_for_followers.reset_mock()
        self.queue.enqueue.reset_mock()
        self.sender.wake_delivery_queue.reset_mock()
        result = await self.save([self.item()])
        self.assertEqual(result["new_count"], 0)
        self.history.create_for_followers.assert_not_awaited()
        self.queue.enqueue.assert_not_awaited()
        self.sender.wake_delivery_queue.assert_not_called()

    async def test_all_source_categories_are_included(self):
        result = await self.save([self.item(123), self.item(124, source="market")])
        self.assertEqual(result["notification_created_count"], 4)
        self.assertEqual(self.queue.enqueue.await_count, 2)

    async def test_first_scan_is_baseline_not_historical_spam(self):
        self.stock.notification_tracking_started_at = None
        result = await self.save([self.item()])
        self.assertEqual(result["notification_tracking_status"], "baseline_initialized")
        self.history.create_for_followers.assert_not_awaited()
        self.queue.enqueue.assert_not_awaited()

    async def test_pre_baseline_kap_does_not_notify(self):
        await self.save([self.item(hours_ago=2)])
        self.history.create_for_followers.assert_not_awaited()
        self.queue.enqueue.assert_not_awaited()

    async def test_expired_kap_history_is_saved_without_late_push(self):
        self.stock.notification_tracking_started_at = self.now - timedelta(days=3)
        await self.save([self.item(hours_ago=25)])
        self.history.create_for_followers.assert_awaited_once()
        self.queue.enqueue.assert_not_awaited()

    async def test_no_followers_no_push(self):
        self.history.create_for_followers.return_value = []
        await self.save([self.item()])
        self.queue.enqueue.assert_not_awaited()

    async def test_failed_commit_never_wakes_sender(self):
        self.session.commit.side_effect = RuntimeError("fake commit failure")
        with self.assertRaises(RuntimeError):
            await self.save([self.item()])
        self.sender.wake_delivery_queue.assert_not_called()
        self.session.rollback.assert_awaited_once()

    async def test_missing_source_rolls_back(self):
        item = self.item()
        item["source_type"] = None
        with self.assertRaises(ValueError):
            await self.save([item])
        self.session.rollback.assert_awaited_once()
        self.session.commit.assert_not_awaited()

    async def test_kap_to_phone_payload_contract(self):
        jobs = []
        async def enqueue(**values):
            jobs.append({"id": 77, "lease_token": "fake-lease", "attempt_count": 1,
                "expires_at": values["expires_at"]})
            return 1
        self.queue.enqueue.side_effect = enqueue
        self.queue.claim = AsyncMock(side_effect=lambda **k: [jobs.pop(0)] if jobs else [])
        self.queue.get_payload = AsyncMock(return_value={"symbol": "ASELS", "title": self.item()["title"],
            "summary": self.item()["summary"], "disclosure_index": 123, "token": "fake-phone-token"})
        self.queue.finish = AsyncMock(return_value=True)
        async def send(**payload):
            self.assertEqual(Session.active, 0, "Firebase must not hold a DB connection")
            self.assertEqual(payload["disclosure_index"], 123)
            self.assertEqual(payload["title"], "ASELS - Yeni sözleşme")
            self.assertEqual(payload["body"], "Şirket yeni sözleşme imzaladı.")
            return "fake-fcm-message"
        self.sender, _, _ = make_sender(self.queue, SimpleNamespace(send_notification=AsyncMock(side_effect=send)))
        # The saver namespace captures the sender dependency, so update the wake callback.
        self.saver.save_disclosures.__globals__["notification_service"] = self.sender
        await self.save([self.item()])
        self.assertTrue(self.sender._delivery_wakeup.is_set())
        result = await self.sender.process_next_delivery()
        self.assertEqual(result["status"], "sent")
        self.assertEqual(self.queue.finish.await_args.kwargs["message_id"], "fake-fcm-message")


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sender, self.repo, self.firebase = make_sender()
        self.job = {"id": 7, "lease_token": "lease", "attempt_count": 1,
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
        self.repo.claim.return_value = [self.job]
        self.repo.get_payload.return_value = {"symbol": "ASELS", "title": "Başlık",
            "summary": "KAP kaynak açıklaması", "token": "fake-token", "disclosure_index": 123}

    async def test_idle_has_no_firebase_call(self):
        self.repo.claim.return_value = []
        self.assertEqual(await self.sender.process_next_delivery(), {"status": "idle"})
        self.firebase.send_notification.assert_not_awaited()

    async def test_success_records_fcm_message_id(self):
        self.assertEqual((await self.sender.process_next_delivery())["status"], "sent")
        self.assertEqual(self.repo.finish.await_args.kwargs["message_id"], "test-message-id")

    async def test_removed_follow_or_device_cancels(self):
        self.repo.get_payload.return_value = None
        self.assertEqual((await self.sender.process_next_delivery())["status"], "cancelled")
        self.firebase.send_notification.assert_not_awaited()

    async def test_expired_job_is_never_sent(self):
        self.job["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.assertEqual((await self.sender.process_next_delivery())["status"], "expired")
        self.firebase.send_notification.assert_not_awaited()

    async def test_invalid_fcm_token_is_cancelled(self):
        self.firebase.send_notification.side_effect = UnregisteredError()
        self.assertEqual((await self.sender.process_next_delivery())["status"], "cancelled")

    async def test_temporary_firebase_failure_is_retried(self):
        self.firebase.send_notification.side_effect = UnavailableError()
        self.assertEqual((await self.sender.process_next_delivery())["status"], "pending")
        self.assertGreater(self.repo.finish.await_args.kwargs["retry_at"], datetime.now(timezone.utc))

    async def test_permanent_failure_never_leaks_raw_token_or_error(self):
        self.firebase.send_notification.side_effect = ValueError("fake-token private credential")
        self.assertEqual((await self.sender.process_next_delivery())["status"], "failed")
        self.assertEqual(self.repo.finish.await_args.kwargs["error_code"], "ValueError")

    async def test_attempt_limit_stops_retries(self):
        self.job["attempt_count"] = 5
        self.firebase.send_notification.side_effect = UnavailableError()
        self.assertEqual((await self.sender.process_next_delivery())["status"], "failed")

    async def test_stale_lease_result_not_marked_sent(self):
        self.repo.finish.return_value = False
        self.assertEqual((await self.sender.process_next_delivery())["status"], "result_not_recorded")

    async def test_empty_summary_falls_back_to_title(self):
        self.repo.get_payload.return_value["summary"] = " \n "
        await self.sender.process_next_delivery()
        self.assertEqual(self.firebase.send_notification.await_args.kwargs["body"], "Başlık")

    async def test_short_source_text_has_bounded_payload(self):
        title, body = self.sender.build_push_text("ASELS", "T" * 300, "A" * 10000)
        self.assertLessEqual(len(title), 120)
        self.assertLessEqual(len(body), 240)
        self.assertTrue(title.startswith("ASELS - "))
        self.assertTrue(body.endswith("…"))
        self.assertEqual(self.sender.build_push_text("ASELS", None, None),
            ("ASELS - Yeni KAP Bildirimi", "Yeni KAP Bildirimi"))

    async def test_committed_job_wakes_idle_wait(self):
        waiting = asyncio.create_task(self.sender.wait_for_delivery())
        await asyncio.sleep(0)
        self.sender.wake_delivery_queue()
        await asyncio.wait_for(waiting, timeout=0.1)

    async def test_signal_before_idle_wait_is_not_lost(self):
        self.sender.wake_delivery_queue()
        await asyncio.wait_for(self.sender.wait_for_delivery(), timeout=0.1)

    async def test_idle_timeout_and_cancel_are_safe(self):
        await self.sender.wait_for_delivery()
        waiting = asyncio.create_task(self.sender.wait_for_delivery())
        await asyncio.sleep(0)
        waiting.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiting


class RepositoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Compile real repository queries against actual models without connecting.
        import ast
        from pathlib import Path
        source = Path(__file__).resolve().parents[1] / "repositories/push_delivery_repository.py"
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        namespace = dict(AsyncSession=object, datetime=datetime, timedelta=timedelta,
            timezone=timezone, sha256=sha256, uuid4=uuid4, select=select,
            update=update, insert=insert, and_=and_, or_=or_,
            DeviceToken=DeviceToken, Disclosure=Disclosure, PushDelivery=PushDelivery,
            Stock=Stock, User=User, Watchlist=Watchlist)
        exec(compile(ast.Module(body=[node for node in tree.body if isinstance(node, ast.ClassDef)],
            type_ignores=[]), str(source), "exec"), namespace)
        self.repo = namespace["PushDeliveryRepository"]()

    def sql(self, statement):
        return str(statement.compile(dialect=postgresql.dialect()))

    async def test_enqueue_filters_active_followers_and_keeps_each_device(self):
        devices = [SimpleNamespace(id=11, user_id=2, token="phone"),
                   SimpleNamespace(id=12, user_id=2, token="pc")]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: devices))
        inserted = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [101, 102]))
        session = SimpleNamespace(execute=AsyncMock(side_effect=[result, inserted]))
        self.assertEqual(await self.repo.enqueue(session, 1, 9, [2],
            datetime.now(timezone.utc) + timedelta(hours=1)), 2)
        query, insert_query = [call.args[0] for call in session.execute.await_args_list]
        query_sql = self.sql(query)
        self.assertIn("watchlists.stock_id", query_sql)
        self.assertIn("users.is_active IS true", query_sql)
        self.assertIn("device_tokens.user_id IN", query_sql)
        compiled = insert_query.compile(dialect=postgresql.dialect())
        self.assertEqual(compiled.params["device_token_id_m0"], 11)
        self.assertEqual(compiled.params["device_token_id_m1"], 12)
        self.assertEqual(compiled.params["expected_token_hash_m0"], sha256(b"phone").hexdigest())
        self.assertIn("ON CONFLICT", str(compiled))

    async def test_payload_rechecks_owner_follow_and_token_hash(self):
        row = {"token": "phone", "symbol": "ASELS", "disclosure_index": 123,
               "title": "Başlık", "summary": "Kaynak açıklaması"}
        session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
            mappings=lambda: SimpleNamespace(one_or_none=lambda: row))))
        job = {"id": 7, "lease_token": "fake-lease", "expected_token_hash": sha256(b"phone").hexdigest()}
        self.assertEqual((await self.repo.get_payload(session, job))["token"], "phone")
        sql = self.sql(session.execute.await_args.args[0])
        for required in ("device_tokens.user_id = push_deliveries.user_id",
                         "watchlists.user_id = push_deliveries.user_id",
                         "watchlists.stock_id = push_deliveries.stock_id",
                         "users.is_active IS true", "push_deliveries.expires_at >"):
            self.assertIn(required, sql)
        job["expected_token_hash"] = sha256(b"old-device").hexdigest()
        self.assertIsNone(await self.repo.get_payload(session, job))

    async def test_claim_uses_skip_locked_and_bounded_attempts(self):
        now = datetime.now(timezone.utc)
        def job(index, expiry, attempts):
            return SimpleNamespace(id=index, expires_at=expiry, attempt_count=attempts,
                user_id=2, stock_id=1, disclosure_id=123, device_token_id=11,
                expected_token_hash="hash")
        expired, exhausted, eligible = job(1, now - timedelta(seconds=1), 0), job(2, now + timedelta(hours=1), 5), job(3, now + timedelta(hours=1), 0)
        session = SimpleNamespace(flush=AsyncMock(), execute=AsyncMock(return_value=SimpleNamespace(
            scalars=lambda: SimpleNamespace(all=lambda: [expired, exhausted, eligible]))))
        claimed = await self.repo.claim(session, limit=3)
        self.assertEqual([row["id"] for row in claimed], [3])
        self.assertEqual(expired.status, "expired")
        self.assertEqual(exhausted.status, "failed")
        self.assertEqual(eligible.attempt_count, 1)
        self.assertIn("SKIP LOCKED", self.sql(session.execute.await_args.args[0]))

    async def test_finish_cannot_complete_a_different_lease(self):
        session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: None)))
        self.assertFalse(await self.repo.finish(session, 7, "lease-old", "sent", message_id="fake-fcm-id"))
        sql = self.sql(session.execute.await_args.args[0])
        self.assertIn("push_deliveries.lease_token =", sql)
        self.assertIn("push_deliveries.locked_until >", sql)
        self.assertIn("push_deliveries.status =", sql)


class FirebaseContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_payload_contains_detail_target_and_source_text(self):
        from firebase_admin import messaging as sdk
        app = object()
        send = Mock(return_value="projects/test/messages/fake")
        namespace = load_classes("firebase_service.py",
            firebase_admin=SimpleNamespace(get_app=lambda: app),
            messaging=SimpleNamespace(Message=sdk.Message, Notification=sdk.Notification, send=send))
        service = namespace["FirebaseService"]()
        result = await service.send_notification("fake-phone", "ASELS - Başlık",
            "KAP'ın kaynak açıklaması", "ASELS", 123)
        self.assertEqual(result, "projects/test/messages/fake")
        message, dry_run, used_app = send.call_args.args
        self.assertFalse(dry_run)
        self.assertIs(used_app, app)
        self.assertEqual(message.notification.body, "KAP'ın kaynak açıklaması")
        self.assertEqual(message.data, {"type": "kap_disclosure", "symbol": "ASELS", "disclosure_index": "123"})
