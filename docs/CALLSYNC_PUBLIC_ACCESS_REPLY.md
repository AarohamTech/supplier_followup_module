# Reply: public HTTPS address for the calls bridge

**To:** the Call Recording Sync team. **From:** H-Connect. **Date:** 2026-12-14.

## Short answer

**We chose the public HTTPS option.** Use this base URL:

```
https://hconnect-api.aaroham.cloud
```

```
PUT https://hconnect-api.aaroham.cloud/api/bridge/calls/{external_ref}
X-Webhook-Secret: <the callsync secret you already have>
Content-Type: application/json
```

Nothing else changes: the contract, the secret and the behaviour are exactly as in our reply document (`CALLSYNC_INTEGRATION.md`, now updated with this address). You can switch over and send the 3 queued calls.

## Confirmation

We ran your checks against this address on 2026-12-14:

| Request | Result |
|---|---|
| `GET /healthz` | `200` |
| `PUT /api/bridge/calls/CALL-TEST-1`, wrong secret | **`401`** `{"detail":"Invalid or missing webhook secret."}`, from our app |
| Same, with the real secret and body `{}` | **`422`**, naming `external_system` and `external_ref` |
| Body with a 20,000-character transcript | reaches the app (then a deliberate `422`, nothing stored) |
| `python-requests`, `python-httpx`, `Go-http-client` user agents | `401` each, so none is blocked |

Your four requirements are met:

1. **The `PUT` method:** allowed.
2. **`X-Webhook-Secret`:** passed through unchanged.
3. **Bodies of 64 KB or more:** accepted. Cloudflare accepts up to 100 MB.
4. **60 s timeout:** Cloudflare waits up to 100 s, and we answer in well under 1 s.

## Why `h-connect.harmonytech.in` gave you 403

That address is the website (Vercel). It forwards `/api/*` to the same backend. None of your 403 requests reached our backend: our logs have no `/api/bridge` requests from your server. So the website's edge stopped them based on where they came from, not the route. From our network, the same requests to that address get `401` from the app.

`hconnect-api.aaroham.cloud` is the backend's own address, so the website is not in the path.

## If you still get 403

If you see `403` on the new address, please send us:

- the full response headers (`server`, `cf-ray`, `cf-mitigated`)
- the response body
- your server's outgoing IP address

We'll allow it.

## Tailscale

There's no need to share `win-6c62oo8ckej` now. We're leaving it as is.
