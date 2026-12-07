# Identify a song

Tap the **microphone next to Audarr’s search bar**, then choose **Listen**. Allow
microphone access and keep the music playing nearby while Audarr records a short
sample. Capture lasts up to 15 seconds. When a match is found, review the song,
artist and album before choosing **Add artist**, **Add album** or **Add song**.
These choices use Audarr’s existing artist, album and song pickers; identifying
music does not automatically start downloads. Library Only mode allows adding an
artist for browsing and keeps album/song download actions disabled.

The **History** button in the dialog opens identified songs saved on your Audarr
server, so matches are available across your devices. Repeated artist/title matches
move to the top instead of making duplicate entries. History saves the artist,
title, album and identification time, without recordings or audio fingerprints.

## Requirements

- Open Audarr over **HTTPS**, or use `localhost`, to grant microphone access.
- Use a browser that supports microphone recording. If an installed app or embedded
  browser does not prompt for access, open the same Audarr address in your regular
  browser. The dialog provides a copyable link; saved matches remain available in History.
- **Docker and the refreshed Windows installer include FFmpeg and SongRec**, ready for recognition.
- **Source installations need FFmpeg and SongRec installed separately**
  and accessible to the account running Audarr. Restart Audarr after changing its
  PATH. `AUDARR_SONGREC` may specify an alternative SongRec executable path.
- The Audarr server needs internet access to the recognition service.

## Earlier Windows 0.9.18 installations

The Windows download was refreshed to include recognition tools while retaining
version 0.9.18. If you installed its earlier package, download and run the refreshed
[AudarrSetup-0.9.18.exe](https://github.com/apristel/audarr/releases/download/v0.9.18/AudarrSetup-0.9.18.exe)
over the existing installation once, keeping the same folders. The same-version
repair may not be offered by the update checker. Settings, 2FA, history and music
are preserved. New installations include the tools from the start.

## What is sent

Recording begins only after you choose **Listen**. The browser sends the short
recording to your Audarr server. FFmpeg decodes it locally, and SongRec sends an
audio fingerprint to Shazam using its unofficial interface. Temporary samples are
removed after processing. Closing the dialog stops recording and releases the
microphone; it does not undo a recognition request already received by the server.

SongRec is an independent open-source client. Audarr is not affiliated with Shazam
or Apple, and availability depends on the external service. No separate recognition
API key is needed. See [SongRec](https://github.com/marin-m/SongRec).
