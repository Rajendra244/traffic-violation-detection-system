"""Automatic lane directions: learn which way traffic normally moves in each part of the picture.

The picture is divided into small cells. Every vehicle votes once in each cell it drives through.
When enough vehicles agree, that is the usual direction there. Where they disagree, such as at a
junction, nothing is judged.
"""
import math
from collections import deque

COLUMNS, ROWS = 24, 14
AGREEMENT = 0.8           # 1.0 means every vehicle moved exactly the same way
TRAIL_SECONDS = 1.0       # movement is measured over this window


def movement(trail, t, here, box, size):
    """Add a position to the trail and return the movement, or None if it is too small to trust."""
    trail.append((t, here))
    while t - trail[0][0] > TRAIL_SECONDS:
        trail.popleft()
    start = trail[0][1]
    move = (here[0] - start[0], here[1] - start[1])
    # Box edges shake a little even when a vehicle is parked, so ignore small movement.
    needed = max(0.015 * max(size), 0.12 * min(box[2] - box[0], box[3] - box[1]))
    return move if math.hypot(*move) >= needed else None


def _opposite(a, b):
    return a[0] * b[0] + a[1] * b[1] < -0.5 * math.hypot(*a) * math.hypot(*b)


class Flow:
    def __init__(self, size, needed, earlier=None):
        self.size, self.needed = size, needed
        self.earlier = earlier or {}      # "column,row" -> [sum x, sum y, vehicles] from older footage
        self.votes = {}                   # "column,row" -> {track id: (x, y)}
        self.trails = {}

    def _cell(self, p):
        return (min(COLUMNS - 1, max(0, int(p[0] / self.size[0] * COLUMNS))),
                min(ROWS - 1, max(0, int(p[1] / self.size[1] * ROWS))))

    def learn(self, vehicles, t):
        for v in vehicles:
            x1, y1, x2, y2 = v["box"]
            here = ((x1 + x2) / 2, (y1 + y2) / 2)
            trail = self.trails.setdefault(v["id"], deque())
            move = movement(trail, t, here, v["box"], self.size)
            if move is None:
                continue
            length = math.hypot(*move)
            unit = (move[0] / length, move[1] / length)
            column, row = self._cell(here)
            for c in range(max(0, column - 1), min(COLUMNS, column + 2)):
                for r in range(max(0, row - 1), min(ROWS, row + 2)):
                    self.votes.setdefault(f"{c},{r}", {})[v["id"]] = unit

    def _decide(self, x, y, n):
        """The agreed direction, or None if there are too few vehicles or they disagree."""
        if n >= self.needed and math.hypot(x, y) / n >= AGREEMENT:
            return (x, y), int(n)
        return None

    def direction(self, track_id, here):
        """Usual direction at this place, leaving out the vehicle being judged."""
        cell = "{},{}".format(*self._cell(here))
        x, y, n = self.earlier.get(cell, (0, 0, 0))
        known = self._decide(x, y, n)
        if known:                         # earlier footage already settled it
            return known
        for other, (ox, oy) in self.votes.get(cell, {}).items():
            if other != track_id:
                x, y, n = x + ox, y + oy, n + 1
        return self._decide(x, y, n)

    def export(self):
        """What this footage taught us, without votes that contradict a settled direction."""
        result = {}
        for cell, votes in self.votes.items():
            settled = self._decide(*self.earlier.get(cell, (0, 0, 0)))
            kept = [v for v in votes.values() if not (settled and _opposite(v, settled[0]))]
            if kept:
                result[cell] = [round(sum(v[0] for v in kept), 3), round(sum(v[1] for v in kept), 3), len(kept)]
        return result


def combine(parts, limit=300):
    """Add several exports together. Old footage fades slowly so that a changed road is relearned."""
    total = {}
    for part in parts:
        for cell, values in part.items():
            total[cell] = [a + b for a, b in zip(total.get(cell, (0, 0, 0)), values)]
    return {c: [v * limit / n[2] for v in n] if n[2] > limit else n for c, n in total.items()}
