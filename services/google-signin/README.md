# Audarr shared Google sign-in service

This is project infrastructure. People installing Audarr do not deploy it or register a Google app.
Their server uses `audarr/youtube_shared.py`; library requests bypass this service and go directly to Google.

## Public availability

As of December 4, 2026, Google has verified Audarr's branding and `youtube.readonly` data access. The service is deployed at `https://audarr-auth.asecomputerrepair.com` and shared sign-in is included in Audarr 0.9.9. People installing Audarr do not create Google Cloud projects or supply app credentials.

Fresh-install authorization, read-only library reading, encrypted credential renewal, and local logout have been tested with the project owner's Google account. Google verification is confirmed in the project's Verification Center. This approval is distinct from testing every account type; account eligibility and API quotas remain controlled by Google.

The Worker forwards only device authorization and token renewal to fixed Google OAuth endpoints. Device codes
and refresh credentials are wrapped with AES-256-GCM, bound to the client ID, scope and purpose. Refresh grants
are held on the user's server in encrypted form; no database of connections is maintained here. Browser-origin
requests, redirects to arbitrary endpoints, broad scopes, malformed grants, oversized bodies, and unconfigured
rate limiting are rejected. Secrets and provider response bodies must never be logged. Worker observability is disabled.

## Project maintainer deployment

1. Finish the project's public Google app configuration and verification as required by Google. Enable YouTube Data
   API v3 and use a TVs and Limited Input devices OAuth client requesting only `youtube.readonly`.
2. Deploy the Worker with `wrangler deploy` from this directory to the project's Cloudflare account. The configuration
   includes the project's custom domain and native rate-limit bindings. This does not require a paid Workers plan.
3. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and a cryptographically random 32-byte hexadecimal `AUDARR_AUTH_KEY`
   with the hosting secret store (`wrangler secret put NAME`, or the Cloudflare secret editor). Never put values in
   Git, the Worker source, its config, release assets, or logs. Back up the encryption key privately: losing or replacing
   it invalidates existing shared connections and requires users to reconnect.
4. Verify HTTPS `/health` returns `{"status":"ready"}`. Test a fresh Audarr configuration with **no** custom Google
   credentials through authorization, library reading, credential renewal and logout. Test a non-test-user Google
   account after publishing Google's app. Do not describe unrestricted public sign-in as verified before this succeeds.
5. Keep the privacy page accurate and accessible from the Google consent screen. Shared sign-in relies on this service
   remaining available and the project's shared Google quotas. Native rate limits are approximate per Cloudflare location,
   not a worldwide quota guarantee. Monitor aggregate service errors and Google quotas without recording token payloads.

In Google Testing, unlisted accounts cannot authorize the app. Publishing an unverified sensitive-scope app may still
show Google's warning and impose a user cap. Finishing Google verification is an external prerequisite for unrestricted
use; shipping client code or switching to Production alone does not establish that approval.

## Checks

`node --test services/google-signin/worker.test.mjs` from the repository root.
