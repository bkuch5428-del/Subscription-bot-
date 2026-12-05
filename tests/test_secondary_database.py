import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
    def test_existing_user_stays_in_legacy_collection(self):
        legacy_users = AsyncMock()
        legacy_users.find_one = AsyncMock(return_value={"_id": 7})
        legacy_users.update_one = AsyncMock(return_value=SimpleNamespace(upserted_id=None))
        secondary_users = AsyncMock()

        async def save():
            with (
                patch.object(database, "_users", legacy_users),
                patch.object(database, "_secondary_users", secondary_users),
            ):
                return await database.save_user(7, "existing", "Existing User")

        self.assertFalse(asyncio.run(save()))
        legacy_users.update_one.assert_awaited_once()
        secondary_users.update_one.assert_not_awaited()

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
