<p align="center">
  <img src="docs/banner.png" alt="Audarr — your music, sorted" width="100%">
</p>

<p align="center">
  <b>A self-hosted home for your music — organizing, playback and optional music sources.</b><br>
  Library Only or download management · YouTube favorites · Audarr Buddies · CD ripping<br>
  <sub>by <a href="https://github.com/apristel">apristel</a> · <a href="https://apristel.github.io/audarr/">website</a> · <a href="https://github.com/apristel/audarr/releases/latest">download</a></sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-19b37a?style=flat-square" alt="GPL-3.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3c8fdc?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/core-standard%20library-19b37a?style=flat-square" alt="Standard-library core">
  <img src="https://img.shields.io/badge/docker-ready-3c8fdc?style=flat-square" alt="Docker">
  <img src="https://img.shields.io/badge/windows-installer-3c8fdc?style=flat-square" alt="Windows installer">
  <a href="#home-assistant"><img src="https://img.shields.io/badge/Home%20Assistant-integration-3c8fdc?style=flat-square" alt="Home Assistant integration"></a>
  <img src="https://github.com/apristel/audarr/actions/workflows/release.yml/badge.svg" alt="Build and release checks">
  <img src="https://img.shields.io/badge/version-0.9.40-9a7be6?style=flat-square" alt="v0.9.40">
</p>

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo-poster.jpg" alt="Watch the 30-second Audarr tour: library, song selection, Discover, verified Google sign-in, YouTube Music, Buddies and browser playback" width="100%"></a>
</p>

---

## Mixtapes, listening and help

Hand-pick songs from your library in **Discover → Mixtape Maker**, browse by genre, or suggest a mix from a genre already tagged in your files. Arrange and save your selections, and play them in Audarr. Connect [Music Assistant](docs/music-assistant.md) to browse the library and play saved mixtapes on your speakers. Open **Help & guides** in the sidebar to search the built-in documentation.

[Library Time Machine and Sleeve Notes](docs/library-memory.md) help you review reversible organization changes and keep album notes and artwork together.

## Library Import and Plugins

- **Missing songs** — Open an album and choose **Find on Soulseek** or **Find on YouTube**. Configured providers search automatically. Check the recordings and confirm the ready songs. You can stop after the current lookup and review matches so far.
- **Collections** — Under **Add New Artist → Add album to a collection**, enter a collection name and a MusicBrainz release or release-group URL. For a bare ID, choose its type. A release selects that edition. A release group uses the default edition. Reuse the same name and library root for more albums. Added albums start unmonitored.
- **FLAC + CUE albums** — Put one or more FLAC files and one matching CUE in a download folder. Use the normal album import. Each FILE line names a FLAC beside the sheet. Number tracks consecutively across sides. INDEX 01 times increase within each file and can restart at zero on the next side. Splitting requires FFmpeg and temporary space. Existing library folders are not rewritten by a scan.

- Import artist folders, individual albums and multi-disc compilations. Review the exact edition and tracklist, or use **Change match** to search again or paste a MusicBrainz artist, release or release-group link. Search relevance is never presented as match confidence. Album adoption keeps files and per-song artist tags in place, leaves monitoring off and never browses the whole Various Artists catalogue.
- Open **Plugins** in the sidebar for **Installed** and **Browse plugins**. Manage packages and source connections, install/update or disable providers, uninstall managed packages, and download the official Windows/portable packages and checksums directly. Soulseek is an included connector to a separately running slskd service.
- [Synced lyrics and audio fingerprint matching](docs/feature-plugins.md) have independently versioned plugin packages. Follow lyrics in the player or identify an uncertain file while reviewing track matches. Neither feature changes your audio automatically.
- [Library Time Machine and Sleeve Notes](docs/library-memory.md) help you review and undo library organization, covers and embedded artwork, and keep booklets, sleeve scans, credits and personal album notes together.

## Why Audarr?

Audarr started with one frustration: **adding an artist in Lidarr**. Search for a name and the same artist came back
several times over, with nothing to tell the entries apart. Getting the one you actually wanted was guesswork, and the
wrong pick brought the wrong discography with it.

So in Audarr, adding an artist is the easy part:

- **One result per real artist**, straight from MusicBrainz.
- **You can see who each one is**: a photo, MusicBrainz's own description (*"Brighton UK two piece rock band"*,
  *"90's metal band"*), whether it's a person or a group, the country and the year they started. Artists you already
  have say **In library**.
- **Renamed artists are found under every name.** Ye is still found as Kanye West, and his old uploads still count.
- **Adding reuses the artist's existing folder** instead of making a second one.

The rest follows from getting the artist right:

| The usual problem | What Audarr does |
|---|---|
| Adding an artist: the same name listed several times, no way to tell which one is right | **One result per real artist** with a photo, description, type, country and start year, plus *In library* when you have them already. Former names found too. |
| An artist = hundreds of entries (editions, reissues, bootlegs, singles) | **One entry per artist**, and under it **each real album once** (a MusicBrainz release group, every edition folded in), filtered by a **metadata profile** — studio albums only, or + EPs, live, soundtracks… — and by release status, so bootleg-only "albums" never show up. |
| It grabs the wrong thing | A **decision engine** with ~25 rules, each with a plain-English reason shown in interactive search: TV episodes named like albums, singles, lone tracks, "feat." appearances, VA compilations, another album by the same band, other artists with a similar title, best-ofs, password/exe malware, per-file indexer junk… Every rule exists because of a real misgrab, and every one has a test. |
| A single track gets imported as "the album" | Downloads are imported only when the files **match the album's tracklist**. Otherwise they wait in the queue with the reason and an *Import anyway* button. |
| A broken release is retried forever | Failed downloads are blocklisted (by name *and* size — the same upload is often listed under several names) and the next-best release is grabbed; after repeated failures it stops and tells you. |
| Coming from Lidarr | **Import from Lidarr** reads your Lidarr (URL + API key) or a Lidarr backup zip and brings over artists with their monitored albums, profiles, indexers, download clients and path mappings. |
| Your existing library is a mess | **Library Import** adopts existing folders, **Organize** renames and merges them into a clean structure, and **Wrong Files → Reconcile** works out what mislabeled folders really contain and fixes them. |
| No CDs | **Rip CDs on any computer** straight into the library — identified by Disc ID, verified against AccurateRip, encoded to FLAC. |

## A tour

<p align="center"><img src="docs/screenshots/library.jpg" alt="Library" width="100%"></p>

<table>
<tr>
<td width="50%"><img src="docs/screenshots/artist.jpg" alt="Artist page"><br><b>Artist pages</b> — albums grouped by type, per-album monitoring, track progress, quality and status at a glance.</td>
<td width="50%"><img src="docs/screenshots/album-files.jpg" alt="Tracks and files"><br><b>Every file, every path</b> — the folder on disk, where new imports go, and the exact file, size and bit depth of each track.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/interactive-search.jpg" alt="Interactive search"><br><b>Interactive search that explains itself</b> — scores, quality, and the reason for every rejection. Grab anything anyway.</td>
<td width="50%"><img src="docs/screenshots/rip-cd.jpg" alt="Rip CD"><br><b>Remote CD ripping</b> — the drive is in your laptop, the library is on your server. 12/12 tracks verified by AccurateRip.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/naming.jpg" alt="Naming"><br><b>Naming with live examples</b> — use artist, album and track tokens, including MusicBrainz disambiguation comments, and preview the result as you type.</td>
<td width="50%"><img src="docs/screenshots/wanted.jpg" alt="Wanted"><br><b>Wanted</b> — missing albums, cutoff upgrades and wrong files, each with one-click search.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/buddies.jpg" alt="Audarr Buddies private library sharing"><br><b>Audarr Buddies</b> — share your whole library or selected artists with a trusted friend, with encrypted outbound connections and automatic reconnection.</td>
<td width="50%"><img src="docs/screenshots/youtube-library.jpg" alt="YouTube Music liked songs and playlists in Audarr"><br><b>Your YouTube Music library</b> — browse likes and owned playlists, filter songs, and match artists before choosing any downloads.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/google-signin.jpg" alt="Built-in read-only Google sign-in"><br><b>Connect with Google</b> — built-in, verified read-only sign-in. No Google Cloud setup or cookie copying.</td>
<td width="50%"><img src="docs/screenshots/buddy-sharing.jpg" alt="Choosing which artists to share with an Audarr buddy"><br><b>Your sharing choices</b> — choose a separate sharing policy for each buddy. Nothing is shared until you choose it.</td>
</tr>
</table>

<p align="center"><img src="docs/screenshots/phones.png" alt="Audarr on a phone" width="80%"><br>
<b>Installable on your phone</b> — a real mobile layout and a PWA you can add to your home screen.</p>

<p align="center"><img src="docs/screenshots/phones-0.9.1.png" alt="Rip CD, mass editor and restore on a phone" width="100%"></p>

## Features

### New in 0.9.24

- **Artist images:** upload or paste an image URL, preview the result, and save it to an artist. Custom images are included in configuration backups.
- **Source priority:** choose the order of Usenet, torrents and Soulseek. Opt in to automatic Soulseek searching when desired; matches and quality are checked before import.
- **Torrent support:** connect Torznab indexers and qBittorrent (Web API 2.16.2 or newer), including indexers imported from Prowlarr. Audarr requests that torrents stop when complete and, by default, removes them after a successful import. Peers may upload pieces during a download. [Download source setup](docs/download-sources.md).

### New in 0.9.19

- **Automatic song imports:** confident artist/title/audio-duration matches import without another prompt. Only uncertain recordings need your help in Activity.
- **Soulseek:** connect slskd, search peers and select files without leaving Audarr. Use a shared completed-download spool, including when slskd runs on another computer. [Setup guide](docs/soulseek.md).
- **Optional YouTube provider:** install a separate verified package from Plugins → Browse plugins. Queue multiple playlist songs or an artist's missing songs. Google sign-in remains read-only and separate from the provider.
- **Indexer-first fallback:** check each album once, then choose another source for songs with no suitable release. These manual searches do not download automatically, and failed/incomplete searches are labeled honestly.
- **Track matching for packs:** select and map individual downloaded files; skip the rest. Restart-safe choices protect against changed files and tracklists. [Track import guide](docs/track-match-import.md).

Explore the [Plugins page](https://apristel.github.io/audarr/plugins.html) for source options, one-click installation and setup.

### Song recognition

- **Identify nearby music:** tap the microphone beside search and listen for up to 15 seconds. Review the match, then choose an artist, album or single song to add through Audarr’s existing pickers.
- **Keep your discoveries:** open Song history to revisit identified tracks from any of your devices. Recognition never starts downloads automatically.
- Docker and the refreshed Windows installer include FFmpeg and SongRec. Microphone access needs HTTPS or localhost; source installs require those tools separately. [Setup and privacy](docs/song-recognition.md)

**Installed an earlier Windows package without the recognition tools?** Update to 0.9.19, or run the [latest installer](https://github.com/apristel/audarr/releases/latest) over the same installation and data folders. Your settings and library are preserved.

### Included in 0.9.17

- **Optional authenticator 2FA:** scan a QR code with your authenticator app, confirm a code, and save ten single-use recovery codes. No Google Cloud registration or external authentication service is needed.
- **Straightforward recovery:** use a recovery code with your password if your phone is unavailable; replace codes or turn off 2FA with password-and-code verification.
- Sign-in works with reverse proxies and browser gateways, with signed login-page tokens and clearer connection errors. Existing API-key integrations keep working.
- [Authenticator setup and recovery guide](docs/two-factor-authentication.md)

### Included in 0.9.16

- **Library health:** review missing or damaged files, incomplete albums, possible duplicates, tag issues and artwork without automatic changes.
- **Edition preferences and search details:** choose the edition you want, preview tracklist changes, and understand saved release-search decisions.
- **BuddySync:** automatically copy new music from chosen buddies while keeping your existing collection. Enable it per buddy inside **Sharing**.
- **[AudarrSync](sync/README.md):** a separate Windows/server companion for an encrypted, resumable one-way mirror, including recoverable source removals. Set it up under **System → AudarrSync**.
- Smarter buddy copies skip owned tracks and offer eligible quality upgrades. Existing buddy features work across different app versions.
- Cleaner Buddies controls and an artist-level **Monitor all / Unmonitor all** toggle.

### Included in 0.9.14

- **Find albums beyond the first page.** Search structured music and text results, then older pages when needed, using the album decision engine to stop on a usable match.
- **Handle collaborative credits.** Recognize the album’s credited lead and lineup without relaxing checks for unrelated artists or wrong albums.
- **Explain unsuccessful searches.** History separates empty results, rejected releases and incomplete searches, with saved rejected titles, reasons and the queries/pages checked.
- **Respect indexer limits.** Keep partial results, honor rate-limit cooldowns, and finish searches within a shared time budget.

### Included in 0.9.13

Give your instance a **buddy avatar**: upload or paste a picture, crop it, and share it automatically with approved buddies. Images travel over the existing encrypted connection and are included in database backups.

The updated [Home Assistant integration](https://github.com/apristel/ha-audarr) adds buddy avatars and connection sensors, library browsing, artist/album/song copy choices, destination/profile review and copy activity with retry/cancel controls. The full buddy workflow stays inside HA.

Search result icons no longer overlap headings, and artist search handles older buddies correctly. The [website](https://apristel.github.io/audarr/) now features the HA card and its buddy workflow.

### Included in 0.9.12

- Select multiple buddy artists and copy their available music in the background, with saved copy reports.
- Search local artists, albums and songs first, then buddy libraries, with source labels and Copy actions. Download mode offers an explicit Usenet fallback when there are no library matches.
- **Settings → Library Only** controls optional features individually. Calendar, Discover, YouTube and CD ripping are off by default in this mode; enabled Buddies remains searchable. The top bar stays within your libraries.
- A wider, responsive Buddy Browser filter. [Library Only guide](docs/library-only.md)

### Library and setup features

- Optional, resumable **setup wizard**, including Lidarr migration guidance and connection tests.
- **Library Only mode** without download nags or automatic release searches.
- A grouped, customizable sidebar and clickable health messages.
- Library search across **artists, albums and songs**.
- **Identify song** from the microphone next to the search bar. Review an artist, album or single song to add. Open **History** in the same dialog to revisit matches saved on your Audarr server. Microphone access needs HTTPS (or localhost). Docker and Windows include FFmpeg and SongRec. For source installs, make both commands available on the Audarr server's PATH. SongRec uses an unofficial Shazam interface and needs internet access.
- **Explore → Buddy Browser** opens everyone's shared artists immediately, with artwork and source labels. Choose a buddy, open a full artist page, and browse albums and tracks. **Manage → Buddies** holds connections and sharing choices. Search is optional.
- Cleaner album details, artwork upload/URL previews, and optional **cover embedding** into supported track files.
- Windows updater recovery, **Restart Audarr**, and desktop/Start menu shortcuts.

- Optional [authenticator two-factor authentication](docs/two-factor-authentication.md), with QR setup and single-use recovery codes.

[Getting started and feature guide](docs/getting-started.md)

### Windows upgrade notice: 0.9.10 and earlier

**Manually run [AudarrSetup-0.9.19.exe](https://github.com/apristel/audarr/releases/download/v0.9.19/AudarrSetup-0.9.19.exe) over your existing installation once.** Keep the same installation and data folders; your library, settings and buddy connections are preserved. Use in-app updates from **0.9.11 onward**.

If the old updater is stuck at “already installing,” press **Win + R**, enter **services.msc**, find **Audarr**, and choose **Restart**, then run the downloaded installer. Restarting alone does not install the update. Sign-in mode users can sign out and back into Windows first.

### New in 0.9.10

- **Buddy names:** name a connection during setup and rename it any time. Names are private to your instance, survive reconnects, and identify whose shared library you are browsing.
- **YouTube artist review:** browse Songs or Artists, add artists individually or in a reviewed batch, recognize aliases already in your library, and confirm suggested song matches.
- **Artwork fixes:** prefer local covers, try release artwork when group artwork is missing, and avoid covers from the wrong artist or album.

### New in 0.9.9

- **In-app music player:** play library albums or individual tracks, with a persistent player, queue, seeking, volume, and previous/next controls.
- **Audarr Buddies:** optional private sharing, whole-library or selected-artist access, manual artist/album/song copies, encrypted outbound connections, and automatic reconnect/resume.
- **Simple Google sign-in:** verified read-only access without creating a Google Cloud project, registering an app, or copying cookies.
- **YouTube Music browsing:** import likes and owned playlists, filter songs, and match missing artists without leaving the playlist. Nothing downloads automatically.
- **Discover:** recommendations from your library and saved playlists, custom inspirations, and reversible dismissals; works without YouTube sign-in.
- **Artist and album choices:** adding an artist defaults to all albums, with options to choose albums or individual songs. Clear whole-album automatic and interactive search actions.
- **Live progress:** Activity badges, downloads, album statuses, library totals and other background views update without reloading.
- **Clearer updates and recovery:** a Check now button, correct release notes after upgrades, search retry feedback, and clickable import-attention notices.

### Library and everyday tools

**In-app music player** — play an album in order or an individual library song, with a persistent player,
seek and volume controls, previous/next and a play queue. Playback continues as you browse Audarr.
Uses your existing Audarr login and streams original files; browser format support applies (no transcoding).

**Audarr Buddies** — invite someone you trust, share your entire library or selected artists,
and browse and manually copy artists, albums or individual songs. Outbound encrypted relay connections need no
public Audarr address or router changes. Name each buddy during setup and rename existing connections in place. Names are private to your instance. Off by default, with the tab hidden until enabled in Settings → General.
See the [Buddies guide](docs/buddies.md).

**Discover** — personalized artist suggestions, artists from saved playlists, and more adventurous
connections, with portraits, album previews, custom inspirations, and reversible dismissals. Works without a YouTube
connection or another API key. Browsing never starts downloads. See the [Discover guide](docs/discover.md).

**Choose songs and browse YouTube Music** — choose individual songs from an artist or album and review releases before downloading;
import and browse YouTube Music likes and playlists without starting downloads.
See the [song selection and YouTube Music guide](docs/song-selection-youtube-preview.md) for connection steps and API limitations.
**Google-verified sign-in is built in.** Choose **Connect with Google**, copy the short code, and approve read-only access on Google's page. No Google Cloud account, app registration, client secret, or browser cookies are needed. Audarr imports music-category likes and playlists you own; you choose what happens next.
Docker and Windows include the dependencies; source installs can use `pip install -r requirements.txt`.

**Library** — poster & table views, sorting, filters · mass editor with *Select all* and *monitor all / missing / none*
albums · *Monitor all albums* per artist · Add New (MusicBrainz search) · Library Import (adopt existing folders, or
*Import all*) · Import from Lidarr (live, or from a Lidarr backup zip — keys included) · owned EPs/singles/live albums outside your profile are tracked automatically · Organize
(one folder per album, renamed to your format, duplicates merged — always previewed first) · Wrong Files → Reconcile
(other edition / other album / duplicate / other artist — fixed and re-searched) · Calendar

**Getting music** — automatic, RSS and scheduled missing/cutoff searches · interactive search · quality profiles with
cutoff & upgrades · metadata profiles · Newznab indexers (one-click import from Prowlarr) · NZBGet and SABnzbd ·
remote path mappings · blocklist · failed-download handling

**Importing** — tracklist matching (tags + filenames, decorations like "(Produced By …)" ignored) · edition picker per
album · zip/rar/7z unpacking · rename tokens · move/copy/hardlink · permissions · recycle bin · cover art & extras

**CD ripping** — ripping stations on any Windows PC (one small program, nothing installed, paired with a code) · the
Audarr PC's own drive as the built-in *This PC* station · MusicBrainz Disc ID ·
drive read-offset correction · AccurateRip v1/v2 verification · automatic re-reads of tracks that don't verify (drive
cache flushed) · test & copy for unknown discs · FLAC with full MusicBrainz tags and cover art

**Runs anywhere** — Docker (AMD64 and ARM64) · Unraid template · Windows installer (as a service, or at sign-in for NAS shares;
switchable later) · installable PWA with a real phone layout · behind Cloudflare / IIS / nginx

**Metadata** — public MusicBrainz, or your own mirror as an explicit choice (Settings › Metadata checks it before
switching; [guide + script](docs/musicbrainz-mirror.md)) · international names matched properly (Røyksopp,
*Ágætis byrjun*, Beyoncé, KoЯn) · artist photos (Deezer) and biographies (Wikipedia)

**Safe by default** — home-network only until you set a password · forwarded addresses believed only from your own
proxy · cross-site requests refused · sign-in lockout · sessions end on password change · deletes limited to album
folders and download leftovers, never a root folder · executables in releases refused · every rule covered by tests

**Everything else** — Queue / History / Blocklist · health checks · tasks · logs · scheduled backups with one-click
restore (also from a file — move a Docker install to Windows or back) · Webhook & Plex
notifications · forms/basic login + API key · dark & light themes · REST API (`/api/v1`) · durable SQLite job queue
(work survives restarts) · update check with one-click install on Windows (System › Updates) · pure Python standard library, no dependencies

**Home Assistant** — a companion [integration and card](#home-assistant): sensors, buttons, a release calendar, a wanted
to-do list, live grab/import/rip events, actions, and a card where you browse every artist › album › track

## Quick start

```bash
docker run -d --name audarr -p 8690:8690 \
  -e PUID=1000 -e PGID=1000 -e TZ=America/Chicago \
  -v /path/to/audarr-config:/config \
  -v /path/to/downloads:/data/downloads \
  -v /path/to/music:/data/media/Audio \
  --restart unless-stopped ghcr.io/apristel/audarr:latest
```

Or with Compose:

```yaml
services:
  audarr:
    image: ghcr.io/apristel/audarr:latest
    container_name: audarr
    environment:
      - PUID=1000                      # the owner of your music library
      - PGID=1000
      - TZ=America/Chicago
    volumes:
      - ./config:/config
      - /path/to/downloads:/data/downloads   # the SAME path your download client uses
      - /path/to/music:/data/media/Audio
    ports:
      - "8690:8690"
    restart: unless-stopped
```

**Windows:** download **[AudarrSetup.exe](https://github.com/apristel/audarr/releases/latest)** from the latest release
and run it. Python, FLAC, 7-Zip, FFmpeg and SongRec are bundled — nothing else to install. The installer asks one question:

- **Start when I sign in** — pick this if your music is on a **network share** (NAS, `\\server\Music`, mapped drive).
- **Windows service** — runs before anyone signs in, but can only see local disks.

You can switch later in Settings. Settings and the database live in `C:\ProgramData\Audarr`; upgrading is running the
newer installer. The CD drive in that PC works straight away as the **This PC** ripping station.

**Unraid:** Docker → *Add Container* → *Template repositories*, add
`https://github.com/apristel/audarr`, then pick **Audarr** — or paste the template URL
`https://raw.githubusercontent.com/apristel/audarr/main/unraid/audarr.xml`. Map *Downloads* to the same share your
download client uses.

Open `http://your-server:8690`. The optional setup wizard guides you through security, folders, existing-library import and connections. Choose **Library Only** if you do not want download services. You can pause or reopen the wizard from Settings.

For manual setup:

1. **Settings › Media Management** — add your music root folder (one sub-folder per artist).
2. **Settings › Indexers** — add Newznab indexers, or *Import from Prowlarr*.
3. **Settings › Download Clients** — add NZBGet or SABnzbd (use a `Music` category).
4. **Library Import** to adopt the artists you already have — or **Import from Lidarr** to bring your whole Lidarr
   setup over — or **Add New**.
5. **Settings › General** — set a username and password.

Build it yourself: `docker build -t audarr .` — or without Docker: `python3 -m audarr --config ./config` (Python 3.11+, no packages needed; `flac` and `7z` on the PATH
enable CD ripping and packed releases).

### Coming from Lidarr

<img src="docs/screenshots/lidarr-import.jpg" alt="Import from Lidarr" width="100%">

**Library Import › Import from Lidarr** reads a running Lidarr (URL + API key) or a **Lidarr backup zip** and brings
over your artists with each album's monitored state, quality and metadata profiles, indexers, download clients and
remote path mappings. Lidarr is only read — keep it running side by side until you're happy. A backup zip also carries
the indexer keys and passwords that Lidarr's API hides; with a live Lidarr you type those in during the import.

**Backups** (System › Backup) restore with one click, or from a file — the same way to move Audarr between Docker and
Windows.

**Big library? Run your own MusicBrainz mirror.** The public server allows one lookup per second, while a mirror makes
adding and refreshing artists instant. [The mirror guide](docs/musicbrainz-mirror.md) has a script that checks your
machine and asks before downloading anything. Then choose **Settings › Metadata › My own MusicBrainz mirror**.

## Ripping CDs

<img src="docs/screenshots/rip-cd.jpg" alt="Rip CD" width="100%">

Your server has no CD drive — your laptop does. Open **Rip CD › Add ripping station**, download **AudarrRipper.exe**
on the computer with the drive and run it (Windows 10/11; it uses the .NET Framework built into Windows). Insert a CD:

1. The ripper reads the disc's table of contents; Audarr finds the exact pressing by its **MusicBrainz Disc ID**.
2. Pick the release (cover art and track list shown) and click **Rip to library**.
3. The ripper reads the audio with your drive's **read offset** applied and uploads it.
4. Audarr checks every track against **AccurateRip** (other people's rips of the same pressing) and re-reads any that
   don't match, encodes **FLAC**, tags it, adds cover art and imports it like any download.

The ripper is new and unsigned, so Windows SmartScreen may ask once (*More info → Run anyway*).

## Home Assistant

**Buddy status, profile avatars and copies—entirely inside HA.** Browse all shared libraries or one buddy, pick artists/albums/songs, review destination and profiles, then follow progress, retry or cancel in the card.

[![Home Assistant buddy card](docs/screenshots/ha/buddy-status.png)](https://github.com/apristel/ha-audarr)


<p align="center"><img src="docs/screenshots/ha/card.jpg" alt="The Audarr card in Home Assistant" width="70%"></p>

**[ha-audarr](https://github.com/apristel/ha-audarr)** puts Audarr in Home Assistant: the library on your dashboard,
live events for automations, and actions to manage it.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/ha/browse-artists.jpg" alt="Browse artists"><br><b>Browse the library</b> — every artist, with a search box and how many of their albums you have.</td>
<td width="50%"><img src="docs/screenshots/ha/browse-artist.jpg" alt="Artist with albums"><br><b>Drill into an artist</b> — albums by type, newest first, badged complete ✓, partial (14/18), missing or downloading.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/ha/album.jpg" alt="Album tracks"><br><b>Tap any album</b> — its track list with length, file quality and a ✓ for every track you have.</td>
<td width="50%"><img src="docs/screenshots/ha/album-missing.jpg" alt="Missing album"><br><b>Missing albums</b> show what's not there yet, with <i>Search now</i> one tap away.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/ha/card-wanted.jpg" alt="Wanted albums"><br><b>Wanted albums with covers</b> — a 🔍 on each cover searches for it right away.</td>
<td width="50%"><img src="docs/screenshots/ha/phones.jpg" alt="On a phone"><br><b>Made for phones too</b> — the pop-up becomes a bottom sheet.</td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/ha/add-artist.jpg" alt="Add an artist from Home Assistant"><br><b>Add artists from Home Assistant</b> — search MusicBrainz, then choose folder, monitoring and profiles, like in Audarr.</td>
<td width="50%"></td>
</tr>
</table>

What you get:

- **Card** (`custom:audarr-card`, loaded automatically, with a visual editor): library numbers, live downloads with
  covers, CD rip progress, recently added, upcoming releases, wanted albums, an all-artists grid, the library
  browser shown above, and **Add artist** (search MusicBrainz, pick folder, monitoring and profiles, add).
- **Sensors:** artists, albums, tracks, library size, missing albums, upgrades wanted, wrong files, downloading (with
  progress), blocked downloads, health issues, last added (with cover), next release, CD ripping (with progress).
  **Binary sensors:** problem, ripping, ripping station online.
- **Buttons:** RSS sync, search all missing, refresh all artists, rescan library, back up now.
- **Calendar** of album releases, a **to-do list** of wanted albums (tick one to search for it), and an **update**
  entity for new Audarr releases.
- **Events** for automations, pushed the moment they happen: `audarr_grab`, `audarr_import`, `audarr_failure`,
  `audarr_rip`. The integration sets up Audarr's webhook for you.
- **Actions:** search for or add an artist, search for an album, monitor albums, remove or force-import a download,
  run any Audarr command.

Covers go through Home Assistant's own login, so your Audarr API key never reaches the browser.

### Install it

Needs **Audarr 0.9.5 or newer** and Home Assistant 2025.1 or newer.

1. Add the repository to Home Assistant:
   - **Home Assistant 2026.11 and newer:** **Settings › Marketplace › ⋮ › Add from link**, paste
     `https://github.com/apristel/ha-audarr` and choose **Integration**. (The Marketplace asks you to connect a GitHub
     account for custom links.)
   - **Older versions, with HACS:** **HACS › ⋮ › Custom repositories**, add `https://github.com/apristel/ha-audarr`,
     type **Integration**.
2. Open **Audarr** in the list, **Download**, then restart Home Assistant.
3. **Settings › Devices & services › Add integration › Audarr.** Enter Audarr's address (for example
   `http://192.168.1.10:8690`) and its API key (Audarr › **Settings › General**).
4. Edit a dashboard › **Add card** › **Audarr**.

Manual install: copy `custom_components/audarr` from the [ha-audarr repository](https://github.com/apristel/ha-audarr)
into your Home Assistant `config/custom_components/` folder and restart. More card options and automation examples are in
the [ha-audarr README](https://github.com/apristel/ha-audarr#readme).

## Behind a reverse proxy

Audarr reads the visitor's real address from `CF-Connecting-IP`, `X-Forwarded-For` or `X-Real-IP`. Until a password is
set it only answers on your home network, so publishing it through Cloudflare, IIS or nginx never exposes an open
instance. Login pages, the manifest and icons are public so the sign-in page and phone install work. Keep rippers on
your LAN address (**Rip CD › Ripping options › Ripper connects to**) — rips upload hundreds of megabytes.

## API

Everything in the UI is a REST call under `/api/v1`, authenticated with the `X-Api-Key` header (Settings › General).
Main resources: `artist`, `artist/lookup`, `album`, `release` (interactive search / grab), `queue`, `history`,
`blocklist`, `wanted/missing`, `wanted/cutoff`, `wanted/mismatch`, `reconcile/{album}`, `calendar`, `command`
(RefreshArtist, AlbumSearch, ArtistSearch, MissingAlbumSearch, RssSync, RescanLibrary, OrganizeArtist, OrganizeAll,
Backup…), `rip`, `rootfolder`, `qualityprofile`, `metadataprofile`, `indexer`, `downloadclient`, `remotepathmapping`,
`notification`, `config/{section}`, `system/status`, `health`, `log`, and `summary` (everything a dashboard needs in
one call: status, health, library numbers, queue, recent imports, upcoming releases, ripping stations).

## Development

```bash
python3 -m unittest discover tests     # matching rules, security, and end-to-end scenarios against
                                       # a fake MusicBrainz / Newznab / NZBGet with real FLAC & MP3 files (needs ffmpeg, flac)
python3 -m audarr --config ./config    # run locally
```

The ripper (`ripper/`) is a .NET Framework 4.8 console app; `dotnet build -c Release ripper/` builds it on any OS.

## Roadmap

- Code-signed ripper and installer, macOS/Linux ripping stations
- Import lists (Last.fm, Spotify)
- Per-track manual matching in Manual Import

Ideas and bug reports are welcome: [open an issue](https://github.com/apristel/audarr/issues/new/choose). Security
problems: please report them [privately](SECURITY.md).

## Made by

Audarr is written and maintained by **[apristel](https://github.com/apristel)**: a home-lab music manager built because
the existing one kept grabbing TV episodes and calling them albums. If it sorts out your library too, a ⭐ on the repo
is the nicest way to say so.

[Website](https://apristel.github.io/audarr/) · [Releases](https://github.com/apristel/audarr/releases) ·
[Changelog](CHANGELOG.md) · [Issues](https://github.com/apristel/audarr/issues)

## License

Audarr is free software under the **GNU General Public License v3.0** — see [LICENSE](LICENSE).
You may use, study, share and modify it; if you distribute a modified version, you must publish its source under the
same license.
