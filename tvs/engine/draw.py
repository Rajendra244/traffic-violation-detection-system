"""Drawing boxes, lanes and counts on frames (colours are BGR)."""
import cv2
import numpy as np

from .analyzer import best_plate

COLOURS = {"car": (224, 125, 37), "motorcycle": (48, 114, 244),
           "bus": (148, 184, 0), "truck": (0, 166, 242)}
ALERT = (60, 50, 220)
WHITE = (255, 255, 255)


def _scale(frame):
    return max(0.45, frame.shape[0] / 1000)


def label(frame, text, x, y, colour):
    s = _scale(frame)
    thick = max(1, round(s * 1.6))
    (w, h), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, s, thick)
    x = int(max(0, min(x, frame.shape[1] - w - 8)))
    y = int(max(h + base + 4, y))
    cv2.rectangle(frame, (x, y - h - base - 4), (x + w + 8, y), colour, -1)
    cv2.putText(frame, text, (x + 4, y - base - 1), cv2.FONT_HERSHEY_SIMPLEX, s, WHITE, thick, cv2.LINE_AA)


def road(frame, analyzer):
    thick = max(2, frame.shape[0] // 300)
    for lane in analyzer.lanes:
        points = np.array(lane["points"], dtype=np.int32)
        cv2.polylines(frame, [points], True, (170, 200, 90), thick, cv2.LINE_AA)
        cx, cy = points.mean(axis=0)
        dx, dy = lane["direction"]
        size = max(1.0, (dx * dx + dy * dy) ** 0.5)
        half = 0.07 * frame.shape[0]
        ux, uy = dx / size * half, dy / size * half
        cv2.arrowedLine(frame, (int(cx - ux), int(cy - uy)), (int(cx + ux), int(cy + uy)),
                        (170, 200, 90), thick + 1, cv2.LINE_AA, tipLength=0.35)
    for a, b in analyzer.solid:
        cv2.line(frame, tuple(int(v) for v in a), tuple(int(v) for v in b), ALERT, thick + 1, cv2.LINE_AA)
    if analyzer.line:
        a, b = (tuple(int(v) for v in p) for p in analyzer.line)
        cv2.line(frame, a, b, (0, 215, 255), thick, cv2.LINE_AA)


def scene(frame, analyzer, vehicles, only=None):
    """A copy of the frame with everything drawn on it. `only` highlights one track."""
    out = frame.copy()
    road(out, analyzer)
    thick = max(2, frame.shape[0] // 300)
    for vehicle in vehicles:
        track = analyzer.tracks.get(vehicle["id"])
        if track is None or (only is not None and vehicle["id"] != only):
            continue
        x1, y1, x2, y2 = (int(v) for v in vehicle["box"])
        flagged = bool(track.flags)
        colour = ALERT if flagged else COLOURS[track.category]
        cv2.rectangle(out, (x1, y1), (x2, y2), colour, thick + (1 if flagged else 0))
        names = {"helmet": "NO HELMET?", "wrong_way": "WRONG WAY?", "lane_crossing": "LANE CROSSING?"}
        text = f"#{track.id} {track.category} {vehicle['confidence']:.2f}"
        if flagged:
            text += " " + " ".join(names[f] for f in sorted(track.flags))
        label(out, text, x1, y1, colour)
        plate = best_plate(track)[0]
        if plate:
            label(out, plate, x1, min(frame.shape[0] - 2, y2 + int(30 * _scale(frame)) + 6), (61, 41, 19))
        if only is not None and "wrong_way" in track.flags and track.expected and not analyzer.lanes:
            dx, dy = track.expected                 # show the direction that was expected here
            size = (dx * dx + dy * dy) ** 0.5
            reach = 0.2 * frame.shape[0]
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            tip = (int(cx + dx / size * reach), int(cy + dy / size * reach))
            cv2.arrowedLine(out, (cx, cy), tip, (170, 200, 90), thick + 2, cv2.LINE_AA, tipLength=0.3)
        if flagged and len(track.trail) > 1:
            trail = [tuple(int(v) for v in p) for _, p in track.trail]
            length = max(1.0, float(np.hypot(trail[-1][0] - trail[0][0], trail[-1][1] - trail[0][1])))
            cv2.arrowedLine(out, trail[0], trail[-1], ALERT, thick + 1, cv2.LINE_AA,
                            tipLength=min(0.3, 0.05 * frame.shape[0] / length))
    if only is None:
        label(out, f"Counted: {analyzer.count}", 8, int(34 * _scale(frame)) + 14, (61, 41, 19))
    return out


def crop(frame, box, pad=0.25):
    x1, y1, x2, y2 = box
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    h, w = frame.shape[:2]
    return frame[int(max(0, y1 - py)):int(min(h, y2 + py)), int(max(0, x1 - px)):int(min(w, x2 + px))]
