# Changelog

## [Unreleased]
- Phone: yes/no questions show as a small card instead of a full screen; long dialog titles wrap.
- Import from Lidarr: clearer hint when Lidarr's music folder isn't at the same path on this machine.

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

[Unreleased]: https://github.com/apristel/audarr/compare/v0.9.1...main
[0.9.1]: https://github.com/apristel/audarr/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/apristel/audarr/releases/tag/v0.9.0
