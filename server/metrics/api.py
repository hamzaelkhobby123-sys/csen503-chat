"""GET /metrics (JSON) and GET /metrics/live (auto-refreshing page for the demo)."""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from ..core import router as core            # read-only: A's manager and current store
from .metrics import metrics

router = APIRouter()


@router.get("/metrics")
def get_metrics():
    store = core.store
    stats = store.stats() if hasattr(store, "stats") else {}
    return metrics.snapshot(core.manager.count(), store.last_seq(), stats)


@router.get("/metrics/live", response_class=HTMLResponse)
def live_page():
    return LIVE_HTML


LIVE_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chat server - live metrics</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 0; padding: 20px; background: #f6f7f9; color: #1d2433; }
  h1 { font-size: 20px; margin: 0 0 16px; } .muted { color: #6b7280; font-size: 13px; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
  .tile { background: #fff; border-radius: 10px; padding: 14px; box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  .tile .v { font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .tile .l { font-size: 12px; color: #6b7280; text-transform: uppercase; letter-spacing: .04em; }
  .card { background: #fff; border-radius: 10px; padding: 14px; margin-top: 12px; box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td { text-align: right; padding: 6px 8px; border-bottom: 1px solid #eef0f3; font-size: 14px; }
  th:first-child, td:first-child { text-align: left; } th { color: #6b7280; font-weight: 500; }
  canvas { width: 100%; height: 120px; display: block; }
  .bad { color: #b42318; }
</style></head><body>
<h1>Chat server &mdash; live metrics <span class="muted" id="status">connecting...</span></h1>
<div class="tiles">
  <div class="tile"><div class="l">Connections</div><div class="v" id="conn">-</div></div>
  <div class="tile"><div class="l">Messages / sec</div><div class="v" id="rate">-</div></div>
  <div class="tile"><div class="l">Messages stored</div><div class="v" id="total">-</div></div>
  <div class="tile"><div class="l">Bytes in / out</div><div class="v" id="bytes">-</div></div>
  <div class="tile"><div class="l">Errors</div><div class="v" id="errs">-</div></div>
  <div class="tile"><div class="l">Uptime</div><div class="v" id="up">-</div></div>
</div>
<div class="card"><div class="muted">Messages / sec, last 2 minutes</div><canvas id="chart"></canvas></div>
<div class="card"><table><thead><tr><th>Protocol</th><th>Frames in</th><th>Frames out</th>
  <th>Bytes in</th><th>Bytes out</th><th>Bytes / frame</th></tr></thead><tbody id="proto"></tbody></table></div>
<div class="card muted" id="extra"></div>
<script>
const hist = [];
const fmtB = b => b < 1024 ? b + " B" : b < 1048576 ? (b/1024).toFixed(1) + " KB" : (b/1048576).toFixed(1) + " MB";
const fmtT = s => { s = Math.floor(s); const h = Math.floor(s/3600), m = Math.floor(s%3600/60);
  return h ? h + "h " + m + "m" : m ? m + "m " + (s%60) + "s" : s + "s"; };
const $ = id => document.getElementById(id);
function draw() {
  const c = $("chart"), dpr = window.devicePixelRatio || 1;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
  const g = c.getContext("2d"), max = Math.max(1, ...hist), w = c.width, h = c.height;
  g.clearRect(0, 0, w, h); g.strokeStyle = "#2a6fdb"; g.lineWidth = 2 * dpr; g.beginPath();
  hist.forEach((v, i) => { const x = w * i / 119, y = h - 4*dpr - (h - 8*dpr) * v / max;
    i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.stroke(); g.fillStyle = "#6b7280"; g.font = (11*dpr) + "px system-ui"; g.fillText("max " + max, 4*dpr, 12*dpr);
}
async function tick() {
  try {
    const m = await (await fetch("/metrics", {cache: "no-store"})).json();
    $("status").textContent = "updated " + new Date().toLocaleTimeString();
    $("conn").textContent = m.connections; $("rate").textContent = m.msgs_per_sec;
    $("total").textContent = m.messages_total;
    $("bytes").textContent = fmtB(m.totals.bytes_in) + " / " + fmtB(m.totals.bytes_out);
    $("errs").textContent = m.errors_total; $("errs").className = "v" + (m.errors_total ? " bad" : "");
    $("up").textContent = fmtT(m.uptime_s);
    $("proto").innerHTML = Object.entries(m.per_protocol).map(([k, p]) => {
      const fr = p.frames_in + p.frames_out, by = p.bytes_in + p.bytes_out;
      return `<tr><td>${k}</td><td>${p.frames_in}</td><td>${p.frames_out}</td><td>${fmtB(p.bytes_in)}</td>` +
             `<td>${fmtB(p.bytes_out)}</td><td>${fr ? (by/fr).toFixed(0) : "-"}</td></tr>`; }).join("")
      || '<tr><td colspan="6" class="muted">no traffic yet</td></tr>';
    const errs = Object.entries(m.errors).map(([k, v]) => k + ": " + v).join(", ") || "none";
    const s = m.store || {};
    $("extra").textContent = `Errors by code: ${errs}  |  HTTP requests: ${m.http_requests}` +
      (s.users !== undefined ? `  |  Users: ${s.users}, groups: ${s.groups}` : "");
    hist.push(m.msgs_per_sec); if (hist.length > 120) hist.shift(); draw();
  } catch (e) { $("status").textContent = "server unreachable"; }
}
tick(); setInterval(tick, 1000); window.addEventListener("resize", draw);
</script></body></html>"""
