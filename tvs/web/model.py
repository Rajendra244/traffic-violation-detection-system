"""Shows accuracy figures produced by scripts/evaluate.py and measured processing speed."""
import json

from flask import Blueprint, render_template

from .. import config, db

bp = Blueprint("model", __name__)


@bp.get("/model-performance")
def home():
    results = {}
    # Figures that came with the models first, then anything measured on this computer.
    for path in (config.MODELS_DIR / "evaluation.json", config.DATA_DIR / "evaluation.json"):
        if path.exists():
            results.update(json.loads(path.read_text(encoding="utf-8")))
    speed = db.rows("SELECT id, original_name, width, height, fps, processing_fps FROM videos"
                    " WHERE status='done' ORDER BY id DESC LIMIT 10")
    return render_template("model.html", results=results, speed=speed)
