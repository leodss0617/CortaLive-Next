#!/usr/bin/env python3
"""Build icon-only platform art and the reaction layout's branded title band."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONT = "/system/fonts/Roboto-Regular.ttf"
KICK = ASSETS / "platform/Kick.com_icon_logo.png"
TIKTOK = ASSETS / "platform/Tiktok_icon.png"
TWITCH = ASSETS / "platform/Twitch_icon_2012.png"
LOGO = ASSETS / "clipesdss_logo.png"

inputs = [
    "-f", "lavfi", "-i", "color=c=0x0b1d30:s=1080x272:r=1",
    "-i", str(KICK), "-i", str(TIKTOK), "-i", str(TWITCH), "-i", str(LOGO),
]
art = (
    "[1:v]crop=960:370:0:290,scale=152:58:flags=lanczos,format=rgba,"
    "colorkey=black:0.12:0.1[kick];"
    "[2:v]scale=62:62:flags=lanczos,format=rgba[tiktok];"
    "[3:v]scale=62:70:flags=lanczos,format=rgba[twitch];"
)
band = (
    "[0:v]format=rgba,"
    "drawbox=x=0:y=0:w=1080:h=3:color=0x1e4862:t=fill,"
    "drawbox=x=0:y=269:w=1080:h=3:color=0x1e4862:t=fill,"
    "drawbox=x=740:y=13:w=318:h=246:color=0x070d19:t=fill,"
    "drawbox=x=740:y=13:w=318:h=246:color=0xFF831A:t=2[bg];"
    + art
    + "[4:v]scale=218:218:flags=lanczos,eq=contrast=1.16:saturation=1.45:brightness=0.035,"
    "unsharp=5:5:0.9:5:5:0.0,format=rgba[channel];"
    "[bg][kick]overlay=72:8:format=auto[a];"
    "[a][twitch]overlay=117:94:format=auto[b];"
    "[b][tiktok]overlay=117:184:format=auto[c];"
    "[c][channel]overlay=790:19:format=auto,"
    "drawtext=fontfile=" + FONT + ":text='CLIPESD.S.S':fontsize=28:fontcolor=0xFF8B2D:"
    "x=808:y=225,format=rgba[v]"
)
icons = (
    "color=c=black@0.0:s=296x260:r=1,format=rgba[blank];"
    + art
    + "[blank][kick]overlay=72:5:format=auto[a];"
    "[a][twitch]overlay=117:94:format=auto[b];"
    "[b][tiktok]overlay=117:184:format=auto,format=rgba[icons]"
)


def render(graph: str, output: Path) -> None:
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        *inputs, "-filter_complex", graph, "-map", "[v]" if output.name == "brand_strip.png" else "[icons]",
        "-frames:v", "1", "-update", "1", str(output),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise SystemExit(result.stderr[-3500:])
    if output.stat().st_size < 5000:
        raise SystemExit(f"Arte incompleta: {output} ({output.stat().st_size} bytes)")


render(band, ASSETS / "brand_strip.png")
render(icons, ASSETS / "platform_icons.png")
print("BRAND_ASSETS", ASSETS / "brand_strip.png", ASSETS / "platform_icons.png")
