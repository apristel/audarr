# Audarr Buddies

Buddies lets two people browse the music they choose to share and automagically copy artists,
albums, or selected songs into their own Audarr libraries.

## Your buddy image

Open **Manage → Buddies → Your buddy image → Change image**. Upload a JPEG, PNG or WebP, paste an image from your clipboard, or load a public image URL. Drag the preview or use the position and zoom sliders to crop your circular avatar, then choose **Save buddy image**.

This profile represents your Audarr instance to every approved buddy. Images are reduced to a small 256 × 256 JPEG, with uploaded metadata removed. Updates and removals travel over the existing encrypted connection, usually within 20 seconds while both ends are online. A reconnect sends the current profile again. Older peers keep their default icon until updated to an avatar-enabled release.

Use **Remove image** to return to the default icon. The profile and cached buddy avatars are part of Audarr’s normal database backups. Removing a buddy revokes avatar access and removes that cached profile.

## Home Assistant

The [Audarr integration](https://github.com/apristel/ha-audarr) shows buddy avatars, connection sensors and a combined or per-buddy library browser. Select artists, albums or songs, review destination and profile choices, and start copies entirely inside its card. Follow preparation reports, progress, retries and cancellation in **Copy activity**. Copy-management actions require an HA administrator. No Audarr window is needed for these workflows.

## Turn it on

Open **Settings → General → Audarr Buddies**, enable it, and save. It is off by default;
the Buddies and Buddy Browser navigation items are hidden while it is off. Your friend needs a build that
includes Buddies too. Both instances need outbound HTTPS/WebSocket access on port 443.
Neither instance needs a public address, port forwarding, a VPN account, or router changes.

## Buddy names

Choose a **Buddy name** when creating or joining an invitation. It is your private label for that connection; it does not rename your friend's server or change their label for you.

On an existing connection, choose **Rename**, enter a name, and save. The card and any open shared-library heading update immediately. Names survive reconnects and restarts. Approval fingerprints, sharing permissions and unfinished copies stay attached to the same connection. Existing connections keep their original instance names until you rename them.

## Connect privately

1. In **Buddies**, choose **Invite a buddy** and enter a name you will recognize, such as **Sam’s NAS**.
2. Choose what this person can browse: **Nothing yet**, **Selected artists**, or
   **My entire library**. Selected artists include their current and future library files.
3. Send the invitation code privately. It expires after 24 hours.
4. Your friend chooses **I have an invitation**, pastes it, and chooses their own sharing settings.
5. Compare the connection fingerprints on both screens, then the inviter approves the connection.

Sharing settings are independent in each direction and for each buddy. You can receive
music while sharing nothing yourself. The inviter's approval is required before any catalogue
or file request is served. A copied invitation cannot replace an already pinned peer identity.
Remove an expired invitation before creating another. Up to 20 connections are supported per instance.

## Browse and copy

In Buddy Browser, use the artist checkboxes or **Select visible**, then **Copy selected artists…** to copy several artists at once. Up to 100 selections can span buddies, filters and loaded pages. Choose the destination and confirm **Copy artists to my library**. Audarr prepares album transfers in the background, skips owned songs and already queued albums, and reports unavailable buddies or edition conflicts. Use **Last copy report** to reopen the latest result in the same browser. Per-album and selected-song copying remain available.

The top search bar also finds shared artists, albums and songs and labels their source. Use **Copy…** beside a shared result to review a copy. This works in Library Only mode whenever Buddies is enabled there. Older peers provide artist-only search until updated.

Open **Explore → Buddy Browser** to see the shared artist library immediately, without searching. Browse everyone together or choose one buddy, open a full artist page, then open an album to select songs. **Manage → Buddies** holds connection setup, names and sharing choices. Songs already
in your library are marked and skipped. **Copy artist…** lets you select multiple albums.
Review the root folder and profiles before submitting. Existing artists retain their settings;
new artists/albums are unmonitored and no indexer searches are started.

Only recognized audio files linked to library tracks are available. Unmatched extra files,
unlinked folders, settings, Google credentials, and saved YouTube playlists are not shared.
Cached artist/album artwork is available when the source instance already has it.

Transfers run on the servers after your browser closes. Progress appears under **Activity → Queue**
and **Buddies → Recent copies**. Interrupted copies retain partial files and resume when the
connection returns; **Resume** also retries them manually. Files are SHA-256 verified before
normal Audarr importing and naming. A different local album edition may need manual matching
before those songs can be imported. Files are limited to 2 GiB each and selections to 500 songs per album.

**Cancel** stops an unfinished copy; it does not remove music already imported. Turning
Buddies off closes its connections and pauses copies. Removing a buddy revokes their access;
copies already received by either person remain theirs to manage.

## Connection and privacy

Both instances establish outbound WSS connections to a small relay. This first version uses
the relay for all traffic; direct peer-to-peer NAT traversal is not implemented. It does not
create a network interface, open an inbound port, expose the Audarr REST API, or grant access
to other services on either network. It works inside the existing Docker container without
host networking, privileged mode, or a TUN device.

Invitations authenticate setup. X25519 keys are generated and retained on each instance;
approval pins the other public key. HKDF derives directional keys and AES-GCM authenticates
and encrypts messages, scoped to the connection and protocol. Replay checks and bounded
messages protect the transport. The relay receives opaque packets and separate connection
capabilities; it has no content-decryption key. TLS certificate verification remains enabled.
This implementation uses established cryptographic primitives; it has not had an independent
security audit and remains a preview feature.

The relay stores capability hashes, connection expiry and revocation metadata, not music or
catalogues. The hosting provider processes connection IP addresses, timing and traffic volumes.
Abandoned room metadata expires after 30 days. Private keys and buddy credentials are stored
in your local Audarr database, so configuration backups must be kept private. Restoring the same
buddy connection on two running instances can cause a connection conflict; remove/re-pair it
on the replacement instance after retiring the old one.

Owners may review a custom **Buddy relay** under Advanced in Settings. Both people must
choose the same HTTPS relay; pasting an invitation cannot silently change that setting.
See [the relay deployment guide](../services/buddy-relay/README.md) and the
[privacy policy](privacy.html).
