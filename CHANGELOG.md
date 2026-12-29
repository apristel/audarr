# Changelog

## [0.9.42] — 2026-12-29

- Soulseek searches now share a pacing queue, including simplified retries. Settings → Download Clients → Soulseek defaults to 8 evenly spaced searches per minute. Transfer slots are independent. Audarr waits on HTTP 429 and pauses searches while slskd reports a disconnect (#15).
- Choose Check for upgrades on an artist or album. Select multiple artists in Mass editor or check albums on an artist page. Checks run in source order and skip missing tracks and files already at cutoff. Keep the review open while searching. Nothing is queued until you select tracks and confirm (#16).
- Selected indexer upgrades may fetch a whole release. Import checks the actual file quality before replacing an existing track. Soulseek matches still require recording and quality checks.

## [0.9.41] — 2026-12-23

- Artists loads faster on large libraries. Audarr adds an index for album counts and disk usage automatically at startup (#13).
- Artist scans keep existing file assignments when folder names or tags are ambiguous. An exact title such as Infinite EP now takes priority over a similar album named Infinite (#14).
- If a previous refresh already assigned files to the wrong album, use Manual Import to select the intended album. Existing files do not need to be downloaded again.

## [0.9.40] — 2026-12-20

- One CUE sheet can now split multiple FLAC files, including a different file for each vinyl side. Keep them together, with consecutive track numbers and a FILE line per side. Times can restart at zero for each file.
- Automatic downloads use the same split as Manual import → Split and import. Manual preview checks every source before import and preserves the originals.
- Includes sortable History, the Download flow panel, confirmed Soulseek matches and cleanup of replaced rejections.

## [0.9.39] — 2026-12-20

- Sort Activity history by any column across all pages. Click again to reverse the order.
- Remove completed now also clears uniquely matched zero-byte Soulseek rejections that lost their batch ID after a replacement was queued. Partial transfers and ambiguous matches stay untouched.
- Includes the Download flow panel and explicit Soulseek title confirmation fix.

## [0.9.38] — 2026-12-20

- Download Clients now shows the automatic album search order, selected clients, skipped sources and manual providers, with a shortcut to Search settings.

## [0.9.37] — 2026-12-20

- Choose tracks now honors explicit Soulseek matches when titles differ, including remastered editions. Automatic imports still require matching titles. File and destination checks remain in place.

## [0.9.36] — 2026-12-20

- The Add download client dialog now uses eight aligned buttons with consistent names, type labels and keyboard focus. The layout switches to a single column on phones.
- Includes YouTube in Find another source when available, slskd restart recovery, and the new torrent clients and slot controls.

## [0.9.35] — 2026-12-20

- **Activity → Find another source** offers YouTube when the provider is installed and enabled. Search for a recording or paste a video link. Works for one song or multiple rejected Soulseek requests. A request is replaced only when its new download is successfully queued.
- Includes verified restart recovery for slskd, automatic and manual slot controls, Soulseek under Download Clients, and Transmission, Deluge, rTorrent and aria2 support.

## [0.9.34] — 2026-12-20

- Reconnect interrupted Soulseek transfers after slskd restarts without a batch ID. Recovery checks the original batch, peer, filename, size and restart time. Only the matching completed file is moved into its own import folder.
- Preserve peer rejection details after a retry in slskd.
- Includes Transmission, Deluge, rTorrent, aria2 and Find another source in Activity from 0.9.33.

## [0.9.33] — 2026-12-20

- Add Transmission, Deluge Web, rTorrent (HTTP XML-RPC) and aria2 under Settings → Download Clients. Torrent imports copy files. Removing jobs in rTorrent and aria2 leaves the source files on disk.
- In Activity, choose Find another source or search for all rejected Soulseek songs together. Audarr skips the previous peer and keeps the original request until a replacement is queued. Choose tracks appears only when there is audio to review.
- Includes Soulseek setup under Download Clients and automatic or manual slot limits.

## [0.9.32] — 2026-12-20

- **Settings → Download Clients → + → Soulseek (slskd)** adds or edits the same connection shown in Plugins. The client card shows its slot count and mode. First-time setup also supports testing slskd.
- Activity explains when a sharing peer rejects a request or no longer shares the file. Choose another source for those tracks.
- Includes automatic slot detection, manual override and the four-slot fallback from 0.9.31.

## [0.9.31] — 2026-12-20

- Soulseek download slots now default to Automatic. Audarr reads the running slskd limit when permitted and falls back to four slots otherwise. Existing saved limits remain manual.
- Choose Plugins → Soulseek → Configure service to override the limit. Audarr warns if it exceeds a detected server limit. No extra permissions are required for manual mode.

## [0.9.30] — 2026-12-20

- **Manual import for FLAC + CUE (#10).** Open the destination album, choose Manual import and select the folder. Review the track list and choose Split and import. The original pair stays in place. New whole-album downloads split automatically.
- **Soulseek (#8).** Includes the recording checks, cleanup, download slot limit, simpler search retries and delayed search response fixes from the preceding updates. Set Download slots to the capacity available in slskd (4 by default).

## [0.9.29] — 2026-12-20

- Soulseek search (#8) waits for slskd to finish saving peer responses before reading them. Slow searches now report a timeout instead of silently showing no sources.
- Includes the slot limit, search retries, recording checks and completed transfer cleanup from 0.9.27 and 0.9.28.

## [0.9.28] — 2026-12-20

- Soulseek search (#8) retries without short query words when peers miss the full title. Original artist and track checks still apply.
- Download slots in Soulseek settings control how many songs are sent to slskd at once (default 4). Extra songs wait in Audarr so they avoid slskd’s local queue timeout. Missing batches are flagged for review.

## [0.9.27] — 2026-12-20

- Soulseek now checks the song portion of filenames and blocks conflicting recording titles even during manual match review.
- Remove completed now clears imported and cancelled Audarr transfers from slskd. Cancelled tracks can be selected again. Other clients’ transfers are left alone.
- With failed download retries enabled, timed-out or errored transfers get one fresh attempt after slskd finishes its own retries. Cancellations are respected.

## [0.9.26] — 2026-12-20

- **Find missing songs directly from an album.** Choose Soulseek or YouTube under Tracks & files to start looking for missing songs. Review the recordings, stop a long search, or download the ready matches while keeping unresolved songs open. Downloads still require confirmation in this flow.
- **Soulseek search (#8).** Retry simpler queries when the first search returns no matches. Artist checks still apply. Results without a known length remain manual choices.
- **Album artwork (#9).** Album images now carry their MusicBrainz identity so a reused library number cannot serve another album’s cached cover.
- **FLAC + CUE (#10).** Album imports can split one FLAC image using a matching cue sheet. FFmpeg is required. Audarr checks the split lengths before passing the tracks through normal matching.
- **Individual albums.** On an artist page, use **Add an album** to keep one release outside your metadata profile.
- **Named collections (#11).** Under Add New Artist, choose Add album to a collection. Paste a MusicBrainz release or release-group link or ID. Reuse a collection name to add albums individually without monitoring the entire Various Artists catalog.
- **SABnzbd (#12).** Completed jobs are removed from history even when SABnzbd reports an empty queue deletion. Other client errors still surface.

### Upgrade

Back up your configuration first. Docker users can pull `ghcr.io/apristel/audarr:0.9.26` or `:latest` and recreate the container with the same mounts. Windows users on 0.9.11 or later can use the in-app update. Reopen installed web apps after upgrading to refresh the cover cache.

## [0.9.25] — 2026-12-15

- **More reliable library scans.** Refreshing an artist while downloads are importing no longer races to register the same file. Repeated scans and overlapping album folders are handled safely, and files belonging to another artist remain untouched.

### Upgrade

Back up your configuration before updating. Docker users can pull `ghcr.io/apristel/audarr:0.9.25` or `:latest` and recreate the container with the same mounts. Windows installations on 0.9.11 or later can use the in-app update; older versions need one manual installer run over the existing installation.

## [0.9.24] — 2026-12-15

- **Choose artist images.** Upload a JPEG, PNG or WebP image or preview a public image URL on an artist page. Custom artist images take priority over automatic artwork and are included in Audarr configuration backups.
- **Prioritize download sources.** Set the order for Usenet, torrents and Soulseek under Settings → Search. Opt-in automatic Soulseek searches select suggested tracks within the quality profile, verify imported audio, and continue looking for missing tracks after a partial batch. Unsure matches remain in the queue for review.
- **Torrent clients and indexers.** Connect qBittorrent and Torznab indexers, including those imported from Prowlarr. Audarr requests that torrents stop at completion, copies music into the library, and removes completed torrents after a successful import when the existing Remove completed option is enabled. Blocked imports retain their source. BitTorrent may upload pieces during a download. qBittorrent requires Web API 2.16.2 or newer.
- **Safer cleanup and clearer health.** Torrent paths overlapping a library root are blocked before import or cleanup; Soulseek-only installations no longer show missing-indexer or missing-client warnings.

### Upgrade

Back up your configuration before updating. Existing library files, settings, connections and saved mixtapes are preserved. Docker users can pull `ghcr.io/apristel/audarr:0.9.24` or `:latest` and recreate the container with the same mounts. Windows installations on 0.9.11 or later can use the in-app update; older versions need one manual installer run over the existing installation. Time Machine audio snapshots require a separate backup of the `TimeMachine/` configuration directory.

## [0.9.23] — 2026-12-13

- **Disambiguation in naming settings.** Insert MusicBrainz artist and album disambiguation comments into supported folder and track formats using the new buttons in Settings → Media Management. The live examples illustrate both tokens; missing comments leave the token empty. Changing a format does not rename existing files until you organize them.
- **More reliable rejected requests on Windows.** Cross-site requests and unavailable or busy recognition uploads receive their error response before the connection closes, avoiding intermittent connection-aborted errors. Rejected uploads are not processed, and the cleanup is bounded in size and time.

### Upgrade

Back up your configuration before updating. Existing library files, settings, connections and saved mixtapes are preserved. Docker users can pull `ghcr.io/apristel/audarr:0.9.23` or `:latest` and recreate the container with the same mounts. Windows installations on 0.9.11 or later can use the in-app update; older versions need one manual installer run over the existing installation. Time Machine audio snapshots require a separate backup of the `TimeMachine/` configuration directory.

## [0.9.22] — 2026-12-11

- **Mixtapes by genre.** Browse and select songs by their embedded genre tags, or suggest a mixtape from a chosen genre. The background scan reads existing tags without changing your music; songs without genre tags do not appear in genre-filtered results.
- **Clearer album disambiguation.** MusicBrainz comments now appear in the album selection and details screens, and the album picker can filter by those comments. This makes similarly named albums easier to tell apart. Artist and album comments continue to be shown where MusicBrainz provides them.

### Upgrade

Back up your configuration before updating. Existing library files, connections and saved mixtapes are preserved. Docker users can pull `ghcr.io/apristel/audarr:0.9.22` or `:latest` and recreate the container with the same mounts. Windows installations on 0.9.11 or later can use the in-app update; older versions need one manual installer run over the existing installation. Time Machine audio snapshots require a separate backup of the `TimeMachine/` configuration directory.

## [0.9.21] — 2026-12-10

- **Library Time Machine.** Review and undo new file organization, custom cover changes and artwork embedding. Check current hashes, original-name conflicts and library links before restoring; keep byte-exact originals for file replacements, with a configurable 2 GB snapshot limit and recovery for interrupted undo. Access the full timeline in System or filter it from an album. Audio snapshots remain on the config volume and are excluded from standard configuration ZIP backups.
- **Sleeve Notes.** Add album notes, credits, sleeve images and PDF booklets directly on an album. Protect unsaved drafts and concurrent edits. Include notes and attachments in configuration backup/restore without changing music folders or sharing them with buddies.

- **Optional synced lyrics.** See the current timed line in the play bar using local `.lrc` sidecars or the new LRCLIB plugin. Click for the full view, which automatically follows the active line through playback and seeking. Save lyrics beside a song only when requested, preserving existing files and audio tags.
- **Audio identification during track matching.** The optional fingerprint plugin uses bundled FFmpeg and SongRec to recognize a short sample. Review the recognized artist and recording, then apply an eligible destination suggestion or choose your own. Identification never starts an import.
- **Independent feature-plugin updates.** A versioned capability protocol, separate official package catalogue and checksum-verified universal packages let these plugins update without a new Audarr release. Manage enable/disable, install/update and uninstall in Plugins; verified packages support offline reinstall. No additional API account is needed.
- **Existing-folder playback.** Play files from explicitly adopted album folders inside configured music roots, including flat compilation collections, while retaining path checks.

- **Make a mixtape.** Hand-pick songs across artists and albums, reorder and save your tracklist, play it in Audarr or export an M3U8 playlist. Automatic suggestions are optional.
- **Music Assistant.** Connect through its OpenSubsonic source to browse Audarr music and play saved mixtapes on supported players. A separate revocable key limits access to local-network browsing and streaming.
- **Help & guides.** Browse and search Audarr documentation inside the app, including Music Assistant, mixtapes, library organization and setup.

### Upgrade

Back up your configuration before updating. Existing library files and connections are preserved. Docker users can pull `ghcr.io/apristel/audarr:0.9.21` or `:latest` and recreate the container with the same mounts. Windows installations on 0.9.11 or later can use the in-app update; older versions need one manual installer run over the existing installation. Time Machine audio snapshots require a separate backup of the `TimeMachine/` configuration directory.

## [0.9.20] — 2026-12-10

- **Import compilations as albums.** Library Import distinguishes artist folders from flat album folders and CD subfolders. It reads album, album-artist, year and MusicBrainz tags, searches release editions and lets you review their tracklist before importing. The MusicBrainz search score is no longer presented as match confidence.
- **Correct a match yourself.** Every import row has Change match, including rows with suggestions. Search again or paste a MusicBrainz artist, release or release-group link while keeping the original folder. Ambiguous artists are not selected automatically, and compilation albums are excluded from bulk artist imports.
- **Keep existing music in place.** Reviewed albums are adopted without moving, renaming or rewriting files. Individual song-artist tags are preserved, each selected album starts unmonitored, and Various Artists never triggers a catalogue-wide discography import. Explicit album folders survive rescans and metadata refreshes. Changed folders and altered queued import plans require another review.
- **Plugins, inside Audarr.** A dedicated customizable sidebar menu has Installed and Browse plugins views. See package/connector status, configure sources, install or update YouTube, enable or disable providers, and uninstall managed packages while retaining downloaded music. Active YouTube downloads block uninstall; custom provider files are never removed. Browse and download Windows/portable packages and checksums directly without leaving for the website. Soulseek is clearly shown as an included connector to a separately running slskd service.
- Build and smoke-test both native AMD64 and ARM64 images before publishing the combined Docker tags.

### Upgrade

Back up before updating. Schema 22 adds the original folder path for individually adopted albums. Existing artists, library files, Google connections, buddy identities, two-factor enrollment and recovery codes are retained. Existing custom sidebar layouts gain Plugins without losing their saved order. Docker users can recreate with the same mounts using `ghcr.io/apristel/audarr:0.9.20` or `:latest` on AMD64 or ARM64. Windows 0.9.11+ can use the in-app update; older installations need the current installer over the same folders once.

## [0.9.19] — 2026-12-09

- **ARM64 Docker support.** The `0.9.19` and `latest` tags support Linux AMD64 and ARM64. Docker selects the matching architecture automatically. Native ARM64 builds include FFmpeg, SongRec, artwork, QR codes and buddy encryption, with audio-processing and startup smoke tests before publication. The original 0.9.19 AMD64 image and Windows downloads are retained.

- **Import the certain ones automatically.** Optional source downloads with matching artist, recording title and actual audio duration enter the library without another confirmation. Missing evidence, changed tracklists and possible live/remix/clean/version differences wait in Activity. Existing equal or better files are kept; automatic import can be turned off.
- **Soulseek inside Audarr.** Connect a separately running slskd service, search peer files, see quality and size, and queue selected songs from artists or imported playlists. Completed files use a dedicated shared spool outside library roots, with completion and size checks before import. Service credentials stay out of settings responses. Audarr does not configure library sharing automatically.
- **Optional YouTube download provider.** Install a separate, checksum-verified package from Settings → Download Clients. Windows has a self-contained provider executable; Docker/Linux use a portable package stored in the configuration volume. Google sign-in remains a separate read-only metadata connection; its credentials are never passed to the provider.
- **Batch songs and entire artists.** Select multiple playlist songs, or use an artist's Choose songs → Select missing songs. Check each album's indexers once, then choose another source for songs without a suitable release. Incomplete searches are not treated as missing releases. Searches never start downloads; duplicate requests and existing library audio are skipped.
- **Match tracks from a pack.** Manual Import and blocked downloads offer file-to-song mapping. Skip unwanted files and correct track matches without importing the rest of an album pack. Saved choices survive restarts and retries; changed files, duplicate destinations and changed tracklists are blocked before import.
- Add a [Plugins page](https://apristel.github.io/audarr/plugins.html) with setup instructions and real-world source workflows. Keep provider workers independent of Usenet checks and buddy transfers, and preserve cancellation across late responses and restarts.

### Upgrade

Back up first. The database migrates from schema 20 to 21 to retain reviewed file mappings. Existing library files, monitoring, Google connections, buddies, two-factor enrollment and recovery codes are retained. Both additional music sources are optional and disabled until configured; Library Only keeps acquisition off.

Windows 0.9.11 and newer can use the in-app update. For 0.9.10 and older, run the latest installer over the same installation and data directories once. Docker users can pull `ghcr.io/apristel/audarr:0.9.19` or `:latest` and recreate with the existing mounts. After moving/restoring a server, reconnect providers: Soulseek and Google connection credentials are excluded from normal backups.

Optional YouTube provider packages and their checksums are attached separately to this release. They are not bundled into the standard Audarr installer/image. FFmpeg and SongRec remain included in Windows and Docker.

## [0.9.18] — 2026-12-07

- **Windows installer repair:** bundle the official portable SongRec runtime and its included FFmpeg, verify the upstream download checksum, and make both tools available to Audarr automatically. Test installed decoding, offline fingerprint generation and service tool discovery. Windows users no longer need separate recognition-tool installation. If you installed the earlier 0.9.18 Windows package, run the refreshed installer over it once, keeping the same folders. This repair keeps version 0.9.18 and leaves Docker unchanged.
- **Identify song:** use the microphone beside the search bar to identify nearby music from a short recording. See listening progress, cancel recording by closing the dialog, and retry if the sample does not match.
- Review the recognized artist, album and song before choosing **Add artist**, **Add album** or **Add song**. Exact song/album suggestions still go through confirmation and release selection; recognition does not automatically download anything. Library Only keeps album/song download actions off.
- **Song history:** revisit identified songs from the dialog’s History button on any connected device. Repeated artist/title matches move to the top; history stores match details and timestamps, without recordings or fingerprints.
- Include FFmpeg and SongRec in Docker and the repaired Windows installer. Recognition decodes audio locally and sends an audio fingerprint through SongRec’s unofficial Shazam interface. HTTPS or localhost and browser microphone permission are required. Source installs need those optional tools installed separately. [Setup and privacy details](https://github.com/apristel/audarr/blob/main/docs/song-recognition.md).
- Handle microphone denial, unsupported recording formats, short/unreadable samples, busy recognition slots, provider failures and timeouts. Limit uploaded recordings to 2 MB, bound concurrent processing, and delete temporary samples after processing.
- Keep existing artist monitoring choices when adding a recognized album, and add a single-song selection flow that requires choosing the recording and edition.

### Upgrade

Take a normal backup first. The database migrates from schema 19 to 20 to store song-recognition history. Existing libraries, 2FA enrollment and recovery codes, Google connections, buddy connections and API keys are retained. Song recognition starts only when you choose Listen.

Windows 0.9.11+: use **System → Updates**. Windows 0.9.10 or earlier: run the latest installer over the existing installation once, keeping the same folders. Docker: pull `ghcr.io/apristel/audarr:0.9.18` or `:latest` and recreate with the existing mounts.

## [0.9.17] — 2026-12-05

- Add optional authenticator two-factor authentication under **Settings → General**: confirm the current password, scan a locally generated QR code (or enter its setup key), verify a six-digit code, and save ten single-use recovery codes.
- Require password and authenticator or recovery code before signing in when 2FA is on, including on the LAN. Enabling 2FA ends other browser sessions. Existing API-key integrations keep working.
- Add recovery-code replacement and authenticated 2FA disabling, with replay protection, expiring setup/login challenges and attempt limits. Authenticator secrets and recovery hashes are excluded from settings responses. [Setup guide](https://github.com/apristel/audarr/blob/v0.9.17/docs/two-factor-authentication.md).
- Keep recovery codes visible through background session changes and require acknowledgment before closing their dialog. Preserve them if a settings refresh fails; avoid freezing navigation while the dialog is protected.
- Fix sign-in from browsers and proxies that rewrite origin headers. Use a signed login-page token tied to an HTTP-only cookie, while rejecting forged or expired tokens. Show a useful error if the server or proxy returns HTML instead of JSON.

### Upgrade

2FA is **off by default**. Enable it in **Settings → General** after updating. Existing passwords, libraries, Google connections, buddy connections and API keys are retained; API-key integrations continue to work. No database migration from 0.9.16. Private 0.9.17 preview users keep their existing 2FA enrollment and remaining recovery codes.

Windows 0.9.11+: use **System → Updates**. Windows 0.9.10 or earlier: run the latest installer over the existing installation once, keeping the same folders. Docker: pull `ghcr.io/apristel/audarr:0.9.17` or `:latest` and recreate with the existing mounts.

## [0.9.16] — 2026-12-04

- **Library health:** scan existing files for missing, empty, changed or unreadable files, incomplete albums, possible duplicate tracks, tag issues, missing artwork and edition mismatches. Review findings without automatically changing your music.
- **Edition choices:** prefer standard, remastered, deluxe, anniversary, live, mono or stereo editions, with optional strict matching. Preview an album’s expected tracklist before applying a different edition; existing audio stays untouched.
- **Search details:** open saved search explanations from the album page to review queries, pages, candidate releases and rejection reasons without repeating the search. Private download URLs and credentials are excluded.
- **Smarter buddy copies:** skip owned songs, optionally copy eligible quality upgrades, and recheck before transferring to avoid duplicate work or downgrades. Existing buddy operations remain compatible across different app versions; newer capabilities are negotiated separately.
- **BuddySync:** opt in from a buddy’s **Sharing** settings to follow all shared artists or selected artists automatically. New music is copied on a schedule; your existing music is kept when the buddy removes theirs. Off by default.
- **AudarrSync 0.1.0:** install the lightweight companion on Windows or a Python 3.11+ server to mirror your managed library over an encrypted outbound connection. No inbound ports or full Audarr installation are needed at the destination. Download it from **System → AudarrSync** or this release.
- AudarrSync resumes interrupted copies, verifies checksums and reconnects automatically. Source removals affect only files the companion copied and move those files into local recovery, which is not automatically purged. Large removal plans need explicit review; unavailable sources, incomplete inventories and local edits prevent unsafe removals.
- Refresh the Buddies page with aligned invitation actions and cleaner connection cards. AudarrSync computers have their own System page; BuddySync stays inside Sharing.
- Toggle **Monitor all albums / Unmonitor all albums** from the artist page without triggering a search or deleting files.

### Upgrade

Take a normal backup before updating: the database migrates from schema 16 to 19 for edition preferences, BuddySync policies and sync-computer identities. Existing library files, profiles, monitoring and buddy sharing settings are retained. Both sync features are opt-in.

Windows 0.9.11+: use **System → Updates**. Windows 0.9.10 or earlier: run the latest Audarr installer over the existing installation once, keeping the same folders. Docker: pull `ghcr.io/apristel/audarr:0.9.16` or `:latest` and recreate with the existing mounts.

AudarrSync is a separate optional install. Windows users want **AudarrSyncSetup-0.1.0.exe**; servers use **audarrsync-0.1.0-py3-none-any.whl**. [Setup and recovery guide](https://github.com/apristel/audarr/blob/v0.9.16/sync/README.md).

## [0.9.15] — 2026-12-04

- Tighten the album/artist separator check after reviewing previously blocked misgrabs. Do not mistake **Alabama 3 — Blues** for **Alabama — #3** by taking the album number from the artist’s name.
- Reject a longer, different album title such as **Christmas Songs by Sinatra** when looking for **Songs by Sinatra**. Continue allowing dates and edition labels before the actual title, artist names containing hyphens, and collaborative artist credits.
- Includes the 0.9.14 fixes for older indexer pages, collaborative album searches, detailed search history, request-limit cooldowns and retry scheduling. No database migration; existing monitoring, profiles, files and buddy connections are retained.

## [0.9.14] — 2026-12-04

- Fix missed albums beyond the first 100 indexer results. Search both structured music and plain text forms when no usable release has been found, then follow older pages with bounded requests, deduplication and detection of indexers that ignore paging. Stop early on a release that passes the actual album decisions.
- Recognize an album’s credited lead before a long “with” or “featuring” lineup, without treating those names as global aliases. This fixes legitimate collaborative releases such as *Soul Junction* under John Coltrane. Keep suffixes such as Jr./Sr. intact and continue rejecting unrelated featured appearances.
- Fix album-title matching when words in a collaborator’s name also occur in the album title, including *Waylon & Willie*. Preserve the checks for wrong artists, other albums, compilations, individual files, executable names, quality profiles and blocklisted releases.
- Distinguish **Nothing found**, **No suitable release** and **Search incomplete** in History. New unsuccessful searches save sample rejected titles, every rejection reason, and the queries/pages checked; private download links and indexer API keys are excluded. Older history remains intact and is clearly marked as a previously reported reason.
- Keep partial results and show a warning when paging or a request fails. Bound album searches to a shared time budget to avoid running beyond common reverse-proxy timeouts.
- Respect indexer request limits: stop alternate queries after HTTP 429 or a Newznab request-limit response, share a cooldown with RSS, and honor `Retry-After` when provided. Report these searches as incomplete rather than claiming the album is unavailable.
- Do not postpone incomplete searches for another 12 hours. When every indexer is rate-limited, pause the bulk search rather than logging failures for all remaining albums.

### Upgrade

No database migration. Existing library files, monitoring, profiles, history and buddy connections are retained. Windows 0.9.11+ can use **System → Updates**; older installations need the current installer run over the existing installation once. Docker: pull `ghcr.io/apristel/audarr:0.9.14` and recreate with the existing mounts.

## [0.9.13] — 2026-12-04

- Add an instance-wide buddy avatar under **Manage → Buddies → Your buddy image**. Upload or paste a JPEG, PNG or WebP, or load a public image URL; drag and zoom the circular crop before saving. Images are resized to 256 × 256, stripped of uploaded metadata, and included in normal database backups.
- Share avatar updates and removals with approved buddies over the existing encrypted connection. Profiles refresh automatically on changes and reconnects. Invalid peer images are ignored without interrupting transfers; revoked buddies lose avatar access. Older peers retain their default icon until updated.
- Extend the dashboard summary with safe buddy connection metadata, avatar revisions and Library Only feature flags. The companion Home Assistant integration can display avatars and live connection sensors without exposing Audarr credentials.
- Home Assistant integration 0.1.8 adds combined/per-buddy library browsing, artist selection, album and individual-song copies with folder/profile review, saved preparation reports, progress, retry/resume and confirmed cancellation. These workflows stay entirely in HA. The integration also includes Audarr brand icons for the HA Marketplace. See [the companion integration](https://github.com/apristel/ha-audarr).
- Fix search result icons overlapping section headings. Correct legacy buddy artist-search fallback for the error actually sent over older encrypted connections.
- Feature Home Assistant prominently on the redesigned website, with new enlargable card screenshots. Animate the decorative record while honoring reduced-motion preferences.

### Upgrade

Update both buddies to 0.9.13 for profile images. Existing sharing policies, names, identities and transfers are retained. The database migrates to schema 16 to store small profile images; take a normal backup before updating.

Windows 0.9.11 and newer: use **System → Updates**. Windows 0.9.10 or earlier: run the latest installer over the existing installation once, keeping the same folders. Docker: pull `ghcr.io/apristel/audarr:0.9.13` or `:latest` and recreate using the existing mounts. Home Assistant integration updates are installed separately.

## [0.9.12] — 2026-12-04

- Select up to 100 shared artists in Buddy Browser, including selections across buddies, filters and loaded pages, then explicitly copy their available music. Preparation runs on the durable command queue; existing songs and already queued albums are skipped, per-artist errors are reported, and the latest report can be reopened. Album and individual-song copy controls remain available.
- The top bar searches local artists, albums and songs first, then enabled buddy libraries. Shared results identify their source and offer Copy actions. A selected song opens only that song's selection. Offline peers and older peers with artist-only search are identified; a short search timeout does not disconnect a transfer.
- If no library matches are found in download mode, offer an explicit read-only search of configured Usenet indexers. Nothing downloads automatically; the existing artist/album review flow handles acquisition.
- Settings → Library Only now controls optional pages. Calendar, Discover, YouTube Music and CD ripping are hidden/off by default in this mode; each can be enabled individually. Buddies remains available when globally enabled, unless turned off here. Hidden optional pages are also blocked by their API routes. Importing, organization, renaming, artwork, playback and local library checks remain available.
- Library Only top-bar search includes enabled buddy libraries and never offers MusicBrainz or Usenet lookup. Broader MusicBrainz metadata functions for the existing library remain available.
- Widen and responsively wrap the Buddy Browser filter so its placeholder remains readable.

### Upgrade

Windows 0.9.11: use **System → Updates**. Windows 0.9.10 or earlier: manually run [AudarrSetup-0.9.12.exe](https://github.com/apristel/audarr/releases/download/v0.9.12/AudarrSetup-0.9.12.exe) over your existing installation once, keeping the same installation and data folders. The old updater cannot repair its own launch failure. Docker: pull `ghcr.io/apristel/audarr:0.9.12` (or `:latest`) and recreate with the same mounts.

Update both buddies for album/song search; older buddies remain compatible and provide artist results. Existing monitoring, integration settings and sharing policies are preserved. Library Only users will initially see fewer optional pages; enable them individually in **Settings → Library Only**.

## [0.9.11] — 2026-12-04

### Corrected 0.9.11 build

- The Windows installer now waits for the installed version to respond before reporting success, keeps the existing service account, stops only Audarr processes, and records progress/failures in `C:\ProgramData\Audarr\logs\installer.log`. A real Windows service update test covers installer handoff, restart, settings, existing files and shortcuts.
- **Explore → Buddy Browser** opens a visual shared library immediately, without searching first. Browse all buddies or one, open full artist pages, then explore albums and tracks. **Manage → Buddies** holds connections, names and sharing permissions. Both menu items remain hidden while Buddies is disabled.
- This build replaces the earlier 0.9.11 installer and image. If you installed the first 0.9.11 build, run the refreshed installer once or recreate Docker from the refreshed image to receive these corrections; the version number is unchanged.

### Windows: one manual upgrade is required

**Running 0.9.10 or earlier? Download and run [AudarrSetup-0.9.11.exe](https://github.com/apristel/audarr/releases/download/v0.9.11/AudarrSetup-0.9.11.exe) over your existing installation once.** Keep the same installation and data folders. Your library, settings and buddy connections are preserved. Use in-app updates from **0.9.11 onward**; the old updater cannot repair itself reliably.

If the old updater is stuck, press **Win + R**, run **services.msc**, find **Audarr**, and choose **Restart**, then run the downloaded installer. Restarting alone does not install the update. Sign-in mode users can sign out and back into Windows first.

### Improvements

- **Windows update recovery:** independent installer handoff, durable progress, actual installer results, retryable failures and duplicate-install protection. Reopening Updates resumes progress tracking.
- **Restart Audarr** from System → Status or Updates, with confirmation and reconnection. The Windows installer adds a desktop shortcut and retains Start menu shortcuts; service registration/start failures are reported.
- **Library Only mode** keeps local importing, organizing, metadata, artwork, playback, CD ripping, YouTube browsing and buddy sharing. Download controls, indexer/client nags, release searches and download-client polling are paused. Existing settings are retained; downloads already running in another client are not cancelled.
- **Your sidebar, your way:** collapsible groups, reordered/hidden items, custom group names, moving items between groups, and reset defaults. Customization stays reachable even if Settings is hidden. Navigation visibility does not change feature permissions or background activity.
- **Optional setup wizard:** first-run invitation, Lidarr-first migration guidance, mode choice, login/security, accessible music folders, tested indexers/clients, existing-library import, explicit skips and persistent progress. Library Only skips download setup. First-login setup keeps the current browser signed in.
- **Artist, album and song search:** grouped local results, accent/alias matching, direct album opening and highlighted song matches. Late replies cannot overwrite newer queries.
- **Buddy Browser:** combine all shared artist libraries or choose one buddy. Source labels, independent loading, offline/error feedback, retry and per-buddy pagination make multiple connections easier to browse.
- **Cleaner albums:** playback, cover and tracks take priority; folders, file paths and MusicBrainz links move into expandable Details. Local-file and whole-album download actions remain distinct.
- **Choose artwork:** upload JPEG/PNG/WebP or paste a public image URL, preview and save. Google Images becomes an optional finding aid. Chosen covers survive metadata refreshes, appear in buddy libraries, refresh browser caches and are included in backups. Image sizes and redirects are bounded; private-network image URLs are rejected.
- **Embed covers in track files:** optional background embedding for FLAC, MP3, M4A/ALAC, Ogg Vorbis, Opus, WAV and AIFF. Per-file results distinguish updated, already embedded, unsupported and failed files. Writes are verified on a private copy before replacement; titles and decoded audio are preserved. Interrupted jobs resume. Unsupported formats remain unchanged.
- **Actionable health:** every Status health item links to the relevant settings, queue, library checks or Updates page.
- **Reliable folder browsing:** a Go button, typed-path validation, stale-response protection, clearer Windows guidance and rejection of drive-relative paths.

### Upgrade

Docker: pull `ghcr.io/apristel/audarr:0.9.11` (or `:latest`) and recreate with the same mounts. Windows: follow the manual-upgrade notice above. This release adds an artwork cache-version database field; back up before downgrading.

## [0.9.10] — 2026-12-04

- **Name your buddies.** Creating or joining a buddy connection asks for a recognizable, private name. Rename existing connections in place without reconnecting, changing sharing choices, or interrupting copies. Names persist through approval, reconnects and restarts, and appear on connection cards, library headings and the Activity queue.
- **YouTube artists, individually or together.** Switch between Songs and Artists in a saved collection, select artists, review their matches and add them without monitoring albums or starting downloads. Known artist aliases are grouped together, and artists already in Audarr are recognized locally.
- **Better song matching.** Artist aliases and album credits are respected. Recognized YouTube version labels produce possible matches for the user to confirm; different live recordings are not silently treated as the studio track.
- **More reliable artwork.** Prefer cover files already beside an album, fall back from release-group art to the selected release, and match Deezer artist/album names strictly. Concurrent image requests use separate temporary files, and missing covers can be searched on Google Images.
- Existing buddy connections upgrade automatically and retain their current names until renamed. Older buddy clients remain compatible; private nicknames are never sent to the other instance.

### Upgrade

Docker: pull `ghcr.io/apristel/audarr:0.9.10` (or `:latest`) and recreate the container with the same mounts. Windows: run `AudarrSetup-0.9.10.exe` over your installation, or use **System → Updates**. Your library, connections and sharing settings are preserved.

## [0.9.9] — 2026-12-04

- Play library albums and individual songs directly in the web UI. A persistent player keeps music playing while browsing, with seek, volume, previous/next and an album queue. Streaming uses the existing login and supports byte-range seeking; original files remain unchanged. Browser-supported formats play directly without transcoding.
- Artist search retries now finish within the web request budget and explain whether public MusicBrainz or a custom search service is unavailable. A retry button preserves the search; local metadata lookups remain independent.

- Buddy copies reconnect and resume automatically after network interruptions. Stale relay connections can be replaced securely, silent connections time out, and temporary disconnects preserve partial files without requiring approval again or a Resume click.

- Audarr Buddies adds opt-in private library sharing, separate whole-library or selected-artist permissions per buddy, mutual approval and manual artist/album/song copies. Both instances connect outward through an end-to-end encrypted relay. Transfers appear in Activity, resume interrupted files, verify checksums and import without enabling monitoring. The tab is hidden until the feature is enabled in General settings.

- Activity badges update promptly after actions and keep tracking background downloads. Queue, history, blocklist, library totals, Wanted, calendar, ripping stations, and system status pages update without reloading. Updates retain unchanged views, pause around dialogs and active inputs, and recover from temporary connection failures. Ripping options keep unfinished edits.
- Command tracking retries connection interruptions. Late page and playlist responses cannot replace a newer view, and artist search refreshes its cache after library changes.

- Discover brings similar artists, artists from saved playlists, and more adventurous recommendations into a visual browsing page. It works without YouTube sign-in, supports custom inspirations and reversible dismissals, and never adds or downloads music on its own.
- Artist pages update automatically as monitored albums queue, download and import. Background updates pause while dialogs are open and retain expanded album groups and biographies.
- Playlist songs can be selected before their artists are in the library. Guided matching adds artists without monitoring, waits for tracklists, and keeps playlist choices in place. Artist results include thumbnails, and songs with incomplete YouTube details can be matched manually.
- Album actions now live together at the bottom, with explicit whole-album search labels and an interactive shortcut that switches tabs without opening another dialog.
- Download dialogs now advance one step at a time, retain choices when going Back, and close after a successful request.

- Adding an artist defaults to all albums, with choices to pick albums or individual songs from an album.
  Album and song pickers wait for the discography and do not start searches until the user makes a choice.

- **Google-verified sign-in, built in.** Connect YouTube Music without creating a Google Cloud project, registering an app, copying browser cookies, or supplying a client secret. The shared service is deployed and Google has verified read-only data access. Custom Google app registration remains optional under Advanced.
- A prominent **Check now** button appears beside the Updates heading, with checking feedback and error handling.
- Updates refreshes older cached release information after an upgrade and no longer labels old notes as this release.
- Removed the outdated “New in 0.9.1” label from the website and added the integration privacy policy.


- Import-blocked attention notices link directly to **Activity → Queue**.
- Refreshed the website and README with Buddies, YouTube Music and Google sign-in screenshots, plus a current nine-feature animated tour.

### Upgrade

- **Docker:** pull `ghcr.io/apristel/audarr:0.9.9` (or `:latest`) and recreate the container with the same configuration and music mounts.
- **Windows:** run `AudarrSetup-0.9.9.exe` over your existing installation, or use **System → Updates**. Keep your existing data folder.
- **YouTube Music:** open **Connect with Google → Sign in with Google**. Existing custom Google app connections remain supported; use **Audarr sign-in instead** under Advanced to switch.
- **Buddies:** enable **Settings → General → Audarr Buddies** on both instances before connecting. Share only music you have permission to share.


## [0.9.8] — 2026-11-30

### New
- **Choose individual songs.** Select one or more songs from an artist or album, review matching Usenet releases,
  and import only those songs. Packed NZBs may still require downloading the full release. Selecting songs never
  enables monitoring or automatic searches; failed selected-song downloads do not retry as whole albums.
- **YouTube Music library.** Import liked-song and playlist JSON exports, browse and filter songs, match against
  the library, then manually review songs to download. Importing or refreshing never starts music downloads.
- **Read-only Google sign-in.** A device code with a Copy code button connects Google without browser cookies.
  The server owner must configure an OAuth client first. Google's supported read-only API returns music-category
  likes (including music videos) and playlists owned by the signed-in account; some saved playlists and music metadata
  still need file imports. See the [setup guide](docs/song-selection-youtube-preview.md).
- **Connection controls.** Sign-in refreshes Audarr automatically, and logout is shown only while connected.
  Saved library imports remain available after logout. YouTube Music appears below Rip CD in the sidebar.

### Upgrade notes
- Based on stable 0.9.7; excludes the withdrawn build’s metadata changes. Database schema advances to version 12;
  back up your configuration before upgrading and restore that backup before downgrading.
- Older broad Google grants and browser-cookie authentication are not used. Revoke an older Audarr grant in your
  Google account and reconnect with read-only access. Google's consent screen still grants account-wide YouTube
  read access because Google provides no scope limited to Music likes and playlists.
- Windows installer, checksums, and Docker image are built and checked by the release workflow.

## [0.9.7] — 2026-11-30
Audarr tells you when there's a new version, and installs it for you on Windows.

### New
- **System › Updates.** Audarr checks GitHub once a day for a newer release and shows what's new. A notice appears under
  System › Status when one is out, and **Check now** checks right away. The check is one anonymous request to GitHub's
  public API; nothing about your install is sent. Turn it off in Settings › General.
- **One-click updates on Windows.** **Install** downloads the new installer from the GitHub release, checks it against
  the release's SHA-256 checksums, and installs it silently. Audarr restarts by itself about a minute later, with your
  settings and library untouched. As a service there are no questions; in sign-in mode Windows asks once for permission.
- **Docker and source installs** get the exact update commands, with copy buttons. A container can't safely replace
  itself, so it doesn't try.

 — 2026-11-30
Artists who changed their name. Found with Ye (formerly Kanye West): every upload still says "Kanye West", so his
missing albums could never be found.

### Fixed
- **Renamed artists are found under every name.** Audarr now knows an artist's other names: former names from
  MusicBrainz ("Kanye West" for Ye), the name each album was credited to when it came out, and names you add yourself.
  - Searches use the name the album came out under first (*The College Dropout* is searched as "Kanye West"), then the
    current name. A second name is only tried when the first finds nothing usable, so most artists still cost one
    search.
  - Releases credited to any of those names count as the artist's ("Kanye West-ye-2018" is Ye's album *ye*).
  - The **Wrong files** check no longer calls files tagged with a former name "another artist's files".
  - Adding a renamed artist reuses their existing folder under the old name instead of making a second one.
- **No more mixtape, "DJ … presents", tribute or karaoke versions** grabbed for an album, unless the album itself is
  one. MusicBrainz mixtapes are still fine.
- **No more sequels:** "Donda 2" is not *Donda*. Albums that really are numbered (*Led Zeppelin II*, *Peter
  Gabriel 2*, Beyoncé's *4*) still match.

### New
- **Other names** on the artist's Edit dialog, and **Also known as** on the artist page.

 — 2026-11-30
Audarr in Home Assistant, and an Install app button.

### New
- **Home Assistant integration and card** ([ha-audarr](https://github.com/apristel/ha-audarr)). It adds sensors,
  buttons, a release calendar, a wanted-albums to-do list, live events for automations, and actions. The card shows
  your library and lets you browse every artist › their albums › each album's tracks, with what you have and what's
  missing. See [Home Assistant](README.md#home-assistant) for screenshots and install steps.
- **`GET /api/v1/summary`:** everything a dashboard needs in one call (version, health, library numbers, the live queue,
  recent imports and rips, upcoming releases, ripping stations).
- **Webhooks carry album and artist ids** and the release date, and there is a new **rip** event when a CD rip is
  imported.
- **Install app button** in the top bar. In Chrome, Edge and on Android it opens the browser's own install dialog. On
  iPhone/iPad it shows the Share › *Add to Home Screen* steps, and Safari on Mac and Firefox get their own steps. On
  a plain-http LAN address, where browsers never install apps, it explains why and offers a one-tap jump to your
  https address. Audarr learns that address when you open it through your proxy. The button hides itself in the
  installed app, and can be hidden by hand.

## [0.9.4] — 2026-11-29
Smarter grabs for self-titled albums, deluxe editions done right, and finished downloads really cleaned up. Found
while clearing a real queue of 11 blocked downloads.

### Fixed
- **Self-titled and name-based albums grabbed the wrong release.** The artist's name turning up *anywhere* in a
  release name was taken as "the self-titled album". It now has to repeat right after the artist:
  - *Beyonce-BEYONCE-2013* counts.
  - *Grant Miller – Madonna Her Name Is Just Madonna*, *Korn – Good God…*, *Patsy Cline – Remembering Patsy Cline…*
    and *Aerosmith – Ultimate Aerosmith Hits* don't.

  Albums named after part of the artist's name (*Clapton*, *Coltrane*) need that title on its own after the artist,
  so *Eric Clapton – Eric Clapton* is no longer grabbed as *Clapton*. Band credits like *John Coltrane Quartet* are
  understood.
- **EPs are no longer grabbed for full albums** (*Butterfly EP* for *Butterfly*).
- **A title word at the end of a release name is no longer ignored.** *Patsy Cline - 1961 Showcase* isn't her 1957
  self-titled album. Only a scene-style *-GROUP* tag is skipped.
- **CD+DVD and Blu-ray editions:** the videos on the DVD no longer count as songs. *BEYONCÉ* was expecting 32 tracks
  (14 songs plus 18 videos), so the real 14-song album could never import. Album editions and tracklists now count
  songs only.
- **The same upload is never grabbed for two albums at once** (two different albums both titled *Coltrane*).
- **Finished downloads are really removed.** NZBGet's "delete from history" leaves the files on disk, so Audarr
  deletes the download's own folder after a successful import, a removal from the queue or a failure (when
  *Remove completed/failed* is on). It only does this when the folder clearly belongs to that download: the name
  matches, it isn't a category or top-level folder, and it isn't a library folder.

### Tests
- The real wrong releases and their correct counterparts were added to the matching tests. New tests cover video
  discs and download-folder deletion: 97 tests in total.

## [0.9.3] — 2026-11-29

### New
- **Your own MusicBrainz mirror, as an explicit choice.** Settings › Metadata now asks *Public MusicBrainz* or *My
  own MusicBrainz mirror*. Enter the mirror's address and **Check mirror** confirms it really is MusicBrainz and how
  fast it answers. **Use this mirror** switches lookups to unlimited.
- **Mirror guide and setup script** ([docs/musicbrainz-mirror.md](docs/musicbrainz-mirror.md),
  `scripts/musicbrainz-mirror.sh`):
  - checks disk space, memory and Docker first;
  - shows exactly what it will do, and downloads nothing until you type `yes`;
  - starts only what Audarr needs, without the search index;
  - can switch Audarr over for you.

  `--dry-run` and `--status` are included.
- A health notice suggests a mirror when a large library (100+ artists) is on the public server.
- Issue templates and a security policy (report security problems privately).

### Fixed
- **Names with ligatures and special letters now match and search properly:** æ, ø, œ, ß, ł, đ, þ, ð
  (*Ágætis byrjun*, Røyksopp, Œuvre). Searches used to send *"ag tis byrjun"* and reject the right release.
- **If a release's NZB link is broken, Audarr tries the next-best release** (up to 3) instead of failing the search.
  A download client that refuses the NZB is reported with the reason.
- An indexer that answers with a login or Cloudflare page (well-formed HTML) is reported as such, instead of
  silently returning no results.
- Very long non-Latin titles are cut to fit the 255-byte file-name limit. A long Japanese title could make an import
  fail with "file name too long".
- Albums added by ripping a CD are pinned, so a later refresh keeps them even when they're outside your metadata
  profile.
- File deletion checks its input. One task failing no longer hides why.

### Tests
- **42 end-to-end scenarios** run against a fake MusicBrainz, a fake Newznab indexer and a fake NZBGet, with real
  FLAC/MP3 files:
  - **the normal lifecycle:** add, search, grab, import, upgrade, failure and blocklist, health-paused downloads,
    reconcile, organize, rename, RSS sync, path mappings, zip releases, Library Import, Lidarr backup import,
    backup and restore, a full CD rip with a re-read;
  - **the awkward cases:** accented and punctuation-only names, multi-disc folders, untagged files, bonus tracks,
    malware, services down, corrupt files, read-only folders, very long titles.

  94 tests in total.

## [0.9.2] — 2026-11-29
A security and safety release. Everyone should update.

### Security
- **Home-network detection can't be spoofed.** Proxy headers (`X-Forwarded-For`, `X-Real-IP`, `CF-Connecting-IP`) are
  trusted only when the connection comes from a proxy on your network. A request counts as local only if every address
  in it is local. Before, a forged header could make an internet visitor look like they were at home when no password
  was set, or with "not required for local addresses".
- **Cross-site requests are refused.** Changes to Audarr must be same-site JSON (or a zip upload), or carry the API key.
  A web page you visit can no longer quietly post a form to Audarr on your network.
- **Sign-in lockout:** 10 failed attempts from one address in 15 minutes locks that address out until the window
  passes. Failed sign-ins are logged.
- **Changing the password or username signs out every other session.** The browser that made the change stays
  signed in.
- Requests are limited to 32 MB (backup zips to 1 GB). Backup file names are checked strictly, and static files use
  proper path containment.

### Safety
- After a move-import, a download folder is deleted only if what's left is release leftovers (nfo, sfv, covers,
  playlists, par2…). Before, any folder with no audio left could be removed. Pointed at a shared downloads folder,
  that could take other apps' files with it.
- Deleting an artist *with files* refuses when the artist's path is a root folder, isn't inside one, or is shared with
  another artist.
- Wrong Files › Reconcile never removes the artist folder or a root folder as "the album folder", even when an album's
  files were loose in it.

### Fixed
- Cancelling a rip while a track was uploading caused a server error. The upload now stops cleanly with
  "this rip was cancelled".
- Two searches for the same album at once no longer fail with "album already has an active download".
- Creating a root folder, profile, indexer, client, mapping or notification with missing fields now says which field is
  missing (it used to be a database error). Updating something that doesn't exist returns 404.
- Request bodies must be JSON objects. Manual Import checks that the album and path exist, and testing a download
  client of an unknown type returns a clear error.
- Phone: yes/no questions show as a small card instead of a full screen, and long dialog titles wrap.
- Import from Lidarr: clearer hint when Lidarr's music folder isn't at the same path on this machine.
- RSS sync runs at most every 10 minutes and missing-album search at most hourly. One bad setting can't stop the
  scheduler.
- The database reopens cleanly when a different database file is opened in the same process (tests, restore).

## [0.9.1] — 2026-11-29

### New
- **Windows version** (`AudarrSetup-0.9.1.exe`). Python, FLAC and 7-Zip are bundled. The installer asks one question:
  run as a Windows service, or start when you sign in (needed for music on network shares). You can switch later in
  Settings.
- **This PC ripping station.** On Windows, the Audarr PC's own CD drive is ready to rip, with no separate download or
  pairing.
- **Import from Lidarr**, from a running Lidarr (URL + API key) or a Lidarr backup zip. It brings over:
  - artists, with each album's monitored state
  - quality and metadata profiles
  - Newznab indexers and NZBGet/SABnzbd clients
  - remote path mappings

  Albums picked by hand outside the metadata profile are kept and pinned. A backup zip also brings the API keys and
  passwords that Lidarr's API hides.
- **Restore backups** from System › Backup with one click, or *Restore from file*. The current state is backed up
  first, and Audarr restarts by itself (Docker, Windows service or sign-in mode).
- **Monitor everything.** The mass editor gets *Select all* and *Albums: monitor all / monitor missing / unmonitor
  all*. Artist pages get *Monitor all albums*.
- **Library Import › Import all** imports every folder with an exact artist match and leaves the rest for you to
  choose.

### Improved
- Phone layout: every page and dialog fits a 390 px screen.
  - The Rip CD page reflows.
  - Table cards put short fields two to a row.
  - Dialog footers are compact.
- The Rip CD page links to the artist in your library.
- Ripper 0.9.4 is now one identical download for everyone, paired with a short code, which means fewer antivirus
  false alarms. It also has `--headless` mode.
- Track matching repairs Latin-1 file names (`Se\xf1orita` → `Señorita`) and links numbered files to empty slots
  when the album clearly matches.

### Fixed
- Windows paths: backslashes, UNC shares, drive letters and reserved names (`CON`, `aux`).
- Windows: `.js`/`.css` are served with the right content types.
- The installer stops a running Audarr before upgrading or uninstalling.
- Two backups made in the same second no longer overwrite each other.

## [0.9.0] — 2026-11-28
First public release.
- One entry per real album (MusicBrainz release groups and metadata profiles).
- Decision engine with plain-English rejection reasons.
- Imports verified against the tracklist.
- Failed-download handling with blocklisting by name and size.
- Library Import, Organize and Wrong Files › Reconcile.
- Remote CD ripping with AccurateRip.
- PWA with a phone layout, REST API, NZBGet/SABnzbd, Newznab/Prowlarr, backups.

[Unreleased]: https://github.com/apristel/audarr/compare/v0.9.12...main
[0.9.12]: https://github.com/apristel/audarr/compare/v0.9.11...v0.9.12
[0.9.11]: https://github.com/apristel/audarr/compare/v0.9.10...v0.9.11
[0.9.10]: https://github.com/apristel/audarr/compare/v0.9.9...v0.9.10
[0.9.9]: https://github.com/apristel/audarr/compare/v0.9.8...v0.9.9
[0.9.8]: https://github.com/apristel/audarr/releases/tag/v0.9.8
[0.9.4]: https://github.com/apristel/audarr/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/apristel/audarr/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/apristel/audarr/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/apristel/audarr/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/apristel/audarr/releases/tag/v0.9.0

[0.9.13]: https://github.com/apristel/audarr/compare/v0.9.12...v0.9.13
[0.9.14]: https://github.com/apristel/audarr/compare/v0.9.13...v0.9.14
[0.9.15]: https://github.com/apristel/audarr/compare/v0.9.14...v0.9.15
