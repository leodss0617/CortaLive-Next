#!/usr/bin/env python3
"""Manually request local-only visual suggestions for one reviewed clip."""
import argparse
import json

from publisher_local.local_multimodal import infer_clip, pilot_enabled
from publisher_local.queue_local import Queue, clip_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clip_id')
    args = parser.parse_args()
    if not pilot_enabled():
        raise SystemExit('Piloto desativado ou runtime ausente.')
    q = Queue()
    try:
        row = q.db.execute("""SELECT * FROM clips WHERE id=? AND state IN ('REVIEW','READY')
            AND NOT EXISTS (SELECT 1 FROM zernio_submissions s WHERE s.clip_id=clips.id)""",
                           (args.clip_id,)).fetchone()
        if not row:
            raise SystemExit('Clipe ausente, aprovado ou fora de revisão.')
        suggestions = infer_clip(q, clip_path(q.source, row['filename']), row)
        print(json.dumps({'suggestions': suggestions or [], 'publication': 'NOT_SENT'}, ensure_ascii=False))
    finally:
        q.db.close()


if __name__ == '__main__':
    main()
