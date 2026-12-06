#!/bin/bash
# Called by webhook with the whole JSON payload as the only argument.
DIR="$(cd "$(dirname "$0")/.." && pwd)"
set -a
source "$DIR/.env"
exec python3 "$DIR/scripts/ffmpeg-progress.py" "$1"
