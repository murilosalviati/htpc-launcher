# Spotify

The Spotify button plays music on the HTPC with **Spotify Soloist**, Spotify's own headless player. Everything is done from the gamepad:

- above the button: **Recent** (what you played lately), **Playlists** and **Albums**. Ⓐ on a card plays it here;
- the button itself opens **Now playing**: cover, song, artist, previous / play-pause / next / shuffle. Ⓑ closes it, and the music keeps playing;
- while something plays, its name shows under the button.

You can still pick the HTPC from the Spotify app on your phone (it shows up as a speaker called **HTPC**).

You need **Spotify Premium**. The launcher logo is a plain music note; to use another one, choose your own picture in edit mode (Icon).

## Setting it up (once)

1. **Install** Soloist, its service and the button:

   ```sh
   scripts/soloist/install.sh
   ```

   Then add the button: Settings → edit mode → **+ Add** → **Spotify**.

2. **The player's key.** Log in at <https://developer.spotify.com/dashboard/soloist>, generate a Soloist API key, then on the HTPC:

   ```sh
   ~/.local/bin/soloist setup-api-key        # paste the key, Enter
   systemctl --user restart htpc-soloist
   ```

3. **Pair it.** On your phone, open Spotify, tap the devices icon and choose **HTPC**. Only the first time.

4. **Your playlists above the button** (optional: without this, choose what to play on the phone). At <https://developer.spotify.com/dashboard>, create an app:
   - Redirect URI: `http://127.0.0.1:8888/callback` (exactly);
   - API: Web API.

   Copy its **Client ID**, then log in. The address has to be opened on the HTPC itself; from another computer, go through ssh:

   ```sh
   ssh -L 8888:127.0.0.1:8888 you@the-htpc
   htpc-spotify login CLIENT_ID
   ```

   Open the address it prints in the browser of the computer you're on and accept. The login stays in `~/.config/htpc-launcher/spotify.json` (only you can read it). `htpc-spotify status` shows how both halves are doing.

## Limits

- Spotify keeps personal apps ("development mode") to a few endpoints. **Liked Songs** can't be started by Soloist, so it doesn't show up; the songs you played from it show one by one in Recent.
- There's no search from the gamepad yet. Search on your phone and choose HTPC there.
- Soloist's builds stop working 90 days after they're made. The service fetches a new one when its copy is a month old, and a weekly timer does too.
