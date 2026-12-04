#!/bin/bash
# Wakes the Cursor session every Friday at 7:20am local. No API key.
set -euo pipefail
cd "/Users/gerhardneeb/Documents/App Development/pastaamasta-site"
exec /usr/bin/python3 tools/weekly-scoop/friday_wake.py
