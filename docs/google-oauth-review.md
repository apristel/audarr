# Audarr: Google OAuth review instructions

Google project: **audarr**, project number **282603359990**.

Audarr is a self-hosted application for headless servers and NAS devices. The website is an installation
and information page, not a hosted copy of a user's library. Reviewers can run a clean, isolated instance
without access to the project owner's home network and without configuring Google Cloud credentials.

## Isolated Docker preview

The review image is public and can be pulled without GitHub authentication. It is a preview, not the stable release.

```sh
docker run -d --name audarr-google-review -p 127.0.0.1:8690:8690 -v audarr-google-review:/config ghcr.io/apristel/audarr:0.9.9-preview-ed15241 python -m audarr --no-jobs
```

Open **http://127.0.0.1:8690/#/youtube** on the machine running Docker. A fresh local installation does not need an
Audarr username/password. No root music folder, indexer, media client, payment method, or phone verification is
needed to test this integration. The `--no-jobs` option leaves unrelated background music-management tasks off.

1. Open **YouTube Music**, then **Connect with Google** and **Sign in with Google**.
2. Open **Continue on Google**, or visit **https://www.google.com/device**, and enter the displayed device code.
3. Choose an authorized Google test account with YouTube likes and/or owned playlists.
4. Google's unverified-app screen is expected while the sensitive scope is under review. The Google Cloud project
   remains **In production** with an **External** audience.
5. Expand the permission details. The only requested scope is **https://www.googleapis.com/auth/youtube.readonly**.
6. Approve the connection and return to Audarr. It checks for completion and reads library metadata automatically.
7. Use the **Browse** selector to view **Liked songs** or an owned playlist. **Refresh library** refreshes metadata.
8. **Log out of YouTube Music** removes the local connection credential. Imported snapshots remain until removed
   with **Remove playlist**. This does not remove the original playlist or likes from Google.

There is no need to provide or use the project owner's Google credentials. A reviewer uses their own authorized
test account. An account without music-category likes or owned playlists may return an empty library.

## Scope and API behavior

`youtube.readonly` is used for `playlists.list(mine=true)`, `playlistItems.list`, and
`videos.list(myRating=like)`. Likes are filtered to the Music category. It does not grant write, upload, comment,
rating, or deletion access. API-key-only access cannot retrieve private likes and owned playlists; Google does not
offer a narrower permission limited to YouTube Music likes and playlists.

Google's supported read-only API does not return every detail available in the YouTube Music website. In particular,
playlists saved from other creators and some artist/album information may be absent. Audarr does not broaden the
permission to work around those limits.

The shared service handles device-code authorization and token renewal. The user's Audarr server reads library
metadata directly from Google. Google app secrets stay in Cloudflare's secret store, and refresh credentials are
encrypted into a sealed credential returned to that Audarr instance. No Google password is entered in Audarr.

- [Registered application homepage](https://audarr-auth.asecomputerrepair.com/)
- [Consent-linked privacy policy](https://audarr-auth.asecomputerrepair.com/privacy.html)
- [Shared authorization service source](../services/google-signin/)
- [Read-only API reader](../audarr/youtube_readonly.py)

The fresh-install flow, read-only library read, return-to-app behavior, and local logout were rechecked on
November 30, 2026. Branding has been approved; sensitive data-access review remains pending. No claim of unrestricted
public Google access is made while review is pending.
