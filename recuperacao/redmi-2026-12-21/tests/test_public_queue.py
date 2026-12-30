import unittest
from publisher_local.test_queue import TestLocalQueue
class ExtendedClips(TestLocalQueue):
    def test_eight_minute_limit_preserves_review(self):
        self.add('eight',score=92,duration=480)
        self.add('too_long',score=92,duration=481.1)
        self.add('weak',score=80,duration=480)
        self.q.scan()
        r=self.q.rows()
        self.assertEqual([(x['id'],x['state']) for x in r],[('eight','REVIEW')])
if __name__=='__main__': unittest.main()
