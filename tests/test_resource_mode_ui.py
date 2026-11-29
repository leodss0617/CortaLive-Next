from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]

class ResourceModeUiTests(unittest.TestCase):
    def test_settings_exposes_opt_in_metrics_and_safe_optimization(self):
        html=(ROOT/'web/index.html').read_text()
        script=(ROOT/'web/app.js').read_text()
        self.assertIn('id="tab-settings"',html)
        self.assertIn('id="resourceModeEnabled"',html)
        self.assertIn('id="resourceSafeOptimization"',html)
        self.assertIn("'/api/resource-mode'",script)
        self.assertIn('mode.ram_available_kb',script)
        self.assertIn('mode.swap_free_kb',script)
        self.assertIn('mode.pressure',script)
        self.assertIn('ramUsed',script)
        self.assertIn('swapUsed',script)
        self.assertIn('value===null||value===undefined?NaN',script)
        self.assertIn('Gerenciamento adaptativo de memória',html)
        self.assertIn('swap é gerenciada pelo Android',html)
        self.assertIn('data.active_captures',script)

    def test_existing_settings_route_still_reaches_motor_connection(self):
        html=(ROOT/'web/index.html').read_text()
        script=(ROOT/'web/app.js').read_text()
        self.assertIn('id="settingsMotors"',html)
        self.assertIn("window.CortaLiveAndroid?.openSettings",script)

if __name__=='__main__': unittest.main()
