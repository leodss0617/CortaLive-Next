#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ffmpeg
python -m pip install --user --disable-pip-version-check "streamlink>=8.5" "yt-dlp>=2026.10.1" "faster-whisper>=1.2" opencv-python-headless
echo "CORTALIVE_CODESPACE_DEPENDENCIES_READY"
