# Changelog

## [Unreleased]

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

[Unreleased]: https://github.com/apristel/audarr/compare/v0.9.2...main
[0.9.2]: https://github.com/apristel/audarr/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/apristel/audarr/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/apristel/audarr/releases/tag/v0.9.0
