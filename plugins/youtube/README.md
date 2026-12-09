# Optional YouTube download provider

This is a separate Audarr plugin. The core Docker image and Windows installer do
not include it or yt-dlp, and its setting defaults to off. Choosing Audarr's
Install / update provider action installs and enables it. It never uses Audarr's
Google OAuth credentials or Google APIs.

Available separately with Audarr 0.9.19. Audarr's existing Google sign-in approval
covers its read-only library integration. This provider does not use that grant;
keeping a provider separate does not establish compliance with YouTube's terms
or API policies.

## Install from Audarr

Open **Settings → Download Clients → Configure YouTube plugin → Install / update
provider**. Audarr downloads the package from its matching official GitHub release,
checks SHA-256, and stores it in its configuration directory so Docker updates do
not remove it. Windows uses a self-contained executable and needs no separate
Python installation. Linux/Docker use a portable Python zipapp. The normal Docker
image and Windows installer already contain FFmpeg. The plugin is not installed
or enabled until you choose it.

## Install on the Audarr server

Requires Python 3.11+ and FFmpeg on PATH. FFprobe is optional. Install from this checkout in a
separate virtual environment (not Audarr's embedded Windows Python):

```powershell
py -m venv C:\AudarrPlugins\youtube
C:\AudarrPlugins\youtube\Scripts\python.exe -m pip install .\plugins\youtube
```

On Linux:

```sh
python3 -m venv /opt/audarr-plugins/youtube
/opt/audarr-plugins/youtube/bin/python -m pip install ./plugins/youtube
```

The virtual environment and its executable must be accessible to Audarr's service
account. For Docker, install inside a custom image based on the same Python and
OS as Audarr, using a separate venv; a host venv cannot be shared into a container
with a different interpreter/OS. The standard image already supplies FFmpeg.

YouTube can require a JavaScript runtime for extraction. Follow the pinned
[yt-dlp runtime instructions](https://github.com/yt-dlp/yt-dlp/wiki/EJS) if needed.
The provider does not bundle that runtime, cookies, browser login, premium-account
access or restriction bypasses. Availability can change when YouTube changes.

In **Settings → Download Clients → Configure YouTube plugin**, set the full path:

- Windows: `C:\AudarrPlugins\youtube\Scripts\audarr-youtube.exe`
- Linux: `/opt/audarr-plugins/youtube/bin/audarr-youtube`

Enable the plugin. Select songs in **Choose songs** or in an imported playlist,
then choose **YouTube fallback**. **Select missing songs** in an artist's song
picker selects across that artist's albums. **Check indexers first** checks each
album once and leaves only songs with no suitable release selected; incomplete
searches require an explicit source choice. **Find YouTube matches** suggests
recordings when playlist video links are unavailable. Check the recording and
edition, or paste a video URL for each song, then explicitly choose **Download**.
No artist or playlist is downloaded automatically. The original AAC or
Opus quality is retained; it is never presented as lossless FLAC.

Confident artist, title and actual audio-duration matches import automatically.
Only uncertain recordings wait in **Activity → Queue → Choose tracks**. You can
turn off automatic song imports in the plugin settings. Equal or better existing files are kept. Use Retry for extraction
failures. Queue removal cancels a running provider. Library Only mode blocks new
downloads; manual imports remain available.

## Protocol and limits

Audarr starts the configured local executable without a shell, sends one UTF-8
JSON request on stdin and reads one JSON response from stdout. Protocol version
is `1`. Logs go to stderr. Requests contain only an action, public video URL or
artist/song search text and, for downloads, a dedicated output directory. Providers execute with the service
account's permissions: this is an extension interface, not an OS sandbox. Install
only trusted providers.

- `inspect`: returns canonical URL, title, artist, duration and format label.
- `search`: returns candidate video URLs, titles, channels and durations.
- `download`: returns exactly one relative audio filename in `files`.
- Errors: `{"protocol":1,"error":"human-readable reason"}` and nonzero exit.
- One dedicated download worker; batches and the active queue support up to 5,000
  songs. One song failing does not prevent later queued songs from running.
  Duplicate requests and songs with existing library files are skipped. Two
  video checks/source searches can run at once.
- Video checks time out after 45 seconds; downloads after 30 minutes.
- Single videos only, at most two hours and 512 MB. No live streams.
- Restarted jobs resume through Audarr's durable command queue and yt-dlp partial
  files. Removed jobs cannot reappear when a late subprocess exits.

Download only content you have permission to save. No upload, Google app changes,
review submission, deployment or public release is performed by installing this
source package.
