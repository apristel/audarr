# Download sources and priority

Audarr can use Usenet indexers, Torznab torrent indexers with a compatible client, and the optional Soulseek plugin. Configure them in **Settings → Indexers**, **Settings → Download Clients**, and **Plugins → Soulseek**. Prowlarr import can add its enabled Usenet and torrent indexers. Configure a shared download folder and remote path mapping when Audarr and the download client see different paths.

In **Settings → Search**, enter the three source names in the order you prefer: `usenet`, `torrent`, and `soulseek`. Audarr tries configured sources in that order for automatic album searches and upgrades. A source without a suitable result falls through to the next. Soulseek automatic searching is off by default; enable **Use Soulseek in automatic searches** when you want this behavior. For Soulseek, Audarr searches for individual tracks and only queues suggested matches allowed by the quality profile; a partial selection can be queued when only some tracks have a suitable match. The actual downloaded audio and the existing quality are checked again before import. Uncertain matches wait for review.

Indexers have their own priority, and compatible download clients have an order in their settings. A torrent goes only to a compatible torrent client, and an NZB goes only to a Usenet client. Interactive searches let you choose a result yourself.

For qBittorrent, Audarr requires a Web API supporting per-torrent stop limits (2.16.2 or newer). It requests zero seeding time and ratio and the stop action. After a successful import, **Remove completed** removes the torrent and its files from the client; if import is blocked, the source is retained for review. Imported music is copied so cleanup does not delete the library copy. The stop limit applies after completion: BitTorrent peers may exchange pieces during the download, so this is not a guarantee of zero upload traffic. Client and network configuration remain under the installer's control.

## More torrent clients

Choose **Settings → Download Clients → +**, select the client and test the connection before saving. Use the lowest order number for your preferred torrent client. These clients use their default download directory. Map it into Audarr and keep it separate from the library.

| Client | Default port and RPC path | Authentication |
| --- | --- | --- |
| Transmission | 9091 /transmission/rpc | Username and password if enabled |
| Deluge | 8112 /json | Deluge Web password. Connect Web to the daemon first. |
| rTorrent | 80 /RPC2 | HTTP XML-RPC gateway with optional basic authentication. Do not enter the raw SCGI port. |
| aria2 | 6800 /jsonrpc | RPC secret. Requires BitTorrent support. |

Transmission, Deluge and rTorrent are stopped when Audarr checks completed jobs. Set seeding limits in the client as well. aria2 receives a zero seed time. Imports copy the content. Remove completed clears jobs after successful import. Transmission and Deluge also delete the downloaded source data. rTorrent and aria2 leave it on disk.

For rejected Soulseek songs, open **Activity → Queue → Find another source**, or choose **Find other sources** to search for multiple songs together. When YouTube is installed and enabled, choose Soulseek or YouTube. You can search YouTube or paste a video link. Confirm the replacements to retire the rejected attempts. Closing the picker leaves the queue unchanged.
