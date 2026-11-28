# Audarr

**A music collection manager for Usenet — Lidarr, but working.** ([github.com/apristel/audarr](https://github.com/apristel/audarr)) Add an artist, Audarr finds their real albums,
grabs good releases from your indexers, sends them to NZBGet/SABnzbd, and imports the finished downloads into a tidy,
consistently named library.

## Why another one
Lidarr's weak spots are exactly where Audarr is opinionated:

| Problem | Audarr |
|---|---|
| An artist added = hundreds of "albums" (every compilation, live bootleg, single, regional edition) | One entry per MusicBrainz **release group**, filtered by a **metadata profile** (studio albums only, + EPs, + live…) and by release status (no bootleg-only albums). |
| Grabs the wrong thing (TV episodes named like an album, singles, a track "feat." the artist, another album by the same band, VA compilations, password/exe malware) | A decision engine with ~20 rules, each with a **human-readable rejection** shown in interactive search. Every rule comes from a real misgrab and has a unit test. |
| Imports a single track as "the album" | Imports only when the files **match the album's tracklist** (configurable %), otherwise the download waits in the queue with the reason and an "Import anyway" button. |
| Failed downloads stall forever | Failed/incomplete downloads are blocklisted and the next-best release is grabbed automatically. |
| Work lost on restart | A **durable job queue** in SQLite; interrupted work resumes. |
| Slow, rate-limited metadata | Works with the public MusicBrainz server **or your own MusicBrainz mirror** (instant, unlimited). |

## Features
Library (poster/table views, mass editor) · Add New (MusicBrainz search) · Library Import (adopt existing folders) ·
Artist pages with album groups, per-album monitoring, track lists **with the exact file path of every track** ·
Interactive search with scores and rejection reasons · Automatic + RSS + scheduled missing/cutoff searches ·
Quality profiles with cutoff and upgrades · Metadata profiles · Naming with tokens and live examples · Rename preview ·
Manual import · Calendar · Queue / History / Blocklist · Wanted (Missing, Cutoff Unmet) · NZBGet and SABnzbd ·
Newznab indexers (one-click import from Prowlarr) · Remote path mappings · Webhook and Plex notifications ·
Recycle bin · Permissions · Forms/Basic auth + API key · Backups · Tasks · Logs · Dark/light UI · REST API (`/api/v1`).

## Run it
```
docker build -t audarr:0.9.0 .
docker compose up -d        # see docker-compose.yml
```
Open `http://host:8690`, then:
1. **Settings › Media Management** – add your music root folder (one sub-folder per artist).
2. **Settings › Indexers** – add Newznab indexers (or *Import from Prowlarr*).
3. **Settings › Download Clients** – add NZBGet or SABnzbd (use a `Music` category).
4. **Library Import** to adopt the artists you already have, or **Add New**.
5. **Settings › General** – set a username/password.

Without Docker: `python3 -m audarr --config ./config` (Python 3.11+, no dependencies; `7z` optional for packed releases).

## API
Every UI action is a REST call under `/api/v1`, authenticated with the `X-Api-Key` header (key in Settings › General).
Main resources: `artist`, `artist/lookup`, `album`, `release` (interactive search / grab), `queue`, `history`,
`blocklist`, `wanted/missing`, `wanted/cutoff`, `calendar`, `command` (RefreshArtist, AlbumSearch, ArtistSearch,
MissingAlbumSearch, RssSync, RescanLibrary, RenameArtist, Backup…), `rootfolder`, `qualityprofile`, `metadataprofile`,
`indexer`, `downloadclient`, `remotepathmapping`, `notification`, `config/{section}`, `system/status`, `health`, `log`.

## Tests
`python3 -m unittest discover tests`

## License
Audarr is free software, licensed under the **GNU General Public License v3.0** — see [LICENSE](LICENSE).
You may use, study, share and modify it; if you distribute a modified version, you must publish its source under the same license.
