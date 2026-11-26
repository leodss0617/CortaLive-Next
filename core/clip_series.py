"""Identify consecutive excerpts by position in the original capture."""
import json
import re
from math import isfinite
from pathlib import Path


def source_position(folder, files, offset):
    # Existing clips without a source interval remain available individually.
    try:
        paths = [Path(p) for p in files]
        records = json.loads((folder / 'capture-timeline.json').read_text(encoding='utf8'))
        cursor = 0.0
        for index, item in enumerate(records):
            if Path(item['path']) == paths[0]:
                window = records[index:index + len(paths)]
                if ([Path(row['path']) for row in window] == paths
                        and all(p.parent == paths[0].parent for p in paths)):
                    return cursor + float(offset), paths[0].parent.name
                break
            duration = float(item['dur'])
            if not isfinite(duration) or duration <= 0:
                break
            cursor += duration
    except (OSError, ValueError, IndexError, TypeError, KeyError):
        pass
    return None, None


def continues(previous, row, gap):
    if row['duration'] + gap <= 5 or gap < -8 or gap > 35:
        return False
    if gap <= 5:
        return True
    # A short break needs extra evidence that the same topic continues.
    ignored = {'agora', 'ainda', 'assim', 'corte', 'gente', 'isso', 'mais',
               'mesmo', 'muito', 'para', 'porque', 'quando', 'streamer', 'também'}
    def topics(clip):
        return set(re.findall(r'[^\W\d_]{4,}', clip['title'].casefold())) - ignored
    return len(topics(previous) & topics(row)) >= 2


def history(rows):
    series = []
    group = []

    def finish(closed):
        if len(group) >= 2:
            series.append({'clips': list(group), 'closed': closed})

    for row in rows:
        if group:
            previous = group[-1]
            same_capture = (previous['job_id'], previous['sequence_connection']) == (
                row['job_id'], row['sequence_connection'])
            gap = row['sequence_start'] - previous['sequence_start'] - previous['duration']
            if not same_capture or not continues(previous, row, gap):
                finish(previous['job_id'] == row['job_id'] or previous['capture_state'] in ('DONE', 'STOPPED'))
                group = []
        group.append(row)
    if group:
        finish(group[-1]['capture_state'] in ('DONE', 'STOPPED'))
    return sorted(series, key=lambda entry: max(c['created'] for c in entry['clips']), reverse=True)
