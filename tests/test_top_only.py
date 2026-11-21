"""Exercise webcam detection using video decoded by FFmpeg."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.engine import camera_for_render


class WebcamOverlayTests(unittest.TestCase):
    def test_crops_stay_inside_actual_camera_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'overlay.mp4'
            for side, x, y in [('left', 0, 0), ('right', 238, 25), ('right', 241, 65), ('right', 218, 65)]:
                with self.subTest(side=side, x=x, y=y):
                    subprocess.run([
                        'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=c=0x202020:s=320x180:r=8:d=5',
                        '-f', 'lavfi', '-i', "nullsrc=s=44x28:r=8:d=5,geq=lum='100+60*sin(2*T+X/8)':cb=128:cr=128",
                        '-filter_complex',
                        f'[0:v]drawbox=x={x}:y={y}:w=76:h=46:color=white:t=fill[base];'
                        f'[base][1:v]overlay={x+14}:{y+8}',
                        '-c:v', 'libx264', '-threads', '1', str(source)
                    ], check=True, timeout=20)
                    camera = camera_for_render([source], source)
                    self.assertIsNotNone(camera)
                    self.assertEqual(camera[0], side)
                    cx, cy, cw, ch = camera[3:7]
                    for actual, expected in zip(
                        [cx*320, cy*180, (cx+cw)*320, (cy+ch)*180],
                        [x, y, x+76, y+46],
                    ):
                        self.assertAlmostEqual(actual, expected, delta=2)

    def test_full_width_scene_edges_are_not_a_webcam(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'game.mp4'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                'color=c=black:s=320x180:r=8:d=5', '-vf',
                'drawbox=x=0:y=30:w=320:h=56:color=white:t=fill',
                '-c:v', 'libx264', '-threads', '1', str(source)
            ], check=True, timeout=20)
            self.assertIsNone(camera_for_render([source], source))

    def test_static_side_panel_is_not_a_webcam(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'game.mp4'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                'color=c=black:s=320x180:r=8:d=5', '-vf',
                'drawbox=x=240:y=60:w=76:h=46:color=white:t=fill',
                '-c:v', 'libx264', '-threads', '1', str(source)
            ], check=True, timeout=20)
            self.assertIsNone(camera_for_render([source], source))

    def test_camera_at_start_is_not_reused_when_it_disappears(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'scene-change.mp4'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                'color=c=black:s=320x180:r=8:d=26',
                '-f', 'lavfi', '-i', "nullsrc=s=44x28:r=8:d=26,geq=lum='100+60*sin(2*T+X/8)':cb=128:cr=128",
                '-filter_complex',
                "[0:v]drawbox=x=0:y=0:w=76:h=46:color=white:t=fill:enable='lt(t,11)'[base];"
                "[base][1:v]overlay=14:8:enable='lt(t,11)'",
                '-c:v', 'libx264', '-threads', '1', str(source)
            ], check=True, timeout=20)
            self.assertIsNotNone(camera_for_render([source], source, duration=10))
            self.assertIsNone(camera_for_render([source], source, duration=26))


if __name__ == '__main__':
    unittest.main()
