"""Small geometry helpers. Points are (x, y) in pixels."""
import math


def centre(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def side(p, a, b):
    """Positive on one side of line a-b, negative on the other."""
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def crossed(p, q, a, b):
    """Return 'A' or 'B' (the side moved to) if step p->q crosses segment a-b, else None."""
    before, after = side(p, a, b), side(q, a, b)
    if (before > 0) == (after > 0):
        return None
    if (side(a, p, q) > 0) == (side(b, p, q) > 0):
        return None                       # crossed the line's extension, not the segment
    return "A" if after > 0 else "B"


def inside(p, polygon):
    x, y = p
    result = False
    j = len(polygon) - 1
    for i in range(len(polygon)):
        (xi, yi), (xj, yj) = polygon[i], polygon[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            result = not result
        j = i
    return result


def angle_between(u, v):
    """Angle in degrees, 0 (same direction) to 180 (opposite)."""
    size = math.hypot(*u) * math.hypot(*v)
    if size == 0:
        return 0.0
    cos = (u[0] * v[0] + u[1] * v[1]) / size
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))
