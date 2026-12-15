#!/usr/bin/env sh
# ParcelTrack launcher for macOS / Linux: ./start_parceltrack.sh  (add --cli for text mode)
cd "$(dirname "$0")" || exit 1
exec python3 launcher.py "$@"
