import pathlib,unittest,xml.etree.ElementTree as ET
import sys
root=pathlib.Path(__file__).resolve().parents[1]
webroot=pathlib.Path(sys.argv.pop(1))
src=root/'android/app/src/main'
java=src/'java/br/com/cortalive/next'
class TikTokIntegration(unittest.TestCase):
 def test_drawer_and_tab(self):
  html=(webroot/'web/index.html').read_text()
  self.assertIn('data-menu-tab="tiktok"',html)
  self.assertIn('id="tab-tiktok"',html)
  self.assertIn('id="openTikTok"',html)
  js=(webroot/'web/app.js').read_text()
  self.assertIn("'tiktok'",js.split('const TAB_NAMES=')[1].split(';')[0])
  self.assertIn('openTikTok()',js)
 def test_manifest_isolated(self):
  ns='{http://schemas.android.com/apk/res/android}'
  rows=ET.parse(src/'AndroidManifest.xml').findall('./application/activity')
  activity=next((a for a in rows if a.get(ns+'name')=='.TikTokActivity'),None)
  self.assertIsNotNone(activity)
  self.assertEqual(activity.get(ns+'exported'),'false')
  self.assertEqual(activity.get(ns+'process'),':tiktok')
 def test_no_privileged_bridge(self):
  p=java/'TikTokActivity.java'
  self.assertTrue(p.exists())
  s=p.read_text()
  self.assertNotIn('addJavascriptInterface',s)
  for x in ['setDataDirectorySuffix("tiktok")','setAllowFileAccess(false)','setAllowContentAccess(false)','MIXED_CONTENT_NEVER_ALLOW','setAcceptThirdPartyCookies(browser,false)','TikTokNavigation.allowed','CookieManager.getInstance().flush()','customtabs.extra.SESSION']:
   self.assertIn(x,s)
  self.assertIn('trustedInlineDashboard()', (java/'MainActivity.java').read_text().split('public boolean openTikTok()')[1].split('@JavascriptInterface')[0])
if __name__=='__main__': unittest.main()
