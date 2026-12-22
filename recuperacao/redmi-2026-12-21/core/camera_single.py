"""Face and action tracking for portrait renders from a single camera."""
from __future__ import annotations

import os
import sys
import statistics
from pathlib import Path


def resolve_haar_cascade(cv2_module=None):
    """Find OpenCV's frontal-face XML across desktop and Termux packages."""
    if cv2_module is None:
        import cv2 as cv2_module

    data = getattr(cv2_module, "data", None)
    haar_dir = getattr(data, "haarcascades", None)
    candidates = []
    if haar_dir:
        candidates.append(Path(haar_dir) / "haarcascade_frontalface_default.xml")
    configured = os.environ.get("OPENCV_HAAR_CASCADE_PATH")
    if configured:
        candidates.append(Path(configured))
    for prefix in (Path(sys.prefix), Path("/data/data/com.termux/files/usr")):
        for version in ("opencv5", "opencv4", "opencv"):
            candidates.append(prefix / "share" / version / "haarcascades" /
                              "haarcascade_frontalface_default.xml")
    candidates.extend((
        Path("/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml"),
        Path("/usr/share/opencv/haarcascades/haarcascade_frontalface_default.xml"),
    ))
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def crop_geometry(width, height):
    """Return an exact 9:16 crop with chroma-safe dimensions."""
    width, height = int(width), int(height)
    if width <= 0 or height <= 0 or height >= width:
        return None
    unit = min(width // 18, height // 32)
    if unit < 1:
        return None
    return unit * 18, unit * 32


def matte_bounds(gray):
    """Find persistent near-black letterbox rows at the top and bottom edges."""
    import numpy as np

    if gray is None or gray.ndim != 2:
        return None
    means = gray.mean(axis=1)
    p90 = np.percentile(gray, 90, axis=1)
    matte = (means <= 28) & (p90 <= 32)
    top = 0
    while top < len(matte) and matte[top]:
        top += 1
    bottom = len(matte)
    while bottom > top and matte[bottom - 1]:
        bottom -= 1
    if top < 16 or len(matte) - bottom < 16:
        return (0, len(matte))
    if top + len(matte) - bottom > len(matte) * 0.22:
        return (0, len(matte))
    return top, bottom


_CONTENT_BOUNDS_CACHE = {}


def detect_content_bounds(source, start=0.0, duration=10.0):
    """Return stable visible-row bounds, excluding encoded top/bottom mattes."""
    import cv2

    try:
        path = Path(source)
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key in _CONTENT_BOUNDS_CACHE:
            return _CONTENT_BOUNDS_CACHE[key]
    except OSError:
        key = None
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return None
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    span = max(0.0, float(duration))
    offsets = sorted(set(min(max(0.0, span - .05), span * fraction)
                         for fraction in (.08, .28, .5, .72, .92)))
    bounds = []
    for offset in offsets:
        cap.set(cv2.CAP_PROP_POS_MSEC, (float(start) + offset) * 1000)
        ok, frame = cap.read()
        if ok:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            bounds.append(matte_bounds(gray))
    cap.release()
    if len(bounds) < 3:
        return (0, height) if height else None
    visible = [item for item in bounds if item and item != (0, height)]
    if len(visible) < max(3, (len(bounds) * 3 + 4) // 5):
        result = (0, height)
    else:
        tops = [item[0] for item in visible]
        bottoms = [item[1] for item in visible]
        if max(tops) - min(tops) > 8 or max(bottoms) - min(bottoms) > 8:
            result = (0, height)
        else:
            result = (round(statistics.median(tops)),
                      round(statistics.median(bottoms)))
    if key is not None:
        _CONTENT_BOUNDS_CACHE[key] = result
    return result


def sample_face_profile(source, start=0.0, duration=10.0, samples=5):
    """Sample the largest face as normalized (center-x, center-y, width) tuples."""
    import cv2

    cascade_file = resolve_haar_cascade(cv2)
    if not cascade_file:
        return []
    cascade = cv2.CascadeClassifier(cascade_file)
    cap = cv2.VideoCapture(str(source))
    if cascade.empty() or not cap.isOpened():
        cap.release()
        return []
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    duration = max(0.0, float(duration))
    results = []
    for fraction in (.05, .2, .35, .5, .65, .8, .95)[:max(1, int(samples))]:
        offset = min(max(0.0, duration - .05), duration * fraction)
        cap.set(cv2.CAP_PROP_POS_MSEC, (float(start) + offset) * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        scale = min(1.0, 640 / width)
        small = cv2.resize(frame, (round(width * scale), round(height * scale)),
                           interpolation=cv2.INTER_AREA) if scale < 1 else frame
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        faces = cascade.detectMultiScale(gray, 1.1, 4, minSize=(28, 28))
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda box: box[2] * box[3])
            results.append(((x + fw / 2) / gray.shape[1],
                            (y + fh / 2) / gray.shape[0],
                            fw / gray.shape[1]))
    cap.release()
    return results


def camera_face_confidence(source, camera_box, start=0.0, duration=10.0, samples=7):
    """Return the fraction of sampled moments with a detected face in webcam box."""
    import cv2

    if not camera_box or len(camera_box) < 7:
        return 0.0
    cascade_file = resolve_haar_cascade(cv2)
    if not cascade_file:
        return 0.0
    cascade = cv2.CascadeClassifier(cascade_file)
    cap = cv2.VideoCapture(str(source))
    if cascade.empty() or not cap.isOpened():
        cap.release()
        return 0.0
    frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if frame_width <= 0 or frame_height <= 0:
        cap.release()
        return 0.0
    x, y, width, height = map(float, camera_box[3:7])
    x0 = max(0, round(x * frame_width))
    y0 = max(0, round(y * frame_height))
    x1 = min(frame_width, round((x + width) * frame_width))
    y1 = min(frame_height, round((y + height) * frame_height))
    if x1 - x0 < 24 or y1 - y0 < 24:
        cap.release()
        return 0.0

    duration = max(0.0, float(duration))
    moments = 7 if duration >= 30 else max(1, int(samples))
    fractions = [0.05 + .9 * i / (moments - 1) for i in range(moments)] if moments > 1 else [.5]
    present = 0
    for fraction in fractions:
        offset = min(max(0.0, duration - .05), duration * fraction)
        cap.set(cv2.CAP_PROP_POS_MSEC, (float(start) + offset) * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        roi = frame[y0:y1, x0:x1]
        scale = min(2.0, 640 / max(roi.shape[:2]))
        if scale > 1:
            roi = cv2.resize(roi, (round(roi.shape[1] * scale), round(roi.shape[0] * scale)),
                             interpolation=cv2.INTER_CUBIC)
        gray = cv2.equalizeHist(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY))
        minimum = max(16, round(min(gray.shape[:2]) * .07))
        faces = cascade.detectMultiScale(gray, 1.1, 3, minSize=(minimum, minimum))
        present += bool(len(faces))
    cap.release()
    return present / max(1, len(fractions))


def is_single_camera(face_samples, camera_box=None, min_face_width=.12):
    """Distinguish a prominent full-frame speaker from a small reaction inset."""
    if not face_samples:
        return False
    prominent = [sample for sample in face_samples if sample[2] >= min_face_width]
    if len(prominent) < max(2, (len(face_samples) + 1) // 2):
        return False
    if not camera_box or len(camera_box) < 7:
        return True
    x, y, width, height = map(float, camera_box[3:7])
    outside = [not (x <= cx <= x + width and y <= cy <= y + height)
               for cx, cy, _ in prominent]
    return sum(outside) > len(outside) / 2


def smooth_centers(targets, width, crop_width, fps, hold_seconds=2,
                   recenter_seconds=3, face_boxes=None, max_speed=180):
    """Smooth normalized centers, hold after loss, then gently return to center."""
    if not targets:
        return []
    fps = max(float(fps), 0.1)
    width, crop_width = float(width), float(crop_width)
    low, high = crop_width / (2 * width), 1 - crop_width / (2 * width)
    result = []
    current = 0.5
    last_seen = None
    last_detection_index = None
    alpha = 0.28

    for index, target in enumerate(targets):
        if target is not None:
            wanted = min(high, max(low, float(target)))
            first_detection = last_detection_index is None
            last_detection_index = index
            safe_limits = None
            if face_boxes and index < len(face_boxes) and face_boxes[index]:
                left, right = map(float, face_boxes[index])
                margin = min(24.0, max(8.0, (right - left) * 0.22))
                safe_low = max(low, (right + margin - crop_width / 2) / width)
                safe_high = min(high, (left - margin + crop_width / 2) / width)
                if safe_low <= safe_high:
                    safe_limits = (safe_low, safe_high)
                    wanted = min(safe_high, max(safe_low, wanted))
            if first_detection:
                current = wanted
            else:
                delta = wanted - current
                current += min(max(delta * alpha, -max_speed / width / fps),
                               max_speed / width / fps)
            if safe_limits:
                current = min(safe_limits[1], max(safe_limits[0], current))
            last_seen = current
        elif last_seen is not None and last_detection_index is not None:
            lost = (index - last_detection_index) / fps
            if lost <= hold_seconds:
                current = last_seen
            else:
                progress = min(1.0, (lost - hold_seconds) / max(recenter_seconds, 0.1))
                current = last_seen + (0.5 - last_seen) * progress
        else:
            current += (0.5 - current) * 0.12
        current = min(high, max(low, current))
        result.append(current)
    return result


def _motion_center(previous_gray, gray):
    """Return an action center only for a bounded, coherent amount of motion."""
    import cv2
    import numpy as np

    diff = cv2.absdiff(previous_gray, gray)
    _, mask = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)
    mask = cv2.medianBlur(mask, 5)
    fraction = float(np.count_nonzero(mask)) / mask.size
    if not 0.004 <= fraction <= 0.30:
        return None
    moments = cv2.moments(mask, binaryImage=True)
    if moments["m00"] <= 0:
        return None
    return moments["m10"] / moments["m00"] / gray.shape[1]


def track_video(source, start=0.0, duration=10.0, sample_fps=4.0):
    """Analyze a landscape clip and return (time, center) points for its crop."""
    import cv2

    cascade_file = resolve_haar_cascade(cv2)
    if not cascade_file:
        return []
    cascade = cv2.CascadeClassifier(cascade_file)
    if cascade.empty():
        return []
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return []
    source_fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    content = detect_content_bounds(source, start, duration) or (0, height)
    content_height = content[1] - content[0]
    geometry = crop_geometry(width, content_height)
    if not geometry:
        cap.release()
        return []
    crop_width, _ = geometry
    interval = max(1, round(source_fps / max(0.5, sample_fps)))
    first_frame = max(0, round(float(start) * source_fps))
    last_frame = min(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
                     round((float(start) + max(0, float(duration))) * source_fps))
    cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame)
    points, boxes = [], []
    previous_gray = None
    frame_index = first_frame
    while frame_index < last_frame:
        ok, frame = cap.read()
        if not ok:
            break
        if (frame_index - first_frame) % interval == 0:
            scale = min(1.0, 640 / width)
            small = cv2.resize(frame, (round(width * scale), round(height * scale)),
                               interpolation=cv2.INTER_AREA) if scale < 1 else frame
            gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
            faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4,
                                              minSize=(28, 28))
            candidates = []
            for x, y, fw, fh in faces:
                area = fw * fh / (gray.shape[0] * gray.shape[1])
                if area < 0.009:
                    continue
                left, right = x / scale, (x + fw) / scale
                candidates.append((area, (left + right) / (2 * width),
                                   (left, right)))
            face = max(candidates, default=None, key=lambda item: item[0])
            action = None if face else (_motion_center(previous_gray, gray)
                                        if previous_gray is not None else None)
            chosen = face[1] if face else action
            face_box = face[2] if face else None
            rel_time = (frame_index - first_frame) / source_fps
            points.append((rel_time, chosen))
            boxes.append(face_box)
            previous_gray = gray
        frame_index += 1
    cap.release()
    if not points:
        return []
    centers = smooth_centers([point[1] for point in points], width, crop_width,
                             source_fps / interval, face_boxes=boxes)
    return [(points[i][0], centers[i]) for i in range(len(points))]


def crop_x_expression(track):
    """Build FFmpeg's time expression for a fixed-size, interpolated crop."""
    if not track:
        return "(iw-ow)/2"
    points = [(max(0.0, float(t)), min(1.0, max(0.0, float(center))))
              for t, center in track]
    points.sort(key=lambda item: item[0])
    # FFmpeg's expression parser rejects deeply nested if() chains. Keep both
    # endpoints and uniformly sample long tracks below its practical limit.
    max_expression_points = 64
    if len(points) > max_expression_points:
        last = len(points) - 1
        points = [points[round(index * last / (max_expression_points - 1))]
                  for index in range(max_expression_points)]
    expression = f"{points[-1][1]:.6f}*iw-ow/2"
    for index in range(len(points) - 2, -1, -1):
        t0, c0 = points[index]
        t1, c1 = points[index + 1]
        if t1 <= t0:
            continue
        x0, x1 = f"({c0:.6f}*iw-ow/2)", f"({c1:.6f}*iw-ow/2)"
        span = f"({x0}+({x1}-{x0})*(t-{t0:.3f})/{(t1-t0):.3f})"
        expression = f"if(lt(t,{t1:.3f}),{span},{expression})"
    return f"clip({expression},0,iw-ow)".replace(",", r"\,")
