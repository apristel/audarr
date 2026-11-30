# Audarr buddy relay

A small Cloudflare Worker and SQLite-backed Durable Object forward opaque binary WebSocket
messages between two Audarr instances. All music-library operations stay inside Audarr's
end-to-end encrypted, app-scoped protocol. This is not a general TCP tunnel or an HTTP proxy.

Each random room has independent owner/guest capabilities, stored as SHA-256 hashes. A room
has at most two sockets, one per side; messages go only to the other side. Credentials use
headers, never URL parameters. The entry point rejects browser origins and applies a connection
rate limit. Frames are bounded to 2 MiB, no message buffer or music is persisted, inactive room
metadata expires, and either endpoint can revoke a room. Observability is disabled in the
deployment configuration. Hosting-level network metadata remains subject to the provider's policy.

## Deploy

1. Review `worker.mjs` and the tests. Choose a Cloudflare account and an HTTPS hostname you own.
2. Update `wrangler.jsonc` with the hostname. Keep the SQLite `exports` declaration; legacy KV-backed objects
   are not required. SQLite-backed Durable Objects are supported on Workers Free within its limits.
3. Authenticate Wrangler with account/user/zone read and Workers scripts/routes publishing access.
4. Run `node --test worker.test.mjs`, then `wrangler deploy`.
5. Verify `/health` reports `{"service":"audarr-buddies","protocol":1}`. Confirm connections without
   credentials, browser-origin requests and revoked rooms are refused. Test two disposable Audarr
   instances, approval fingerprints, scoped browsing, a song transfer, reconnect/resume and revocation.

No automatic plan upgrades or paid-service enrollment are part of this deployment. Review your
account quotas and any existing usage-based plan before operating a public relay. Account-wide
limits can affect availability. Operators can disable the Worker to stop new and existing service.

Both users set this relay hostname in Audarr's advanced Buddies settings. The default project
hostname is `https://audarr-buddies.asecomputerrepair.com`.

## Tests

`node --test worker.test.mjs` checks capability isolation, admission races, limits, routing,
expiry and revocation. Use `wrangler dev --local` for the actual Cloudflare WebSocket runtime;
Node's ordinary `Response` class does not implement a 101 WebSocket upgrade. Audarr's Python
tests cover the encrypted protocol, sharing policies, path boundaries, partial copies, checksums,
metadata import and cancellation. The browser flow is covered in `tests/test_buddies_ui.cjs`.
