import unittest
from pathlib import Path
class DrawerTests(unittest.TestCase):
 def test_drawer_removes_publications_without_deleting_sent(self):
  root=Path(__file__).resolve().parents[1]
  page=(root/'web/index.html').read_text()
  script=(root/'web/app.js').read_text()
  self.assertNotIn('data-menu-tab="publisher"',page)
  self.assertIn('data-menu-tab="sent"',page)
  self.assertIn('id="tab-publisher"',page)
  self.assertIn("const TAB_NAMES=['monitor','live','clips','channels','cloud','sent','settings'];",script)
if __name__=='__main__':unittest.main()
