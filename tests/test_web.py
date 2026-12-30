"""Login, pages, reviews and reports, using a temporary database."""
import io
import json
from datetime import datetime

import cv2
import numpy as np
import pytest

from conftest import PASSWORD, token
from tvs import db
from tvs.engine.analyzer import Analyzer
from tvs.engine.recorder import Recorder
from tvs.web.cameras import hide_password, read_road

PAGES = ["/", "/videos", "/live", "/cameras", "/cameras/new", "/violations", "/evidence", "/reports",
         "/settings", "/account", "/model-performance"]


@pytest.fixture()
def record(admin):
    """A camera with one wrong-way violation and its evidence files."""
    admin.send("/cameras/new", {"name": "Test road", "location": "Kathmandu", "source_type": "none"})
    con = db.connect()
    an = Analyzer({"line": None, "lanes": [{"points": [[0, 0], [1, 0], [1, 1], [0, 1]],
                                            "arrow": [[.2, .5], [.8, .5]]}]},
                  {"wrong_way_seconds": 0.8, "helmet_votes": 4, "helmet_confidence": .5}, 640, 360)
    rec = Recorder(con, 1, None, lambda t: datetime.now())
    frame = np.full((360, 640, 3), 90, np.uint8)
    for i in range(30):
        cars = [{"id": 1, "box": (500 - 10 * i, 100, 580 - 10 * i, 160), "confidence": .8, "category": "car"}]
        rec.save(an.step(frame, i / 10, cars, []), frame, an, cars, i / 10)
    rec.save(an.close(), None, an, [], 0)
    con.close()
    return admin


def test_first_start_login_and_logout(client):
    assert "/setup" in client.get("/login").location
    bad = client.post("/setup", data={"csrf": token(client), "username": "a", "password": "short", "repeat": "short"})
    assert b"at least 10" in bad.data.lower()
    client.post("/setup", data={"csrf": token(client), "username": "a", "password": PASSWORD, "repeat": PASSWORD})
    assert client.get("/").status_code == 200
    assert client.get("/setup").status_code == 302
    client.post("/logout", data={"csrf": token(client, "/account")})
    assert "/login" in client.get("/").location
    for _ in range(5):
        assert client.post("/login", data={"csrf": token(client), "username": "a", "password": "wrong"}).status_code == 200
    assert client.post("/login", data={"csrf": token(client), "username": "a", "password": PASSWORD}).status_code == 429


@pytest.mark.parametrize("url", [*PAGES, "/reports/violations.csv", "/media/evidence/x.jpg"])
def test_pages_need_login(client, url):
    assert "/login" in client.get(url).location


def test_forms_need_token(admin):
    assert admin.post("/settings", data={"reset": 1}).status_code == 400


def test_login_does_not_redirect_to_other_sites(admin):
    admin.send("/logout")
    answer = admin.post("/login?next=//evil.example", data={"csrf": token(admin), "username": "admin", "password": PASSWORD})
    assert answer.location == "/"


def test_all_pages_open_empty_and_with_records(admin):
    for url in PAGES:
        assert admin.get(url).status_code == 200, url
    assert admin.get("/violations/99").status_code == 404


def test_violation_review_evidence_and_reports(record):
    for url in [*PAGES, "/violations/1"]:
        assert record.get(url).status_code == 200, url
    con = db.connect()
    images = con.execute("SELECT * FROM evidence").fetchall()
    row = con.execute("SELECT * FROM violations").fetchone()
    assert len(images) == 2 and row["status"] == "Pending" and row["code"].startswith("V-")
    for image in images:
        assert record.get(f"/media/evidence/{image['file_name']}").data[:2] == b"\xff\xd8"

    record.send("/violations/1", {"status": "Verified", "notes": "=1+1"})
    row = con.execute("SELECT * FROM violations").fetchone()
    assert (row["status"], row["reviewed_by"]) == ("Verified", "admin")
    text = record.get("/reports/violations.csv").get_data(as_text=True)
    assert "Wrong way" in text and "'=1+1" in text              # formulas are made harmless
    assert record.get("/reports/violations.csv?type=helmet&from=").get_data(as_text=True).count("\n") == 1
    assert record.get("/reports/vehicles.csv").get_data(as_text=True).count("\n") == 2
    assert record.get("/reports/summary.csv?group=month&period=30").status_code == 200
    con.close()


def test_plate_correction_and_search(record):
    record.send("/violations/1", {"plate": "abc-12d", "status": ""})
    con = db.connect()
    row = con.execute("SELECT * FROM violations").fetchone()
    con.close()
    assert (row["plate"], row["plate_by"], row["status"]) == ("ABC12D", "admin", "Pending")
    assert "V-" in record.get("/violations?plate=c12").get_data(as_text=True)
    assert "No records match" in record.get("/violations?plate=zzz").get_data(as_text=True)
    assert "ABC12D" in record.get("/reports/violations.csv").get_data(as_text=True)


def test_new_violations_are_announced(record):
    data = record.get("/api/violations/new?after=0").get_json()
    assert data["pending"] == 1 and data["items"][0]["type"] == "Wrong way"
    assert record.get("/api/violations/new?after=1").get_json()["items"] == []


def test_old_database_is_upgraded(tmp_path, monkeypatch):
    from tvs import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    con = db.connect()
    con.executescript(db.SCHEMA)
    con.close()
    db.init()
    db.init()
    con = db.connect()
    assert "plate" in {r["name"] for r in con.execute("PRAGMA table_info(violations)")}
    con.close()


def test_upload_checks(admin):
    admin.send("/cameras/new", {"name": "Road", "source_type": "none"})

    def upload(name, content):
        return admin.send("/videos", {"camera": 1, "file": (io.BytesIO(content), name)},
                          content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
    assert "Use an MP4" in upload("notes.txt", b"hello")
    assert "could not be read" in upload("fake.mp4", b"not a video")
    assert "No videos yet" in admin.get("/videos").get_data(as_text=True)


def test_settings_limits(admin):
    values = {"vehicle_confidence": 0.5, "helmet_confidence": 0.5, "helmet_votes": 4,
              "wrong_way_seconds": 1, "learn_vehicles": 5, "plate_mode": 1, "plate_confidence": 0.7, "frame_step": 2, "image_size": 640}
    assert "Settings saved" in admin.send("/settings", values, follow_redirects=True).get_data(as_text=True)
    values["vehicle_confidence"] = 7
    assert "must be between" in admin.send("/settings", values, follow_redirects=True).get_data(as_text=True)
    con = db.connect()
    assert db.load_settings(con)["vehicle_confidence"] == 0.5
    con.close()


def test_road_drawing_is_checked():
    lane = {"points": [[0, 0], [1, 0], [1, 1]], "arrow": [[0, 0], [1, 1]]}
    assert read_road(json.dumps({"line": None, "lanes": [lane]}))[1][0]["points"][1] == [1, 0]
    for bad in ("", "[]", '{"lanes":[{"points":[[0,0]],"arrow":[[0,0],[1,1]]}]}',
                '{"line":[[0,0],[5,5]]}', '{"line":[[0.5,0.5],[0.5,0.5]]}'):
        with pytest.raises(ValueError):
            read_road(bad)


def test_camera_passwords_are_hidden():
    assert hide_password("rtsp://user:p@ss@10.0.0.5/live") == "rtsp://user:***@10.0.0.5/live"
