# Your own MusicBrainz mirror

Audarr gets every artist, album and tracklist from [MusicBrainz](https://musicbrainz.org). The public server
politely allows **one request per second**, so Audarr waits between lookups:

| | Public MusicBrainz | Your own mirror |
|---|---|---|
| Setup | none | one-time, a few hours (mostly unattended) |
| Adding an artist with 40 albums | ~1 minute | about a second |
| Refreshing a 500-artist library | ~an hour | a minute or two |
| Disk | — | about 100 GB |
| Works offline | no | yes |

A small library is fine on the public server. If you have hundreds of artists, or you add artists often, a mirror
makes Audarr feel instant.

## What you need

- A Linux machine that's always on (your NAS, a home server, the box Audarr runs on). Docker with the Compose plugin,
  `git` and `curl`.
- **About 120 GB free** where Docker keeps its data (`docker info -f '{{.DockerRootDir}}'`). The finished database is
  roughly 70–100 GB.
- 8 GB of memory or more (less works, but importing is slow).
- A few hours for the first import. It runs on its own; you can leave it overnight.

## The easy way: the script

Audarr ships a script that checks your machine and explains what it will do. It **downloads nothing until you type
`yes`**.

```bash
curl -fsSLO https://raw.githubusercontent.com/apristel/audarr/main/scripts/musicbrainz-mirror.sh
chmod +x musicbrainz-mirror.sh

./musicbrainz-mirror.sh --dry-run     # see every step, change nothing
./musicbrainz-mirror.sh               # check, explain, ask, then set up
```

When it finishes, it prints the mirror's address. To have it switch Audarr over for you, pass Audarr's address and API
key (Audarr › Settings › General):

```bash
./musicbrainz-mirror.sh --audarr http://192.168.1.10:8690 --api-key YOUR_API_KEY
```

Other options:
- `--status` checks that the mirror is answering.
- `--dir` chooses where it's installed (default `~/musicbrainz-docker`).
- `--port` sets the web port (default 5000).
- `--reimport` starts the database over.

The script is safe to run again. It skips the download when the database already exists and does nothing at all when
a mirror is already answering.

## The manual way

The script only wraps the official [musicbrainz-docker](https://github.com/metabrainz/musicbrainz-docker) project:

```bash
git clone --depth 1 https://github.com/metabrainz/musicbrainz-docker.git
cd musicbrainz-docker
docker compose build
docker compose run --rm musicbrainz createdb.sh -fetch    # the long download + import
docker compose up -d db valkey musicbrainz                # only what Audarr needs
```

Check it: `curl "http://localhost:5000/ws/2/artist/b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d?fmt=json"` should mention
The Beatles.

Audarr doesn't need the `search` and `indexer` services. They build a large search index, and Audarr uses the public
server for artist search instead: a few requests, and only when you add an artist.

## Point Audarr at it

**Settings › Metadata** › *Where Audarr gets music data* › **My own MusicBrainz mirror**. Enter
`http://your-mirror-host:5000`, then press **Check mirror** and **Use this mirror**.

Audarr checks that it really is MusicBrainz and how fast it answers. It then sets lookups to unlimited and keeps
artist search on the public server, unless your mirror has a search index. To go back, choose **Public MusicBrainz**.

If Audarr runs in Docker on the same machine as the mirror, use the machine's LAN address, not `localhost`.

## Keeping it up to date

Without updates the mirror keeps working, but albums released after the import won't appear. MusicBrainz publishes
hourly updates ("replication"):

1. Get a free access token at <https://metabrainz.org/profile>.
2. Follow **Enable replication** in the
   [musicbrainz-docker README](https://github.com/metabrainz/musicbrainz-docker#enable-replication). It covers
   storing the token, turning replication on, and running it on a schedule.

## Troubleshooting

| Audarr says | Meaning |
|---|---|
| *cannot reach …* | Wrong address or port, a firewall, or the containers aren't running (`docker compose ps`). |
| *answered, but not like MusicBrainz* | Something else is on that port. The web service is usually `:5000`. |
| *the mirror is up but not ready* | Still importing, or the web service is starting. Give it a few minutes. |

Logs: `cd ~/musicbrainz-docker && docker compose logs --tail 50 musicbrainz`.
