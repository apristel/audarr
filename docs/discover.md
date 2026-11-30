# Discover (0.9.9 preview)

Discover suggests artists without adding them, turning on monitoring, or starting downloads.
No extra account, API key, or YouTube connection is needed.

- **Because you like…** uses ListenBrainz similar-artist data based on artists in your Audarr library.
  Library artists appearing in saved playlists receive more weight when choosing inspirations.
- **From your playlists** finds artists in your saved likes and playlists who are missing from your library.
  Saved imports work while signed out. With no saved collections, a small invitation links to YouTube Music,
  where you can connect Google or import library files. There is no required sign-in screen.
- **Something different** uses ListenBrainz's more adventurous recommendation mode.
- **Shape your mix** lets you pick inspirations without adding those artists to your library.
  This also works on an empty installation.
- **Hidden artists** lets you restore suggestions you dismissed. Preferences are shared by the Audarr instance.

Artist cards explain why they appear. Explore previews artist identity and albums through MusicBrainz.
Add artist opens the usual setup, defaulting to all albums, with choices for albums or individual songs.
Nothing downloads until the user confirms an add/search or chooses a release.

The server caches recommendations for a day, fetches a small rotating sample rather than the whole library,
and shows results as they arrive. Fresh mix chooses another sample, with a one-minute request cooldown.
Cached recommendations and saved playlist artists remain usable during provider outages. Suggestions already
in the library are filtered immediately, even before the recommendation cache updates.

The Audarr server sends seed MusicBrainz artist IDs to ListenBrainz for recommendations and artist names
to the configured photo provider for pictures. Google credentials, playlist names, song lists, and music
files are not sent to ListenBrainz. Requests go from the user's Audarr server, without an Audarr discovery proxy.

Sources: [ListenBrainz API](https://listenbrainz.readthedocs.io/en/latest/users/api/core.html#lb-radio),
[MusicBrainz](https://musicbrainz.org), and the existing Deezer artist-photo integration.
