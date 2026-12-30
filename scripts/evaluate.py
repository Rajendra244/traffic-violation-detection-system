"""Measure a model on a labelled test set: precision, recall, mAP50, mAP50-95 and FPS.

    python scripts/evaluate.py vehicle --data path/to/data.yaml
    python scripts/evaluate.py helmet  --data path/to/data.yaml --split test

The labels must use the same class numbers as the model. For the standard YOLO26n vehicle model that
means COCO numbering (2 car, 3 motorcycle, 5 bus, 7 truck). Results appear on the Model performance page.
"""
import argparse
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tvs import config  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model", choices=["vehicle", "helmet"])
    parser.add_argument("--data", required=True, help="dataset YAML file")
    parser.add_argument("--split", default="val", choices=["val", "test", "train"])
    parser.add_argument("--imgsz", type=int, default=640)
    args = parser.parse_args()

    import torch
    from ultralytics import YOLO
    path = config.VEHICLE_MODEL if args.model == "vehicle" else config.HELMET_MODEL
    if not path.exists():
        sys.exit(f"{path} was not found.")
    classes = list(config.VEHICLE_CLASSES) if args.model == "vehicle" else None
    result = YOLO(str(path)).val(data=args.data, split=args.split, imgsz=args.imgsz, classes=classes,
                                 batch=1, plots=False, verbose=False)
    box = result.box
    per_class = []
    for i, number in enumerate(box.ap_class_index):
        p, r, ap50, ap = box.class_result(i)
        per_class.append({"name": result.names[int(number)], "precision": float(p), "recall": float(r),
                          "map50": float(ap50), "map50_95": float(ap)})
    if not per_class:
        sys.exit("The dataset has no labels that match this model's classes, so nothing was measured.")
    report = {"model": path.name, "dataset": Path(args.data).name, "split": args.split,
              "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "hardware": torch.cuda.get_device_name(0) if torch.cuda.is_available()
              else f"CPU ({platform.processor() or platform.machine()})",
              "precision": float(box.mp), "recall": float(box.mr), "map50": float(box.map50),
              "map50_95": float(box.map), "fps": 1000 / sum(result.speed.values()), "classes": per_class}

    config.ensure_dirs()
    target = config.DATA_DIR / "evaluation.json"
    everything = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    everything[args.model] = report
    target.write_text(json.dumps(everything, indent=2), encoding="utf-8")
    for key in ("precision", "recall", "map50", "map50_95", "fps"):
        print(f"{key:10} {report[key]:.3f}")
    print(f"Saved to {target}")


if __name__ == "__main__":
    main()
