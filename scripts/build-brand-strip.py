#!/usr/bin/env python3
"""Generate a consistent, high-resolution middle band with authentic platform artwork."""
from pathlib import Path
import subprocess
ROOT = Path(__file__).resolve().parent.parent
assets = ROOT / "assets"
out = assets / "brand_strip.png"
font = "/system/fonts/Roboto-Regular.ttf"
args = [
    "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
    "-f","lavfi","-i","color=c=0x0b1d30:s=1080x272:r=1",
    "-i", str(assets/"platform/Kick.com_icon_logo.png"),
    "-i", str(assets/"platform/Tiktok_icon.png"),
    "-i", str(assets/"platform/Twitch_icon_2012.png"),
    "-i", str(assets/"clipesdss_logo.png"),
]
g = (
    "[0:v]format=rgba,"
    "drawbox=x=0:y=0:w=1080:h=3:color=0x1e4862:t=fill,"
    "drawbox=x=0:y=269:w=1080:h=3:color=0x1e4862:t=fill,"
    "drawbox=x=740:y=13:w=318:h=246:color=0x070d19:t=fill,"
    "drawbox=x=740:y=13:w=318:h=246:color=0xFF831A:t=2,"
    "drawtext=fontfile="+font+":text='KICK':fontsize=27:fontcolor=0xD4FFE9:x=173:y=42,"
    "drawtext=fontfile="+font+":text='TIKTOK':fontsize=27:fontcolor=white:x=109:y=116,"
    "drawtext=fontfile="+font+":text='TWITCH':fontsize=27:fontcolor=white:x=109:y=191,"
    "drawbox=x=12:y=77:w=273:h=1:color=0x315169:t=fill,"
    "drawbox=x=12:y=153:w=273:h=1:color=0x315169:t=fill[bg];"
    "[1:v]crop=960:370:0:290,scale=132:52:flags=lanczos,format=rgba[kick];"
    "[2:v]scale=60:60:flags=lanczos,format=rgba[tiktok];"
    "[3:v]scale=60:68:flags=lanczos,format=rgba[twitch];"
    "[4:v]scale=218:218:flags=lanczos,eq=contrast=1.16:saturation=1.45:brightness=0.035,"
    "unsharp=5:5:0.9:5:5:0.0,format=rgba[channel];"
    "[bg][kick]overlay=25:13:format=auto[a];"
    "[a][tiktok]overlay=31:92:format=auto[b];"
    "[b][twitch]overlay=31:162:format=auto[c];"
    "[c][channel]overlay=790:19:format=auto,"
    "drawtext=fontfile="+font+":text='CLIPESD.S.S':fontsize=28:fontcolor=0xFF8B2D:"
    "x=808:y=225,format=rgba[v]"
)
args += ["-filter_complex",g,"-map","[v]","-frames:v","1","-update","1",str(out)]
p = subprocess.run(args, capture_output=True, text=True, timeout=60)
if p.returncode:
    raise SystemExit(p.stderr[-3500:])
assert out.stat().st_size > 18000,out.stat().st_size
print("BRAND_STRIP",out,"BYTES",out.stat().st_size)
