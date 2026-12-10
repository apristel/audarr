# Music Assistant

Listen to your Audarr library and saved mixtapes through Music Assistant players on your home network.

## Connect Audarr

1. In Audarr, open **Settings → General → Music Assistant** and select **Create connection key**. Copy the key; it is shown once.
2. In Music Assistant, open **Settings → Music sources → Add a music source** and choose **OpenSubsonic Media Server Library**.
3. Enter Audarr's local address (for example `http://192.168.1.20`) and port (normally `8690`). Paste the key into **API Key**. If Audarr has a URL base, enter that under **Server Path**.
4. Finish setup. Music Assistant imports the library in the background. In its source settings, rename the source to Audarr if desired.

In Music Assistant choose **Browse → OpenSubsonic Media Server Library → Playlists** to find saved Audarr mixtapes. Open one, select a player, and press play. Save and edit mixtapes in **Discover → Mixtape Maker** in Audarr. Music Assistant may cache playlist details; refresh the listing or rescan the source after changes.

The key only permits browsing and streaming on the local network. It cannot change music, playlists, settings, or log into Audarr. Replace or disconnect it in Audarr if needed; replacing it requires updating Music Assistant. Keep the key private. When using plain HTTP, traffic remains unencrypted on your local network.

## Troubleshooting

- If no playlists appear, save a mixtape first, then refresh or rescan the source.
- If Music Assistant cannot connect, verify that it can reach Audarr's local address and port, including your configured URL base. Do not use `localhost` unless both services share the same network namespace.
- Audio files must remain accessible to Audarr. Music Assistant must have a player configured to hear them.
- The source is read-only. Create and edit your mixtapes in Audarr.
