# Lyrics and audio matching plugins

Requires Audarr 0.9.21 or newer. These features are optional and work in Library Only mode.

## Follow a song’s lyrics

Play a library song, then choose **Lyrics** (♫) in the player. Audarr uses a local `.lrc` file first, or a `.lyrics.txt` file with the same base name as the audio file. Local lyrics need no plugin or network connection.

For online lookups, install **Synced lyrics** in **Plugins → Browse plugins**. When playback starts with the plugin enabled, Audarr looks up that song using its artist, title, album and duration. Audio and Google credentials are not sent. The current timed line appears in the play bar; click it to open the full lyrics view, which follows the active line automatically. Seeking updates both views. Results are cached for seven days (misses for one hour). **Try again** requests a fresh lookup. Choose a line to seek to its timestamp. Some recordings have plain lyrics, are instrumental, or have no result; the play bar stays uncluttered when timed lyrics are unavailable.

**Save .lrc beside song** is optional. Plain text saves as `.lyrics.txt`. Audarr needs write access to the song’s folder and keeps existing sidecars. A changed song invalidates an old save request. Saving never changes the audio file or its tags. Disabling the provider stops further online lookups; existing local sidecars still work.

## Identify an uncertain source file

Install **Audio fingerprint matching** from Plugins. Open **Match tracks** from a blocked download or an album’s Manual import flow, then choose **Identify by audio** beside a source file.

FFmpeg decodes a temporary 12-second mono sample on the Audarr server. SongRec generates its acoustic fingerprint locally and queries Shazam’s recognition service. The temporary sample is deleted. Source installations need `ffmpeg` and `songrec` on PATH; current Docker and Windows installations include them. No API account is needed.

Review the recognized artist, song and album. **Use suggestion** appears only when the recognized title has exactly one matching destination within this import’s eligible songs. It does not verify the edition for you. You can choose another destination or Skip. Files never import, move or change tags just from identification. **Import selected tracks** remains the separate final action, with duplicate, changed-file and tracklist checks.

Recognition coverage depends on the external service. Live recordings, alternate mixes and uncommon music may need manual matching.

## Updates independent of Audarr

These universal Python packages live in the separate [audarr-plugins repository](https://github.com/apristel/audarr-plugins). **Check plugin updates** refreshes their catalogue. Use **Update plugin** on a card without updating Audarr. A new host capability can still require a newer Audarr version; the card states its minimum version.

Downloads come from the official plugin repository and must match their catalogue’s SHA-256. Verified packages remain cached for offline reinstallation. Enable, disable and uninstall are available from Installed. Uninstall keeps music, local lyrics and the verified package cache. Active identification/lookups block replacement or uninstall; disabling discards late results.

Plugins run with Audarr’s service-account permissions and are not sandboxed. They are passed only the metadata or source-file/tool paths needed for their capability, without Audarr’s application credentials. Install only providers you trust.
