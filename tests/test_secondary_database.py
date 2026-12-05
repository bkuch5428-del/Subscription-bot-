import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pymongo.errors import OperationFailure

os.environ.setdefault("BOT_TOKEN", "test-token")
os.environ.setdefault("ADMIN_IDS", "1")
os.environ.setdefault("MONGODB_URI", "mongodb://localhost:27017")

import database  # noqa: E402


class _Cursor:
    def __init__(self, documents):
        self.documents = documents

    def __aiter__(self):
        async def generate():
            for document in self.documents:
                yield document

        return generate()


class SecondaryDatabaseTests(unittest.TestCase):
    def test_init_with_secondary_never_writes_or_indexes_legacy_database(self):
        legacy_admin = SimpleNamespace(command=AsyncMock())
        secondary_admin = SimpleNamespace(command=AsyncMock())
        legacy_orders = AsyncMock()
        legacy_reminders = AsyncMock()
        legacy_demo_sessions = AsyncMock()
        secondary_orders = AsyncMock()
        secondary_reminders = AsyncMock()
        secondary_demo_sessions = AsyncMock()
        plans = AsyncMock()
        counters = AsyncMock()
        settings = AsyncMock()

        async def initialize():
            with (
                patch.object(database, "_client", SimpleNamespace(admin=legacy_admin)),
                patch.object(database, "_secondary_client", SimpleNamespace(admin=secondary_admin)),
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_reminders", legacy_reminders),
                patch.object(database, "_demo_sessions", legacy_demo_sessions),
                patch.object(database, "_secondary_orders", secondary_orders),
                patch.object(database, "_secondary_reminders", secondary_reminders),
                patch.object(database, "_secondary_demo_sessions", secondary_demo_sessions),
                patch.object(database, "_plans", plans),
                patch.object(database, "_counters", counters),
                patch.object(database, "_settings", settings),
            ):
                await database.init_db()

        asyncio.run(initialize())

        legacy_admin.command.assert_awaited_once_with("ping")
        secondary_admin.command.assert_awaited_once_with("ping")
        for collection in (legacy_orders, legacy_reminders, legacy_demo_sessions):
            collection.create_index.assert_not_awaited()
        for collection in (secondary_orders, secondary_reminders, secondary_demo_sessions):
            collection.create_index.assert_awaited()
        plans.find.assert_not_called()
        counters.update_one.assert_not_awaited()
        settings.update_one.assert_not_awaited()

    def test_existing_user_stays_in_legacy_collection(self):
        legacy_users = AsyncMock()
        legacy_users.find_one = AsyncMock(return_value={"_id": 7})
        secondary_users = AsyncMock()

        async def save():
            with (
                patch.object(database, "_users", legacy_users),
                patch.object(database, "_secondary_users", secondary_users),
            ):
                return await database.save_user(7, "existing", "Existing User")

        self.assertFalse(asyncio.run(save()))
        legacy_users.find_one.assert_awaited_once_with({"_id": 7}, {"_id": 1})
        legacy_users.update_one.assert_not_awaited()
        secondary_users.update_one.assert_not_awaited()

    def test_existing_secondary_user_updates_profile_without_overwriting_subscription(self):
        legacy_users = AsyncMock()
        legacy_users.find_one = AsyncMock(return_value=None)
        secondary_users = AsyncMock()
        secondary_users.update_one = AsyncMock(return_value=SimpleNamespace(upserted_id=None))

        async def save():
            with (
                patch.object(database, "_users", legacy_users),
                patch.object(database, "_secondary_users", secondary_users),
            ):
                return await database.save_user(7, "updated", "Updated User")

        self.assertFalse(asyncio.run(save()))
        legacy_users.update_one.assert_not_awaited()
        secondary_users.update_one.assert_awaited_once()
        query, update = secondary_users.update_one.await_args.args
        self.assertEqual(query, {"_id": 7})
        self.assertEqual(update["$set"], {"username": "updated", "first_name": "Updated User"})
        self.assertNotIn("premium", update["$set"])
        self.assertNotIn("subscription_expiry", update["$set"])
        self.assertNotIn("payment_history", update["$set"])

    def test_new_user_is_created_only_in_secondary_collection(self):
        legacy_users = AsyncMock()
        legacy_users.find_one = AsyncMock(return_value=None)
        secondary_users = AsyncMock()
        secondary_users.find_one = AsyncMock(return_value=None)
        secondary_users.update_one = AsyncMock(return_value=SimpleNamespace(upserted_id=7))

        async def save():
            with (
                patch.object(database, "_users", legacy_users),
                patch.object(database, "_secondary_users", secondary_users),
            ):
                return await database.save_user(7, "new", "New User")

        self.assertTrue(asyncio.run(save()))
        legacy_users.update_one.assert_not_awaited()
        secondary_users.update_one.assert_awaited_once()

    def test_new_user_falls_back_to_legacy_when_secondary_is_unset(self):
        legacy_users = AsyncMock()
        legacy_users.find_one = AsyncMock(return_value=None)
        legacy_users.update_one = AsyncMock(return_value=SimpleNamespace(upserted_id=7))

        async def save():
            with (
                patch.object(database, "_users", legacy_users),
                patch.object(database, "_secondary_users", None),
            ):
                return await database.save_user(7, "new", "New User")

        self.assertTrue(asyncio.run(save()))
        legacy_users.update_one.assert_awaited_once()

    def test_new_order_is_written_only_to_secondary_collection(self):
        legacy_orders = AsyncMock()
        legacy_orders.find_one = AsyncMock(return_value=None)
        secondary_orders = AsyncMock()

        async def create():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", secondary_orders),
            ):
                await database.create_order(7, "Gold", "199", "30 days", "ORDER-NEW")

        asyncio.run(create())
        legacy_orders.insert_one.assert_not_awaited()
        secondary_orders.insert_one.assert_awaited_once()

    def test_new_reminder_does_not_delete_legacy_schedule(self):
        legacy_reminders = AsyncMock()
        secondary_reminders = AsyncMock()

        async def create():
            with (
                patch.object(database, "_reminders", legacy_reminders),
                patch.object(database, "_secondary_reminders", secondary_reminders),
            ):
                await database.set_pending_reminder(
                    7,
                    "ORDER-NEW",
                    1,
                    "Gold",
                    "199",
                    "30 days",
                    datetime.now(timezone.utc),
                    datetime.now(timezone.utc) + timedelta(days=1),
                )

        asyncio.run(create())
        legacy_reminders.delete_one.assert_not_awaited()
        secondary_reminders.replace_one.assert_awaited_once()

    def test_expiry_failure_in_legacy_does_not_block_secondary_orders(self):
        now = datetime.now(timezone.utc)
        legacy_order = {"_id": "ORDER-LEGACY", "user_id": 7}
        secondary_order = {"_id": "ORDER-SECONDARY", "user_id": 8}

        class ExpiringCollection:
            def __init__(self, document, error=None):
                self.document = document
                self.error = error

            def find(self, *_args):
                return _Cursor([self.document])

            async def update_one(self, *_args):
                if self.error:
                    raise self.error
                return SimpleNamespace(modified_count=1)

        legacy_orders = ExpiringCollection(
            legacy_order,
            OperationFailure("legacy storage quota exceeded"),
        )
        secondary_orders = ExpiringCollection(secondary_order)

        async def expire():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", secondary_orders),
            ):
                return await database.expire_due_orders(now)

        self.assertEqual(asyncio.run(expire()), [secondary_order])

    def test_existing_order_id_is_not_reused_in_secondary_collection(self):
        legacy_orders = AsyncMock()
        legacy_orders.find_one = AsyncMock(return_value={"_id": "ORDER-EXISTS"})
        secondary_orders = AsyncMock()

        async def create():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", secondary_orders),
            ):
                await database.create_order(7, "Gold", "199", "30 days", "ORDER-EXISTS")

        with self.assertRaisesRegex(Exception, "UNIQUE constraint"):
            asyncio.run(create())
        secondary_orders.insert_one.assert_not_awaited()

    def test_existing_legacy_subscription_datetime_remains_active(self):
        expiry = datetime.now(timezone.utc) + timedelta(days=14)
        legacy_orders = SimpleNamespace(find=lambda query: _Cursor([{
            "_id": "ORDER-LEGACY",
            "user_id": 7,
            "payment_status": "approved",
            "plan_name": "Gold",
            "plan_price": "199",
            "plan_validity": "30 days",
            "subscription_start": datetime.now(timezone.utc),
            "subscription_end": expiry,
        }]))

        async def lookup():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", None),
            ):
                return await database.get_user_active_subscription(7)

        subscription = asyncio.run(lookup())
        self.assertEqual(subscription["order_id"], "ORDER-LEGACY")
        self.assertEqual(subscription["subscription_end"], expiry.isoformat())

    def test_active_subscription_uses_latest_expiry_across_both_databases(self):
        now = datetime.now(timezone.utc)
        legacy_orders = SimpleNamespace(find=lambda query: _Cursor([{
            "_id": "ORDER-LEGACY",
            "user_id": 7,
            "payment_status": "approved",
            "plan_name": "Legacy",
            "subscription_end": now + timedelta(days=5),
        }]))
        secondary_orders = SimpleNamespace(find=lambda query: _Cursor([{
            "_id": "ORDER-SECONDARY",
            "user_id": 7,
            "payment_status": "approved",
            "plan_name": "New",
            "subscription_end": (now + timedelta(days=15)).isoformat(),
        }]))

        async def lookup():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", secondary_orders),
            ):
                return await database.get_user_active_subscription(7)

        subscription = asyncio.run(lookup())
        self.assertEqual(subscription["order_id"], "ORDER-SECONDARY")
        self.assertEqual(subscription["plan_name"], "New")

    def test_admin_subscriber_ids_include_both_stores_without_duplicates(self):
        legacy_orders = AsyncMock()
        legacy_orders.distinct = AsyncMock(return_value=[7, 8])
        secondary_orders = AsyncMock()
        secondary_orders.distinct = AsyncMock(return_value=[8, 9])

        async def lookup():
            with (
                patch.object(database, "_orders", legacy_orders),
                patch.object(database, "_secondary_orders", secondary_orders),
            ):
                return await database.get_approved_subscriber_ids(12)

        self.assertEqual(set(asyncio.run(lookup())), {7, 8, 9})


if __name__ == "__main__":
    unittest.main()
