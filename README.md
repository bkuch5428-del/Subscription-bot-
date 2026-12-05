# PremiumBot

## MongoDB databases

`MONGODB_URI` remains the legacy database and continues to hold plans, settings,
and existing user/order history. Set `SECONDARY_MONGO_URI` in Render to a
different MongoDB cluster to store newly created users, orders, reminders, and
demo sessions there. The bot checks both databases when resolving users,
subscriptions, orders, and admin reports; it does not migrate or copy existing
records. If `SECONDARY_MONGO_URI` is unset, the bot keeps using the legacy
database for all records as before.

When a secondary URI is configured, startup pings both MongoDB clients and
creates indexes only on the secondary database. It skips legacy index
creation, plan backfills, counter initialization, settings seeding, and
settings migrations. Legacy plans, settings, users, and orders remain
available for reads and are not migrated or changed during startup. New
reminder schedules are written to the secondary database without deleting
legacy schedules.

Some runtime operations still need to update the legacy database: updates to
existing legacy user/order/reminder records, legacy plan and settings
administration, and related counters. These operations are not redirected to
the secondary database. If the legacy cluster rejects writes because it is
full, the requested operation may fail; verified payment activation is not
reported as confirmed unless the order update succeeds. Resolve the legacy
cluster's storage limit before relying on those write-dependent operations.

## Payment providers

Payment Provider Settings in the admin panel independently control FamApp, Manual Payment, and VC Gateway. FamApp and Manual Payment start enabled; VC Gateway starts disabled. VC Gateway creates a fresh ten-minute order and QR for every checkout and only activates a subscription after the stored VC order ID and amount match a successful provider response.

VC Gateway environment variables:

```env
VC_GATEWAY_API_URL=https://vcgatewaypro.com/payment_api.php
VC_GATEWAY_API_KEY=
VC_GATEWAY_UPI_ID=
```