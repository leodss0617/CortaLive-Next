#!/data/data/com.termux/files/usr/bin/bash
nohup "$PREFIX/bin/python" "$HOME/CortaLive-Next/scripts/termux-session-retention.py" --watch </dev/null >>"$HOME/.cortalive-termux/retention.log" 2>&1 &
