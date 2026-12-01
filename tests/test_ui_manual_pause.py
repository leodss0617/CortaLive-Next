import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ManualPauseUiTests(unittest.TestCase):
    def test_monitor_card_has_persistent_pause_and_resume_for_manual_job(self):
        app = (ROOT / "web/app.js").read_text()
        card = app.split("function renderJobs(data)", 1)[1].split("function liveEmbed", 1)[0]
        self.assertIn("j.manual", card)
        self.assertIn("Pausar monitoramento", card)
        self.assertIn("Retomar monitoramento", card)
        self.assertIn("/api/jobs/'+j.id+'/'+(paused?'resume':'pause')", card)
        self.assertIn("j.pause_requested", card)

    def test_hybrid_panel_displays_stage_reason_and_retry_action(self):
        app=(ROOT/"web/app.js").read_text()
        self.assertIn("sync.recent",app)
        self.assertIn("Tentar análise novamente",app)
        self.assertIn("PREPARE_TIMEOUT",app)
        self.assertIn("bytes_transferred",app)

    def test_web_assets_are_cache_versioned(self):
        index = (ROOT / "web/index.html").read_text()
        self.assertRegex(index, r"/app\.js\?v=[0-9a-zA-Z._-]+")
        self.assertRegex(index, r"/style\.css\?v=[0-9a-zA-Z._-]+")


if __name__ == "__main__":
    unittest.main()
