"""Train the helmet model and install it as models/helmet.pt.

    python scripts/train_helmet.py --data path/to/data.yaml --epochs 80

The dataset must be in YOLO format and have two classes: riders' heads with a helmet and heads
without one, for example "helmet" and "no_helmet". Use a GPU (Google Colab is fine).
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tvs import config  # noqa: E402
from tvs.engine.detector import helmet_label  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", required=True, help="dataset YAML file")
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    args = parser.parse_args()

    from ultralytics import YOLO
    from ultralytics.utils import YAML
    names = YAML.load(args.data)["names"]
    names = list(names.values()) if isinstance(names, dict) else names
    labels = {n: helmet_label(n) for n in names}
    print("Class names:", labels)
    if "no_helmet" not in labels.values():
        sys.exit("No class was recognised as 'without helmet'. Rename it to no_helmet in the dataset YAML.")

    model = YOLO(str(config.VEHICLE_MODEL))
    model.train(data=args.data, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, patience=20)
    config.MODELS_DIR.mkdir(exist_ok=True)
    shutil.copy(model.trainer.best, config.HELMET_MODEL)
    print(f"Installed {config.HELMET_MODEL}. Restart the application to use it.")
    print("Now measure it:  python scripts/evaluate.py helmet --data", args.data, "--split test")


if __name__ == "__main__":
    main()
