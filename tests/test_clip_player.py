from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class VideoElements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.videos = []

    def handle_starttag(self, tag, attrs):
        if tag == 'video':
            self.videos.append(dict(attrs))


class ClipPlayerTests(unittest.TestCase):
    def test_single_inline_video_modal_has_mobile_and_native_controls(self):
        parser = VideoElements()
        parser.feed((ROOT / 'web/index.html').read_text())
        self.assertEqual(len(parser.videos), 1)
        video = parser.videos[0]
        self.assertIn('controls', video)
        self.assertIn('playsinline', video)
        self.assertEqual(video.get('preload'), 'metadata')
        html = (ROOT / 'web/index.html').read_text()
        for element in ('clipPlayerClose', 'clipPlayerSeek', 'clipPlayerFullscreen',
                        'clipPlayerVolume', 'clipPlayerBack', 'clipPlayerForward'):
            self.assertIn(f'id="{element}"', html)

    def test_clip_card_uses_modal_and_keeps_clip_actions(self):
        script = (ROOT / 'web/app.js').read_text()
        self.assertIn("btn('▶','clip-preview'", script)
        self.assertIn('openClipPlayer(c,e.currentTarget,storyClips)', script)
        card = script.split('function appendClipCard', 1)[1].split('function renderSeries', 1)[0]
        self.assertNotIn("el('video')", card)
        for action in ('↓ Baixar', 'Compartilhar', 'Renomear', 'Excluir'):
            self.assertIn(action, script)

    def test_player_pauses_and_releases_its_source_on_close_and_restores_scroll(self):
        script = (ROOT / 'web/app.js').read_text()
        close = script.split('function closeClipPlayer', 1)[1].split('function openClipPlayer', 1)[0]
        self.assertIn('video.pause()', close)
        self.assertIn("video.removeAttribute('src')", close)
        self.assertIn('window.scrollTo(0,y)', close)
        self.assertIn('history.pushState', script)
        self.assertIn("window.addEventListener('popstate'", script)
        self.assertIn("credentials:'same-origin'", script)

    def test_android_back_uses_webview_history_for_modal_state(self):
        source = (ROOT / 'android/app/src/main/java/br/com/cortalive/next/MainActivity.java').read_text()
        self.assertIn('if(web!=null&&web.canGoBack())web.goBack();else super.onBackPressed();', source)


if __name__ == '__main__':
    unittest.main()
