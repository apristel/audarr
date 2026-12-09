# Song selection and YouTube Music

Song selection and library imports are available in Audarr 0.9.8, built on the stable 0.9.7 behavior.
Audarr 0.9.9 includes Google-verified, shared read-only sign-in. People installing Audarr do not need a Google Cloud project or their own app credentials.

## Choose one or more songs

Open an artist and choose **Choose songs**, or open an album and choose **Choose songs to download**.
Filter the list, select songs, and choose **Review selected songs**. Selections are grouped by album. Open **Find releases**
for a group, review the usual release decisions, and use a release's download button to send it to NZBGet or SABnzbd.

Nothing downloads just by selecting songs, reviewing, or finding releases. Album and artist monitoring stays unchanged.
Existing monitoring continues to behave as configured; adding songs does not turn it on.

Usenet releases may contain an entire album inside multipart archives. This implementation downloads the selected
release, then imports only the requested songs. It does not promise to download only those songs' bytes. Unrequested
audio is excluded from the library; the normal completed-download cleanup setting controls removal of the source.

Selections are saved with each download and survive restarts. Imports require every requested song to match before
moving any files. A changed tracklist or missing song blocks import for review. Even **Import anyway** cannot widen a
song selection into an album import. Failed song downloads do not trigger the normal automatic whole-album retry.
Other ordinary album downloads retain their existing behavior.

## Artist review and artwork in 0.9.10

Each saved collection has **Songs** and **Artists** views. Add an artist on its own, or select several artists and review the matches before adding them. Already-known aliases resolve to the existing library artist, and newly added artists start unmonitored.

Song matching respects saved aliases and album artist credits. Recognized YouTube title qualifiers can produce suggested matches; you confirm the recording and album edition before using them. Album covers prefer local artwork, then release-group and selected-release artwork, with a strict artist/album fallback.

## Import and browse YouTube Music

Open **YouTube Music** in the sidebar.

* **Import library files** accepts `liked_songs.json` and `playlist_*.json` from a ytmusicapi export. Select multiple
  files together. Index/summary files are ignored. Files without playlist IDs use their filenames to identify snapshots.
* **Connect** offers **Sign in with Google**. Google displays its own sign-in and consent page; users enter the short
  code displayed by Audarr. Once approved, Audarr imports the likes and playlists without downloading any music.
  Sign-in requests only Google's `youtube.readonly` permission. Browser-session file sign-in is no longer accepted,
  because cookies cannot limit Google account permissions to read-only.
* **Refresh library** fetches likes and playlists on demand. It never monitors artists or starts downloads. A failed
  refresh preserves the previous snapshot. There is no scheduled YouTube refresh or download task.
* **Log out of YouTube Music** removes saved OAuth tokens, browser credentials, and pending sign-ins while retaining imported
  playlists and the server's Google app setup. It removes local access; account grants can also be revoked at Google.
  The logout button is shown only while connected. A connection card distinguishes a live account connection from
  the saved library, which remains browsable after logging out.

Songs match existing library tracks by normalized title and artist, preferring an exact album match. Multiple editions
require a user choice. **Find artist** lets the user pick an artist from MusicBrainz and add it for browsing with all
albums unmonitored and search disabled. Once metadata has loaded, reopen the playlist to match its songs. Select
matched songs and choose **Review selected songs** to enter the same manual release-selection flow.

The Google connection reads metadata only. A separately installed optional
[YouTube provider](https://apristel.github.io/audarr/plugins.html) can download
explicitly selected songs without receiving Google credentials. Library reads use Google's official
YouTube Data API. A missing sign-in or expired session does not prevent file imports.
The normal Audarr backup includes database snapshots but deliberately does not include Google sign-in files or the
Google client secret; configure and reconnect after restoring or moving to another server.

### Connect with Google

Choose **Connect with Google → Sign in with Google**, copy the displayed code,
and complete approval on Google's page. Audarr then imports the available library automatically. People installing
Audarr do not create a Google Cloud project, register an app, or supply a client secret.

The project's shared sign-in service handles device authorization and token renewal. Library metadata goes directly
from Google to the user's Audarr server. Google's refresh credential is encrypted by the service and returned as an
opaque connection credential stored only on that server; the service does not keep a user-credential database.
See the [privacy policy](https://apristel.github.io/audarr/privacy.html).

**Verified shared sign-in:** Google has verified Audarr's branding and `youtube.readonly` data access. The shared service is deployed, so normal installations can use **Connect with Google** directly. Google still controls account eligibility and API quotas. Maintaining the shared service is the project's responsibility; users do not deploy it. See the [maintainer deployment guide](../services/google-signin/README.md).

### Advanced: use your own Google app

This is optional. Open **Advanced: use your own Google app** in the connection dialog. Enable YouTube Data API v3
in a separate Google Cloud project and create a **TVs and Limited Input devices** OAuth client. Add test users if
that app is in Testing. Enter its client ID and secret; they are stored privately on that server. Environment overrides
`AUDARR_YOUTUBE_CLIENT_ID` and `AUDARR_YOUTUBE_CLIENT_SECRET` are also supported. Existing custom connections keep
using their matching app. **Use Audarr sign-in instead** clears the custom setup and requires reconnection.

Only `https://www.googleapis.com/auth/youtube.readonly` is requested. Google provides no narrower permission for Music
likes and playlists. Do not embed a private Google app secret in a source repository, container image, or installer.

Device codes are held in memory and expire; server polling respects Google's interval and `slow_down`. Cancel,
disconnect, or a restart invalidates pending local sessions. Verified tokens are stored privately in `youtube-oauth.json`
and refreshed using Google's OAuth credentials. Library reads use the official YouTube Data API with GET requests;
the private YouTube Music library endpoint rejects `youtube.readonly`. API responses never return device codes,
access tokens, refresh tokens, or client secrets.
A declined, expired, or failed reconnect preserves the previously working connection.
Older tokens with management permissions and tokens containing extra scopes are not used. Revoke Audarr's previous
grant in Google Account connections and reconnect to replace any earlier broad authorization. An old grant at Google
is not downgraded merely by changing the scope requested by Audarr.

The sign-in dialog checks again immediately when the browser returns to Audarr, serializes simultaneous checks,
and stops with a clear message when a session ends. Successful status checks can be retried for five minutes if a
response was lost, so a completed connection does not get stuck waiting for a manual page refresh.
The Google code has a Copy code button, with a fallback for instances served over plain HTTP.

Google's read-only API returns playlists **owned by the signed-in account** and liked videos classified as Music
(category 10), including music videos. It does not expose an identical YouTube Music library: playlists saved from
other creators, misclassified likes, album metadata, and some performer metadata may be missing. File import remains
available for complete exports. Existing imported playlists are retained, and richer metadata for matching video IDs
is preserved during refresh. No broader permission or cookie fallback is used.

API references: [owned playlists](https://developers.google.com/youtube/v3/docs/playlists/list),
[playlist contents](https://developers.google.com/youtube/v3/docs/playlistItems/list),
[liked videos](https://developers.google.com/youtube/v3/docs/videos/list).

References: [ytmusicapi OAuth setup](https://ytmusicapi.readthedocs.io/en/stable/setup/oauth.html),
[Google device authorization](https://developers.google.com/identity/protocols/oauth2/limited-input-device).

The read-only Google flow was verified in the local browser: approval completed, Audarr closed the sign-in
dialog and refreshed automatically. The connection stayed read-only and no downloads were queued.

## Run privately for review

```powershell
python -m pip install -r requirements-youtube.txt
python -m audarr --config C:\AudarrPreview --port 8691 --no-jobs
```

Use an isolated configuration and loopback bind for a local preview. `--no-jobs` permits browsing the UI/API without
running background tasks, including download handling or metadata jobs. Remove it only in a separately configured
test instance when exercising downloads. Do not point an older Audarr build at this branch's migrated database.

The Dockerfile includes the pinned YouTube client. The Windows packaging script vendors its dependencies into the
packaged app. Existing export-file imports do not require that dependency. No build or release publishing is performed
by running the app or its tests.

## Checks

```powershell
python -m unittest discover -s tests -p test_music_sources.py -v
python -m unittest discover -s tests -p test_http.py -v
python -m unittest discover -s tests -p test_youtube_oauth.py -v
python -m unittest discover -s tests -p test_youtube_readonly.py -v
node --check web/music.js
node --check web/library.js
node --test tests/test_google_signin_ui.cjs
```

The added tests cover single/multiple selected imports, missing songs, tracklist changes, selection persistence,
unchanged monitoring, rejection before contacting a downloader, failure behavior, read-only library import/refresh,
matching, credentials, disconnect, and HTTP routes. The existing scenario suite additionally needs ffmpeg and flac;
some older tests assume POSIX filename, file-locking, and permission behavior and do not run correctly on Windows.

Local verification also exercised real YouTube sign-in and refresh: 32 collections were fetched with zero downloads
queued, then the temporary test sign-in was removed. Browser checks covered playlist filtering and selecting multiple
songs through release review at a mobile width. Automated file selection was blocked by the Chrome extension's file
access setting; the same real export files were successfully imported through the backend instead. No extension
permissions were changed. The untouched 0.9.7 baseline reproduces the same five full-suite failures on this Windows
machine (filename decoding, restore file locking, POSIX permissions, and two FLAC-tool-related scenario failures).
