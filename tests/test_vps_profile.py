import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android/app/src/main/java/br/com/cortalive/next/MainActivity.java"


class VpsProfileTests(unittest.TestCase):
    def test_vps_is_a_separate_saved_engine_profile(self):
        source = ANDROID.read_text()
        self.assertIn('"vps".equals(choice)', source)
        self.assertIn('"vps_address"', source)
        self.assertIn('"key_"+pairingProfile()', source)
        self.assertIn('motorCard(panel,"VPS Ubuntu"', source)

    def test_candidate_version_is_distinct_from_existing_android_install(self):
        gradle = (ROOT / "android/app/build.gradle").read_text()
        manifest = (ROOT / "android/app/src/main/AndroidManifest.xml").read_text()
        self.assertIn("versionCode 37", gradle)
        self.assertIn("versionName '2.8.0'", gradle)
        self.assertIn("CortaLive 2.8.0", manifest)

    def test_vps_endpoint_requires_https(self):
        source = ANDROID.read_text()
        self.assertIn('vps&&!value.isEmpty()&&!value.matches("https://[^/@]+(:[0-9]+)?")', source)

    def test_switching_profile_does_not_stop_or_resume_captures(self):
        source = ANDROID.read_text()
        self.assertIn('prefs().edit().putString("preferred",preference).apply();', source)
        self.assertIn('rememberActive(String json)', source)
        bridge = source.split('class Bridge {', 1)[1].split('private void injectSavedPairing', 1)[0]
        self.assertIn('"active_urls_"+pairingProfile()', bridge)


if __name__ == "__main__":
    unittest.main()
