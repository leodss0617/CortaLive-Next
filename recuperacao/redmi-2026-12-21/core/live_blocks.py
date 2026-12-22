"""Logical recording blocks over one continuous, absolute media timeline."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

TARGET_SECONDS = 30 * 60
MAX_SECONDS = 40 * 60
# At least 20 hours of half-hour block decisions; stay within the bounded JSON format.
HISTORY_LIMIT = 64
FILE = "live-blocks.json"


def _number(value):
    return (type(value) in (int, float) and math.isfinite(value) and value >= 0)


def read_summary(folder):
    """Read a compact UI/retention view; missing or unreadable data is neutral."""
    try:
        path = Path(folder) / FILE
        if path.is_symlink() or path.stat().st_size > 32768:
            return None
        out = json.loads(path.read_text(encoding="utf-8"))
        c, records = out["current"], out["recent_closed"]
        if out.get("version") != 1 or out.get("target_seconds") != TARGET_SECONDS or out.get("max_seconds") != MAX_SECONDS:
            return None
        if not _number(out["recorded_seconds"]) or not _number(c["start_seconds"]) or not _number(c["elapsed_seconds"]):
            return None
        if c["phase"] not in ("recording", "extending", "finished") or type(c["carry_in"]) is not bool:
            return None
        if type(c["number"]) is not int or c["number"] < 1 or c["start_seconds"] > out["recorded_seconds"]:
            return None
        if abs(c["start_seconds"] + c["elapsed_seconds"] - out["recorded_seconds"]) > .01:
            return None
        if not isinstance(records, list) or len(records) > HISTORY_LIMIT:
            return None
        previous_end = 0.
        previous_number = 0
        for r in records:
            if (type(r["number"]) is not int or r["number"] <= previous_number
                    or not _number(r["start_seconds"]) or not _number(r["end_seconds"])
                    or not previous_end <= r["start_seconds"] < r["end_seconds"] <= out["recorded_seconds"]
                    or r["end_seconds"] - r["start_seconds"] > MAX_SECONDS + .001
                    or r["reason"] not in ("target", "resolved", "limit", "done", "stopped", "storage")
                    or type(r["carry_story"]) is not bool):
                return None
            previous_end, previous_number = r["end_seconds"], r["number"]
        if records and previous_end > c["start_seconds"] + (c["elapsed_seconds"] if c["phase"] == "finished" else .001):
            return None
        return out
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None


def _recent(segments, total, edge, lookback=75.):
    """Use only scores from closed, contiguous source blocks preceding edge."""
    result = []
    cursor = total
    group = None
    for item in reversed(segments):
        length = float(item["dur"])
        start, end = cursor - length, cursor
        cursor = start
        span = min(edge, end) - max(edge - lookback, start)
        if end <= edge - lookback:
            break
        if span <= .01:
            continue
        connection = item.get("connection")
        if not connection or connection == "unavailable":
            break
        if group is None:
            if edge - min(edge, end) > .05:
                break
            group = connection
        elif connection != group:
            break
        score = item.get("score")
        if _number(score) and 0 < score <= 100:
            result.append((score, span, min(edge, end), max(start, edge - lookback)))
    return result


def _reserved(centers, edge, floor):
    return any(isinstance(x, tuple) and len(x) == 3 and x[0] == "story_resume"
               and _number(x[1]) and _number(x[2]) and max(0., edge - 70.) <= x[1] <= edge + 25.
               and floor <= x[2] <= 100
               for x in centers)


def evidence(segments, total, edge, centers, floor):
    if _reserved(centers, edge, floor):
        return "active"
    contiguous = _recent(segments, total, edge)
    high = [r for r in contiguous if r[0] >= max(55., floor)]
    if (len(high) >= 2 and sum(r[1] for r in high) >= 25.
            and edge - high[0][2] <= 29.):
        return "active"
    # Missing scores, a reconnect or just one quiet media block are not proof
    # that an already promoted story is over.
    weak = []
    for row in contiguous:
        if row[0] >= max(1., max(55., floor)-12.) or (weak and weak[-1][3]-row[2] > .05):
            break
        weak.append(row)
    if len(weak) >= 2 and edge-weak[0][2] <= .05 and sum(x[1] for x in weak) >= 37.:
        return "resolved"
    return "unknown"


class LiveBlocks:
    def __init__(self, folder, total=0.):
        self.folder = Path(folder)
        existing = read_summary(folder)
        if existing and existing["recorded_seconds"] <= total + .01:
            c = existing["current"]
            self.number, self.start = c["number"], c["start_seconds"]
            self.phase, self.carry = c["phase"], c["carry_in"]
            self.closed = existing["recent_closed"][:]
            if self.phase == "finished":
                self.number += 1
                self.start = existing["recorded_seconds"]
                self.phase, self.carry = "recording", False
        else:
            # Older recordings do not get fictional historical extension
            # decisions. Start tracking at their current ordinary interval.
            self.number = int(total // TARGET_SECONDS) + 1
            self.start = (self.number - 1) * TARGET_SECONDS
            self.phase, self.carry, self.closed = "recording", False, []
        self.last = total

    def _close(self, end, reason, carry):
        if end > self.start:
            self.closed.append(dict(number=self.number, start_seconds=self.start,
                                    end_seconds=end, reason=reason, carry_story=carry))
            self.closed = self.closed[-HISTORY_LIMIT:]
        self.number += 1
        self.start = end
        self.phase, self.carry = "recording", carry

    def advance(self, segments, total, centers=(), floor=85.):
        if total + .01 < self.last:
            return None
        self.last = total
        while total >= self.start + TARGET_SECONDS:
            target, limit = self.start + TARGET_SECONDS, self.start + MAX_SECONDS
            if self.phase == "recording":
                if evidence(segments, total, target, centers, floor) != "active":
                    self._close(target, "target", False)
                    continue
                self.phase = "extending"
            if total >= limit:
                # A cap is an organizational cut, not a narrative cut.
                carry = evidence(segments, total, limit, centers, floor) != "resolved"
                self._close(limit, "limit", carry)
                continue
            if evidence(segments, total, total, centers, floor) == "resolved":
                self._close(total, "resolved", False)
            break
        return self.snapshot()

    def finish(self, total, reason):
        if reason not in ("done", "stopped", "storage"):
            raise ValueError("invalid capture end")
        # Any large jump is accounted for before ending the last interval.
        if total >= self.start + MAX_SECONDS:
            self.advance((), total)
        if total > self.start:
            self.closed.append(dict(number=self.number, start_seconds=self.start,
                                    end_seconds=total, reason=reason, carry_story=False))
            self.closed = self.closed[-HISTORY_LIMIT:]
        self.last, self.phase = total, "finished"

    def snapshot(self):
        return dict(version=1, target_seconds=TARGET_SECONDS, max_seconds=MAX_SECONDS,
                    recorded_seconds=self.last,
                    current=dict(number=self.number, start_seconds=self.start,
                                 elapsed_seconds=max(0., self.last - self.start),
                                 phase=self.phase, carry_in=self.carry),
                    recent_closed=self.closed[:])

    def save(self):
        dest = self.folder / FILE
        tmp = self.folder / (FILE + ".tmp")
        try:
            with tmp.open("w", encoding="utf-8") as output:
                json.dump(self.snapshot(), output, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            os.replace(tmp, dest)
        except OSError:
            # Project state must not be lost just because optional block
            # telemetry cannot be written. The capture timeline still exists.
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
