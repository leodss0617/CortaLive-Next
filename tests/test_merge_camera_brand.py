import importlib.util
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "merge-camera-brand.py"
SPEC = importlib.util.spec_from_file_location("merge_camera_brand", SCRIPT)
merge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(merge)


LAYOUT_REACTION = '''from pathlib import Path
BRAND_STRIP = Path("brand.png")

def filter_graph(source, camera=None, width=720, with_logo=False,
                 with_subtitles=False, layout_mode="auto", face_track=None):
    reaction = layout_mode == "reaction" and bool(camera)
    graph = ""
    if reaction:
        graph += "[game]scale=720:640[bottom];"
        graph += "[top][brandstrip][bottom]vstack=inputs=3[pre]"
    else:
        graph = "[0:v]scale=720:1280[pre]"
    label = "pre"
    return graph + f";[{label}]null[out]"
'''

LAYOUT_SPLIT = '''from pathlib import Path
BRAND_STRIP = Path("brand.png")

def filter_graph(source, camera=None, width=720, with_logo=False,
                 with_subtitles=False, face_track=None):
    split_live=(camera is not None and width > 0)
    graph = ""
    if split_live:
        graph += "[game]scale=720:640[bottom];"
        graph += "[top][brandstrip][bottom]vstack=inputs=3[pre]"
    else:
        graph = "[0:v]scale=720:1280[pre]"
    label = 'pre'
    return graph + f";[{label}]null[out]"
'''


class MergeCameraBrandTests(unittest.TestCase):
    def test_installed_reaction_layout_gets_brand_without_changing_bottom_graph(self):
        result = merge.modify_layout(LAYOUT_REACTION)
        bottom = '[game]scale=720:640[bottom];'
        stack = '[top][brandstrip][bottom]vstack=inputs=3[pre]'
        self.assertIn(bottom, result)
        self.assertIn(stack, result)
        self.assertLess(result.index(stack), result.index(merge.MARKER))
        self.assertIn('and not reaction:', result)
        self.assertIn("label=\"socialized\"", result)

    def test_split_live_variant_ignores_quotes_and_spacing(self):
        result = merge.modify_layout(LAYOUT_SPLIT)
        self.assertIn('and not split_live:', result)
        self.assertIn("[top][brandstrip][bottom]vstack=inputs=3[pre]", result)
        self.assertIn("single_camera=False", result)

    def test_integration_is_idempotent(self):
        once = merge.modify_layout(LAYOUT_REACTION)
        twice = merge.modify_layout(once)
        self.assertEqual(once, twice)
        self.assertEqual(1, twice.count(merge.MARKER))

    def test_engine_forwards_camera_only_state_without_dropping_existing_arguments(self):
        engine = '''def ffmpeg_filter(src, with_logo=False, face_track=None):
    from core.layout_v3 import filter_graph
    return filter_graph(src, with_logo=with_logo, face_track=face_track)

def render_clip(mode, box, face_track):
    filters = ffmpeg_filter("clip.mp4", with_logo=True, face_track=face_track)
    return filters
'''
        result = merge.modify_engine(engine)
        compile(result, "engine.py", "exec")
        self.assertIn("single_camera=single_camera", result)
        self.assertIn("single_camera=(mode=='single' or (mode=='auto' and box is None and bool(face_track)))", result)
        self.assertIn("with_logo=True", result)
        self.assertIn("face_track=face_track", result)

    def test_unknown_layout_fails_closed(self):
        source = LAYOUT_REACTION.replace(
            'reaction = layout_mode == "reaction" and bool(camera)',
            'portrait = width == 720')
        with self.assertRaisesRegex(ValueError, "Modo de reação"):
            merge.modify_layout(source)


if __name__ == "__main__":
    unittest.main()
