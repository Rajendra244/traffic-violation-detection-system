"""Saves vehicles, violations and evidence images as the analyser reports them."""
import uuid

import cv2

from .. import config, db
from . import draw
from .analyzer import best_plate


class Recorder:
    def __init__(self, con, camera_id, video_id, clock, plate_mode=2):
        self.con, self.camera_id, self.video_id = con, camera_id, video_id
        self.clock = clock                  # function(seconds) -> datetime
        self.rows = {}                      # track id -> detections.id
        self.violations = 0
        self.plate_mode = plate_mode        # 0 off, 1 only vehicles with a violation, 2 all vehicles
        self.records = {}                   # track id -> [violations.id]

    def save(self, events, frame, analyzer, vehicles, t):
        for event in events:
            if event["kind"] == "vehicle":
                self._new_vehicle(event["track"])
            elif event["kind"] == "left":
                self._update_vehicle(event["track"])
            else:
                self._violation(event, frame, analyzer, vehicles, t)
        if events:
            self.con.commit()

    def _new_vehicle(self, track):
        cur = self.con.execute(
            "INSERT INTO detections (camera_id, video_id, track_id, category, confidence, first_seen, last_seen)"
            " VALUES (?,?,?,?,?,?,?)",
            (self.camera_id, self.video_id, track.id, track.category, track.best_confidence,
             db.stamp(self.clock(track.first_t)), db.stamp(self.clock(track.last_t))))
        self.rows[track.id] = cur.lastrowid

    def _update_vehicle(self, track):
        self.con.execute(
            "UPDATE detections SET category=?, confidence=?, last_seen=?, counted=?, count_direction=?,"
            " plate=?, plate_confidence=? WHERE id=?",
            (track.category, track.best_confidence, db.stamp(self.clock(track.last_t)),
             int(track.counted is not None), track.counted,
             *(best_plate(track) if self.plate_mode == 2 else (None, None)), self.rows.pop(track.id)))
        self._finish_plate(track)

    def _finish_plate(self, track):
        """The best reading often comes after the violation, so update the record when the vehicle leaves."""
        text, confidence = best_plate(track)
        for violation_id in self.records.pop(track.id, []):
            if not text:
                continue
            # Never replace a number that an administrator has typed.
            self.con.execute("UPDATE violations SET plate=?, plate_confidence=? WHERE id=? AND plate_by IS NULL",
                             (text, confidence, violation_id))
            if track.plate_image and track.plate_image[0] == text:
                row = self.con.execute("SELECT code, occurred_at FROM violations WHERE id=?",
                                       (violation_id,)).fetchone()
                image = track.plate_image[2]
                scale = max(1, 320 / image.shape[1])
                image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                self._save_image(violation_id, row["code"], "plate", image, row["occurred_at"])

    def _violation(self, event, frame, analyzer, vehicles, t):
        track, when = event["track"], self.clock(t)
        cur = self.con.execute(
            "INSERT INTO violations (type, category, camera_id, video_id, track_id, confidence, detail, occurred_at,"
            " plate, plate_confidence) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (event["type"], track.category, self.camera_id, self.video_id, track.id,
             event["confidence"], event["detail"], db.stamp(when), *best_plate(track)))
        violation_id = cur.lastrowid
        self.records.setdefault(track.id, []).append(violation_id)
        code = f"V-{when.year}-{violation_id:05d}"
        self.con.execute("UPDATE violations SET code=? WHERE id=?", (code, violation_id))
        images = {"scene": draw.scene(frame, analyzer, vehicles, only=track.id),
                  "vehicle": draw.crop(frame, track.rider_box if event["type"] == "helmet" else track.box)}
        for kind, image in images.items():
            self._save_image(violation_id, code, kind, image, db.stamp(when))
        self.violations += 1

    def _save_image(self, violation_id, code, kind, image, when):
        name = f"{code}-{kind}-{uuid.uuid4().hex[:8]}.jpg"
        if image.size and cv2.imwrite(str(config.DATA_DIR / "evidence" / name), image):
            self.con.execute("INSERT INTO evidence (violation_id, kind, file_name, captured_at) VALUES (?,?,?,?)",
                             (violation_id, kind, name, when))


def delete_video_results(con, video_id):
    """Remove the vehicles, violations and evidence files that came from one video."""
    names = [r["file_name"] for r in con.execute(
        "SELECT e.file_name FROM evidence e JOIN violations v ON v.id=e.violation_id WHERE v.video_id=?",
        (video_id,))]
    con.execute("DELETE FROM violations WHERE video_id=?", (video_id,))
    con.execute("DELETE FROM detections WHERE video_id=?", (video_id,))
    con.commit()
    for name in names:
        (config.DATA_DIR / "evidence" / name).unlink(missing_ok=True)
