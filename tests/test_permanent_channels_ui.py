from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PermanentChannelsUiTests(unittest.TestCase):
    def test_engine_has_bounded_three_capture_workers_and_persistent_supervisor(self):
        source = (ROOT / 'core/engine.py').read_text()
        self.assertIn('for i in range(MAX_STREAMS)', source)
        self.assertIn("name='cortalive-channel-supervisor'", source)
        self.assertIn("ThreadPoolExecutor(max_workers=3", source)

    def test_channel_screen_and_modal_actions_are_in_app(self):
        html = (ROOT / 'web/index.html').read_text()
        script = (ROOT / 'web/app.js').read_text()
        for item in ('data-menu-tab="channels"', 'id="channelForm"', 'id="channelCapacity"'):
            self.assertIn(item, html)
        for item in ('renderChannels(data)', '/api/channels', 'clipPlayerOrigin', 'clipPlayerShare', 'clipPlayerDownload', 'clipPlayerDelete'):
            self.assertIn(item, html + script)

    def test_waiting_channel_has_exact_message_neutral_badge_and_mobile_layout(self):
        script = (ROOT / 'web/app.js').read_text()
        style = (ROOT / 'web/style.css').read_text()
        self.assertIn("c.state==='WAITING'", script)
        self.assertIn('Aguardando o início da live', script)
        self.assertIn('Verificando conexão. Nova tentativa automática', script)
        self.assertIn("WAITING:'Aguardando'", script)
        self.assertIn('.state.WAITING{background:#2b3c55;color:#c5d9f4}', style)
        self.assertIn('.state.ERROR{background:#502831;color:#ffafb6}', style)
        self.assertIn('@media(max-width:620px)', style)

    def test_android_share_and_download_use_the_existing_native_file_bridge(self):
        source = (ROOT / 'android/app/src/main/java/br/com/cortalive/next/MainActivity.java').read_text()
        self.assertIn('shareClip(String id){fetchClip(id,false);}', source)
        self.assertIn('downloadClip(String id){fetchClip(id,true);}', source)
        self.assertIn('Intent.ACTION_SEND', source)
        self.assertIn('setType("video/mp4")', source)

    def test_termux_supervisor_is_idempotent_and_boot_is_optional(self):
        server = (ROOT / 'scripts/termux-server.sh').read_text()
        watchdog = (ROOT / 'scripts/termux-watchdog.sh').read_text()
        boot = (ROOT / 'scripts/install-termux-boot.sh').read_text()
        self.assertIn('healthy', server)
        self.assertIn('STOP_BLOCKED', server)
        self.assertIn('record_pid', server)
        self.assertIn('termux-watchdog.sh" start', server)
        self.assertIn('CORTALIVE_LOG_KEEP', server + watchdog)
        self.assertIn('.termux/boot', boot)


if __name__ == '__main__':
    unittest.main()
