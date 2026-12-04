#!/bin/zsh
set -eu
mode=$(/usr/bin/osascript <<'APPLESCRIPT'
set b to button returned of (display dialog "Desk Mic always sends your RØDE to BlackHole. The webcam can guide a small reduction in room reflections. Your choice applies the next time Desk Mic opens." with title "Desk Mic" buttons {"Cancel", "RØDE only", "Use webcam guide"} default button "Use webcam guide" cancel button "Cancel")
return b
APPLESCRIPT
)
settings_dir="$HOME/Library/Application Support/Desk Mic"
/bin/mkdir -p "$settings_dir"
case "$mode" in
    'RØDE only') /usr/bin/touch "$settings_dir/rode-only" ;;
    'Use webcam guide') /bin/rm -f "$settings_dir/rode-only" ;;
esac
