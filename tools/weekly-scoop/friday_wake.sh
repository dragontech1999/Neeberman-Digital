#!/bin/bash
# Wakes the Cursor session every Friday at 7:20am local to draw and upload
# the Weekly Scoop. No API key. The Mac has to be on and this chat alive.
set -u
cd "/Users/gerhardneeb/Documents/App Development/pastaamasta-site"
export SCOOP_PROMPT="$(cat <<'EOF'
It is Friday. Generate and publish this week's Max & Friends Weekly Scoop to www.neebermandigital.com. Work only in /Users/gerhardneeb/Documents/App Development/pastaamasta-site. If tools/weekly-scoop/ledger.json already lists today's date, stop and do not redraw. Otherwise run: python3 tools/weekly-scoop/weekly_scoop.py prepare. Read tools/weekly-scoop/style_lock.txt and every prompt in tools/weekly-scoop/build/TODAY/prompts/. Draw the cover and pages 01 to 30 with the image generator, square 1:1, and pass reference images tools/weekly-scoop/references/canon-cover.jpg, canon-page.jpg, and canon-board.jpg on every image. Save the JPEGs into tools/weekly-scoop/build/TODAY/ as 00-cover.jpg and 01.jpg through 30.jpg. Then run: python3 tools/weekly-scoop/weekly_scoop.py publish --date TODAY. Replace TODAY with today's Friday date as YYYY-MM-DD. Do not ask for an API key. Keep the locked art, fonts, and cast. Skip graphic death, crime how-tos, and personal scandal.
EOF
)"

while true; do
  secs=$(python3 -c 'from datetime import datetime, timedelta
now = datetime.now()
days = (4 - now.weekday()) % 7
target = (now + timedelta(days=days)).replace(hour=7, minute=20, second=0, microsecond=0)
if target <= now:
    target += timedelta(days=7)
print(int((target - now).total_seconds()))')
  echo "next Friday wake in ${secs}s"
  sleep "$secs"
  python3 -c 'import json, os; print("AGENT_LOOP_TICK_weekly_scoop " + json.dumps({"prompt": os.environ["SCOOP_PROMPT"]}))'
done
