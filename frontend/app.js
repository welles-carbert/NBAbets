// NBAbets frontend: plain JavaScript, no build step. Talks to the FastAPI backend at /api.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => (x == null ? "—" : `${(x * 100).toFixed(0)}%`);
const money = (x) => (x == null ? "—" : `$${Number(x).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`);
const localTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "TBD");
const ago = (iso) => { if (!iso) return "never"; const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`; };

const TYPE_LABEL = { moneyline: "Moneyline", spread: "Spread", total: "Total", player_points: "Points", player_rebounds: "Rebounds", player_assists: "Assists", player_threes: "Threes" };
const SOURCE_LABEL = { nba_games: "NBA slate", nba_team_form: "Team form", nba_player_logs: "Player logs", injuries: "Injury report", polymarket: "Polymarket lines", grading: "Grading" };

const state = { games: [], selected: new Set(), types: new Set(), risk: "medium", options: null, lastRun: null, chat: [] };

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return res.json();
}

// ---------------- navigation ----------------
function show(view) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${view}`));
  if (view === "results") loadResults();
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => show(t.dataset.view)));
$("chatToggle").onclick = () => $("chat").classList.toggle("hidden");
$("chatClose").onclick = () => $("chat").classList.add("hidden");

// ---------------- data freshness ----------------
async function loadStatus() {
  const s = await api("/api/status");
  const rows = s.sources.filter((r) => SOURCE_LABEL[r.source]);
  $("sources").innerHTML = rows.length ? rows.map((r) => {
    const cls = r.last_error ? "bad" : "ok";
    const txt = r.last_error ? `<span class="muted" title="${esc(r.last_error)}">error: ${esc(r.last_error.slice(0, 70))}</span>`
                             : `<span class="muted">${ago(r.last_success)} · ${r.rows ?? 0} rows</span>`;
    return `<div class="src"><span class="dot ${cls}"></span><span>${esc(SOURCE_LABEL[r.source])}</span>${txt}</div>`;
  }).join("") : `<span class="muted">No data yet.</span>`;
  $("freshMsg").textContent = s.stale ? "Some data is older than 30 min" : "";
}

async function refresh(force) {
  $("refreshBtn").disabled = true;
  $("freshMsg").textContent = force ? "Refreshing… (about a minute on live data)" : "Checking for fresh data…";
  try {
    await api(`/api/refresh?force=${force}`, { method: "POST" });
    await api("/api/grade", { method: "POST" }).catch(() => null); // settle finished games quietly
  } catch (e) { $("freshMsg").textContent = `Refresh failed: ${e.message}`; }
  $("refreshBtn").disabled = false;
  await Promise.all([loadStatus(), loadGames(), loadBankChip()]);
}
$("refreshBtn").onclick = () => refresh(true);

// ---------------- games ----------------
async function loadGames() {
  const d = await api("/api/games/today");
  state.games = d.games;
  for (const id of [...state.selected]) if (!d.games.some((g) => g.game_id === id)) state.selected.delete(id);
  if (!d.games.length) {
    $("games").innerHTML = `<div class="card muted">No NBA games found for ${esc(d.game_date)}. On a day without games, set NBABETS_FIXTURES=1 in .env to explore the sample slate.</div>`;
  } else {
    $("games").innerHTML = d.games.map((g) => {
      const n = Object.entries(g.markets).filter(([t]) => TYPE_LABEL[t]).reduce((a, [, v]) => a + v, 0);
      const inj = (g.injuries || []).slice(0, 4).map((i) =>
        `<span class="tag ${i.status === "Out" ? "out" : "inj"}">${esc(i.team_tricode)} ${esc(i.player_name)} · ${esc(i.status)}</span>`).join("");
      return `<button class="game ${state.selected.has(g.game_id) ? "on" : ""}" data-id="${esc(g.game_id)}">
        <div class="row between"><span class="teams">${esc(g.away_name)} @ ${esc(g.home_name)}</span><span class="muted small">${localTime(g.tip_utc)}</span></div>
        <div class="meta"><span class="tag">${n} markets</span>${inj}</div></button>`;
    }).join("");
    document.querySelectorAll(".game").forEach((b) => (b.onclick = () => {
      const id = b.dataset.id;
      state.selected.has(id) ? state.selected.delete(id) : state.selected.add(id);
      b.classList.toggle("on");
      renderTypes();
    }));
  }
  renderTypes();
}
$("selectAll").onclick = () => {
  const all = state.games.every((g) => state.selected.has(g.game_id));
  state.selected = all ? new Set() : new Set(state.games.map((g) => g.game_id));
  loadGames();
};

// ---------------- bet types, budget, risk ----------------
function availableTypes() {
  const pool = state.selected.size ? state.games.filter((g) => state.selected.has(g.game_id)) : state.games;
  const have = new Set();
  pool.forEach((g) => Object.keys(g.markets).forEach((t) => have.add(t)));
  return have;
}
function renderTypes() {
  if (!state.options) return;
  const have = availableTypes();
  const allowed = new Set(state.options.risk_levels[state.risk].types);
  const types = state.options.bet_types;
  const pill = (t) => {
    const ok = have.has(t) && allowed.has(t);
    const why = !allowed.has(t) ? "Not allowed at Low risk" : !have.has(t) ? "No markets in the selected games" : "";
    return `<button class="pill ${ok && state.types.has(t) ? "on" : ""}" data-type="${t}" ${ok ? "" : "disabled"} title="${why}">${TYPE_LABEL[t]}</button>`;
  };
  $("types").innerHTML = `<button class="pill ${types.every((t) => state.types.has(t)) ? "on" : ""}" data-type="__all">All</button>` + types.map(pill).join("");
  document.querySelectorAll("#types .pill").forEach((b) => (b.onclick = () => {
    const t = b.dataset.type;
    if (t === "__all") state.types = types.every((x) => state.types.has(x)) ? new Set() : new Set(types);
    else state.types.has(t) ? state.types.delete(t) : state.types.add(t);
    renderTypes();
  }));
  const usable = [...state.types].filter((t) => have.has(t) && allowed.has(t));
  $("evaluateBtn").disabled = !state.selected.size || !usable.length;
  $("evalMsg").textContent = !state.selected.size ? "Select at least one game." : !usable.length ? "Select at least one available bet type." : "";
}
const RISK_HELP = {
  low: "Game lines only, edge of 5+ points, busy markets, high confidence. Smallest stakes.",
  medium: "All bet types, edge of 3+ points, medium confidence or better.",
  high: "All bet types, edge of 2+ points, thinner markets allowed. Largest stakes.",
};
document.querySelectorAll("#risk button").forEach((b) => (b.onclick = () => {
  state.risk = b.dataset.risk;
  document.querySelectorAll("#risk button").forEach((x) => x.classList.toggle("on", x === b));
  $("riskHelp").textContent = RISK_HELP[state.risk];
  renderTypes();
}));

// ---------------- evaluate ----------------
$("evaluateBtn").onclick = async () => {
  const [bmin, bmax] = JSON.parse($("budget").value);
  $("evaluateBtn").disabled = true;
  $("evalMsg").textContent = `Evaluating ${state.selected.size} game${state.selected.size > 1 ? "s" : ""}… (10–30 seconds with AI)`;
  try {
    const r = await api("/api/evaluate", { method: "POST", body: JSON.stringify({
      game_ids: [...state.selected], bet_types: [...state.types], budget_min: bmin, budget_max: bmax, risk: state.risk }) });
    state.lastRun = r;
    renderPicks(r);
    $("evalMsg").textContent = "";
    show("picks");
    loadBankChip();
  } catch (e) { $("evalMsg").textContent = `Could not evaluate: ${e.message}`; }
  renderTypes();
};

function renderPicks(r) {
  const ai = r.ai_status === "gemini" ? "Gemini" : r.ai_status.startsWith("partial") ? "Gemini (some games offline)" : "Projections only (AI offline)";
  $("runMeta").textContent = `${r.games} game(s) · ${r.candidates} outcomes checked · risk ${r.risk} · ${ai}`;
  $("copySlip").disabled = !r.picks.length;
  if (!r.picks.length) { $("picks").innerHTML = `<div class="card muted">${esc(r.message || "No picks.")}</div>`; return; }
  $("picks").innerHTML = r.picks.map((p) => `
    <article class="pick">
      <div class="rank">#${p.rank}</div>
      <div>
        <div class="row between"><h3>${esc(p.label)}</h3>
          <div class="row gap"><span class="badge ${esc(p.confidence)}">${esc(p.confidence)} confidence</span>
          <span class="badge">${p.ai_source === "gemini" ? "Gemini" : "Projection"}</span>
          <span class="badge">${p.already_placed ? "Already on paper" : p.bet_id ? "On paper" : "Not placed"}</span></div></div>
        <div class="muted small">${esc(p.game)} · ${esc(TYPE_LABEL[p.market_type] || p.market_type)}</div>
        <div class="stats">
          <div class="stat"><div class="k">Market</div><div class="v">${pct(p.market_prob)}</div></div>
          <div class="stat"><div class="k">Model</div><div class="v">${pct(p.model_prob)}</div></div>
          <div class="stat"><div class="k">AI adjusted</div><div class="v">${pct(p.ai_prob)}</div></div>
          <div class="stat"><div class="k">Edge</div><div class="v good">+${(p.edge * 100).toFixed(1)} pts</div></div>
          <div class="stat"><div class="k">Exp. value</div><div class="v good">+${(p.ev * 100).toFixed(0)}%</div></div>
          <div class="stat"><div class="k">Paper stake</div><div class="v">${money(p.stake)}</div></div>
          <div class="stat"><div class="k">Take at</div><div class="v">${esc(p.take_at || "—")} or better</div></div>
        </div>
        <div class="proscons">
          <div class="pros"><div class="label">Pros</div><ul>${(p.pros || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
          <div class="cons"><div class="label">Cons</div><ul>${(p.cons || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        </div>
        <button class="link small" data-packet="${p.pick_id}">What the AI saw →</button>
      </div>
    </article>`).join("");
  document.querySelectorAll("[data-packet]").forEach((b) => (b.onclick = () => openPacket(b.dataset.packet)));
}

$("copySlip").onclick = async () => {
  const r = state.lastRun; if (!r) return;
  const lines = r.picks.map((p) => `${p.rank}. ${p.label} (${p.game}) - take at ${p.take_at || "n/a"} or better - stake ${money(p.stake)}`);
  const text = `NBAbets picks, ${$("nbaDate").textContent}\n${lines.join("\n")}\nPaper picks from a student project. Not financial advice.`;
  try { await navigator.clipboard.writeText(text); $("copySlip").textContent = "Copied"; }
  catch { prompt("Copy the slip:", text); }
  setTimeout(() => ($("copySlip").textContent = "Copy slip"), 1500);
};

// ---------------- "what the AI saw" ----------------
async function openPacket(pickId) {
  const p = await api(`/api/picks/${pickId}/packet`);
  if (!p) return;
  const form = Object.entries(p.team_form || {}).map(([t, f]) => f ? `<tr><td>${esc(t)}</td><td>${esc(f.record)}</td><td>${f.off_rating}</td><td>${f.def_rating}</td><td>${f.pace}</td><td>${p.rest?.[t]?.days_rest ?? "?"}${p.rest?.[t]?.back_to_back ? " (B2B)" : ""}</td></tr>` : "").join("");
  const inj = (p.injuries || []).map((i) => `<li>${esc(i.team_tricode)} · ${esc(i.player_name)} · ${esc(i.status)} · ${esc(i.reason || "")}</li>`).join("") || "<li>None listed</li>";
  const cands = (p.candidates || []).map((c) => `<tr><td>${esc(c.label)}</td><td>${pct(c.market_prob)}</td><td>${pct(c.model_prob)}</td><td>${money(c.volume)}</td></tr>`).join("");
  $("modalTitle").textContent = `What the AI saw · ${p.game}`;
  $("modalBody").innerHTML = `
    <div class="label" style="margin-top:12px">Team form (last ${esc(Object.values(p.team_form || {})[0]?.last_n ?? 10)}) and rest days</div>
    <table><thead><tr><th>Team</th><th>Record</th><th>Off</th><th>Def</th><th>Pace</th><th>Rest</th></tr></thead><tbody>${form}</tbody></table>
    <div class="label" style="margin-top:12px">Injuries</div><ul>${inj}</ul>
    ${(p.key_absences || []).length ? `<div class="label">Key absences</div><ul>${p.key_absences.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    <div class="label" style="margin-top:12px">Candidates reviewed</div>
    <table><thead><tr><th>Bet</th><th>Market</th><th>Model</th><th>Volume</th></tr></thead><tbody>${cands}</tbody></table>
    <details style="margin-top:12px"><summary class="muted">Raw JSON</summary><pre>${esc(JSON.stringify(p, null, 2))}</pre></details>`;
  $("modal").classList.remove("hidden");
}
$("modalClose").onclick = () => $("modal").classList.add("hidden");
$("modal").onclick = (e) => { if (e.target.id === "modal") $("modal").classList.add("hidden"); };

// ---------------- results ----------------
async function loadBankChip() {
  try {
    const b = await api("/api/bankroll");
    $("bankChip").textContent = `Paper bankroll ${money(b.balance)}`;
    return b;
  } catch { $("bankChip").textContent = "Paper bankroll"; }
}
async function loadResults() {
  let b;
  try { b = await api("/api/bankroll"); } catch (e) { $("tiles").innerHTML = `<div class="muted">${esc(e.message)}</div>`; return; }
  const tile = (k, v, cls = "") => `<div class="card tile"><div class="label">${k}</div><div class="v ${cls}">${v}</div></div>`;
  $("tiles").innerHTML = tile("Available (paper)", money(b.balance)) +
    tile("Profit (settled)", `${b.profit >= 0 ? "+" : ""}${money(b.profit)}`, b.profit >= 0 ? "st-won" : "st-lost") +
    tile("ROI", b.roi == null ? "—" : `${(b.roi * 100).toFixed(1)}%`) +
    tile("Record (W-L-V)", `${b.won}-${b.lost}-${b.void}`) +
    tile("Open bets", `${b.open} · ${money(b.open_stake)}`);
  drawChart(b.history);
  const bets = await api(`/api/bets${$("betFilter").value ? `?status=${$("betFilter").value}` : ""}`);
  document.querySelector("#bets tbody").innerHTML = bets.bets.length ? bets.bets.map((x) => `<tr>
    <td>${esc(x.game_date)}</td><td>${esc(x.label)}</td><td>${pct(x.price)}</td><td>${money(x.stake)}</td>
    <td class="st-${esc(x.status)}">${esc(x.status)}</td><td class="muted">${esc(x.result_note || (x.status === "open" ? "waiting for final score" : ""))}</td></tr>`).join("")
    : `<tr><td colspan="6" class="muted">No paper bets yet.</td></tr>`;
}
$("betFilter").onchange = loadResults;
$("gradeBtn").onclick = async () => {
  $("gradeMsg").textContent = "Grading…";
  try { const g = await api("/api/grade", { method: "POST" }); $("gradeMsg").textContent = `${g.settled} settled, ${g.still_open} still open`; }
  catch (e) { $("gradeMsg").textContent = `Grading failed: ${e.message}`; }
  loadResults(); loadBankChip();
};
function drawChart(history) {
  if (!history || history.length < 2) { $("chart").innerHTML = `<div class="muted small">The chart starts once the first paper bets are settled.</div>`; return; }
  const W = 800, H = 180, pad = 28;
  const ys = history.map((h) => h.balance_after);
  const lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
  const X = (i) => pad + (i / (history.length - 1)) * (W - 2 * pad);
  const Y = (v) => H - pad - ((v - lo) / span) * (H - 2 * pad);
  const pts = ys.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
  $("chart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Paper bankroll over time">
    <line x1="${pad}" x2="${W - pad}" y1="${Y(history[0].balance_after)}" y2="${Y(history[0].balance_after)}" stroke="#26324a" stroke-dasharray="4 4"/>
    <polyline points="${pts}" fill="none" stroke="#ff8a3d" stroke-width="2"/>
    <text x="${pad}" y="16" fill="#8b96ad" font-size="12">${money(hi)}</text><text x="${pad}" y="${H - 6}" fill="#8b96ad" font-size="12">${money(lo)}</text></svg>`;
}

// ---------------- chat ----------------
function renderChat() {
  $("chatLog").innerHTML = state.chat.length ? state.chat.map((m) => `<div class="msg ${m.role === "user" ? "user" : "ai"}">${esc(m.text)}</div>`).join("")
    : `<div class="muted small">Try: "Which pick has the biggest edge and why?" or "Who is injured tonight?"</div>`;
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
}
$("chatClear").onclick = () => { state.chat = []; renderChat(); };
$("chatForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("chatInput").value.trim(); if (!text) return;
  $("chatInput").value = "";
  const history = state.chat.slice(-10);
  state.chat.push({ role: "user", text });
  const reply = { role: "assistant", text: "…" };
  state.chat.push(reply); renderChat();
  try {
    const res = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, game_ids: [...state.selected], history }) });
    if (!res.ok || !res.body) throw new Error(res.statusText);
    const reader = res.body.getReader(); const dec = new TextDecoder(); reply.text = "";
    for (;;) { const { done, value } = await reader.read(); if (done) break; reply.text += dec.decode(value, { stream: true }); renderChat(); }
  } catch (err) { reply.text = `Chat failed: ${err.message}`; renderChat(); }
};

// ---------------- start ----------------
(async function init() {
  try {
    const [h, o] = await Promise.all([api("/api/health"), api("/api/options")]);
    $("nbaDate").textContent = new Date(h.nba_date + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) + (h.fixtures ? " · sample data" : "");
    state.options = o;
    state.types = new Set(o.bet_types);
    $("aiChip").textContent = o.ai === "gemini" ? "AI: Gemini" : "AI offline";
    $("aiChip").className = `chip ${o.ai === "gemini" ? "on" : "off"}`;
    $("aiChip").title = o.ai === "gemini" ? "Gemini adjusts and explains picks" : "Add GEMINI_API_KEY to .env for AI. Picks still work from projections.";
    $("budget").innerHTML = o.budgets.map((b, i) => `<option value="${esc(JSON.stringify(b))}" ${i === 1 ? "selected" : ""}>$${b[0]}–$${b[1]}</option>`).join("");
    $("riskHelp").textContent = RISK_HELP[state.risk];
  } catch (e) { $("freshMsg").textContent = `Backend not reachable: ${e.message}`; }
  renderChat();
  await refresh(false);
  try { const lr = await api("/api/runs/latest"); if (lr.run) { /* keep last picks visible after a restart */
    const r = { ...lr.run, games: lr.run.params?.game_ids?.length || 0, candidates: lr.run.n_candidates, risk: lr.run.params?.risk,
      picks: lr.picks.map((p) => ({ ...p, market_prob: p.market_price, game: gameLabel(p.game_id) })) };
    state.lastRun = r; renderPicks(r); } } catch {}
})();
function gameLabel(id) { const g = state.games.find((x) => x.game_id === id); return g ? `${g.away_tricode} @ ${g.home_tricode}` : ""; }
