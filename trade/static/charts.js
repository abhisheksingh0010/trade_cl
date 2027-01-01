"use strict";
// Line charts drawn as SVG, with a cross line and the values of the day under the pointer.
const Charts = (() => {
  const L = 56, R = 16, T = 12, B = 26;
  const month = (day) => new Date(day + "T00:00").toLocaleDateString("en-IN", {month: "short", year: "2-digit"});
  const full = (day) => new Date(day + "T00:00").toLocaleDateString("en-IN", {day: "numeric", month: "short", year: "numeric"});
  const nice = (low, high) => {
    const raw = (high - low) / 4, unit = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((x) => x * unit).find((x) => x >= raw);
    const out = []; for (let v = Math.ceil(low / step) * step; v <= high; v += step) out.push(v); return out;
  };
  // rows: [[day, value, value, ...]]. series: [{name, color}]. marks: [{name, value}]. fan: [{days, levels: [5 prices]}]
  function line(box, {rows, series, marks = [], fan = [], height = 320, say = (v) => v.toLocaleString("en-IN", {maximumFractionDigits: 2})}) {
    const W = Math.max(300, Math.min(1100, box.clientWidth || 900));
    const last = rows.length - 1, ahead = fan.length ? fan[fan.length - 1].days : 0, span = last + ahead;
    let values = rows.flatMap((r) => r.slice(1).filter((v) => v != null)).concat(marks.map((m) => m.value), fan.flatMap((f) => f.levels));
    let low = Math.min(...values), high = Math.max(...values); const pad = (high - low) * .05 || 1; low -= pad; high += pad;
    const x = (i) => L + (W - L - R) * i / span, y = (v) => T + (height - T - B) * (1 - (v - low) / (high - low));
    const path = (points) => points.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join("");
    let svg = nice(low, high).map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${say(v)}</text>`).join("");
    const every = Math.max(1, Math.round(last / Math.max(2, Math.floor(W / 150))));
    for (let i = Math.round(every / 2); i <= last; i += every) svg += `<text x="${x(i)}" y="${height - 6}" text-anchor="middle">${month(rows[i][0])}</text>`;
    if (fan.length) {
      const from = [x(last), y(rows[last][1])], edge = (k) => fan.map((f) => [x(last + f.days), y(f.levels[k])]);
      for (const [a, b, o] of [[0, 4, .14], [1, 3, .22]]) svg += `<path d="${path([from, ...edge(b), ...edge(a).reverse()])}Z" fill="var(--s1)" opacity="${o}"/>`;
      svg += `<text x="${x(last + ahead / 2)}" y="${height - 6}" text-anchor="middle">next ${ahead} days</text>`;
    }
    marks.forEach((m) => { svg += `<line x1="${L}" x2="${W - R}" y1="${y(m.value)}" y2="${y(m.value)}" stroke="var(--soft)" stroke-width="1.5" stroke-dasharray="6 4"/><text x="${L + 6}" y="${y(m.value) - 5}">${m.name} ${say(m.value)}</text>`; });
    [...series].map((s, k) => [s, k]).reverse().forEach(([s, k]) => { svg += `<path d="${path(rows.map((r, i) => [x(i), r[k + 1]]).filter((p) => p[1] != null).map((p) => [p[0], y(p[1])]))}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`; });
    svg += `<circle cx="${x(last)}" cy="${y(rows[last][1])}" r="4.5" fill="${series[0].color}" stroke="var(--panel)" stroke-width="2"/>`;
    svg += `<line class="cross" y1="${T}" y2="${height - B}" stroke="var(--soft)" visibility="hidden"/>`;
    box.innerHTML = (series.length > 1 ? `<div class="legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${s.name}</span>`).join("")}${fan.length ? `<span><i style="background:var(--s1);opacity:.35;height:10px"></i>Likely range</span>` : ""}</div>` : "")
      + `<div class="chart"><svg viewBox="0 0 ${W} ${height}" role="img" aria-label="${series.map((s) => s.name).join(", ")}">${svg}</svg><div class="tip" hidden></div></div>`;
    const chart = box.querySelector(".chart"), tip = box.querySelector(".tip"), cross = box.querySelector(".cross");
    chart.addEventListener("pointermove", (e) => {
      const r = chart.getBoundingClientRect(), i = Math.round(((e.clientX - r.left) / r.width * W - L) / (W - L - R) * span);
      if (i < 0 || i > last) return leave();
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible"); tip.hidden = false;
      tip.innerHTML = `<strong>${full(rows[i][0])}</strong>` + series.map((s, k) => rows[i][k + 1] == null ? "" : `<br>${s.name}: ${say(rows[i][k + 1])}`).join("");
      const at = x(i) / W * r.width; tip.style.left = (at > r.width / 2 ? at - tip.offsetWidth - 12 : at + 12) + "px";
    });
    const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
    chart.addEventListener("pointerleave", leave);
  }
  // A range of five prices as a bar, with the price of now as a line.
  function range(levels, now) {
    const low = Math.min(levels[0], now), high = Math.max(levels[4], now), at = (v) => 100 * (v - low) / (high - low || 1);
    return `<div class="range" aria-hidden="true"><i style="left:${at(levels[0])}%;width:${at(levels[4]) - at(levels[0])}%"></i><i class="in" style="left:${at(levels[1])}%;width:${at(levels[3]) - at(levels[1])}%"></i><b style="left:${at(now)}%"></b></div>`;
  }
  return {line, range};
})();
