import ast, unittest
from pathlib import Path
from core import clip_variants as v

def nodes(fn):
    path=Path(__file__).resolve().parent.parent/'core'/'engine.py'
    tree=ast.parse(path.read_text())
    return next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==fn)

class StoryEvidenceTests(unittest.TestCase):
    def test_manual_persist_is_not_conditional_on_auto_priority(self):
        node=nodes('render_clip')
        for branch in ast.walk(node):
            if isinstance(branch,ast.If) and 'priority' in ast.unparse(branch.test) and "'auto'" in ast.unparse(branch.test):
                for child in branch.body:
                    self.assertNotIn("manifest['variant_speech']",ast.unparse(child))
        self.assertIn("manifest['variant_speech']",ast.unparse(node))
    def test_private_clip_emits_timed_speech_and_story_composes_it(self):
        src=ast.unparse(nodes('render_clip'))
        self.assertIn('variant_speech=clip_variants.speech_lines',src)
        self.assertIn("merge_story_speech(meta, elapsed)",ast.unparse(nodes('render_confirmed_story')))
    def test_join_preserves_exact_timed_phrases_after_private_parts(self):
        parts=[{'duration':240.,'variant_speech':[(2.,8.,'Primeira ideia'),(232.,239.,'Antes da transição')]},
               {'duration':240.,'variant_speech':[(0.,4.,'Continuação'),(230.,239.,'Desfecho')] }]
        self.assertEqual(v.merge_story_speech(parts,480.),[(2.,8.,'Primeira ideia'),(232.,239.,'Antes da transição'),(240.,244.,'Continuação'),(470.,479.,'Desfecho')])
    def test_join_never_invents_timing_when_part_missing_or_runtime_mismatch(self):
        self.assertEqual(v.merge_story_speech([{'duration':20.,'transcript':'Sem tempo'}],20.),[])
        self.assertEqual(v.merge_story_speech([{'duration':20.,'variant_speech':[(1.,2.,'Palavra real')]}],30.),[])
    def test_editorial_sampling_keeps_head_and_payoff_without_cutting_words(self):
        lines=[(i*2.,i*2.+1.,f'Fala número {i}') for i in range(220)]
        rows=v.representative_speech(lines,480.,180)
        self.assertEqual(len(rows),180)
        self.assertEqual((rows[0],rows[-1]),(lines[0],lines[-1]))
        self.assertEqual(rows,sorted(rows))
    def test_long_story_keeps_tail_evidence(self):
        lines=[(i*2.,i*2.+1.,f'Fala número {i}') for i in range(220)]
        self.assertEqual(v.speech_lines(lines,480.)[-1],lines[-1])
if __name__=='__main__':unittest.main()
