"""Background analysis of uploaded videos, one at a time."""
import logging
import queue
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta

import cv2

from .. import config, db
from . import detector, draw, plates
from .analyzer import Analyzer
from .flow import Flow
from .recorder import Recorder, delete_video_results

log = logging.getLogger(__name__)


class BrowserVideo:
    """Writes H.264 MP4, which browsers can play (OpenCV's own writer usually cannot)."""

    def __init__(self, path, width, height, fps):
        import imageio_ffmpeg
        scale = min(1.0, 1280 / width)
        self.size = (int(width * scale) // 2 * 2, int(height * scale) // 2 * 2)
        self.process = subprocess.Popen(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo",
             "-pix_fmt", "bgr24", "-s", f"{self.size[0]}x{self.size[1]}", "-r", f"{fps:.4f}", "-i", "-",
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)

    def write(self, frame):
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        self.process.stdin.write(frame.tobytes())

    def close(self):
        self.process.stdin.close()
        return self.process.wait() == 0


def inspect(path):
    """Read a video's size, speed and first usable frame. Raises ValueError if unreadable."""
    capture = cv2.VideoCapture(str(path))
    try:
        ok, frame = capture.read()
        if not ok:
            raise ValueError("This file could not be read as a video.")
        fps = capture.get(cv2.CAP_PROP_FPS)
        return {"width": frame.shape[1], "height": frame.shape[0],
                "fps": fps if 1 <= fps <= 240 else 25.0,
                "frames": max(0, int(capture.get(cv2.CAP_PROP_FRAME_COUNT))), "frame": frame}
    finally:
        capture.release()


def read_frames(path, step):
    """Yield (frame number, frame) for every Nth frame."""
    capture = cv2.VideoCapture(str(path))
    index = 0
    try:
        while capture.grab():
            if index % step == 0:
                ok, frame = capture.retrieve()
                if ok:
                    yield index, frame
            index += 1
    finally:
        capture.release()


class Progress:
    """Saves the progress about once a second."""

    def __init__(self, con, video_id, frames):
        self.con, self.video_id, self.frames = con, video_id, frames
        self.last = time.monotonic()

    def __call__(self, index, low, high):
        if self.frames and time.monotonic() - self.last > 1:
            self.last = time.monotonic()
            done = low + (high - low) * min(1, index / self.frames)
            self.con.execute("UPDATE videos SET progress=? WHERE id=?", (min(0.99, done), self.video_id))
            self.con.commit()


class VideoWorker:
    def __init__(self):
        self.jobs = queue.Queue()
        self.stop_requests = set()
        threading.Thread(target=self._loop, daemon=True, name="video-worker").start()

    def add(self, video_id):
        self.stop_requests.discard(video_id)
        self.jobs.put(video_id)

    def stop(self, video_id):
        self.stop_requests.add(video_id)

    def _loop(self):
        while True:
            video_id = self.jobs.get()
            con = db.connect()
            try:
                if con.execute("SELECT 1 FROM videos WHERE id=? AND status='queued'", (video_id,)).fetchone():
                    self.analyse(con, video_id)
            except Exception as error:
                log.exception("Video %s failed", video_id)
                con.rollback()
                con.execute("UPDATE videos SET status='failed', message=? WHERE id=?",
                            (f"Analysis failed: {error}", video_id))
                con.commit()
            finally:
                con.close()

    def analyse(self, con, video_id):
        video = con.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        camera = con.execute("SELECT * FROM cameras WHERE id=?", (video["camera_id"],)).fetchone()
        settings, road = db.load_settings(con), db.road_setup(camera)
        delete_video_results(con, video_id)
        helmet_on = detector.helmet_status()[0] == "ready"
        plates_on = settings["plate_mode"] > 0 and plates.status()[0] == "ready"
        automatic = not road["lanes"]
        con.execute("UPDATE videos SET status='processing', progress=0, message='',"
                    " helmet_checked=?, plates_checked=?, direction_checked=? WHERE id=?",
                    (int(helmet_on), int(plates_on), 2 if automatic else 1, video_id))
        con.commit()

        started_at = datetime.strptime(video["recorded_at"], "%Y-%m-%d %H:%M:%S")
        fps, step, size = video["fps"], settings["frame_step"], (video["width"], video["height"])
        source = config.DATA_DIR / "uploads" / video["stored_name"]
        tracker = detector.VehicleTracker(settings)
        report = Progress(con, video_id, video["frames"])
        begun = time.monotonic()
        stopped = False

        # Without drawn lanes, watch the whole video first to learn how traffic normally moves.
        # The detections are kept, so the second pass does not run the vehicle model again.
        flow, known = None, None
        if automatic:
            flow = Flow(size, settings["learn_vehicles"], db.learned_directions(con, camera["id"], video_id))
            known = []
            for index, frame in read_frames(source, step):
                if video_id in self.stop_requests:
                    stopped = True
                    self.stop_requests.discard(video_id)
                    break
                known.append(tracker(frame))
                flow.learn(known[-1][0], index / fps)
                report(index, 0, 0.6)

        analyzer = Analyzer(road, settings, *size, detector.find_heads if helmet_on else None, flow,
                            plates.read if plates_on else None)
        recorder = Recorder(con, camera["id"], video_id, lambda t: started_at + timedelta(seconds=t),
                            settings["plate_mode"])
        name = f"{uuid.uuid4().hex}.mp4"
        path = config.DATA_DIR / "processed" / name
        output = BrowserVideo(path, *size, fps / step)
        analysed = index = 0
        saved = False
        try:
            for index, frame in read_frames(source, step):
                if video_id in self.stop_requests or (known is not None and analysed >= len(known)):
                    stopped = True
                    break
                t = index / fps
                vehicles, people = known[analysed] if known is not None else tracker(frame)
                events = analyzer.step(frame, t, vehicles, people)
                recorder.save(events, frame, analyzer, vehicles, t)
                output.write(draw.scene(frame, analyzer, vehicles))
                analysed += 1
                report(index, 0.6 if automatic else 0, 1)
            recorder.save(analyzer.close(), None, analyzer, [], 0)
            if flow:
                db.save_directions(con, camera["id"], video_id, flow.export())
        finally:
            saved = output.close()
            if not saved:
                path.unlink(missing_ok=True)

        seconds = max(0.001, time.monotonic() - begun)
        self.stop_requests.discard(video_id)
        con.execute("UPDATE videos SET status=?, progress=?, processed_name=?, processing_fps=?, message=? WHERE id=?",
                    ("stopped" if stopped else "done",
                     index / video["frames"] if stopped and video["frames"] else 1,
                     name if saved else None, analysed / seconds,
                     "Stopped early. Results cover only the analysed part." if stopped else "", video_id))
        con.commit()
