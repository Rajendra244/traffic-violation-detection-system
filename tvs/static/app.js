// Ask before anything that deletes or replaces records.
document.addEventListener("submit", (e) => {
  const text = e.submitter?.dataset.confirm || e.target.dataset.confirm;
  if (text && !confirm(text)) e.preventDefault();
});

// Stacked bar chart.  <div class="chart" data-chart='{"rows":[...],"series":[["car","Cars"],...]}'>
function drawChart(box) {
  const { rows, series } = JSON.parse(box.dataset.chart);
  const W = Math.max(280, box.clientWidth), H = 220, left = 38, bottom = 26, top = 10;
  const total = (r) => series.reduce((s, [k]) => s + r[k], 0);
  const max = Math.max(1, ...rows.map(total));
  const raw = max / 4, power = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw));
  const limit = Math.ceil(max / step) * step;
  const y = (v) => top + (H - top - bottom) * (1 - v / limit);
  const slot = (W - left) / rows.length, bar = Math.min(34, slot * 0.68);
  let out = "";
  for (let v = 0; v <= limit; v += step)
    out += `<line x1="${left}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="#e3e8eb"/><text x="${left - 7}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const every = Math.ceil(58 / slot);
  rows.forEach((r, i) => {
    const x = left + slot * i + (slot - bar) / 2;
    const used = series.filter(([k]) => r[k] > 0);
    let sum = 0;
    used.forEach(([k], n) => {
      const y1 = y(sum + r[k]), h = Math.max(1, y(sum) - y1 - (n ? 2 : 0));
      const c = n === used.length - 1 ? Math.min(4, h, bar / 2) : 0;   // round only the top of the bar
      out += `<path fill="var(--${k})" d="M${x} ${y1 + h}V${y1 + c}q0-${c} ${c}-${c}h${bar - 2 * c}q${c} 0 ${c} ${c}V${y1 + h}z"/>`;
      sum += r[k];
    });
    if (i % every === 0)
      out += `<text x="${x + bar / 2}" y="${H - 7}" text-anchor="middle">${r.label}</text>`;
    out += `<rect data-i="${i}" x="${left + slot * i}" y="0" width="${slot}" height="${H - bottom}" fill="transparent"/>`;
  });
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${box.dataset.label}">${out}</svg><div class="tip"></div>`;
  const tip = box.querySelector(".tip");
  box.onmousemove = (e) => {
    const i = e.target.dataset?.i;
    if (i === undefined) return void (tip.style.display = "none");
    const r = rows[i];
    tip.innerHTML = `<b>${r.label}</b><br>` + series.map(([k, name]) => `${name}: ${r[k]}`).join("<br>");
    tip.style.display = "block";
    const at = e.clientX - box.getBoundingClientRect().left;
    tip.style.left = Math.max(0, Math.min(at + 14, box.clientWidth - tip.offsetWidth)) + "px";
    tip.style.top = "10px";
  };
  box.onmouseleave = () => (tip.style.display = "none");
}
const charts = () => document.querySelectorAll("[data-chart]").forEach(drawChart);
document.fonts.ready.then(charts);
addEventListener("resize", charts);

// Tell the administrator about new violations on whichever page is open.
const alertsBox = document.querySelector("#alerts-box");
if (alertsBox) {
  const seen = () => { try { return Number(localStorage.getItem("tvs-last-seen")) || 0; } catch { return 0; } };
  const remember = (id) => { try { localStorage.setItem("tvs-last-seen", id); } catch { /* private window */ } };
  const desktopOn = () => { try { return localStorage.getItem("tvs-desktop") === "on"; } catch { return false; } };
  // Continue from the last alert shown in this tab, so nothing is missed while changing page.
  let last = Number(alertsBox.dataset.last);
  try { last = Math.min(last, Number(sessionStorage.getItem("tvs-last") ?? last)); sessionStorage.setItem("tvs-last", last); } catch { /* private window */ }
  const show = (text, url) => {
    const card = document.createElement("div"), link = document.createElement("a"), close = document.createElement("button");
    link.href = url; link.textContent = text;
    close.textContent = "Close"; close.onclick = () => card.remove();
    card.append(link, close);
    alertsBox.append(card);
    setTimeout(() => card.remove(), 15000);
    // Only one open tab raises the desktop alert.
    if (desktopOn() && "Notification" in window && Notification.permission === "granted" && seen() < last)
      new Notification("Traffic violation", { body: text }).onclick = () => { focus(); location.href = url; };
  };
  const check = async () => {
    const reply = await fetch(`${alertsBox.dataset.url}?after=${last}`).catch(() => null);
    if (!reply?.ok || reply.redirected) return;
    const data = await reply.json(), badge = document.querySelector("#pending-badge");
    badge.textContent = data.pending; badge.hidden = !data.pending;
    if (!data.items.length) return;
    last = data.items.at(-1).id;
    if (data.items.length > 3) show(`${data.items.length} new potential violations`, "/violations?status=Pending");
    else data.items.forEach((v) => show(`${v.type}: ${v.category}, ${v.camera} (${v.code})`, v.url));
    remember(last);
    try { sessionStorage.setItem("tvs-last", last); } catch { /* private window */ }
  };
  check();
  setInterval(check, 4000);

  const button = document.querySelector("#desktop-alerts");
  if (button) {
    const label = () => { button.textContent = desktopOn() ? "Turn off desktop alerts" : "Turn on desktop alerts"; };
    button.onclick = async () => {
      const turnOn = !desktopOn();
      const note = document.querySelector("#desktop-note");
      if (turnOn && (!("Notification" in window) || (await Notification.requestPermission()) !== "granted")) {
        note.textContent = "Your browser blocked desktop alerts. Allow notifications for this address first.";
        return;
      }
      try { localStorage.setItem("tvs-desktop", turnOn ? "on" : "off"); } catch { /* private window */ }
      label();
    };
    label();
  }
}
