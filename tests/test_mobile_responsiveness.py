from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MobileResponsivenessTests(unittest.TestCase):
    def test_monitor_cards_keep_identity_full_url_status_and_actions_available(self):
        script = (ROOT / 'web/app.js').read_text()
        style = (ROOT / 'web/style.css').read_text()
        self.assertIn('job-identity', script)
        self.assertIn('job-url-details', script)
        self.assertIn('job-group', script)
        self.assertIn('job-url-details a', style)
        self.assertRegex(style, r'\.jobhead\s*\{[^}]*minmax\(0,\s*1fr\)')
        self.assertRegex(style, r'\.jobfoot\s*\{[^}]*flex-wrap:\s*wrap')

    def test_settings_and_publication_cards_allow_grid_children_to_shrink(self):
        style = (ROOT / 'web/style.css').read_text()
        self.assertRegex(style, r'\.resource-panel[^{}]*\{[^}]*min-width:\s*0')
        self.assertRegex(style, r'\.resource-metrics\s*\{[^}]*minmax\(0,\s*1fr\)')
        self.assertRegex(style, r'\.tabpage,\.joblist[^{}]*\.publisher-card[^{}]*\{min-width:0;')
        self.assertIn('.publisher-card .primary{width:100%', style)

    def test_breakpoints_cover_requested_narrow_android_widths(self):
        style = (ROOT / 'web/style.css').read_text()
        breakpoints = [int(value) for value in re.findall(r'@media\s*\(max-width:\s*(\d+)px\)', style)]
        self.assertIn(360, breakpoints)
        self.assertIn(620, breakpoints)
        self.assertIn('overflow-wrap:anywhere', style)


if __name__ == '__main__':
    unittest.main()
