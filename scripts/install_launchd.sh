#!/usr/bin/env bash
# Instaluje codzienne uruchomienie radaru jako LaunchAgent użytkownika (macOS).
# Użycie: ./scripts/install_launchd.sh [godzina]   (domyślnie 8)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOUR="${1:-8}"
LABEL="com.aleksander.dotnetjobradar"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
RUNNER="$ROOT/scripts/run_daily.sh"

if [ ! -x "$RUNNER" ]; then
  chmod +x "$RUNNER"
fi
mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/data/logs"

cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$RUNNER</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>$HOUR</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>RunAtLoad</key><false/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$ROOT/data/logs/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$ROOT/data/logs/launchd.err.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl enable "gui/$(id -u)/$LABEL"
echo "Zainstalowano $LABEL na godzinę ${HOUR}:00."
echo "Podgląd: launchctl print gui/$(id -u)/$LABEL | head -30"
echo "Ręcznie: launchctl kickstart -k gui/$(id -u)/$LABEL"
