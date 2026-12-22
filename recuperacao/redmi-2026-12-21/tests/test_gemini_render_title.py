import tempfile
import unittest
from pathlib import Path
from unittest import mock

from publisher_local import gemini_worker


def analysis(titles=None):
    return {
        'titles': titles or [
            'O plano que virou a partida',
            'A reação inesperada no combate',
            'O momento decisivo da luta',
        ],
        'best_title_index': 0,
        'caption': 'A partida muda durante o combate.',
        'hashtags': ['#jogo', '#partida', '#combate', '#reacao', '#live'],
        'description': 'Um momento decisivo da partida.',
        'quality_score': 91,
        'engagement_score': 88,
        'category': 'jogos',
        'main_subject': 'Partida de jogo',
        'summary': 'A partida muda durante o combate.',
        'start_seconds': 0.0,
        'end_seconds': 150.0,
        'cut_incomplete': False,
        'speaker_distinction': 'discernible',
        'evidence': [
            {'start_seconds': 1.0, 'end_seconds': 2.0,
             'text': 'O combate começa.', 'confidence': 0.94},
            {'start_seconds': 145.0, 'end_seconds': 147.0,
             'text': 'A partida termina.', 'confidence': 0.92},
        ],
        'continuity_candidate_ids': [],
        'continuity_confidence': 0.0,
        'continuity_reason': '',
    }


class GeminiRenderTitleTests(unittest.TestCase):
    def test_requires_a_validated_contextual_gemini_title(self):
        self.assertEqual(
            gemini_worker.validated_render_title(analysis(), 150, 90),
            'O plano que virou a partida',
        )

    def test_rejects_generic_audio_fallback_as_a_gemini_title(self):
        result = analysis([
            'Destaque de áudio da transmissão',
            'A reação inesperada no combate',
            'O momento decisivo da luta',
        ])
        with self.assertRaisesRegex(ValueError, 'contextual'):
            gemini_worker.validated_render_title(result, 150, 90)

    def test_rejects_titles_without_quality_and_evidence_gate(self):
        result = analysis()
        result['quality_score'] = 70
        with self.assertRaises(ValueError):
            gemini_worker.validated_render_title(result, 150, 90)

    def test_title_gate_does_not_require_publication_completeness_or_clip_score(self):
        result = analysis()
        result['cut_incomplete'] = True
        self.assertEqual(
            gemini_worker.validated_render_title(result, 150, 0),
            'O plano que virou a partida',
        )

    def test_render_title_requires_existing_gemini_consent_before_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / 'context.mp4'
            video.write_bytes(b'context video')
            with mock.patch.object(gemini_worker.api, 'upload_video') as upload:
                with self.assertRaisesRegex(RuntimeError, 'consentimento'):
                    gemini_worker.analyze_render_title(
                        video, 'render-title-test', 150, 90,
                        home=root / 'publisher', source=root / 'runtime',
                    )
                upload.assert_not_called()

    def test_context_integrity_checks_are_constant_cost_during_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / 'context.mp4'
            video.write_bytes(b'context video')
            stat = video.stat()
            identity = (stat.st_size, stat.st_mtime_ns)
            self.assertTrue(gemini_worker.render_context_unchanged(video, identity))
            video.write_bytes(b'changed context')
            self.assertFalse(gemini_worker.render_context_unchanged(video, identity))

    def test_missing_runtime_paths_use_safe_queue_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root / 'context.mp4'
            video.write_bytes(b'context video')

            def isolated_queue(home=None, source=None):
                self.assertIsNotNone(home)
                self.assertIsNotNone(source)
                from publisher_local.queue_local import Queue
                return Queue(home=root / 'publisher', source=root / 'runtime')

            with mock.patch.object(gemini_worker, 'Queue', side_effect=isolated_queue):
                with mock.patch.object(gemini_worker.api, '_read_secret',
                                       side_effect=gemini_worker.api.GeminiError('KEY_NOT_CONFIGURED')):
                    with self.assertRaisesRegex(RuntimeError, 'consentimento'):
                        gemini_worker.analyze_render_title(video, 'render-title-test', 150, 90)


if __name__ == '__main__':
    unittest.main()
