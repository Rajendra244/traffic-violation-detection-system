// Draw the counting line and the lanes on a picture from the camera. All positions are stored as 0..1.
const board = document.querySelector("#board"), hint = document.querySelector("#hint");
const road = JSON.parse(document.querySelector("#road-data").textContent);
let mode = null, points = [], shape = null, mouse = null, dirty = false;

const hints = {
  idle: "Choose what to draw.",
  line: "Counting line: click where it starts, then where it ends.",
  lane: "New lane: click each corner of the lane, then press Finish shape.",
  solid: "No-crossing line: click where it starts, then where it ends.",
  arrow: "Direction: click a start point, then a second point in the direction traffic is allowed to move.",
};
const $ = (id) => document.getElementById(id);

function say(text) { hint.textContent = text || hints[mode || "idle"]; }
function start(next) { mode = next; points = []; mouse = null; say(); draw(); }

function arrow(a, b, W, H, colour) {
  const [x1, y1, x2, y2] = [a[0] * W, a[1] * H, b[0] * W, b[1] * H];
  const t = Math.atan2(y2 - y1, x2 - x1), s = W / 45;
  const wing = (d) => `${x2 - s * Math.cos(t + d)},${y2 - s * Math.sin(t + d)}`;
  return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${colour}" stroke-width="${W / 200}"/>
          <polygon points="${x2},${y2} ${wing(0.5)} ${wing(-0.5)}" fill="${colour}"/>`;
}

function draw() {
  const W = 1000, H = (1000 * board.clientHeight) / board.clientWidth || 562;
  board.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const poly = (list) => list.map((p) => `${p[0] * W},${p[1] * H}`).join(" ");
  let out = "";
  road.lanes.forEach((lane, i) => {
    const cx = lane.points.reduce((s, p) => s + p[0], 0) / lane.points.length * W;
    const cy = Math.min(...lane.points.map((p) => p[1])) * H + 30;
    out += `<polygon points="${poly(lane.points)}" fill="#5ac8aa33" stroke="#5ac8aa" stroke-width="3"/>` +
      arrow(...lane.arrow, W, H, "#5ac8aa") +
      `<text x="${cx}" y="${cy}" text-anchor="middle" fill="#fff" stroke="#0f1820" stroke-width="5" paint-order="stroke" font-size="22">Lane ${i + 1}</text>`;
  });
  if (road.line) out += `<line x1="${road.line[0][0] * W}" y1="${road.line[0][1] * H}" x2="${road.line[1][0] * W}" y2="${road.line[1][1] * H}" stroke="#ffd700" stroke-width="4"/>`;
  road.solid.forEach(([a, b]) => (out += `<line x1="${a[0] * W}" y1="${a[1] * H}" x2="${b[0] * W}" y2="${b[1] * H}" stroke="#ff5a4d" stroke-width="5"/>`));
  if (shape) out += `<polygon points="${poly(shape)}" fill="#ffffff22" stroke="#fff" stroke-width="3"/>`;
  const live = mouse && points.length ? [...points, mouse] : points;
  if (mode === "arrow" && live.length > 1) out += arrow(live[0], live[1], W, H, "#fff");
  else if (live.length > 1) out += `<polyline points="${poly(live)}" fill="none" stroke="#fff" stroke-width="3"/>`;
  points.forEach((p) => (out += `<circle cx="${p[0] * W}" cy="${p[1] * H}" r="7" fill="#fff"/>`));
  board.innerHTML = out;

  $("finish").hidden = mode !== "lane";
  $("finish").disabled = points.length < 3;
  $("cancel").hidden = !mode;
  $("remove-line").hidden = !road.line;
  $("save").disabled = Boolean(mode);
  $("solid").innerHTML = road.solid.map((_, i) => `<tr><td>Line ${i + 1}</td><td class="r">
      <button type="button" class="btn danger" data-cut="${i}">Remove</button></td></tr>`).join("")
    || `<tr><td class="muted">No lines drawn, so lane crossing is off for this camera.</td></tr>`;
  $("lanes").innerHTML = road.lanes.map((_, i) => `<tr><td>Lane ${i + 1}</td><td class="r">
      <button type="button" class="btn" data-turn="${i}">Reverse direction</button>
      <button type="button" class="btn danger" data-drop="${i}">Remove</button></td></tr>`).join("")
    || `<tr><td class="muted">No lanes drawn. Direction is learned automatically.</td></tr>`;
}

const place = (e) => {
  const r = board.getBoundingClientRect();
  const fit = (v) => Math.min(1, Math.max(0, v));
  return [fit((e.clientX - r.left) / r.width), fit((e.clientY - r.top) / r.height)];
};
const far = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) >= 0.02;

board.addEventListener("pointerdown", (e) => {
  if (!mode) return;
  const p = place(e);
  if (points.length && !far(points.at(-1), p)) return;
  points.push(p);
  if (mode !== "lane" && points.length === 2) {
    if (mode === "line") road.line = points;
    else if (mode === "solid") road.solid.push(points);
    else { road.lanes.push({ points: shape, arrow: points }); shape = null; }
    dirty = true;
    start(null);
    say("Drawn. Press Save road set-up to keep it.");
  }
  draw();
});
board.addEventListener("pointermove", (e) => { if (mode && points.length) { mouse = place(e); draw(); } });
$("add-line").onclick = () => { shape = null; start("line"); };
$("add-solid").onclick = () => { shape = null; start("solid"); };
$("solid").onclick = (e) => {
  if (e.target.dataset.cut === undefined) return;
  road.solid.splice(e.target.dataset.cut, 1);
  dirty = true;
  draw();
};
$("add-lane").onclick = () => { shape = null; start("lane"); };
$("whole").onclick = () => { shape = [[0, 0], [1, 0], [1, 1], [0, 1]]; start("arrow"); };
$("finish").onclick = () => { shape = points; start("arrow"); };
$("cancel").onclick = () => { shape = null; start(null); };
$("remove-line").onclick = () => { road.line = null; dirty = true; draw(); };
$("lanes").onclick = (e) => {
  const { turn, drop } = e.target.dataset;
  if (turn !== undefined) road.lanes[turn].arrow.reverse();
  else if (drop !== undefined) road.lanes.splice(drop, 1);
  else return;
  dirty = true;
  draw();
};
$("road-form").onsubmit = () => { dirty = false; $("road-value").value = JSON.stringify(road); };
addEventListener("beforeunload", (e) => { if (dirty) e.preventDefault(); });
addEventListener("resize", draw);
const picture = document.querySelector(".draw img");
picture.complete ? draw() : (picture.onload = draw);
say();
