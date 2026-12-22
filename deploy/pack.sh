#!/usr/bin/env bash
# Packs this station to move it to another computer (a Pi, a mini PC): the program, and optionally
# a sound library and a data folder. Stop the station first, so its database is complete.
#
#   bash deploy/pack.sh [--data DIR] [--library DIR] [--out FILE]
#
# On the new computer:
#   tar -xzf mother-station-pack.tgz && cd mother-station
#   sudo bash deploy/install.sh --address IP --lan-if IF --setup-if none --data pack/data --library pack/library
set -euo pipefail

DATA=""; LIBRARY=""; OUT="mother-station-pack.tgz"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --data)    DATA="$2"; shift 2 ;;
    --library) LIBRARY="$2"; shift 2 ;;
    --out)     OUT="$2"; shift 2 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/mother-station/pack"
cp -R "$SRC/mother_station" "$SRC/deploy" "$SRC/docs" "$TMP/mother-station/"
cp "$SRC"/*.md "$SRC/LICENSE" "$SRC/pyproject.toml" "$TMP/mother-station/"
find "$TMP" -name __pycache__ -prune -exec rm -rf {} +

if [[ -n "$DATA" ]]; then
  [[ -f "$DATA/mother-station.db" ]] || { echo "no mother-station.db in $DATA" >&2; exit 1; }
  if pgrep -f "mother_station" >/dev/null; then
    echo "A station is still running on this computer: stop it (Ctrl+C) before packing its data." >&2; exit 1
  fi
  mkdir -p "$TMP/mother-station/pack/data"
  for f in mother-station.db mother-station.db-wal mother-station.db-shm password; do
    if [[ -f "$DATA/$f" ]]; then cp "$DATA/$f" "$TMP/mother-station/pack/data/"; fi
  done
  # "My messages" (custom sounds), without the ones taken off the Mother
  if [[ -d "$DATA/sounds" ]]; then
    mkdir -p "$TMP/mother-station/pack/data/sounds"
    find "$DATA/sounds" -maxdepth 1 -type f -name '*.wav' -exec cp {} "$TMP/mother-station/pack/data/sounds/" \;
    echo "My messages: $(find "$TMP/mother-station/pack/data/sounds" -name '*.wav' | wc -l | tr -d ' ') sound(s)"
  fi
fi
if [[ -n "$LIBRARY" ]]; then
  [[ -d "$LIBRARY/sound" && -d "$LIBRARY/animation" ]] || { echo "expected sound/ and animation/ in $LIBRARY" >&2; exit 1; }
  cp -R "$LIBRARY" "$TMP/mother-station/pack/library"
fi

# macOS's tar (bsdtar) adds Mac-only attributes that GNU tar on Linux warns about: leave them out
export COPYFILE_DISABLE=1
if grep -q bsdtar <<<"$(tar --version 2>/dev/null)"; then
  tar --no-xattrs --no-mac-metadata -C "$TMP" -czf "$OUT" mother-station
else
  tar -C "$TMP" -czf "$OUT" mother-station
fi
echo "Written: $OUT ($(du -h "$OUT" | cut -f1))"
