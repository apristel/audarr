# Soulseek through slskd

Audarr 0.9.19 connects to a separately running [slskd](https://github.com/slskd/slskd)
service. You can search and choose files within Audarr; there is no need to open
slskd for ordinary searches and downloads.

1. Run slskd, supply your Soulseek username/password and change its default Web UI
   credentials. Configure a dedicated completed-download directory.
2. Create a slskd API key with `readwrite` access. Restrict service/network access
   to your trusted network; do not expose an unauthenticated slskd instance.
3. In Audarr, open **Settings → Download Clients → + → Soulseek (slskd)**. The Plugins page opens the same connection. Enter the
   service address, API key and completed-download root as Audarr sees it.
4. Test the saved connection. The result shows whether Soulseek is logged in.

Both machines/containers must access the same completed files. For example,
slskd might use `/downloads` while Audarr sees the same directory at
`/data/downloads/soulseek`. Configure the latter path in Audarr. Keep it outside
your library roots. Audarr creates a dedicated destination for each request and
checks completion and file size before importing.

Choose songs in an artist or imported playlist, then choose **Soulseek**. An
artist's **Select missing songs** works across its albums. Check indexers first
if desired; incomplete searches are distinguished from no suitable results.
**Find Soulseek matches** shows peer files, their quality and size. Select the
recordings and click Download to queue the selected songs together. Searching
never downloads by itself in this manual flow; duplicate requests and existing library files are
skipped. Locked source files are excluded. For automatic album searches and upgrades,
enable **Use Soulseek in automatic searches** and set the source order in **Settings → Search**. This is off by default. Audarr selects only suggested matches
that meet the artist’s quality profile. It verifies the downloaded audio again before
import; uncertain matches wait in the queue for review.

Downloads appear in **Activity → Queue**. Confident artist/title/audio-duration
matches import automatically; missing tags, changed tracklists and uncertain
recordings wait for **Choose tracks**. Existing equal or better quality files are
kept. Failed peers can be retried or replaced with another source. A service
outage does not stop the Usenet client checks. Library Only blocks new searches
and acquisitions.

The connector does not automatically configure shared music directories. Choose
what to share in slskd. Your Soulseek account remains on that service; Audarr stores
only its service API key privately in `soulseek.json`, never in settings responses.
Normal Audarr backups do not include that connection credential: save it securely
and reconnect after a move or restore. Download/share only permitted content.

Under **Settings → Download Clients → Soulseek (slskd)**, **Download slots** defaults to
**Automatic**. Audarr checks the running slskd download limit every five minutes
while needed. **Test saved connection** refreshes it immediately. When the key
cannot read startup options, Automatic uses four slots. Keep your normal read/write
key and choose **Manual override** (1–100) to match your server or reserve capacity
for other apps. Previously saved numbers stay manual. This setting only affects
Audarr. It does not reconfigure slskd or interrupt transfers in progress.

Additional songs wait in Audarr until the next download check sees room. Transfers queued at a
remote peer still occupy a slot. With **Remove completed** enabled, Audarr clears
its own imported and cancelled entries on the next check. If a user clears a
batch in slskd before import, check the completed files before retrying in Activity.
