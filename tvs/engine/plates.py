"""Number plates: one model finds the plate on a vehicle, a second one reads it.

Both come from the open-source FastALPR project (MIT licence) and run on ONNX Runtime.
The reader was trained on Latin-letter plates from many countries, including Australia.
"""
import re
import threading

import cv2

from .. import config

_lock = threading.Lock()
_finder = _reader = None
_error = ""
MIN_WIDTH = 32            # narrower plates cannot be read


def _load():
    global _finder, _reader, _error
    if _reader is None and not _error:
        try:
            from fast_plate_ocr import LicensePlateRecognizer
            from open_image_models.detection.core.yolo_v9.inference import YoloV9Detector
            cpu = ["CPUExecutionProvider"]
            _finder = YoloV9Detector(config.PLATE_FINDER, class_labels=["License Plate"], conf_thresh=0.35,
                                     providers=cpu)
            _reader = LicensePlateRecognizer(onnx_model_path=config.PLATE_READER, providers=cpu,
                                             plate_config_path=config.PLATE_CONFIG)
        except ModuleNotFoundError as error:
            _error = (f"A library is missing ({error.name}). Close the program and start it again with the start "
                      "file, or run: python -m pip install -r requirements.txt")
        except Exception as error:
            _error = f"The number plate models could not be loaded: {error}"
    return _reader is not None


def status():
    if not all(p.exists() for p in (config.PLATE_FINDER, config.PLATE_READER, config.PLATE_CONFIG)):
        return "missing", "The number plate model files are missing from the models folder."
    with _lock:
        return ("ready", "Number plate models loaded.") if _load() else ("error", _error)


def clean(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def plausible(text):
    """Real plates have 3 to 9 characters. Nearly all have a digit; this drops signs and stickers."""
    return 3 <= len(text) <= 9 and any(c.isdigit() for c in text)


def read(frame, box):
    """Find and read a plate on one vehicle. Returns (text, confidence, plate box) or None."""
    h, w = frame.shape[:2]
    left, top = int(max(0, box[0])), int(max(0, box[1]))
    crop = frame[top:int(min(h, box[3])), left:int(min(w, box[2]))]
    if crop.shape[0] < 40 or crop.shape[1] < 40:
        return None
    with _lock:
        if not _load():
            return None
        found = _finder.predict(crop)
        if not found:
            return None
        best = max(found, key=lambda f: f.confidence).bounding_box
        pad = max(1, round(0.04 * (best.x2 - best.x1)))
        x1, y1 = max(0, best.x1 - pad), max(0, best.y1 - pad)
        plate = crop[y1:best.y2 + pad, x1:best.x2 + pad]
        if best.x2 - best.x1 < MIN_WIDTH or plate.size == 0:
            return None
        result = _reader.run_one(cv2.cvtColor(plate, cv2.COLOR_BGR2RGB), return_confidence=True)
    text = clean(result.plate)
    if not plausible(text):
        return None
    # The weakest letter decides: one wrong letter makes the whole number wrong.
    confidence = float(min(result.char_probs[:len(text)]))
    return text, confidence, (left + x1, top + y1, left + best.x2 + pad, top + best.y2 + pad)
