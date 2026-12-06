from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Elements(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids = set(); self.buttons = []; self.links = {}; self.nav_count = 0
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'): self.ids.add(attrs['id'])
        if tag == 'button': self.buttons.append(attrs)
        if tag == 'a' and attrs.get('id'): self.links[attrs['id']] = attrs
        if tag == 'nav' and 'tabs' in attrs.get('class', '').split(): self.nav_count += 1


class MobileDrawerClipCardTests(unittest.TestCase):
    def test_drawer_replaces_the_horizontal_tabs_and_contains_all_destinations(self):
        html = (ROOT / 'web/index.html').read_text()
        parser = Elements(); parser.feed(html)
        self.assertEqual(parser.nav_count, 0)
        for element in ('menuButton', 'menuBackdrop', 'sideDrawer', 'openSettings', 'menuClipsCount', 'menuChannelsCount'):
            self.assertIn(element, parser.ids)
        script = (ROOT / 'web/app.js').read_text()
        for name in ('monitor', 'live', 'clips', 'channels', 'cloud'):
            self.assertIn(f'data-menu-tab="{name}"', html)
        self.assertIn('cortalive.activeTab', script)
        self.assertIn('closeDrawer(true)', script)
        self.assertIn("e.target===by('menuBackdrop')", script)
        self.assertIn('window.addEventListener(\'popstate\'', script)

    def test_bobe_shortcut_opens_chatgpt_without_transferring_cortalive_data(self):
        html = (ROOT / 'web/index.html').read_text()
        parser = Elements(); parser.feed(html)
        shortcut = parser.links['openBobe']
        self.assertEqual(shortcut['href'], 'https://chatgpt.com/dots')
        self.assertIn('noreferrer', shortcut['rel'].split())
        self.assertNotIn('target', shortcut)
        self.assertNotIn('onclick', shortcut)
        drawer = html.split('id="sideDrawer"', 1)[1].split('</aside>', 1)[0]
        self.assertIn('Falar com o Bobe', drawer)

    def test_bobe_intro_can_be_copied_but_never_submitted_automatically(self):
        html = (ROOT / 'web/index.html').read_text()
        self.assertRegex(html, r'<button type="button" id="copyBobeIntro"')
        self.assertRegex(html, r'id="bobeIntroText"[^>]*readonly[^>]*>Bobe, vim pelo CortaLive\.')
        script = (ROOT / 'web/app.js').read_text()
        copy = script.split("by('copyBobeIntro')?.addEventListener", 1)[1].split("by('settingsMotors')", 1)[0]
        self.assertIn('navigator.clipboard.writeText(text.value)', copy)
        self.assertIn("document.execCommand('copy')", copy)
        self.assertIn('cole a introdução e envie', copy)
        self.assertNotIn('fetch(', copy)
        self.assertNotIn('submit(', copy)

    def test_render_progress_clears_when_queue_is_empty_and_never_calls_auto_manual(self):
        script = (ROOT / 'web/app.js').read_text()
        block = script.split('function renderJobs', 1)[1].split('function compactName', 1)[0]
        self.assertIn("progress.replaceChildren()", block)
        self.assertIn("progress.classList.add('hidden')", block)
        self.assertIn("task.kind==='manual'", block)
        self.assertIn("Number(task.progress)>0", block)
        self.assertIn('Cancelar edição', script)
        self.assertIn("/api/marks/", script)

    def test_clip_card_has_distinct_wrapping_metadata_and_keeps_actions(self):
        script = (ROOT / 'web/app.js').read_text()
        self.assertIn('clip-info', script)
        for field in ('clip-streamer', 'clip-title', 'clip-origin', 'clip-date', 'clip-duration', 'clip-score'):
            self.assertIn(field, script)
        for action in ('↓ Baixar', 'Compartilhar', 'Renomear', 'Excluir'):
            self.assertIn(action, script)
        css = (ROOT / 'web/style.css').read_text()
        self.assertRegex(css, r'\.clip-info\{[^}]*min-width:0')
        self.assertIn('overflow-wrap:anywhere', css)
        self.assertNotIn('.clip .clip-meta{grid-area:metadata', css)
        self.assertIn('grid-template-areas:"preview info"', css)

    def test_gemini_progress_shows_stage_metrics_without_removing_review_action(self):
        script = (ROOT / 'web/app.js').read_text()
        progress = script.split('function pubProgress', 1)[1].split('let pubLoading', 1)[0]
        for field in ('gemini_ready', 'gemini_model', 'gemini_stage', 'gemini_metrics', 'gemini_elapsed', 'gemini_error'):
            self.assertIn(field, progress)
        self.assertIn('Revisar e agendar', script)
        css = (ROOT / 'web/style.css').read_text()
        self.assertIn('.gemini-progress-meta', css)
        self.assertIn('overflow-wrap:anywhere', css)

    def test_removed_live_counter_cannot_abort_successful_api_render(self):
        script = (ROOT / 'web/app.js').read_text()
        self.assertNotIn("by('liveCount')", script)
        self.assertIn("by('menuLiveCount').textContent", script)
        self.assertIn("renderClips(data)", script)

    def test_api_failure_is_reported_as_unavailable_not_zero_clips(self):
        script = (ROOT / 'web/app.js').read_text()
        self.assertIn('Não foi possível carregar os cortes', script)
        self.assertIn("by('total').textContent='Indisponível'", script)
        self.assertIn("st.clipFingerprint=''", script)

    def test_large_clip_player_contract_remains_present(self):
        html = (ROOT / 'web/index.html').read_text()
        for element in ('clipPlayer', 'clipPlayerVideo', 'clipPlayerClose', 'clipPlayerSeek', 'clipPlayerFullscreen'):
            self.assertIn(f'id="{element}"', html)
        self.assertIn('playsinline', html)


if __name__ == '__main__':
    unittest.main()
