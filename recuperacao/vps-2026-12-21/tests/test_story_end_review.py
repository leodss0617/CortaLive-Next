import unittest
from core import story_end_review as m


class EndingTests(unittest.TestCase):
    def test_resolved_then_moves_to_new_subject(self):
        spans = [(52, 56, 'O vazamento no cano foi resolvido.'),
                 (59, 65, 'Mudando de assunto, vamos falar do calendário do campeonato estadual.')]
        self.assertEqual(m.infer_spoken_end(spans, 300), 57.1)

    def test_pause_or_conjunction_is_not_a_desfecho(self):
        cases = [
            [(52, 56, 'A gente olhou o cano e tinha água pra todo lado.'), (59, 65, 'Mudando de assunto, vamos ver o campeonato estadual.')],
            [(52, 56, 'O vazamento no cano não foi resolvido.'), (59, 65, 'Mudando de assunto, vamos falar do calendário do campeonato estadual.')],
            [(52, 56, 'O vazamento no cano foi resolvido.'), (59, 65, 'Mudando de assunto, o vazamento voltou no mesmo cano.')],
            [(52, 56, 'O vazamento no cano foi resolvido.'), (59, 65, 'Mas o problema acontece de novo quando a água volta.')],
            [(52, 56, 'O vazamento no cano foi resolvido.')],
            [(52, 56, 'O vazamento no cano foi resolvido, mas...'), (59, 65, 'Mudando de assunto, vamos falar do campeonato estadual.')],
            [(52, 56, 'O vazamento no cano foi resolvido.'), (56.1, 65, 'Mudando de assunto, vamos falar do campeonato estadual.')],
            []
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                self.assertIsNone(m.infer_spoken_end(lines, 300))

    def test_respects_actual_evidence_position(self):
        for end in (38, 86, 147):
            lines = [(end-4,end,'A disputa de pênaltis terminou.'),
                     (end+4,end+9,'Mudando de assunto, vamos falar das receitas de sobremesa.')]
            self.assertAlmostEqual(m.infer_spoken_end(lines, 300),end+1.1)

    def test_common_local_and_remote_preflight_keeps_id_score_and_offset(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from core import render_queue_v28 as q
        task=('auto','job','id',('segment',),3.5,300.,88.)
        engine=SimpleNamespace()
        with patch.object(m,'review_task',return_value=(82.1,'evidence')), \
             patch.object(q,'_persist_auto_candidate',return_value=True) as persist, \
             patch.object(q,'_append_render_event'), \
             patch.object(q,'_enqueue_hybrid_source') as send:
            reviewed=q._compare_before_encoding(engine,task,lambda *a:None)
            self.assertEqual(reviewed,('auto','job','id',('segment',),3.5,82.1,88.))
            persist.assert_called_once_with(engine,reviewed,'evidence',refresh_identity=True)
            send.assert_called_once_with(engine,'id','job',('segment',),3.5,82.1,88.)

    def test_no_evidence_or_failed_proof_keeps_original_task(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from core import render_queue_v28 as q
        task=('auto','job','id',('segment',),3.5,300.,88.)
        for candidate in (None,(96.,'evidence')):
            with patch.object(m,'review_task',return_value=candidate), \
                 patch.object(q,'_persist_auto_candidate',return_value=False), \
                 patch.object(q,'_enqueue_hybrid_source') as send:
                self.assertEqual(q._compare_before_encoding(SimpleNamespace(),task,lambda *a:None),task)
                send.assert_not_called()
