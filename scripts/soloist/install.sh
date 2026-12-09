#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Murilo Salviati
# Spotify on the HTPC, from the gamepad:
#   - Spotify Soloist (Spotify's headless player) as the htpc-soloist user service,
#     kept on a fresh build by a weekly timer;
#   - the "Spotify" button for the launcher (htpc-spotify.desktop: add it in edit
#     mode, + Add);
#   - htpc-spotify, to log in to the Web API once (your playlists above the button).
# Then, once: soloist setup-api-key (paste the key, Premium), choose HTPC in the
# Spotify app on the phone, and htpc-spotify login CLIENT_ID.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
data="$HOME/.local/share/htpc-launcher"
units="$HOME/.config/systemd/user"
mkdir -p "$data" "$units" "$HOME/.local/bin" "$HOME/.local/share/applications"

install -m 755 "$here/soloist-update.sh" "$data/soloist-update.sh"
"$data/soloist-update.sh"
install -m 644 "$here/soloist.service" "$units/htpc-soloist.service"
install -m 644 "$here/soloist-update.service" "$units/htpc-soloist-update.service"
install -m 644 "$here/soloist-update.timer" "$units/htpc-soloist-update.timer"

cat > "$HOME/.local/bin/htpc-spotify" <<SH
#!/bin/sh
# Log in to Spotify's Web API (htpc-spotify login CLIENT_ID), or see how it is going (status).
cd "$data" && exec python3 -m htpc.spotify "\$@"
SH
chmod 755 "$HOME/.local/bin/htpc-spotify"

cat > "$HOME/.local/share/applications/htpc-spotify.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Spotify
Comment=Spotify no HTPC, pelo controle (Spotify Soloist)
Icon=$data/icons/music.svg
Exec=true
Categories=AudioVideo;Audio;
DESK

systemctl --user daemon-reload
systemctl --user enable htpc-soloist.service htpc-soloist-update.timer
if systemctl --user is-active --quiet htpc-soloist.service; then
    systemctl --user restart htpc-soloist.service
fi
echo "Spotify: pronto. Falta (uma vez): soloist setup-api-key; escolher HTPC no app do celular; htpc-spotify login CLIENT_ID"
