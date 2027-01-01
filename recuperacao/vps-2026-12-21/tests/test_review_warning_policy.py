import unittest
from core import clip_review_agents as agents
class TestReviewWarningPolicy(unittest.TestCase):
    def test_role_disagreement_without_bad_frames_keeps_first_valid_render(self):
        self.assertEqual(agents.review_disposition([], {'samples':34,'issues':0,'semantic_plan':[1]}, [], {'samples':56,'issues':0,'semantic_plan':[2]}, True), 'original')
    def test_known_bad_first_but_valid_candidate_with_uncertain_role_is_delivered(self):
        self.assertEqual(agents.review_disposition([0], {'issues':1}, [], {'issues':0,'semantic_plan':[1]}, True), 'candidate_warning')
    def test_both_confirmed_bad_are_blocked(self):
        self.assertEqual(agents.review_disposition([0], {'issues':1}, [1], {'issues':1}, True), 'block')
    def test_duplicate_without_confirmed_issue_can_keep_original(self):
        self.assertEqual(agents.review_disposition([], {'issues':0}, [], {}, True, duplicate=True), 'original')
    def test_duplicate_confirmed_bad_blocks(self):
        self.assertEqual(agents.review_disposition([0], {'issues':1}, [], {}, True, duplicate=True), 'block')
    def test_unproven_camera_retains_verified_alternative(self):
        self.assertEqual(agents.review_disposition([], {'issues':0}, [], {'unproven_inset':True}, True), 'original')
    def test_missing_camera_proof_without_measured_defect_is_not_a_block(self):
        self.assertEqual(agents.review_disposition([], {'issues':0,'unproven_inset':True}, [], {'issues':0,'unproven_inset':True}, True), 'original')
    def test_warning_cannot_become_verified_receipt(self):
        f=[{'state':'NO_NARROW_SIGNAL'}]*6
        r=agents.receipt([],f,f,{'samples':34,'issues':0,'unknown':0,'review_warning':'role_uncertain'},['a'])
        self.assertEqual(r['state'],'NEEDS_VISUAL_REVIEW')
        self.assertFalse(r['publish_authorized'])
        self.assertEqual(r['review_warning'],'role_uncertain')
    def test_proven_correction_remains_normal(self):
        self.assertEqual(agents.review_disposition([], {'issues':0}, [], {'issues':0}, False), 'candidate')
if __name__=='__main__': unittest.main()
