# Real-Time Traffic Violation Detection System

A Flask web application that detects, tracks and counts vehicles in traffic video, records potential
wrong-way, no-helmet and lane-crossing violations with evidence images and number plates, alerts the
administrator, and lets them review each record. All AI models are included.

**Updating from an older version?** Unzip this version to a new folder, then copy your old `data` folder
into it. Your account and records are kept, and the database is upgraded at the first start.

## Install and start

You need Python 3.10 or newer. The first install downloads PyTorch, so it takes a while.

**Windows:** double-click `start_windows.bat`.

**Linux:** run `bash start_linux.sh`.

**By hand:**

```
python -m venv .venv
.venv\Scripts\activate          (Linux: source .venv/bin/activate)
pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:5000. The first page asks you to create the administrator account. There is no
default password.

The full guide with pictures is in `docs/user-manual.docx`. The use case and ER diagrams are in the same folder.

## Try it in five minutes

1. **Cameras > Add a camera.** Choose "Uploaded videos only" and save. Nothing needs to be drawn.
2. **Videos.** Upload `traffic-normal.mp4` (sent separately) and press **Start analysis**. The system learns
   which way traffic moves and finds no violations.
3. Upload `traffic-wrong-way.mp4` with the **same camera** and analyse it. The cars go the wrong way and are
   recorded.
4. Open **Violations**, look at the evidence, correct the number plate if needed, and verify or dismiss.

To test live monitoring without a camera, edit the camera and choose "Sample video, played as if live".

## Alerts

New violations appear in the corner of every page within a few seconds. In **Settings** you can also turn on
desktop alerts, which show while you use another program. The system must stay open in a browser tab.

## Helmet model

`models/helmet.pt` is included. It was tested on 283 riders in 142 photos that were kept out of training, 89 of
them without a helmet. Half-helmets and heads seen from behind are
the hardest cases, so always check the picture before verifying.

| Test | Result |
|---|---|
| Alerts that were correct (precision) | 91% |
| Bare-headed riders that were found (recall) | 69% |

These are single photos from India. Results on your own roads will differ, so measure them there.

To improve it, label your own pictures of riders' **heads** in YOLO format with the classes `helmet` and
`no_helmet`, then run this on a computer with a GPU or in Google Colab:

```
python scripts/train_helmet.py --data path/to/data.yaml --epochs 80
```

Restart the application afterwards. Only load `.pt` files that you trained or that come from a source you
trust. They can contain code.

## Number plates

One model finds the plate on the vehicle and another reads it. The reader was trained on Latin-letter plates
from many countries, Australia included. A number is saved only when at least three frames agree and the
plate moves together with the vehicle, so **unclear plates are left empty instead of guessed**. An administrator can type or correct
the number on the violation page. In **Settings** you can save plates for all vehicles, only for vehicles with
a potential violation, or not at all. Plate numbers can identify people, so keep the data private.

Readable plates are usually at least 80 pixels wide and not blurred. Motorcycles in Australia carry a plate
only at the back, so film them from behind.

## Measure accuracy

```
python scripts/evaluate.py vehicle --data path/to/data.yaml
python scripts/evaluate.py helmet  --data path/to/data.yaml --split test
```

This reports precision, recall, mAP50, mAP50-95 and speed, and shows them on the **Model performance** page.
The helmet figures shown there at first came with the model, from 284 rider pictures kept out of training.
Vehicle detection has not been measured on a labelled set yet. Use pictures the model was not trained on. For the vehicle model, label with COCO class numbers
(2 car, 3 motorcycle, 5 bus, 7 truck).

## Filming advice

- Film from street level or a low bridge, at an angle. YOLO26n often misses vehicles seen from almost
  straight above.
- Keep the camera still. A moving camera makes parked vehicles appear to move.
- For helmets, riders should be large and clear in the picture.

## How the rules work

**Counting.** A vehicle counts once, when the centre of its box crosses the counting line.

**Wrong way, automatic.** The picture is divided into small cells. Each vehicle votes once for its direction in
every cell it drives through. When at least 5 other vehicles were there and agree, that is the usual direction.
A vehicle is recorded when it moves 120 degrees or more away from it for 0.8 seconds. An uploaded video is
watched once to learn and once to judge. What was learned is kept for the camera's next videos. Where vehicles
disagree, as at junctions, nothing is judged. If most vehicles in the first video go the wrong way, the system
learns the wrong direction, so start with normal traffic. If you move the camera, press **Clear learned
directions** on the Road set-up page.

**Wrong way, drawn lanes.** For quiet roads, draw each lane and its arrow under **Cameras > Road set-up**.
Drawn lanes replace the automatic method for that camera.

**Lane crossing.** Under **Cameras > Road set-up**, draw a no-crossing line on the lane marking that vehicles must
not cross. The system follows the point where each vehicle meets the road. A record is made when that point is
clearly on the other side of the line. Driving along the line, or passing beyond its end, is not recorded. With
no line drawn, this check is off. After drawing a line, press **Analyse again** on the video.

**No helmet.** People are matched to a motorcycle by position. The helmet model looks only at that area, and
a head must sit on one of that motorcycle's own riders. A record needs at least 4 bare-head frames, making up
at least 70% of the frames checked.

The time and frame limits can be changed in **Settings**.

## Where things are

| Module | Code |
|---|---|
| Admin authentication | `tvs/web/auth.py`, `account.py` |
| Dashboard | `tvs/web/dashboard.py` |
| Vehicle detection and classification | `tvs/engine/detector.py` |
| Tracking and counting | `tvs/engine/detector.py`, `analyzer.py` |
| Helmet violation detection | `tvs/engine/analyzer.py`, `scripts/train_helmet.py` |
| Lane-crossing detection | `tvs/engine/analyzer.py`, `tvs/static/road.js` |
| Violation alerts | `tvs/web/violations.py`, `tvs/static/app.js` |
| Wrong-way detection | `tvs/engine/flow.py` (automatic), `analyzer.py`, `geometry.py` |
| Number plate reading | `tvs/engine/plates.py`, `analyzer.py` |
| Evidence management | `tvs/engine/recorder.py`, `tvs/web/evidence.py` |
| Violation review and management | `tvs/web/violations.py` |
| Reports and analytics | `tvs/web/reports.py`, `tvs/stats.py` |
| Live camera monitoring | `tvs/engine/live.py`, `tvs/web/cameras.py` |

The database has the six tables from the project document (admins, cameras, detections, violations, evidence,
settings) and two more, `videos` and `learned_directions`. Everything the program saves is in the `data` folder. Copy that folder to
make a backup. Delete it to start again, which also removes the accounts.

## Tests

`python -m pytest` runs 48 tests of the traffic rules, login, reviews, uploads and reports.

## Limits

- Records are potential violations. An administrator must verify them, and the system issues no fines.
- When a vehicle is hidden for a while it can get a new track number and appear as a second vehicle.
- Automatic direction cannot judge a road until enough vehicles have passed.
- Small, blurred, dirty or angled number plates are often not read.
- The program uses Flask's built-in server, which suits a demonstration on your own computer or a trusted
  network. It is not ready for the public internet.

## Licences

Ultralytics and the YOLO26n weights are AGPL-3.0, which has conditions if you distribute the project or run it
as a service. The helmet model is AGPL-3.0; see
`models/CREDITS.txt` for where each model came from. The plate models and libraries are MIT. The sample video is CC BY 4.0 (see `samples/CREDITS.txt`). The Barlow font is under the SIL Open
Font License.
