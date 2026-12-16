# Getting started with Audarr

## Docker on AMD64 and ARM64

Both architectures use the same image tags: `ghcr.io/apristel/audarr:latest` or
`ghcr.io/apristel/audarr:0.9.24`. Docker automatically selects the image for your
server. ARM64 requires a 64-bit OS, including on Raspberry Pi; 32-bit ARM is not
supported. Audio recognition, artwork, Google sign-in and buddy encryption are
included on both architectures.

## Windows upgrade from 0.9.10 or earlier

Manually run [AudarrSetup-0.9.15.exe](https://github.com/apristel/audarr/releases/download/v0.9.15/AudarrSetup-0.9.15.exe) over your existing installation once. Keep the existing installation and data folders. The installer preserves your library, settings and connections. Use in-app updates from 0.9.11 onward.

If the old updater is stuck at “already installing,” open Windows Services (`Win + R`, `services.msc`) and restart **Audarr**, then run the downloaded installer. Restarting clears the old state; it does not install an update. For sign-in mode, sign out and back into Windows first.

The installer creates **Audarr** on the desktop and **Open Audarr** in the Start menu. Audarr 0.9.11 also has **Restart Audarr** under System → Status and Updates. Docker updates still require recreating the container with the same mounts.

## Optional setup wizard

Fresh installations ask whether you want help. **No thanks** dismisses the invitation. Reopen the wizard from Settings → Setup wizard; it is also reachable from Customize sidebar. Starting again preserves existing settings and library data.

The wizard asks whether you are moving from Lidarr before guiding you through mode, security, music folders, indexers, download clients and library import. Moving from Lidarr uses the existing migration preview, accepts a running instance or backup file, and lets you choose what to bring over and map folders. Lidarr itself stays unchanged.

Enabled indexers and clients must pass a connection test before continuing; edited settings invalidate a previous pass. You can explicitly skip unfinished steps. **Finish later** saves your place, and the final checklist identifies anything that still needs attention. Passwords are not stored in wizard progress. Library imports can continue in the background after finishing.

Choose the music folder visible to the computer running Audarr. In Docker, use the mapped path inside the container. On Windows, a service uses local drives; the existing folder guidance explains switching to “Start when I sign in” for network shares or mapped drives. Type a full path and choose **Go**, then **Choose**.

## Library Only mode

Enable **Settings → Library Only → Use Library Only mode** to organize and play existing music without configuring indexers or download clients. Importing, organizing, renaming, metadata, artwork and playback remain available. Calendar, Discover, YouTube and CD ripping are hidden/off by default in this mode; enable each individually on the same settings page. Globally enabled Buddies remains available for browsing, manual copies and top-bar search unless turned off here. See the [Library Only guide](library-only.md).

## Naming with MusicBrainz comments

Under **Settings → Media Management**, use the naming buttons to insert `{Artist Disambiguation}` into artist-folder, album-folder, or track formats, and `{Album Disambiguation}` into album-folder or track formats. These use the comments supplied by MusicBrainz to distinguish similarly named artists and albums. Comments are optional, so a token is empty when its comment is missing. The examples are illustrative. Saving a format does not rename existing files; use an artist's **Organize** action to preview and apply changes.

Release-search/download controls and missing-download acquisition pages are hidden. Automatic/manual release acquisition and download-client polling are paused. Existing monitoring and connection settings are retained so you can switch back. Downloads already in another application are not cancelled; switch back to resume their automatic handling, or use local import tools.

## Make the sidebar yours

Use **Customize sidebar** below the menu to rename/add groups, reorder groups/items, move an item to another group, or hide it. Save applies the layout to this Audarr instance; collapsed groups are remembered by the browser. **Reset defaults** restores the standard layout after saving.

Hiding a menu item only changes navigation. Buddies still requires its General setting to be enabled, and Library Only controls acquisition behavior. The customization link stays available even if you hide Settings.

## Search your own library

The top search groups local artist, album and song matches. Artist aliases and accents are supported. Select an artist to open its page, an album to open its details, or a song to open its album with that track highlighted. Searching MusicBrainz is a separate, explicit result.

## Buddy Browser

Enable Buddies in General and name connections during setup. The Buddy Browser combines shared artists from all active buddies, or filters to one buddy. Every result names its source; the same artist can appear from multiple sources. Each library loads independently, with retry and per-buddy pagination. Select artists across loaded pages and sources, then choose **Copy selected artists…**. Copies prepare in the background with a saved report. Album and song selection remain available. Nothing copies until you confirm it, and each buddy’s sharing policy still applies.

## Album artwork and embedding

Open an album and choose **Choose artwork**. Upload JPEG, PNG or WebP (up to 8 MB), or paste a public image URL. Preview, then save. Google Images is an optional way to find the image: copy its image address or download and upload the picture. Chosen covers are stored with Audarr, survive metadata refreshes, and are included in backups.

To put the cover inside the audio files, check **Embed artwork in existing track files when saving**, or use **Embed the current cover in track files** later. Supported formats are FLAC, MP3, M4A/ALAC, Ogg Vorbis, Opus, WAV and AIFF. Raw AAC and other unsupported containers are left unchanged and reported.

Embedding runs in the background and reports every file as updated, already embedded, unsupported or failed. Existing titles and decoded audio are preserved; files are checked before replacement. A locked or unwritable file reports a failure for retry. A private copy requires enough free space for the largest file being updated. New imports are not automatically retagged by this one-time action.

## Add an individual album

On an artist page, choose **Add an album**, search the artist's releases and select **Add album**. This keeps the chosen release in Audarr even if its type is outside the artist's metadata profile. It starts unmonitored and does not trigger a download; open the album to search for a release when you're ready. The artist's metadata profile stays unchanged.

## Existing albums and compilations

Open **Library → Library Import**. Artist folders are matched to artists; folders
with album-level audio or CD subfolders are matched to album editions. Select an
edition, open **Review album**, and check the tracklist before importing. Audarr
keeps the folder and original audio tags in place and imports only that album.
It does not automatically monitor or download more music.

Use **Change match** on any row to search again or paste a MusicBrainz artist,
release or release-group link. An uncertain suggestion is left for your choice.

## Optional plugins

Open **Plugins** in the sidebar. **Installed** shows installed packages and included
connectors. **Browse plugins** lists available sources and direct package downloads.
Install/update YouTube from its card, configure it, enable/disable it or uninstall
its managed executable. Downloaded audio is retained. Soulseek is included in
Audarr and connects to a separately running slskd service through **Configure service**.
