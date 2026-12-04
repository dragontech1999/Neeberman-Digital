#!/bin/bash
# Friday 7:15am local. Chooses the week's stories. Drawing and upload
# happen in the Friday Cursor session, using the reference pages.
set -euo pipefail
cd "/Users/gerhardneeb/Documents/App Development/pastaamasta-site"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
exec /usr/bin/python3 tools/weekly-scoop/weekly_scoop.py run
