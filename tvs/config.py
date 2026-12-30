"""File locations, constants and the default detection settings."""
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("TVS_DATA_DIR", ROOT / "data"))
MODELS_DIR = Path(os.environ.get("TVS_MODELS_DIR", ROOT / "models"))
SAMPLES_DIR = ROOT / "samples"

VEHICLE_MODEL = MODELS_DIR / "yolo26n.pt"
HELMET_MODEL = MODELS_DIR / "helmet.pt"
PLATE_FINDER = MODELS_DIR / "plate_finder.onnx"
PLATE_READER = MODELS_DIR / "plate_reader.onnx"
PLATE_CONFIG = MODELS_DIR / "plate_reader.yaml"

ALLOWED_VIDEO_TYPES = {".mp4", ".avi", ".mov", ".mkv"}
MAX_UPLOAD_MB = 1024

# COCO class numbers used by the standard YOLO26n weights.
PERSON_CLASS = 0
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
CATEGORIES = ["car", "motorcycle", "bus", "truck"]

VIOLATION_TYPES = {"helmet": "No helmet", "wrong_way": "Wrong way", "lane_crossing": "Lane crossing"}
STATUSES = ["Pending", "Verified", "Dismissed"]

# name: (default, minimum, maximum, label, help text)
SETTINGS = {
    "vehicle_confidence": (0.40, 0.10, 0.95, "Vehicle confidence",
        "Lowest score at which a new vehicle is accepted. Raise it if you see false vehicles, "
        "lower it if vehicles are missed."),
    "helmet_confidence": (0.40, 0.10, 0.95, "Helmet confidence",
        "Lowest score at which a helmet or bare-head detection is used."),
    "helmet_votes": (4, 1, 30, "Bare-head frames needed",
        "How many frames must show a rider without a helmet before a record is created."),
    "wrong_way_seconds": (0.8, 0.2, 5.0, "Wrong-way time (seconds)",
        "How long a vehicle must keep moving against its lane before a record is created."),
    "learn_vehicles": (5, 3, 50, "Vehicles needed to learn a direction",
        "For cameras without drawn lanes. How many vehicles must agree before the usual direction is trusted."),
    "plate_mode": (2, 0, 2, "Save number plates",
        "Plate numbers can identify people, so save only what you need."),
    "plate_confidence": (0.70, 0.30, 0.99, "Plate confidence",
        "Lowest score for the weakest letter in a reading. Lower it to get more plates with more mistakes."),
    "frame_step": (1, 1, 10, "Analyse every Nth frame",
        "1 analyses every frame. 2 or 3 is faster on a computer without a GPU, but tracking gets weaker."),
    "image_size": (640, 320, 1280, "Detection image size",
        "Larger finds smaller vehicles but runs slower. Rounded to a multiple of 32."),
}


def ensure_dirs():
    for name in ("uploads", "processed", "evidence", "frames"):
        (DATA_DIR / name).mkdir(parents=True, exist_ok=True)


def secret_key():
    """Create the session signing key once and keep it out of the source code."""
    path = DATA_DIR / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return path.read_text().strip()
