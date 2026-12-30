"""Turns tracked boxes into counts and potential violations.

This file holds the traffic rules and has no AI or database code, so each rule can be
tested on its own (see tests/test_rules.py).
"""
from collections import Counter, deque

from . import geometry as geo
from .flow import movement

HELMET_FLOOR = 0.25       # lowest score at which a worn helmet is accepted
BARE_SHARE = 0.7          # share of checked frames that must show a bare head
MIN_FRAMES = 3            # ignore boxes that flicker for fewer frames than this
FORGET_SECONDS = 4.0      # a vehicle unseen for this long has left
SOLID_MARGIN = 0.25       # share of the vehicle width it must be past a no-crossing line
WRONG_ANGLE = 120         # degrees away from the lane direction that count as "against"
PLATE_TRIES = 12          # attempts before waiting for the vehicle to come closer
PLATE_AGREE = 3           # frames that must show the same number
PLATE_SURE = 6            # stop once the same number was read this often


class Track:
    def __init__(self, track_id, t):
        self.id = track_id
        self.first_t = self.last_t = t
        self.frames = 0
        self.categories = Counter()
        self.best_confidence = 0.0
        self.box = None
        self.trail = deque()          # (t, (x, y)) of the last second
        self.lane = None
        self.wrong_since = None
        self.counted = None
        self.votes = Counter()        # helmet / no_helmet frames
        self.bare_scores = []
        self.flags = set()            # violation types already reported
        self.announced = False
        self.solid_sides = {}         # solid line number -> side the vehicle was last clearly on
        self.rider_box = None         # motorcycle and riders together, for the evidence picture
        self.expected = None          # (dx, dy) of the lane or of normal traffic here
        self.plate_reads = {}         # text -> [(confidence, plate centre, vehicle centre, vehicle width)]
        self.plate_tries = 0
        self.plate_height = 0         # vehicle height when the tries were last reset
        self.plate_image = None       # (text, confidence, picture)

    @property
    def category(self):
        """The label seen most often, so one odd frame does not change the vehicle type."""
        return self.categories.most_common(1)[0][0]


def best_plate(track):
    """The number read most often and most clearly, or (None, None) when unsure."""
    if not track.plate_reads:
        return None, None
    text, reads = max(track.plate_reads.items(), key=lambda item: sum(r[0] for r in item[1]))
    if len(reads) < PLATE_AGREE:
        return None, None
    # A plate moves together with its own vehicle. If it does not, it belongs to one behind.
    (_, plate_a, car_a, width), (_, plate_b, car_b, _) = reads[0], reads[-1]
    drift = max(abs((plate_b[i] - plate_a[i]) - (car_b[i] - car_a[i])) for i in (0, 1))
    if drift > 0.2 * width:
        return None, None
    return text, sum(r[0] for r in reads) / len(reads)


def match_riders(vehicles, people):
    """Give each person to at most one motorcycle. Returns {track_id: [person boxes]}."""
    bikes = [v for v in vehicles if v["category"] == "motorcycle"]
    riders = {}
    for person in people:
        width, height = person[2] - person[0], person[3] - person[1]
        best, best_share = None, 0.5
        for bike in bikes:
            x1, y1, x2, y2 = bike["box"]
            overlap = max(0, min(person[2], x2) - max(person[0], x1))
            share = overlap / max(1, min(width, x2 - x1))
            feet_on_bike = y1 < person[3] <= y2 + 0.15 * (y2 - y1)
            head_above = person[1] < y1 + 0.35 * (y2 - y1)
            whole_bike = x2 - x1 < 2.2 * (y2 - y1)      # not just handlebars at the edge of the picture
            similar_size = height < 3 * (y2 - y1)
            if whole_bike and feet_on_bike and head_above and similar_size and share > best_share:
                best, best_share = bike["id"], share
        if best is not None:
            riders.setdefault(best, []).append(person)
    boxes = {b["id"]: b["box"] for b in bikes}
    return {k: _on_the_bike(boxes[k], group) for k, group in riders.items()}


def _on_the_bike(bike, people):
    """Keep the main rider and anyone sitting close behind; drop people standing in the background."""
    def shared(a, b):
        return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    main = max(people, key=lambda p: shared(p, bike))
    return [p for p in people if p is main or
            min(p[2], main[2]) - max(p[0], main[0]) > 0.4 * min(p[2] - p[0], main[2] - main[0])]


def one_label_per_head(heads):
    """The model may call the same head both 'helmet' and 'no helmet'. Keep the stronger answer."""
    kept = []
    for head in sorted(heads, key=lambda h: -h[1]):
        cx, cy = geo.centre(head[2])
        if not any(k[2][0] <= cx <= k[2][2] and k[2][1] <= cy <= k[2][3] for k in kept):
            kept.append(head)
    return kept


class Analyzer:
    def __init__(self, road, settings, width, height, find_heads=None, flow=None, read_plate=None):
        self.settings = settings
        self.size = (width, height)
        self.find_heads = find_heads      # function(crop, confidence) or None when no helmet model
        self.read_plate = read_plate      # function(frame, box) or None when plates are off
        self.flow = flow if not road.get("lanes") else None     # drawn lanes always win
        self.learn_live = False           # True for live cameras, which learn as they go
        self.line = [self._px(p) for p in road["line"]] if road.get("line") else None
        self.lanes = []
        for lane in road.get("lanes", []):
            start, end = (self._px(p) for p in lane["arrow"])
            self.lanes.append({"points": [self._px(p) for p in lane["points"]],
                               "direction": (end[0] - start[0], end[1] - start[1])})
        self.solid = [tuple(self._px(p) for p in line) for line in road.get("solid", [])]
        self.tracks = {}
        self.count = 0

    def _px(self, p):
        return (p[0] * self.size[0], p[1] * self.size[1])

    def step(self, frame, t, vehicles, people):
        """Process one frame at time t (seconds). Returns a list of event dictionaries."""
        events = []
        if self.flow and self.learn_live:
            self.flow.learn(vehicles, t)
        riders = match_riders(vehicles, people) if self.find_heads else {}
        for vehicle in vehicles:
            track = self.tracks.get(vehicle["id"])
            if track is None:
                track = self.tracks[vehicle["id"]] = Track(vehicle["id"], t)
            previous = geo.centre(track.box) if track.box else None
            track.box = vehicle["box"]
            track.last_t = t
            track.frames += 1
            track.categories[vehicle["category"]] += 1
            track.best_confidence = max(track.best_confidence, vehicle["confidence"])
            here = geo.centre(track.box)

            if self.line and track.counted is None and previous:
                track.counted = geo.crossed(previous, here, *self.line)
                if track.counted:
                    self.count += 1
            self._check_direction(track, here, t)

            if track.frames < MIN_FRAMES:
                continue
            if not track.announced:
                track.announced = True
                events.append({"kind": "vehicle", "track": track})
            if self.read_plate:
                self._look_for_plate(frame, track, vehicles)
            if (track.wrong_since is not None and "wrong_way" not in track.flags
                    and t - track.wrong_since >= self.settings["wrong_way_seconds"]):
                track.flags.add("wrong_way")
                events.append({"kind": "violation", "type": "wrong_way", "track": track,
                               "confidence": track.best_confidence,
                               "detail": f"Moved against {track.rule} for {t - track.wrong_since:.1f} seconds."})
            if self.solid and "lane_crossing" not in track.flags and self._crossed_solid_line(track):
                track.flags.add("lane_crossing")
                events.append({"kind": "violation", "type": "lane_crossing", "track": track,
                               "confidence": track.best_confidence,
                               "detail": "Moved from one side of a no-crossing line to the other."})
            if vehicle["id"] in riders and "helmet" not in track.flags:
                event = self._check_helmet(frame, track, riders[vehicle["id"]])
                if event:
                    events.append(event)
        events += self._finish(t)
        return events

    def _check_direction(self, track, here, t):
        if self.flow:
            self._check_usual_direction(track, here, t)
            return
        lane = next((i for i, l in enumerate(self.lanes) if geo.inside(here, l["points"])), None)
        if lane is None or lane != track.lane:      # left the lane or changed lane: start again
            track.lane, track.wrong_since = lane, None
            track.trail.clear()
            if lane is None:
                return
        move = movement(track.trail, t, here, track.box, self.size)
        self._compare(track, t, move, self.lanes[lane]["direction"], "the set lane direction")

    def _check_usual_direction(self, track, here, t):
        move = movement(track.trail, t, here, track.box, self.size)
        usual = self.flow.direction(track.id, here)
        if usual is None:
            track.wrong_since = None
        else:
            self._compare(track, t, move, usual[0], f"the usual direction here, learned from {usual[1]} vehicles,")

    def _crossed_solid_line(self, track):
        """True once the vehicle is clearly on the other side of a no-crossing line.

        The point where the vehicle meets the road is followed. It must be well past the line, so
        driving along the line or a shaking box does not count.
        """
        x1, y1, x2, y2 = track.box
        ground = ((x1 + x2) / 2, y2)
        crossed = False
        for i, (a, b) in enumerate(self.solid):
            length = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
            along = ((ground[0] - a[0]) * (b[0] - a[0]) + (ground[1] - a[1]) * (b[1] - a[1])) / length ** 2
            if not 0 <= along <= 1:                   # beyond the end of the line: start again
                track.solid_sides.pop(i, None)
                continue
            distance = geo.side(ground, a, b) / length
            if abs(distance) < SOLID_MARGIN * (x2 - x1):
                continue                              # on the line: not clear yet
            now = distance > 0
            if track.solid_sides.get(i, now) != now:
                crossed = True
            track.solid_sides[i] = now
        return crossed

    @staticmethod
    def _compare(track, t, move, direction, rule):
        if move and geo.angle_between(move, direction) >= WRONG_ANGLE:
            if track.wrong_since is None:
                track.wrong_since = t
            track.expected, track.rule = direction, rule
        else:
            track.wrong_since = None

    def _look_for_plate(self, frame, track, vehicles):
        if track.frames % 2 or any(len(s) >= PLATE_SURE for s in track.plate_reads.values()):
            return
        x1, y1, x2, y2 = track.box
        if x2 - x1 < 60 or y2 - y1 < 60:
            return                                    # too far away
        if y2 - y1 > 1.2 * track.plate_height:        # clearly closer than before: try again
            track.plate_height, track.plate_tries = y2 - y1, 0
        if track.plate_tries >= PLATE_TRIES:
            return
        track.plate_tries += 1
        found = self.read_plate(frame, track.box)
        if not found:
            return
        text, confidence, box = found
        cx, cy = geo.centre(box)
        for other in vehicles:                        # where vehicles overlap, it could be either's plate
            ox1, oy1, ox2, oy2 = other["box"]
            if other["id"] != track.id and ox1 <= cx <= ox2 and oy1 <= cy <= oy2:
                return
        if confidence < self.settings["plate_confidence"]:
            return
        track.plate_reads.setdefault(text, []).append(
            (confidence, (cx, cy), geo.centre(track.box), x2 - x1))
        if track.plate_image is None or confidence > track.plate_image[1] or track.plate_image[0] != best_plate(track)[0]:
            left, top, right, bottom = box
            track.plate_image = (text, confidence, frame[top:bottom, left:right].copy())

    def _check_helmet(self, frame, track, people):
        """Look at the rider area only, and decide after several frames rather than one."""
        x1 = min([track.box[0]] + [p[0] for p in people])
        y1 = min([track.box[1]] + [p[1] for p in people])
        x2 = max([track.box[2]] + [p[2] for p in people])
        y2 = max([track.box[3]] + [p[3] for p in people])
        track.rider_box = (x1, y1, x2, y2)
        pad = 0.1 * (y2 - y1)
        left, top = int(max(0, x1 - pad)), int(max(0, y1 - pad))
        right, bottom = int(min(self.size[0], x2 + pad)), int(min(self.size[1], y2 + pad))
        if right - left < 32 or bottom - top < 48:
            return None                               # too small to judge
        seen = Counter()
        score = 0.0
        # A weak "helmet" already counts for the rider; a bare head must be clear.
        for label, confidence, box in one_label_per_head(
                self.find_heads(frame[top:bottom, left:right], HELMET_FLOOR)):
            if label == "no_helmet" and confidence < self.settings["helmet_confidence"]:
                continue
            hx, hy = geo.centre(box)
            hx, hy = hx + left, hy + top
            # The head must sit in the upper part of one of this motorcycle's own riders.
            if any(p[0] - pad <= hx <= p[2] + pad and p[1] - pad <= hy <= p[1] + 0.45 * (p[3] - p[1])
                   for p in people):
                seen[label] += 1
                if label == "no_helmet":
                    score = max(score, confidence)
        if not seen:
            return None
        if seen["no_helmet"]:
            track.votes["no_helmet"] += 1
            track.bare_scores.append(score)
        else:
            track.votes["helmet"] += 1
        bare, total = track.votes["no_helmet"], sum(track.votes.values())
        if bare >= self.settings["helmet_votes"] and bare / total >= BARE_SHARE:
            track.flags.add("helmet")
            return {"kind": "violation", "type": "helmet", "track": track,
                    "confidence": sum(track.bare_scores) / len(track.bare_scores),
                    "detail": f"A rider appeared without a helmet in {bare} of {total} checked frames."}
        return None

    def _finish(self, t):
        gone = [k for k, track in self.tracks.items() if t - track.last_t > FORGET_SECONDS]
        return [{"kind": "left", "track": track} for track in map(self.tracks.pop, gone)
                if track.announced]

    def close(self):
        """Call at the end of a video or live session."""
        events = [{"kind": "left", "track": t} for t in self.tracks.values() if t.announced]
        self.tracks = {}
        return events
