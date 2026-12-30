"""Module: upload, analyse and review traffic videos."""
import uuid
from datetime import datetime
from pathlib import Path

import cv2
from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from .. import config, db
from ..engine import detector
from ..engine.recorder import delete_video_results
from ..engine.videos import inspect

bp = Blueprint("videos", __name__)


def _video(video_id):
    video = db.one("SELECT v.*, c.name camera_name, c.counting_line, c.lanes, c.solid_lines FROM videos v"
                   " JOIN cameras c ON c.id=v.camera_id WHERE v.id=?", (video_id,))
    return video or abort(404)


@bp.get("/videos")
def index():
    videos = db.rows(
        """SELECT v.*, c.name camera_name,
                  (SELECT COUNT(*) FROM detections WHERE video_id=v.id) vehicles,
                  (SELECT COUNT(*) FROM violations WHERE video_id=v.id) violations
           FROM videos v JOIN cameras c ON c.id=v.camera_id ORDER BY v.id DESC""")
    return render_template("videos.html", videos=videos, cameras=db.rows("SELECT * FROM cameras ORDER BY name"),
                           max_mb=config.MAX_UPLOAD_MB, now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
                           has_sample=(config.SAMPLES_DIR / "car-park.mp4").exists())


@bp.post("/videos")
def upload():
    camera = db.one("SELECT * FROM cameras WHERE id=?", (request.form.get("camera", ""),))
    file = request.files.get("file")
    try:
        recorded = datetime.fromisoformat(request.form.get("recorded_at", ""))
    except ValueError:
        recorded = datetime.now()
    problem = None
    if camera is None:
        problem = "Choose the camera that recorded this video."
    elif not file or not file.filename:
        problem = "Choose a video file."
    elif Path(file.filename).suffix.lower() not in config.ALLOWED_VIDEO_TYPES:
        problem = "Use an MP4, AVI, MOV or MKV file."
    if problem:
        flash(problem, "error")
        return redirect(url_for("videos.index"))

    stored = uuid.uuid4().hex + Path(file.filename).suffix.lower()
    path = config.DATA_DIR / "uploads" / stored
    file.save(path)
    try:
        info = inspect(path)
    except ValueError as error:
        path.unlink(missing_ok=True)
        flash(str(error), "error")
        return redirect(url_for("videos.index"))

    thumbnail = f"{Path(stored).stem}.jpg"
    cv2.imwrite(str(config.DATA_DIR / "frames" / thumbnail), info["frame"])
    video_id = db.run(
        "INSERT INTO videos (camera_id, original_name, stored_name, recorded_at, uploaded_at, width, height,"
        " fps, frames, thumbnail) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (camera["id"], Path(file.filename.replace("\\", "/")).name, stored, db.stamp(recorded), db.stamp(),
         info["width"], info["height"], info["fps"], info["frames"], thumbnail))
    db.run("UPDATE cameras SET reference_frame=? WHERE id=?", (thumbnail, camera["id"]))
    return redirect(url_for("videos.show", video_id=video_id))


@bp.get("/videos/<int:video_id>")
def show(video_id):
    video = _video(video_id)
    vehicles = db.rows("SELECT * FROM detections WHERE video_id=? ORDER BY first_seen, track_id", (video_id,))
    violations = db.rows(
        """SELECT v.*, (SELECT file_name FROM evidence WHERE violation_id=v.id AND kind='vehicle') image
           FROM violations v WHERE video_id=? ORDER BY occurred_at""", (video_id,))
    totals = {c: sum(d["category"] == c for d in vehicles) for c in config.CATEGORIES}
    return render_template("video.html", video=video, vehicles=vehicles, violations=violations, totals=totals,
                           counted=sum(d["counted"] for d in vehicles),
                           reviewed=sum(v["status"] != "Pending" for v in violations),
                           road=db.road_setup(video), helmet=detector.helmet_status(),
                           plate_total=sum(bool(d["plate"]) for d in vehicles))


@bp.post("/videos/<int:video_id>/analyse")
def analyse(video_id):
    video = _video(video_id)
    if video["status"] in ("queued", "processing"):
        abort(400, "This video is already being analysed.")
    db.run("UPDATE videos SET status='queued', progress=0, message='', processed_name=NULL WHERE id=?", (video_id,))
    if video["processed_name"]:
        (config.DATA_DIR / "processed" / video["processed_name"]).unlink(missing_ok=True)
    current_app.worker.add(video_id)
    return redirect(url_for("videos.show", video_id=video_id))


@bp.post("/videos/<int:video_id>/stop")
def stop(video_id):
    _video(video_id)
    current_app.worker.stop(video_id)
    db.run("UPDATE videos SET status='stopped', message='Stopped before analysis began.'"
           " WHERE id=? AND status='queued'", (video_id,))
    return redirect(url_for("videos.show", video_id=video_id))


@bp.post("/videos/<int:video_id>/delete")
def delete(video_id):
    video = _video(video_id)
    if video["status"] in ("queued", "processing"):
        abort(400, "Stop the analysis before deleting this video.")
    delete_video_results(db.get_db(), video_id)
    db.run("DELETE FROM videos WHERE id=?", (video_id,))
    db.run("UPDATE cameras SET reference_frame=NULL WHERE reference_frame=?", (video["thumbnail"],))
    for folder, name in (("uploads", video["stored_name"]), ("processed", video["processed_name"]),
                         ("frames", video["thumbnail"])):
        if name:
            (config.DATA_DIR / folder / name).unlink(missing_ok=True)
    flash("Video and its results deleted.", "ok")
    return redirect(url_for("videos.index"))


@bp.get("/api/videos/<int:video_id>")
def progress(video_id):
    video = _video(video_id)
    return jsonify(status=video["status"], progress=video["progress"])


@bp.get("/media/<any(uploads, processed, evidence, frames):folder>/<name>")
def media(folder, name):
    """Stored pictures and videos. Like every page, these need a login."""
    return send_from_directory(config.DATA_DIR / folder, name, as_attachment="download" in request.args,
                               conditional=True)
