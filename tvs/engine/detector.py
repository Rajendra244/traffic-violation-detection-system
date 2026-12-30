"""The AI models: YOLO26n for vehicles, an optional second model for helmets, and ByteTrack."""
import threading

import numpy as np

from .. import config

_lock = threading.Lock()      # one model call at a time; videos and live cameras share the models
_vehicle_model = None
_helmet_model = None
_helmet_error = ""

NO_HELMET_NAMES = {"nohelmet", "withouthelmet", "nohelm", "head", "barehead", "nonhelmet",
                   "helmetless", "riderwithouthelmet", "nothelmet"}
HELMET_NAMES = {"helmet", "withhelmet", "helm", "wearinghelmet", "riderwithhelmet", "hardhat"}


def helmet_label(name):
    """Datasets name their classes differently; map them all to 'helmet' or 'no_helmet'."""
    key = "".join(ch for ch in name.lower() if ch.isalpha())
    if key in NO_HELMET_NAMES:
        return "no_helmet"
    if key in HELMET_NAMES:
        return "helmet"
    return None


def vehicle_model():
    global _vehicle_model
    if _vehicle_model is None:
        from ultralytics import YOLO
        # If the file is missing, Ultralytics downloads it to this path.
        _vehicle_model = YOLO(str(config.VEHICLE_MODEL))
    return _vehicle_model


def helmet_model():
    """The helmet model, or None when models/helmet.pt is missing or unusable."""
    global _helmet_model, _helmet_error
    if _helmet_model is None and not _helmet_error and config.HELMET_MODEL.exists():
        from ultralytics import YOLO
        try:
            model = YOLO(str(config.HELMET_MODEL))
            labels = {helmet_label(n) for n in model.names.values()}
        except Exception as error:
            _helmet_error = f"helmet.pt could not be loaded: {error}"
            return None
        if "no_helmet" not in labels:
            _helmet_error = ("helmet.pt has no class for riders without a helmet. Its classes are: "
                             + ", ".join(model.names.values()))
            return None
        _helmet_model = model
    return _helmet_model


def helmet_status():
    if not config.HELMET_MODEL.exists():
        return "missing", "No helmet model is installed."
    with _lock:
        ready = helmet_model() is not None
    return ("ready", "Helmet model loaded.") if ready else ("error", _helmet_error)


def _iou_with(box, boxes):
    x1 = np.maximum(box[0], boxes[:, 0]); y1 = np.maximum(box[1], boxes[:, 1])
    x2 = np.minimum(box[2], boxes[:, 2]); y2 = np.minimum(box[3], boxes[:, 3])
    overlap = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = (box[2] - box[0]) * (box[3] - box[1])
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    return overlap / np.maximum(area + areas - overlap, 1e-6)


def drop_duplicates(xyxy, conf, limit=0.7):
    """One vehicle is sometimes reported as both car and truck. Keep the more confident box."""
    keep = []
    for i in np.argsort(-conf):
        if not keep or _iou_with(xyxy[i], xyxy[keep]).max() < limit:
            keep.append(int(i))
    return np.array(sorted(keep), dtype=int)


class VehicleTracker:
    """YOLO26n + ByteTrack for one video or one camera."""

    LOW_SCORE = 0.1     # ByteTrack also uses weak boxes to keep an existing track alive

    def __init__(self, settings):
        from types import SimpleNamespace
        from ultralytics.trackers.byte_tracker import BYTETracker

        self.confidence = settings["vehicle_confidence"]
        self.image_size = max(320, round(settings["image_size"] / 32) * 32)
        self.tracker = BYTETracker(SimpleNamespace(
            tracker_type="bytetrack", track_high_thresh=self.confidence,
            track_low_thresh=min(self.LOW_SCORE, self.confidence),
            new_track_thresh=self.confidence, track_buffer=30, match_thresh=0.8, fuse_score=True))
        self.ids = {}

    def __call__(self, frame):
        """Return (vehicles, people). Vehicles carry a stable track id."""
        with _lock:
            result = vehicle_model().predict(
                frame, imgsz=self.image_size, conf=self.LOW_SCORE, verbose=False,
                classes=[config.PERSON_CLASS, *config.VEHICLE_CLASSES])[0]
        boxes = result.boxes.cpu().numpy()
        people = [tuple(b) for b, c, s in zip(boxes.xyxy, boxes.cls, boxes.conf)
                  if int(c) == config.PERSON_CLASS and s >= 0.3]

        vehicles = boxes[boxes.cls != config.PERSON_CLASS]
        if len(vehicles):
            vehicles = vehicles[drop_duplicates(vehicles.xyxy, vehicles.conf)]
        tracked = []
        for row in self.tracker.update(vehicles, frame):
            track_id = self.ids.setdefault(int(row[4]), len(self.ids) + 1)
            tracked.append({"id": track_id, "box": tuple(float(v) for v in row[:4]),
                            "confidence": float(row[5]),
                            "category": config.VEHICLE_CLASSES[int(row[6])]})
        return tracked, people


def find_heads(crop, confidence):
    """Run the helmet model on one rider crop. Returns [(label, confidence, box), ...]."""
    with _lock:
        model = helmet_model()
        if model is None:
            return []
        result = model.predict(crop, imgsz=320, conf=confidence, verbose=False)[0]
    heads = []
    for box in result.boxes.cpu().numpy():
        label = helmet_label(result.names[int(box.cls[0])])
        if label:
            heads.append((label, float(box.conf[0]), tuple(float(v) for v in box.xyxy[0])))
    return heads
