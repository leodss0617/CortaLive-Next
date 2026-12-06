import unittest
from core.clip_source import resolve_clip_source


class ClipSourceTests(unittest.TestCase):
    def test_manual_job_identity_comes_from_its_own_url(self):
        source=resolve_clip_source(None,'https://kick.com/Gaules','kick')
        self.assertEqual(source['source_name'],'Gaules')
        self.assertEqual(source['source_platform'],'kick')

    def test_unknown_or_video_urls_do_not_guess_a_streamer(self):
        source=resolve_clip_source(None,'https://youtube.com/watch?v=private-video-id','youtube')
        self.assertEqual(source['source_name'],'')
        self.assertEqual(source['source_platform'],'youtube')

    def test_stream_metadata_takes_precedence_over_job_url(self):
        stream={'channel_name':'Verified','platform':'twitch','channel_id':'channel-1',
                'stream_id':'stream-1','started_at':12,'detected_at':10}
        source=resolve_clip_source(stream,'https://kick.com/other','kick')
        self.assertEqual((source['source_name'],source['source_platform'],source['source_channel_id'],
                          source['source_stream_id'],source['source_date']),
                         ('Verified','twitch','channel-1','stream-1',12))


if __name__=='__main__':unittest.main()
