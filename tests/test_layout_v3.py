"""Regression coverage for vertical clip layout: no duplicate panels or logo colorkey."""
import unittest
from unittest.mock import patch
from core.layout_v3 import filter_graph

class LayoutV3Tests(unittest.TestCase):
    def test_landscape_reaction_has_two_panels(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('test.mp4',('left',.12,.16),720,True,True,
                               layout_mode='reaction')
        self.assertIn('[top][brandstrip][bottom]vstack=inputs=3',graph)
        self.assertIn('movie=brand_strip.png,scale=-2:154',graph)
        self.assertIn('scale=720:486:force_original_aspect_ratio=increase',graph)
        self.assertIn('scale=720:640:force_original_aspect_ratio=decrease',graph)
        self.assertNotIn('boxblur',graph)
        self.assertIn('ass=subtitles.ass[out]',graph)
        self.assertNotIn('colorkey',graph)

    def test_reaction_uses_exact_contiguous_panels_without_blurred_backdrops(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('reaction.mp4',
                ('right',.875,.264,.759,.161,.231,.206),720,True,False,
                layout_mode='reaction')

        self.assertIn('scale=720:486:force_original_aspect_ratio=increase',graph)
        self.assertIn('crop=720:486:(iw-ow)/2:(ih-oh)/2',graph)
        self.assertIn('scale=-2:154',graph)
        self.assertIn('pad=720:154:(ow-iw)/2:0',graph)
        self.assertIn('scale=720:640:force_original_aspect_ratio=decrease',graph)
        self.assertIn('pad=720:640:(ow-iw)/2:(oh-ih)/2',graph)
        self.assertIn('[top][brandstrip][bottom]vstack=inputs=3',graph)
        self.assertNotIn('boxblur',graph)
        self.assertNotIn('force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos',graph.split('[cam]')[1].split('[top]')[0])

    def test_reaction_canvas_stays_720x1280_when_other_quality_is_requested(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('reaction.mp4',
                ('right',.875,.264,.759,.161,.231,.206),1080,True,False,
                layout_mode='reaction')

        self.assertIn('scale=720:486:',graph)
        self.assertIn('pad=720:640:',graph)
        self.assertNotIn('scale=1080:',graph)

    def test_vertical_without_detected_panels_is_not_double_composed(self):
        with patch('core.layout_v3.video_size',return_value=(720,1280)),\
             patch('core.legacy_top_v29.detect_existing_top',return_value=None):
            graph=filter_graph('portrait.mp4',None,720,layout_mode='single',focus_tracks=[])
        self.assertNotIn('vstack',graph)
        self.assertIn('crop=720:1280',graph)
        self.assertIn('scale=720:1280',graph)

    def test_camera_only_places_separate_logo_and_stacked_platforms(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('camera.mp4',None,720,True,False,
                               layout_mode='single', focus_tracks=[])
        self.assertIn('movie=platform_icons.png',graph)
        self.assertIn('scale=244:-2:flags=lanczos',graph)
        self.assertNotIn('crop=296:260:0:6',graph)
        self.assertIn('overlay=29:H-h-29:format=auto[socialized]',graph)
        self.assertIn('[branded][socialicons]overlay=29:H-h-29',graph)
        self.assertIn('[pre][logo]overlay=W-w-22:22',graph)
        self.assertNotIn('vstack=inputs=3',graph)
        self.assertIn('crop=608:1080',graph)
        self.assertIn('scale=720:1280',graph)

    def test_platform_icons_are_kick_twitch_tiktok_without_word_labels(self):
        import cv2
        image=cv2.imread('assets/brand_strip.png',cv2.IMREAD_COLOR)
        self.assertIsNotNone(image)
        blue,green,red=cv2.split(image)
        kick=(green>170)&(green>red*1.5)&(green>blue*1.5)
        twitch=(red>70)&(blue>100)&(blue>green*1.25)
        white=(red>210)&(green>210)&(blue>210)
        self.assertGreater(int(kick[10:80,:296].sum()),100)
        self.assertGreater(int(twitch[85:170,:296].sum()),50)
        self.assertGreater(int(white[170:260,:296].sum()),50)
        self.assertEqual(int(white[24:245,245:296].sum()),0)

    def test_reaction_brand_strip_keeps_logo_and_empty_title_band(self):
        import cv2
        image=cv2.imread('assets/brand_strip.png',cv2.IMREAD_COLOR)
        blue,green,red=cv2.split(image)
        logo=(red>190)&(green>65)&(green<190)&(blue<70)
        self.assertGreater(int(logo[10:260,730:1070].sum()),1000)
        title_space=(red[:,300:730]>100)|(green[:,300:730]>100)|(blue[:,300:730]>100)
        self.assertLess(int(title_space.sum()),100)

    def test_transparent_icon_asset_contains_only_ordered_symbols(self):
        import cv2
        image=cv2.imread('assets/platform_icons.png',cv2.IMREAD_UNCHANGED)
        self.assertEqual(image.shape,(260,296,4))
        blue,green,red,alpha=cv2.split(image)
        kick=(green>170)&(green>red*1.5)&(green>blue*1.5)&(alpha>0)
        twitch=(red>70)&(blue>100)&(blue>green*1.25)&(alpha>0)
        white=(red>210)&(green>210)&(blue>210)&(alpha>0)
        self.assertEqual(int(alpha[0,0]),0)
        self.assertGreater(int(kick[0:80].sum()),40)
        self.assertGreater(int(twitch[80:175].sum()),40)
        self.assertGreater(int(white[175:260].sum()),40)

    def test_camera_only_uses_transparent_icon_only_asset(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('camera.mp4',None,720,True,False,
                               layout_mode='single', focus_tracks=[])
        self.assertIn('movie=platform_icons.png',graph)
        self.assertNotIn('movie=brand_strip.png,crop=',graph)

    def test_camera_only_without_branding_does_not_add_socials(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('camera.mp4',None,720,False,False,
                               layout_mode='single', focus_tracks=[])
        self.assertNotIn('socialicons',graph)
        self.assertNotIn('movie=logo.png',graph)

    def test_reaction_layout_does_not_duplicate_socials_or_corner_logo(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('reaction.mp4',('left',.12,.16),720,True,False,
                               layout_mode='reaction')
        self.assertIn('[top][brandstrip][bottom]vstack=inputs=3',graph)
        self.assertNotIn('socialicons',graph)
        self.assertNotIn('movie=logo.png',graph)

    def test_game_only_fills_frame(self):
        with patch('core.layout_v3.video_size',return_value=(1920,1080)):
            graph=filter_graph('game.mp4',None,1080,False,False,
                               layout_mode='single', focus_tracks=[])
        self.assertIn('crop=608:1080',graph)
        self.assertIn('scale=1080:1920',graph)
        self.assertNotIn('[cam]',graph)

if __name__=='__main__':
    unittest.main()
