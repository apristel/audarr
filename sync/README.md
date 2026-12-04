# AudarrSync (private preview)

AudarrSync is a standalone, receive-only library mirror for Windows or a server.
It does not run Audarr's web UI, playback, indexers, or download clients. The
installation contains only the sync client and shared encrypted protocol.

## AudarrSync and BuddySync

| | AudarrSync | BuddySync inside Audarr |
|---|---|---|
| Destination | A folder on another computer | An existing Audarr library |
| Purpose | Mirror your managed library | Follow music shared by a buddy |
| Source additions | Copied automatically | Copied automatically after opt-in |
| Source removals | Previously mirrored files move to recovery | Your local music is kept |
| Quality | Copies the source file unchanged | Missing songs; better allowed quality if enabled |
| Scope | Entire managed library | All shared artists or selected artists |

## Windows

Install `AudarrSyncSetup-0.1.0-preview.exe`. It creates desktop and Start menu
shortcuts without requiring administrator access. Starting at Windows sign-in is
an optional installer component. Closing the window stops syncing; use the
optional sign-in shortcut to run it after logging in again.

1. In Audarr, enable encrypted connections in Settings, then open **System > AudarrSync**.
2. Name the sync computer and create its invitation. This shares your entire
   managed library with that connection.
3. Open AudarrSync, paste the invitation, and select a dedicated destination.
4. Approve the new connection in **System > AudarrSync**. Compare its connection
   fingerprint when pairing across computers.

Checks run every 15 minutes while AudarrSync is running. **Check now**, **Pause**,
and **Review source removals** are available in its window. User configuration and
status live in `%LOCALAPPDATA%\AudarrSync`.

## Server / command line

Python 3.11 or newer is required. Install the supplied wheel into a virtual
environment; no full Audarr installation is required:

```sh
python3 -m venv /opt/audarrsync/venv
/opt/audarrsync/venv/bin/pip install ./audarrsync-0.1.0.dev1-py3-none-any.whl
/opt/audarrsync/venv/bin/audarrsync --config /var/lib/audarrsync pair --folder /srv/audarrsync --name "Offsite mirror"
/opt/audarrsync/venv/bin/audarrsync --config /var/lib/audarrsync run
```

The invitation prompt is hidden. Do not pass invitations or private keys on a
command line. Approve the connection at the source after starting the client.
`audarrsync --config /var/lib/audarrsync status` prints the last saved status.

`AudarrSync.service` is an optional systemd example. Create the `audarrsync`
service account and destination/configuration folders, give that account ownership
of them, pair as that account, then install the unit. Adjust the paths if needed.
The service account needs write access only to its configuration and destination.

## What is mirrored

AudarrSync inventories the source's managed audio files and nearby album artwork,
lyrics, cue sheets, and playlists. Root-folder IDs form the first destination
directory (`1/Artist/Album/...`) to prevent collisions between multiple roots.
It does not copy Audarr configuration, Google credentials, arbitrary root-folder
documents, indexer settings, or buddy private keys.

Both computers connect outbound to the buddy relay. Content and metadata are
encrypted between the paired computers; no inbound port forwarding is needed.
The app version may differ as long as the source supports `sync-inventory-v1` on
the stable v1 buddy protocol. Older buddy browsing and copying still use their
existing operations. A source without the sync capability produces an update
message rather than breaking existing buddy connections.

## Removals, interruptions, and recovery

- A complete, consistent source inventory is required before removing anything.
- Offline storage, revoked sharing, incomplete pages, and changed root configuration
  stop the pass. Empty or unavailable individual audio files are reported while
  healthy files can continue copying; all mirror removals are postponed. They never mean “the source is empty.”
- Only files recorded as copied by this mirror can be removed or replaced.
- Edited local files cause a conflict instead of being overwritten.
- Removed/replaced files move to `.audarrsync/recovery` inside the destination.
  They are **not automatically purged**. Restore them manually if needed.
- More than 10 removals affecting over 20% of mirrored files require review of the
  exact removal plan. The Windows window has a review button. On a server, run
  `audarrsync --config /var/lib/audarrsync review-removals`, then
  `audarrsync --config /var/lib/audarrsync approve-removals --plan HASH` using the
  displayed plan hash. Approval expires after 24 hours and is tied to the exact
  files, paths, and checksums being removed.
- Partial files remain in `.audarrsync`, resume after reconnect, and are SHA-256
  verified before becoming visible at their final path.
- Case-only source filename collisions are preserved with stable identity suffixes
  on Windows, rather than overwriting one file with another.
- Uninstalling keeps the mirror, recovery files, and pairing configuration.

The private live smoke test uses a separate configuration capped at two files and
150 MB, with removals disabled. It cannot silently become a full-library mirror.

## Build without publishing

```powershell
python -m pip install pyinstaller build cryptography websocket-client
python -m build --wheel --outdir dist
python -m PyInstaller --noconfirm --onefile --windowed --name AudarrSync --paths . scripts/audarrsync-entry.py
# Run NSIS from sync/ after creating dist/AudarrSync.exe:
makensis sync/audarrsync.nsi
```

For a branded Windows executable, supply Audarr's `.ico` via PyInstaller's
`--icon`. No build command uploads artifacts, creates a tag, or publishes a release.
