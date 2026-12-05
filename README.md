# PremiumBot

## MongoDB databases

`MONGODB_URI` remains the legacy database and continues to hold plans, settings,
and existing user/order history. Set `SECONDARY_MONGO_URI` in Render to a
different MongoDB cluster to store newly created users, orders, reminders, and
demo sessions there. The bot checks both databases when resolving users,
subscriptions, orders, and admin reports; it does not migrate or copy existing
records. If `SECONDARY_MONGO_URI` is unset, the bot keeps using the legacy
database for all records as before.

## Payment providers

Payment Provider Settings in the admin panel independently control FamApp, Manual Payment, and VC Gateway. FamApp and Manual Payment start enabled; VC Gateway starts disabled. VC Gateway creates a fresh ten-minute order and QR for every checkout and only activates a subscription after the stored VC order ID and amount match a successful provider response.

VC Gateway environment variables:

```env
VC_GATEWAY_API_URL=https://vcgatewaypro.com/payment_api.php
VC_GATEWAY_API_KEY=
VC_GATEWAY_UPI_ID=
```