"""The traffic rules, tested with made-up boxes and no AI model."""
import numpy as np
import pytest

from tvs.config import SETTINGS
from tvs.engine import geometry as geo
from tvs.engine.analyzer import Analyzer, best_plate, match_riders
from tvs.engine.flow import Flow, combine
from tvs.engine.detector import drop_duplicates, helmet_label

DEFAULTS = {k: v[0] for k, v in SETTINGS.items()}
FRAME = np.zeros((500, 1000, 3), np.uint8)
FULL = [[0, 0], [1, 0], [1, 1], [0, 1]]
LEFT_TO_RIGHT = {"points": FULL, "arrow": [[0.2, 0.5], [0.8, 0.5]]}


def drive(analyzer, start, move, steps=40, category="car", people=(), dt=0.1, track=1):
    events = []
    for i in range(steps):
        x, y = start[0] + move[0] * i, start[1] + move[1] * i
        vehicle = {"id": track, "box": (x, y, x + 80, y + 50), "confidence": 0.9, "category": category}
        events += analyzer.step(FRAME, i * dt, [vehicle],
                                [(p[0] + x, p[1] + y, p[2] + x, p[3] + y) for p in people])
    return events


def violations(events):
    return [e["type"] for e in events if e["kind"] == "violation"]


def analyzer(lanes=(), line=None, heads=None):
    return Analyzer({"line": line, "lanes": list(lanes)}, DEFAULTS, 1000, 500, heads)


def test_line_crossing_and_side():
    a, b = (0, 10), (100, 10)
    assert geo.crossed((50, 5), (50, 15), a, b) != geo.crossed((50, 15), (50, 5), a, b)
    assert geo.crossed((50, 5), (50, 8), a, b) is None
    assert geo.crossed((150, 5), (150, 15), a, b) is None        # beyond the end of the line


def test_vehicle_is_counted_once_even_if_it_goes_back():
    an = analyzer(line=[[0.5, 0], [0.5, 1]])
    drive(an, (300, 200), (10, 0), 30)
    drive(an, (590, 200), (-10, 0), 30)
    assert an.count == 1


@pytest.mark.parametrize("move, expected", [
    ((10, 0), []), ((-10, 0), ["wrong_way"]), ((0, 5), []), ((0, 0), [])])
def test_wrong_way(move, expected):
    assert violations(drive(analyzer([LEFT_TO_RIGHT]), (500, 200), move)) == expected


def test_no_lanes_and_nothing_learned_means_no_record():
    assert violations(drive(analyzer(), (800, 200), (-10, 0))) == []


def test_shaking_parked_car_is_not_wrong_way():
    an, events = analyzer([LEFT_TO_RIGHT]), []
    rng = np.random.default_rng(1)
    for i in range(200):
        dx, dy = rng.uniform(-4, 4, 2)
        box = (400 + dx, 200 + dy, 480 + dx, 250 + dy)
        events += an.step(FRAME, i * 0.1, [{"id": 1, "box": box, "confidence": .9, "category": "car"}], [])
    assert violations(events) == []


def test_two_way_road_uses_each_lane_direction():
    top = {"points": [[0, 0], [1, 0], [1, .5], [0, .5]], "arrow": [[.8, .2], [.2, .2]]}
    bottom = {"points": [[0, .5], [1, .5], [1, 1], [0, 1]], "arrow": [[.2, .8], [.8, .8]]}
    assert violations(drive(analyzer([top, bottom]), (800, 50), (-10, 0))) == []
    assert violations(drive(analyzer([top, bottom]), (800, 350), (-10, 0))) == ["wrong_way"]


RIDER = (15, -60, 65, 40)


def head(label, x=40, y=15):
    # The crop starts a little above and left of the rider, so this lands on the rider's head.
    return lambda crop, confidence: [(label, 0.8, (x - 8, y - 8, x + 8, y + 8))]


def test_bare_head_is_reported_once():
    an = analyzer(heads=head("no_helmet"))
    assert violations(drive(an, (100, 200), (5, 0), category="motorcycle", people=[RIDER])) == ["helmet"]


def test_helmet_no_rider_and_other_heads_are_not_reported():
    on = drive(analyzer(heads=head("helmet")), (100, 200), (5, 0), category="motorcycle", people=[RIDER])
    empty = drive(analyzer(heads=head("no_helmet")), (100, 200), (5, 0), category="motorcycle")
    feet = drive(analyzer(heads=head("no_helmet", y=100)), (100, 200), (5, 0), category="motorcycle", people=[RIDER])
    car = drive(analyzer(heads=head("no_helmet")), (100, 200), (5, 0), category="car", people=[RIDER])
    assert violations(on + empty + feet + car) == []


def test_a_few_bad_frames_do_not_outvote_a_helmet():
    calls = []

    def mixed(crop, confidence):
        calls.append(1)
        return head("no_helmet" if len(calls) % 3 == 0 else "helmet")(crop, confidence)
    assert violations(drive(analyzer(heads=mixed), (100, 200), (5, 0), category="motorcycle", people=[RIDER])) == []


def test_rider_goes_to_one_motorcycle_and_pedestrian_to_none():
    bikes = [{"id": 1, "box": (0, 100, 80, 160), "category": "motorcycle"},
             {"id": 2, "box": (70, 100, 150, 160), "category": "motorcycle"}]
    assert match_riders(bikes, [(80, 40, 140, 140)]) == {2: [(80, 40, 140, 140)]}
    assert match_riders(bikes, [(300, 40, 350, 160)]) == {}


def test_duplicate_boxes_and_class_names():
    boxes = np.array([[0, 0, 100, 100], [2, 2, 101, 101], [300, 0, 400, 100]], float)
    assert list(drop_duplicates(boxes, np.array([.5, .9, .4]))) == [1, 2]
    assert [helmet_label(n) for n in ("Without Helmet", "no_helmet", "With-Helmet", "plate")] == \
        ["no_helmet", "no_helmet", "helmet", None]


def learned(moves, needed=5, earlier=None):
    """A flow that has watched one vehicle for each (start, move) pair."""
    flow = Flow((1000, 500), needed, earlier)
    for number, (start, move) in enumerate(moves, 100):
        for i in range(40):
            x, y = start[0] + move[0] * i, start[1] + move[1] * i
            flow.learn([{"id": number, "box": (x, y, x + 80, y + 50)}], i * 0.1)
    return flow


def automatic(flow):
    return Analyzer({"line": None, "lanes": []}, DEFAULTS, 1000, 500, None, flow)


EAST, WEST = ((200, 200), (10, 0)), ((600, 200), (-10, 0))


def test_direction_is_learned_without_set_up():
    flow = learned([EAST] * 6)
    assert violations(drive(automatic(flow), (600, 200), (-10, 0))) == ["wrong_way"]
    assert violations(drive(automatic(flow), (200, 200), (10, 0))) == []


def test_too_few_vehicles_or_mixed_traffic_is_not_judged():
    assert violations(drive(automatic(learned([EAST] * 4)), (600, 200), (-10, 0))) == []
    assert violations(drive(automatic(learned([EAST] * 5 + [WEST] * 4)), (600, 200), (-10, 0))) == []


def test_two_way_road_is_learned_lane_by_lane():
    flow = learned([((600, 60), (-10, 0))] * 6 + [((200, 350), (10, 0))] * 6)
    assert violations(drive(automatic(flow), (600, 60), (-10, 0))) == []
    assert violations(drive(automatic(flow), (600, 350), (-10, 0))) == ["wrong_way"]


def test_earlier_footage_wins_and_is_not_spoiled():
    normal = learned([EAST] * 6).export()
    backwards = learned([WEST] * 8, earlier=normal)
    assert violations(drive(automatic(backwards), (600, 200), (-10, 0))) == ["wrong_way"]
    after = combine([normal, backwards.export()])
    assert violations(drive(automatic(Flow((1000, 500), 5, after)), (600, 200), (-10, 0))) == ["wrong_way"]


def plate(text, confidence=0.9):
    return text, confidence, (300, 230, 360, 245)


def test_plate_needs_agreement_between_frames(monkeypatch):
    monkeypatch.setattr("tvs.engine.analyzer.PLATE_SURE", 99)

    def run(reads):
        answers = iter(reads)
        an = Analyzer({"line": None, "lanes": []}, DEFAULTS, 1000, 500, None, None, lambda f, b: next(answers, None))
        for i in range(30):
            an.step(FRAME, i * .1, [{"id": 1, "box": (250, 150, 420, 300), "confidence": .9, "category": "car"}], [])
        return best_plate(an.tracks[1])[0]
    assert run([plate("ABC123"), plate("A8C123"), plate("ABC123"), plate("ABC123")]) == "ABC123"
    assert run([plate("ABC123", .8)]) is None                       # one uncertain reading
    assert run([plate("ABC123", .4)] * 5) is None                   # below the limit


def test_plate_of_a_parked_vehicle_is_not_given_to_a_passing_one():
    def run(plate_moves):
        an = Analyzer({"line": None, "lanes": []}, DEFAULTS, 1000, 500, None, None,
                      lambda f, b: ("ABC123", .95, (int(b[0]) + 50, 230, int(b[0]) + 110, 245)) if plate_moves
                      else plate("ABC123", .95))
        for i in range(14):
            box = (200 + 12 * i, 150, 370 + 12 * i, 300)
            an.step(FRAME, i * .1, [{"id": 1, "box": box, "confidence": .9, "category": "car"}], [])
        return best_plate(an.tracks[1])[0]
    assert run(True) == "ABC123"
    assert run(False) is None


def solid_road(points=((0.5, 0), (0.5, 1))):
    return Analyzer({"line": None, "lanes": [], "solid": [[list(p) for p in points]]}, DEFAULTS, 1000, 500)


def test_crossing_a_solid_line_is_reported_once():
    an = solid_road()
    assert violations(drive(an, (300, 200), (10, 2)) + drive(an, (690, 280), (-10, 0))) == ["lane_crossing"]


def test_driving_beside_or_on_a_solid_line_is_not_reported():
    assert violations(drive(solid_road(), (350, 50), (0, 8))) == []        # beside it
    an, events = solid_road(), []
    for i in range(60):                                                     # shaking on top of it
        x = 460 + (12 if i % 2 else -12)
        events += an.step(FRAME, i * .1, [{"id": 1, "box": (x, 50 + 5 * i, x + 80, 100 + 5 * i),
                                           "confidence": .9, "category": "car"}], [])
    assert violations(events) == []


def test_passing_beyond_the_end_of_a_solid_line_is_allowed():
    assert violations(drive(solid_road(((0.5, 0), (0.5, 0.2))), (300, 300), (10, 0))) == []
