#!/bin/bash
# Friday 7:15am local. Draws the Weekly Scoop and pushes it to the site.
set -euo pipefail
cd "/Users/gerhardneeb/Documents/App Development/pastaamasta-site"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
exec /usr/bin/python3 tools/weekly-scoop/weekly_scoop.py run
