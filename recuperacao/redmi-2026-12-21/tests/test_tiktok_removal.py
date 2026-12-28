from pathlib import Path
import sys
web=Path(sys.argv[1]); html=(web/'index.html').read_text();js=(web/'app.js').read_text()
for x in ('id="tab-tiktok"','data-menu-tab="tiktok"','id="openTikTok"','id="tiktokNotice"'):
 assert x not in html,x
for x in ('launchTikTok','openTikTok','tiktokNotice',"'channels','tiktok','pokeidle'"):
 assert x not in js,x
for x in ('id="tab-pokeidle"','data-menu-tab="pokeidle"','id="tab-studio"','id="tab-sent"','TikTok · @clipesd.s.s'):
 assert x in html,x
assert "if(!TAB_NAMES.includes(name))name='monitor'" in js
print('PASS: only TikTok browsing removed; game, Studio, sent, publishing and stale-tab fallback remain')
