#!/bin/bash
# Started by websocketd once per open dashboard.
DIR="$(cd "$(dirname "$0")/.." && pwd)"
set -a
source "$DIR/.env"
exec python3 "$DIR/scripts/ws-progress.py"
