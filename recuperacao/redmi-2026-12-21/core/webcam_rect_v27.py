"""Locate a persistent webcam frame in the sides of a landscape recording."""
from __future__ import annotations

import statistics
import subprocess

W, H = 320, 180


def _sample(src, start, duration):
    # Output only a few small frames. The input seek targets the actual clip,
    # which may start well after the beginning of a capture segment.
    command = [
        'ffmpeg', '-loglevel', 'error', '-nostdin', '-threads', '2',
        '-ss', f"{start:.6f}", '-i', str(src), '-an',
        '-vf', f'fps=1/2:round=down,scale={W}:{H}:flags=area,format=gray',
        '-t', f"{min(duration, 10):.6f}", '-frames:v', '5',
        '-c:v', 'rawvideo', '-threads:v', '1', '-f', 'rawvideo', 'pipe:1',
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return []
    size = W * H
    return [result.stdout[i:i+size] for i in range(0, len(result.stdout) - size + 1, size)]


def _prefix(values):
    sums = [0]
    for value in values:
        sums.append(sums[-1] + value)
    return sums


def _mean(sums, start, end):
    return (sums[end] - sums[start]) / (end - start)


def _side_rectangle(frames, side, require_motion):
    if side == 'right':
        frames = [b''.join(f[i:i+W][::-1] for i in range(0, W*H, W)) for f in frames]

    def edge(a, b):
        return statistics.median(abs(frame[a] - frame[b]) for frame in frames)

    # Index each edge by the boundary between pixels. A per-pixel temporal
    # median suppresses scene edges that move between the sampled frames.
    vertical = {
        x: _prefix(edge(y*W+x-1, y*W+x) for y in range(H))
        for x in range(1, 120)
    }
    horizontal = {
        y: _prefix(edge((y-1)*W+x, y*W+x) for x in range(150))
        for y in range(1, H)
    }

    best = (0, 0, 0, 0)
    for inner in range(37, 114):
        # A camera's horizontal borders stop at its inner edge. A seam
        # spanning the scene is penalized using the area past that edge.
        scores = [0] + [
            _mean(line, 20, inner-2) - .75 * max(3, _mean(line, inner+2, inner+25))
            for line in horizontal.values()
        ]
        peaks = [
            y for y in range(1, 172)
            if scores[y] >= 5 and scores[y] > scores[y-1] and scores[y] >= scores[y+1]
        ]
        tops = sorted((y for y in peaks if y <= 108), key=scores.__getitem__, reverse=True)
        line = vertical[inner]
        for top in [0, *tops[:8]]:
            for bottom in peaks:
                height = bottom-top
                if not 20 <= height <= 74:
                    continue
                # The detector can also find an internal HUD seam. Reject
                # boxes whose physical aspect is far wider than a webcam,
                # which otherwise crop only the upper half of the camera.
                if not 1.15 <= inner/height <= 2.6:
                    continue
                inside = _mean(line, top+3, bottom-3)
                # The same vertical line must be weaker beyond the proposed
                # corners and on adjacent columns.
                background = max(
                    _mean(line, bottom+2, min(H, bottom+14)),
                    _mean(line, max(0, top-12), top) if top else 0,
                    _mean(vertical[inner-4], top+3, bottom-3),
                    _mean(vertical[inner+4], top+3, bottom-3),
                )
                localized = inside - .8 * background
                if inside < 9 or localized < 5:
                    continue
                top_score = scores[top] if top else .65 * scores[bottom]
                score = (localized * top_score * scores[bottom]) ** (1/3)
                if score > best[0]:
                    best = score, inner, top, bottom

    score, inner, top, bottom = best
    if score < 14:
        return None

    # Most overlays are flush to the side or only slightly inset. Require
    # both the outer vertical line and the ends of the horizontal borders
    # before moving the crop in from the side.
    outer_candidates = []
    for outer in range(1, min(32, inner-31)):
        strength = _mean(vertical[outer], top+3, bottom-3)
        ends = [
            _mean(horizontal[y], outer, outer+8)
            - max(
                _mean(horizontal[y], 0, outer),
                _mean(horizontal[y], max(0, outer-8), outer),
            )
            for y in (top, bottom) if y
        ]
        # Farther from the side, a wall or furniture inside the webcam can
        # create a vertical seam. Both horizontal boundaries must end there.
        threshold = max(8, .25*max(ends)) if outer >= 12 else 8
        if strength >= 12 and min(ends) >= threshold:
            outer_candidates.append((strength * min(ends), outer))
    outer = max(outer_candidates, default=(0, 0))[1]

    # Avoid promoting a persistent, motionless game HUD to the streamer panel.
    if require_motion:
        interior = [
            y*W+x for y in range(top+6, bottom-6, 2)
            for x in range(outer+6, inner-6, 2)
        ]
        moving = any(
            sum(abs(before[i]-after[i]) >= 6 for i in interior) >= .01*len(interior)
            for before, after in zip(frames, frames[1:])
        )
        if not moving:
            return None

    # Downsampling can place an edge on a pixel shared by both images.
    # Stay inside that transition, including at rounded webcam corners.
    inner -= 1
    if outer:
        outer += 1
    if top:
        top += 2
    bottom -= 2
    x = outer if side == 'left' else W-inner
    return score, (x/W, top/H, (inner-outer)/W, (bottom-top)/H)


def _detect_sample(src, start, duration, side, require_motion=True):
    frames = _sample(src, start, duration)
    if len(frames) < 2:
        return None
    sides = (side,) if side else ('left', 'right')
    candidates = []
    for direction in sides:
        match = _side_rectangle(frames, direction, require_motion)
        if match:
            candidates.append((match[0], direction, match[1]))

    if not candidates:
        return None
    candidates.sort(reverse=True)
    score, direction, (x, y, width, height) = candidates[0]
    if len(candidates) > 1 and score < 1.3 * candidates[1][0]:
        return None
    return direction, x, y, x+width, y+height


def detect(src, start=0, duration=10, side=None):
    """Return a webcam box only when it stays stable across the whole clip.

    Long cuts are sampled in seven windows from beginning through end. A
    persistent change of side or position invalidates the fixed reaction crop
    and lets the caller choose a content-based composition instead.
    """
    start = max(0.0, float(start))
    duration = max(0.0, float(duration))
    window = min(10.0, duration)
    if window <= 0:
        return None
    count = 7 if duration >= 12 else 1
    last_start = start + max(0.0, duration - window)
    starts = [start + (last_start - start) * i / (count - 1)
              for i in range(count)] if count > 1 else [start]
    found = [_detect_sample(src, point, window, side) for point in starts]
    valid = [item for item in found if item is not None]
    if len(valid) < max(1, (count * 4 + 4) // 5):
        return None

    direction = valid[0][0]
    if any(item[0] != direction for item in valid):
        return None
    coordinates = [item[1:] for item in valid]
    center = tuple(statistics.median(row[i] for row in coordinates)
                   for i in range(4))
    if any(max(abs(value - target) for value, target in zip(row, center)) > .025
           for row in coordinates):
        return None
    left, top, right, bottom = center
    return direction, (left+right)/2, (top+bottom)/2, left, top, right-left, bottom-top
