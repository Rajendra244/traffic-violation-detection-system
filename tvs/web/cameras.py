"""Modules: camera settings, road set-up and live monitoring."""
import json
import re

from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template, request,
                   url_for)

from .. import config, db
from ..engine import detector

bp = Blueprint("cameras", __name__)
SOURCES = {"none": "Uploaded videos only", "webcam": "Webcam", "rtsp": "Network camera (RTSP or HTTP)",
           "file": "Sample video, played as if live"}
DEFAULT_LINE = "[[0.02, 0.6], [0.98, 0.6]]"


def _camera(camera_id):
    return db.one("SELECT * FROM cameras WHERE id=?", (camera_id,)) or abort(404)


def _samples():
    return sorted(p.name for p in config.SAMPLES_DIR.glob("*") if p.suffix.lower() in config.ALLOWED_VIDEO_TYPES)


def hide_password(source):
    """rtsp://user:secret@host becomes rtsp://user:***@host"""
    return re.sub(r"(://[^:/@]+:).*@", r"\1***@", source)


@bp.get("/cameras")
def index():
    cameras = db.rows("""SELECT c.*, (SELECT COUNT(*) FROM videos WHERE camera_id=c.id) videos,
                         (SELECT COUNT(*) FROM detections WHERE camera_id=c.id) vehicles
                         FROM cameras c ORDER BY c.name""")
    return render_template("cameras.html", cameras=cameras, sources=SOURCES, hide=hide_password)


def _form():
    kind = request.form.get("source_type", "none")
    source = request.form.get(f"source_{kind}", "").strip()
    name = request.form.get("name", "").strip()
    problem = None
    if not name:
        problem = "Enter a camera name."
    elif kind not in SOURCES:
        problem = "Choose where the picture comes from."
    elif kind == "webcam" and not source.isdigit():
        problem = "The webcam number must be 0, 1, 2 and so on."
    elif kind == "rtsp" and not re.match(r"(rtsps?|https?)://\S+$", source):
        problem = "The camera address must start with rtsp:// or http://."
    elif kind == "file" and source not in _samples():
        problem = "Choose a sample video."
    return problem, (name, request.form.get("location", "").strip(), kind, source)


@bp.route("/cameras/new", methods=["GET", "POST"])
def new():
    if request.method == "POST":
        problem, values = _form()
        if not problem:
            camera_id = db.run("INSERT INTO cameras (name, location, source_type, source, counting_line, created_at)"
                               " VALUES (?,?,?,?,?,?)", (*values, DEFAULT_LINE, db.stamp()))
            flash("Camera added.", "ok")
            return redirect(url_for("cameras.road", camera_id=camera_id) if values[2] != "none"
                            else url_for("videos.index"))
        flash(problem, "error")
    return render_template("camera_form.html", camera=None, form=request.form, sources=SOURCES, samples=_samples())


@bp.route("/cameras/<int:camera_id>", methods=["GET", "POST"])
def edit(camera_id):
    camera = _camera(camera_id)
    if request.method == "POST":
        problem, values = _form()
        if not problem:
            db.run("UPDATE cameras SET name=?, location=?, source_type=?, source=? WHERE id=?", (*values, camera_id))
            current_app.live.stop(camera_id)
            flash("Camera saved.", "ok")
            return redirect(url_for("cameras.index"))
        flash(problem, "error")
    form = request.form or {"name": camera["name"], "location": camera["location"],
                            "source_type": camera["source_type"], f"source_{camera['source_type']}": camera["source"]}
    return render_template("camera_form.html", camera=camera, form=form, sources=SOURCES, samples=_samples())


@bp.post("/cameras/<int:camera_id>/delete")
def delete(camera_id):
    _camera(camera_id)
    for table in ("videos", "detections", "violations"):
        if db.one(f"SELECT 1 FROM {table} WHERE camera_id=?", (camera_id,)):
            abort(400, "This camera has videos or records, so it cannot be deleted. Delete its videos first.")
    current_app.live.stop(camera_id)
    db.run("DELETE FROM cameras WHERE id=?", (camera_id,))
    flash("Camera deleted.", "ok")
    return redirect(url_for("cameras.index"))


# ---- road set-up: counting line and lane directions -------------------------------------------

def _point(p):
    if not (isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in p)):
        raise ValueError
    return [round(float(v), 4) for v in p]


def _segment(points):
    a, b = (_point(p) for p in points)
    if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 0.02:
        raise ValueError
    return [a, b]


def read_road(text):
    """Check what the drawing page sent. Raises ValueError when it is not usable."""
    try:
        road = json.loads(text)
        line = _segment(road["line"]) if road.get("line") else None
        lanes = []
        for lane in road.get("lanes", [])[:12]:
            points = [_point(p) for p in lane["points"]]
            if len(points) < 3:
                raise ValueError
            lanes.append({"points": points, "arrow": _segment(lane["arrow"])})
        solid = [_segment(points) for points in road.get("solid", [])[:12]]
        return line, lanes, solid
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as error:
        raise ValueError from error


@bp.route("/cameras/<int:camera_id>/road", methods=["GET", "POST"])
def road(camera_id):
    camera = _camera(camera_id)
    if request.method == "POST":
        try:
            line, lanes, solid = read_road(request.form.get("road", ""))
        except ValueError:
            abort(400, "The drawing was incomplete. Each lane needs a shape and a direction arrow.")
        db.run("UPDATE cameras SET counting_line=?, lanes=?, solid_lines=? WHERE id=?",
               (json.dumps(line) if line else None, json.dumps(lanes), json.dumps(solid), camera_id))
        if current_app.live.get(camera_id):
            current_app.live.stop(camera_id)
            current_app.live.start(_camera(camera_id))
        flash("Road set-up saved. Analyse a video again to apply it to that video.", "ok")
        return redirect(url_for("cameras.road", camera_id=camera_id))
    return render_template("road.html", camera=camera, road=db.road_setup(camera),
                           learned=bool(db.learned_directions(db.get_db(), camera_id)))


@bp.post("/cameras/<int:camera_id>/forget")
def forget(camera_id):
    _camera(camera_id)
    if current_app.live.get(camera_id):
        abort(400, "Stop this live camera first.")
    db.run("DELETE FROM learned_directions WHERE camera_id=?", (camera_id,))
    flash("Learned directions cleared.", "ok")
    return redirect(url_for("cameras.road", camera_id=camera_id))


# ---- live monitoring ----------------------------------------------------------------------------

@bp.get("/live")
def live():
    cameras = db.rows("SELECT * FROM cameras WHERE source_type != 'none' ORDER BY name")
    return render_template("live.html", cameras=cameras, sources=SOURCES, helmet=detector.helmet_status(),
                           running={c["id"] for c in cameras if _running(c["id"])})


def _running(camera_id):
    session = current_app.live.get(camera_id)
    return session is not None and not session.stopping.is_set()


@bp.post("/live/<int:camera_id>/start")
def start(camera_id):
    camera = _camera(camera_id)
    if camera["source_type"] == "none":
        abort(400, "This camera has no live source.")
    current_app.live.start(camera)
    return redirect(url_for("cameras.live"))


@bp.post("/live/<int:camera_id>/stop")
def stop(camera_id):
    current_app.live.stop(camera_id)
    return redirect(url_for("cameras.live"))


@bp.get("/live/<int:camera_id>/stream")
def stream(camera_id):
    session = current_app.live.get(camera_id) or abort(404)
    return Response(session.pictures(), mimetype="multipart/x-mixed-replace; boundary=frame")


@bp.get("/api/live")
def status():
    recent = db.rows("SELECT v.id, v.code, v.type, v.occurred_at, c.name camera FROM violations v"
                     " JOIN cameras c ON c.id=v.camera_id WHERE v.video_id IS NULL ORDER BY v.id DESC LIMIT 8")
    return jsonify(cameras={k: s.info() for k, s in list(current_app.live.sessions.items())},
                   violations=[{**dict(r), "type": config.VIOLATION_TYPES[r["type"]],
                                "url": url_for("violations.show", violation_id=r["id"])} for r in recent])
