"""Live cameras. One thread reads frames, another analyses the newest one."""
import logging
import threading
import time
from datetime import datetime, timedelta

import cv2

from .. import config, db
from . import detector, draw, plates
from .analyzer import Analyzer
from .flow import Flow
from .recorder import Recorder

log = logging.getLogger(__name__)


class LiveSession:
    def __init__(self, camera):
        self.camera = dict(camera)
        self.status, self.message = "connecting", ""
        self.fps = 0.0
        self.vehicles = self.violations = self.counted = 0
        self.jpeg = None
        self.frame, self.frame_no = None, 0
        self.ready = threading.Condition()
        self.stopping = threading.Event()
        self.threads = [threading.Thread(target=self._read, daemon=True),
                        threading.Thread(target=self._analyse, daemon=True)]
        for thread in self.threads:
            thread.start()

    def _open(self):
        kind, source = self.camera["source_type"], self.camera["source"]
        if kind == "webcam":
            return cv2.VideoCapture(int(source or 0))
        if kind == "file":
            return cv2.VideoCapture(str(config.SAMPLES_DIR / source))
        return cv2.VideoCapture(source)

    def _read(self):
        """Always keep only the newest frame, so a slow computer skips frames instead of lagging."""
        while not self.stopping.is_set():
            capture = self._open()
            if not capture.isOpened():
                self.status, self.message = "offline", "Cannot connect. Trying again every 5 seconds."
                capture.release()
                self.stopping.wait(5)
                continue
            fps = capture.get(cv2.CAP_PROP_FPS)
            delay = 1 / (fps if 1 <= fps <= 240 else 25) if self.camera["source_type"] == "file" else 0
            while not self.stopping.is_set():
                ok, frame = capture.read()
                if not ok:
                    if self.camera["source_type"] != "file":
                        self.status, self.message = "offline", "The picture was lost. Reconnecting."
                        self.stopping.wait(2)
                    break
                with self.ready:
                    self.frame, self.frame_no = frame, self.frame_no + 1
                    self.ready.notify_all()
                if self.status != "error":
                    self.status, self.message = "live", ""
                if delay:
                    self.stopping.wait(delay)
            capture.release()

    def _analyse(self):
        con = db.connect()
        analyzer = recorder = None
        try:
            settings = db.load_settings(con)
            helmet_on = detector.helmet_status()[0] == "ready"
            plates_on = settings["plate_mode"] > 0 and plates.status()[0] == "ready"
            tracker = detector.VehicleTracker(settings)
            started, begun = datetime.now(), time.monotonic()
            recorder = Recorder(con, self.camera["id"], None, lambda t: started + timedelta(seconds=t),
                                settings["plate_mode"])
            seen, previous, size = 0, None, None
            while not self.stopping.is_set():
                with self.ready:
                    self.ready.wait_for(lambda: self.frame_no != seen or self.stopping.is_set(), timeout=1)
                    if self.frame_no == seen or self.stopping.is_set():
                        continue
                    frame, seen = self.frame, self.frame_no
                now = time.monotonic()
                t = now - begun
                if size != frame.shape[:2]:
                    if analyzer:
                        recorder.save(analyzer.close(), None, analyzer, [], t)
                        self._keep_directions(con, analyzer)
                        tracker = detector.VehicleTracker(settings)
                    size = frame.shape[:2]
                    flow = Flow((size[1], size[0]), settings["learn_vehicles"],
                                db.learned_directions(con, self.camera["id"]))
                    analyzer = Analyzer(db.road_setup(self.camera), settings, size[1], size[0],
                                        detector.find_heads if helmet_on else None, flow,
                                        plates.read if plates_on else None)
                    analyzer.learn_live = True
                    self._save_reference(con, frame)
                vehicles, people = tracker(frame)
                events = analyzer.step(frame, t, vehicles, people)
                recorder.save(events, frame, analyzer, vehicles, t)
                self.vehicles += sum(e["kind"] == "vehicle" for e in events)
                self.violations, self.counted = recorder.violations, analyzer.count
                ok, data = cv2.imencode(".jpg", draw.scene(frame, analyzer, vehicles),
                                        [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    self.jpeg = data.tobytes()
                if previous:
                    self.fps = 0.9 * self.fps + 0.1 / max(0.001, now - previous) if self.fps else 1 / max(0.001, now - previous)
                previous = now
        except Exception as error:
            log.exception("Live camera %s failed", self.camera["id"])
            self.status, self.message = "error", f"Analysis stopped: {error}"
            self.stopping.set()
        finally:
            if analyzer and recorder:
                recorder.save(analyzer.close(), None, analyzer, [], 0)
                self._keep_directions(con, analyzer)
            con.close()

    def _keep_directions(self, con, analyzer):
        if analyzer.flow:
            db.save_directions(con, self.camera["id"], None, analyzer.flow.export())

    def _save_reference(self, con, frame):
        """Keep one picture so the road set-up page has something to draw on."""
        name = f"camera-{self.camera['id']}-live.jpg"
        if cv2.imwrite(str(config.DATA_DIR / "frames" / name), frame):
            con.execute("UPDATE cameras SET reference_frame=COALESCE(reference_frame, ?) WHERE id=?",
                        (name, self.camera["id"]))
            con.commit()

    def pictures(self):
        """Frames for the browser as a motion-JPEG stream."""
        last = None
        while not self.stopping.is_set():
            if self.jpeg is not None and self.jpeg is not last:
                last = self.jpeg
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + last + b"\r\n"
            time.sleep(0.04)

    def info(self):
        return {"status": self.status, "message": self.message, "fps": round(self.fps, 1),
                "vehicles": self.vehicles, "violations": self.violations, "counted": self.counted}

    def stop(self):
        self.stopping.set()
        with self.ready:
            self.ready.notify_all()
        for thread in self.threads:
            thread.join(timeout=10)


class LiveManager:
    def __init__(self):
        self.sessions = {}
        self.lock = threading.Lock()

    def start(self, camera):
        with self.lock:
            session = self.sessions.get(camera["id"])
            if session is None or session.stopping.is_set():
                self.sessions[camera["id"]] = LiveSession(camera)

    def stop(self, camera_id):
        with self.lock:
            session = self.sessions.pop(camera_id, None)
        if session:
            session.stop()

    def get(self, camera_id):
        return self.sessions.get(camera_id)
