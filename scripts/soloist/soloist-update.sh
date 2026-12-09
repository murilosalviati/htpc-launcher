#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Keeps ~/.local/bin/soloist fresh: Spotify's Soloist builds expire 90 days
# after they're built (exit code 10), so a new one is fetched once it is a
# month old. Run before each start of htpc-soloist, and weekly by its timer
# (with --restart, to move the running one to the new build).
set -eu
bin="$HOME/.local/bin/soloist"
if [ -x "$bin" ] && [ -z "$(find "$bin" -mtime +30 2>/dev/null)" ]; then
    exit 0
fi
case "$(uname -m)" in
    x86_64) arch=x86_64 ;; aarch64) arch=arm64 ;; armv7l) arch=arm32 ;;
    *) echo "soloist: no build for $(uname -m)"; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl --fail --silent --show-error --location -o "$tmp/soloist.tar.gz" \
    "https://soloist-builds.spotifycdn.com/soloist_release_${arch}.tar.gz"
tar -xzf "$tmp/soloist.tar.gz" -C "$tmp"
"$tmp/soloist" --version >/dev/null
mkdir -p "$(dirname "$bin")"
install -m 755 "$tmp/soloist" "$bin"
echo "soloist updated: $("$bin" --version)"
# From the weekly timer: the running one keeps the old build until restarted.
if [ "${1:-}" = "--restart" ]; then
    systemctl --user try-restart htpc-soloist.service
fi
