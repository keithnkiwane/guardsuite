const main = document.getElementById("main");
const companyLine = document.getElementById("company-line");
const state = { company: null, run: null, filter: "ALL", selected: null };

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function money(value) {
  const n = Number(value || 0);
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

async function api(url, options) {
  const response = await fetch(url, options);
  const type = response.headers.get("content-type") || "";
  const data = type.includes("application/json") ? await response.json() : await response.text();
  if (response.status === 401) {
    location.href = "/";
    throw new Error("Sign in required.");
  }
  if (!response.ok) {
    const message = typeof data === "object" ? data.error : data;
    throw new Error(message || "Request failed.");
  }
  return data;
}

function routeName() {
  const path = location.pathname.replace(/\/+$/, "") || "/app";
  if (path === "/app") return "overview";
  return path.split("/")[2] || "overview";
}

function setNav() {
  const current = routeName();
  document.querySelectorAll("#nav a").forEach((link) => {
    link.classList.toggle("active", link.dataset.route === current);
  });
}

function notice(synthetic) {
  if (!synthetic) return "";
  return `<p class="notice"><span class="badge">SYNTHETIC DATA</span> Sample numbers reflect synthetic test data, not a live bank or client.</p>`;
}

function downloadLinks(run) {
  return `<div class="row-actions">
    <a class="btn secondary" href="/api/runs/${esc(run.id)}/report?format=json">Download JSON</a>
    <a class="btn secondary" href="/api/runs/${esc(run.id)}/report?format=csv">Download CSV</a>
    <a class="btn secondary" href="/api/runs/${esc(run.id)}/report?format=html">Download HTML</a>
  </div>`;
}

function reviewMap(run) {
  const map = {};
  (run.reviews || []).forEach((row) => { map[row.item_id] = row; });
  return map;
}

async function loadOverview() {
  const data = await api("/api/overview");
  state.company = data.company;
  companyLine.textContent = `${data.company.name} · ${data.total_runs} saved run${data.total_runs === 1 ? "" : "s"}`;
  const modules = [
    ["leakguard", "LeakGuard", "Find unbilled, under-charged, waived, and uncollected amounts."],
    ["kycguard", "KYCGuard", "Screen applicants and record Approve, Escalate, or Reject."],
    ["amlguard", "AMLGuard", "Work the prioritized alert queue and draft a SAR."],
  ];
  main.innerHTML = `
    <section class="hero">
      <p class="badge live">LIVE WORKSPACE</p>
      <h1>${esc(data.company.name)}</h1>
      <p class="lead">Executive summary across the three engines. Every figure below is read from a saved run computed by the real engine.</p>
      ${data.company.is_sample ? notice(true) : ""}
    </section>
    <section class="grid three">
      <article class="card"><div class="mute">Saved runs</div><div class="metric">${data.total_runs}</div></article>
      <article class="card"><div class="mute">Open items needing review</div><div class="metric">${data.open_total}</div></article>
      <article class="card"><div class="mute">Modules with history</div><div class="metric">${Object.values(data.modules).filter(Boolean).length}</div></article>
    </section>
    <section class="grid three" style="margin-top:16px">
      ${modules.map(([id, title, copy]) => {
        const latest = data.modules[id];
        const open = data.open_items[id] || 0;
        return `<article class="card">
          <h2>${title}</h2>
          <p>${copy}</p>
          <p class="mute">${latest ? `Latest: ${esc(latest.title)}` : "No saved run yet."}</p>
          <p><strong>${open}</strong> open item${open === 1 ? "" : "s"}</p>
          <div class="row-actions">
            <a class="btn" href="/app/${id}">Start a new run</a>
            ${latest ? `<a class="btn secondary" href="/app/${id}?run=${esc(latest.id)}">Open latest</a>` : ""}
          </div>
        </article>`;
      }).join("")}
    </section>
    <section class="card" style="margin-top:16px">
      <h2>Recent runs</h2>
      ${data.recent_runs.length ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Module</th><th>Title</th><th>Source</th></tr></thead><tbody>
        ${data.recent_runs.map((run) => `<tr>
          <td>${esc(run.created_at)}</td>
          <td>${esc(run.module)}</td>
          <td><a href="/app/${esc(run.module)}?run=${esc(run.id)}">${esc(run.title)}</a></td>
          <td>${run.synthetic ? "SYNTHETIC DATA" : esc(run.source)}</td>
        </tr>`).join("")}
      </tbody></table></div>` : `<p class="mute">No runs saved yet. Start with any module.</p>`}
    </section>`;
}

function leakControls() {
  return `<section class="card">
    <h2>New LeakGuard run</h2>
    <p class="mute">The live engine reads agreements, events, charges, and optional settlements or approvers.</p>
    <label for="leak-pack">Industry pack</label>
    <select id="leak-pack">
      <option value="banking">Banking</option>
      <option value="telecom">Telecom billing</option>
      <option value="airports">Airports</option>
      <option value="construction">Construction</option>
    </select>
    <div class="row-actions">
      <button type="button" id="leak-sample">Run synthetic sample</button>
    </div>
    <form id="leak-upload" class="stack">
      <label>Upload CSV tables</label>
      <input type="file" name="agreements" accept=".csv,text/csv">
      <input type="file" name="events" accept=".csv,text/csv">
      <input type="file" name="charges" accept=".csv,text/csv">
      <input type="file" name="settlements" accept=".csv,text/csv">
      <input type="file" name="approvers" accept=".csv,text/csv">
      <button type="submit" class="secondary">Run uploaded files</button>
    </form>
    <p class="error" id="module-error"></p>
  </section>`;
}

function renderLeak(run) {
  const result = run.result;
  const reviews = reviewMap(run);
  const rule = state.filter;
  const findings = (result.findings || []).filter((row) => rule === "ALL" || row.rule_id === rule || row.category === rule);
  const rules = [...new Set((result.findings || []).map((row) => row.rule_id))];
  main.querySelector("#run-panel").innerHTML = `
    ${notice(run.synthetic)}
    <section class="grid three">
      <article class="card"><div class="mute">Recoverable findings</div><div class="metric">${result.total_findings}</div></article>
      <article class="card"><div class="mute">Estimated recoverable loss USD</div><div class="metric">${money(result.total_estimated_loss_usd)}</div></article>
      <article class="card"><div class="mute">Overbilling risk USD</div><div class="metric">${money(result.overbilling_risk.amount_usd)}</div></article>
    </section>
    <p class="mute">Review date ${esc(result.as_of)}. Overbilling is reported separately and is not counted as recoverable leakage.</p>
    ${downloadLinks(run)}
    <div class="filters">
      <button type="button" data-filter="ALL" class="${rule === "ALL" ? "on" : ""}">All</button>
      <button type="button" data-filter="recoverable" class="${rule === "recoverable" ? "on" : ""}">Recoverable</button>
      <button type="button" data-filter="overbilling_risk" class="${rule === "overbilling_risk" ? "on" : ""}">Overbilling risk</button>
      ${rules.map((id) => `<button type="button" data-filter="${esc(id)}" class="${rule === id ? "on" : ""}">${esc(id)}</button>`).join("")}
    </div>
    <div class="table-wrap"><table><thead><tr><th>Finding</th><th>Rule</th><th>Counterparty</th><th>Loss USD</th><th>Record citations</th><th>Review</th></tr></thead><tbody>
      ${findings.map((row) => `<tr>
        <td>${esc(row.id)}</td>
        <td>${esc(row.rule)}</td>
        <td>${esc(row.counterparty)}</td>
        <td>${money(row.estimated_loss_usd)}</td>
        <td>${esc((row.affected_ids || []).join(", "))}</td>
        <td>${reviews[row.id] ? esc(reviews[row.id].decision) : `<button type="button" data-review="${esc(row.id)}" data-decision="REVIEWED">Mark reviewed</button>`}</td>
      </tr>`).join("")}
    </tbody></table></div>`;
}

function kycControls() {
  return `<section class="card">
    <h2>New KYCGuard run</h2>
    <div class="row-actions"><button type="button" id="kyc-sample">Screen synthetic applicants</button></div>
    <form id="kyc-upload">
      <label for="kyc-file">Upload applicant CSV</label>
      <input id="kyc-file" type="file" accept=".csv,text/csv">
      <div class="row-actions"><button type="submit" class="secondary">Screen uploaded batch</button></div>
    </form>
    <form id="kyc-form" class="grid two">
      <div>
        <label>Full name</label><input name="full_name" required>
        <label>Date of birth</label><input name="dob" placeholder="YYYY-MM-DD" required>
        <label>Nationality</label><input name="nationality" placeholder="GHA">
        <label>Country of residence</label><input name="country_of_residence" placeholder="GHA">
        <label>Document number</label><input name="id_number">
      </div>
      <div>
        <label>Issue date</label><input name="id_issue_date" placeholder="YYYY-MM-DD">
        <label>Expiry date</label><input name="id_expiry_date" placeholder="YYYY-MM-DD">
        <label>Phone</label><input name="phone">
        <label>Address</label><input name="address">
        <label>Selfie match (0-1)</label><input name="selfie_match" placeholder="0.90">
        <label>OCR confidence (0-1)</label><input name="doc_ocr_confidence" placeholder="0.92">
      </div>
      <div class="row-actions"><button type="submit">Screen this applicant</button></div>
    </form>
    <p class="error" id="module-error"></p>
  </section>`;
}

function renderKyc(run) {
  const result = run.result;
  const reviews = reviewMap(run);
  const filter = state.filter;
  const rows = (result.results || []).filter((row) => filter === "ALL" || row.decision === filter);
  const selected = (result.results || []).find((row) => row.applicant_id === state.selected) || rows[0];
  main.querySelector("#run-panel").innerHTML = `
    ${notice(run.synthetic)}
    <section class="grid three">
      <article class="card"><div class="mute">Applicants screened</div><div class="metric">${result.count}</div></article>
      <article class="card"><div class="mute">Review</div><div class="metric">${result.counts.REVIEW || 0}</div></article>
      <article class="card"><div class="mute">Reject recommended</div><div class="metric">${result.counts.REJECT_RECOMMENDED || 0}</div></article>
    </section>
    <p class="mute">${esc(result.watch_lists)}. ${esc(result.assumption)}.</p>
    ${downloadLinks(run)}
    <div class="filters">
      ${["ALL", "APPROVE", "REVIEW", "REJECT_RECOMMENDED"].map((id) => `<button type="button" data-filter="${id}" class="${filter === id ? "on" : ""}">${id}</button>`).join("")}
    </div>
    <div class="split">
      <div class="table-wrap"><table><thead><tr><th>Applicant</th><th>Name</th><th>Engine</th><th>Priority</th><th>Analyst</th></tr></thead><tbody>
        ${rows.map((row) => `<tr>
          <td><button type="button" class="secondary" data-select="${esc(row.applicant_id)}">${esc(row.applicant_id)}</button></td>
          <td>${esc(row.full_name)}</td>
          <td class="${esc(row.decision)}">${esc(row.decision)}</td>
          <td>${esc(row.priority)}</td>
          <td>${reviews[row.applicant_id] ? esc(reviews[row.applicant_id].decision) : "Open"}</td>
        </tr>`).join("")}
      </tbody></table></div>
      <aside class="detail">${selected ? kycDetail(selected, reviews[selected.applicant_id]) : "<p>Select an applicant.</p>"}</aside>
    </div>`;
}

function kycDetail(row, review) {
  return `<h3>${esc(row.full_name || row.applicant_id)}</h3>
    <p class="${esc(row.decision)}">${esc(row.decision)} · ${esc(row.next_step)}</p>
    ${(row.findings || []).map((finding) => `<p><strong>${esc(finding.check)}</strong> — ${esc(finding.summary)}</p>`).join("") || "<p>No findings.</p>"}
    ${(row.cleared || []).length ? `<p class="mute">Cleared near-matches: ${row.cleared.map((c) => esc(c.reason)).join("; ")}</p>` : ""}
    ${review ? `<p>Analyst decision: <strong>${esc(review.decision)}</strong></p>` : `
      <div class="row-actions">
        <button type="button" data-review="${esc(row.applicant_id)}" data-decision="APPROVE">Approve</button>
        <button type="button" class="gold" data-review="${esc(row.applicant_id)}" data-decision="ESCALATE">Escalate</button>
        <button type="button" class="secondary" data-review="${esc(row.applicant_id)}" data-decision="REJECT">Reject</button>
      </div>`}`;
}

function amlControls() {
  return `<section class="card">
    <h2>New AMLGuard run</h2>
    <p class="mute">The engine generates alerts from transaction rules, scores them, and applies AUTO_CLEAR, REVIEW, or ESCALATE.</p>
    <div class="row-actions"><button type="button" id="aml-sample">Run synthetic alerts</button></div>
    <form id="aml-upload" class="stack">
      <label>customers.csv</label><input type="file" name="customers" accept=".csv,text/csv">
      <label>transactions.csv</label><input type="file" name="transactions" accept=".csv,text/csv">
      <button type="submit" class="secondary">Run uploaded CSVs</button>
    </form>
    <p class="error" id="module-error"></p>
  </section>`;
}

function networkSvg(network) {
  if (!network || !network.nodes) return "";
  const nodes = network.nodes;
  const cx = 160, cy = 130, r = 88;
  const others = nodes.filter((n) => n.kind !== "subject");
  const pos = { [network.subject]: [cx, cy] };
  others.forEach((node, i) => {
    const a = (Math.PI * 2 * i) / Math.max(1, others.length) - Math.PI / 2;
    pos[node.id] = [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  });
  const lines = (network.edges || []).map((edge) => {
    const a = pos[edge.from], b = pos[edge.to];
    if (!a || !b) return "";
    return `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#9AA8C2" />`;
  }).join("");
  const dots = nodes.map((node) => {
    const p = pos[node.id];
    if (!p) return "";
    const fill = node.kind === "subject" ? "#D4AF37" : node.kind === "confirmed" ? "#8C2F2F" : node.kind === "ring" ? "#16325C" : "#0B1F3A";
    return `<circle cx="${p[0]}" cy="${p[1]}" r="${node.kind === "subject" ? 12 : 8}" fill="${fill}"></circle>
      <text x="${p[0]}" y="${p[1] + (node.kind === "subject" ? 26 : 24)}" text-anchor="middle" font-size="10" fill="#5C6B80">${esc(node.label)}</text>`;
  }).join("");
  return `<svg class="network" viewBox="0 0 320 260" role="img" aria-label="Transfer network around customer ${esc(network.subject)}">${lines}${dots}</svg>`;
}

function renderAml(run) {
  const result = run.result;
  const summary = result.summary || run.summary;
  const reviews = reviewMap(run);
  const filter = state.filter;
  const rows = (result.queue || []).filter((row) => filter === "ALL" || row.action === filter);
  const selected = (result.queue || []).find((row) => String(row.alert_id) === String(state.selected)) || rows[0];
  main.querySelector("#run-panel").innerHTML = `
    ${notice(run.synthetic)}
    <section class="grid three">
      <article class="card"><div class="mute">Alerts</div><div class="metric">${summary.alerts}</div></article>
      <article class="card"><div class="mute">Escalate</div><div class="metric">${summary.escalate}</div></article>
      <article class="card"><div class="mute">Review / auto-clear</div><div class="metric">${summary.review} / ${summary.auto_clear}</div></article>
    </section>
    <p class="mute">${esc(summary.train_note || "")}</p>
    ${downloadLinks(run)}
    <div class="filters">
      ${["ALL", "ESCALATE", "REVIEW", "AUTO_CLEAR"].map((id) => `<button type="button" data-filter="${id}" class="${filter === id ? "on" : ""}">${id}</button>`).join("")}
    </div>
    <div class="split">
      <div class="table-wrap"><table><thead><tr><th>Alert</th><th>Action</th><th>Score</th><th>Rule</th><th>Customer</th><th>Analyst</th></tr></thead><tbody>
        ${rows.slice(0, 250).map((row) => `<tr>
          <td><button type="button" class="secondary" data-select="${esc(row.alert_id)}">${esc(row.alert_id)}</button></td>
          <td class="${esc(row.action)}">${esc(row.action)}</td>
          <td>${Number(row.score).toFixed(3)}</td>
          <td>${esc(row.rule)}</td>
          <td>${esc(row.customer_id)}</td>
          <td>${reviews[String(row.alert_id)] ? esc(reviews[String(row.alert_id)].decision) : (row.action === "AUTO_CLEAR" ? "Cleared" : "Open")}</td>
        </tr>`).join("")}
      </tbody></table></div>
      <aside class="detail">${selected ? amlDetail(run, selected, reviews[String(selected.alert_id)]) : "<p>Select an alert.</p>"}</aside>
    </div>`;
}

function amlDetail(run, row, review) {
  const expl = row.explanation || {};
  return `<h3>Alert ${esc(row.alert_id)}</h3>
    <p class="${esc(row.action)}">${esc(row.action)} · score ${Number(row.score).toFixed(3)}</p>
    <p>${esc(expl.headline || (row.action === "AUTO_CLEAR" ? "Auto-cleared by the AMLGuard policy. Score and action come from the saved engine run." : ""))}</p>
    <p class="mute">Guards: ${esc((row.guards || []).join(", ") || "none")}</p>
    ${(expl.risk_reasons || []).map((reason) => `<p>+ ${esc(reason.text)}</p>`).join("")}
    ${(expl.mitigating_reasons || []).map((reason) => `<p>− ${esc(reason.text)}</p>`).join("")}
    ${networkSvg(row.network) || `<p class="mute">Open a REVIEW or ESCALATE alert to inspect the transfer network.</p>`}
    <p><a href="/api/runs/${esc(run.id)}/sar/${esc(row.alert_id)}">Download DRAFT SAR</a></p>
    ${review ? `<p>Disposition: <strong>${esc(review.decision)}</strong> · ${esc(review.note)}</p>` : `
      <label>Analyst note</label><textarea id="aml-note" rows="3"></textarea>
      <div class="row-actions">
        <button type="button" data-review="${esc(row.alert_id)}" data-decision="CONFIRM">Confirm</button>
        <button type="button" class="secondary" data-review="${esc(row.alert_id)}" data-decision="DISMISS">Dismiss</button>
        <button type="button" class="gold" data-review="${esc(row.alert_id)}" data-decision="ESCALATE_TO_MLRO">Escalate to MLRO</button>
        ${row.action === "AUTO_CLEAR" ? `<button type="button" class="secondary" data-review="${esc(row.alert_id)}" data-decision="REOPEN">Reopen</button>` : ""}
      </div>
      <p class="error" id="detail-error"></p>`}`;
}

async function loadModule(module) {
  const titles = { leakguard: "LeakGuard", kycguard: "KYCGuard", amlguard: "AMLGuard" };
  main.innerHTML = `<section class="hero"><p class="badge live">LIVE MODULE</p><h1>${titles[module]}</h1></section>
    ${module === "leakguard" ? leakControls() : module === "kycguard" ? kycControls() : amlControls()}
    <section id="run-panel" style="margin-top:16px"></section>`;
  bindModule(module);
  const runId = new URLSearchParams(location.search).get("run");
  if (runId) {
    state.run = await api(`/api/runs/${runId}`);
    state.selected = null;
    paintRun(module);
  } else {
    const history = await api(`/api/runs?module=${module}`);
    if (history.runs[0]) {
      state.run = await api(`/api/runs/${history.runs[0].id}`);
      paintRun(module);
    }
  }
}

function paintRun(module) {
  if (!state.run) return;
  if (module === "leakguard") renderLeak(state.run);
  if (module === "kycguard") renderKyc(state.run);
  if (module === "amlguard") renderAml(state.run);
  bindRun(module);
}

function bindRun(module) {
  main.querySelectorAll("[data-filter]").forEach((button) => {
    button.addEventListener("click", () => {
      state.filter = button.dataset.filter;
      paintRun(module);
    });
  });
  main.querySelectorAll("[data-select]").forEach((button) => {
    button.addEventListener("click", () => {
      state.selected = button.dataset.select;
      paintRun(module);
    });
  });
  main.querySelectorAll("[data-review]").forEach((button) => {
    button.addEventListener("click", async () => {
      const noteEl = document.getElementById("aml-note");
      if (module === "amlguard" && button.dataset.decision !== "REOPEN" && !(noteEl && noteEl.value.trim())) {
        const box = document.getElementById("detail-error");
        if (box) box.textContent = "A written note is required for an AML disposition.";
        return;
      }
      try {
        state.run = await api(`/api/runs/${state.run.id}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            item_id: button.dataset.review,
            decision: button.dataset.decision,
            note: noteEl ? noteEl.value : "",
            analyst: state.company ? state.company.name : "Analyst",
          }),
        });
        paintRun(module);
      } catch (err) {
        const box = document.getElementById("detail-error") || document.getElementById("module-error");
        if (box) box.textContent = err.message;
      }
    });
  });
}

function bindModule(module) {
  const error = () => document.getElementById("module-error");
  if (module === "leakguard") {
    document.getElementById("leak-sample").addEventListener("click", async () => {
      error().textContent = "";
      const body = new FormData();
      body.set("sample", "1");
      body.set("pack", document.getElementById("leak-pack").value);
      try {
        state.run = await api("/api/leakguard/run", { method: "POST", body });
        state.filter = "ALL";
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
    document.getElementById("leak-upload").addEventListener("submit", async (event) => {
      event.preventDefault();
      error().textContent = "";
      const body = new FormData(event.target);
      body.set("pack", document.getElementById("leak-pack").value);
      try {
        state.run = await api("/api/leakguard/run", { method: "POST", body });
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
  }
  if (module === "kycguard") {
    document.getElementById("kyc-sample").addEventListener("click", async () => {
      error().textContent = "";
      try {
        state.run = await api("/api/kycguard/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: "sample" }),
        });
        state.filter = "ALL";
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
    document.getElementById("kyc-upload").addEventListener("submit", async (event) => {
      event.preventDefault();
      const file = document.getElementById("kyc-file").files[0];
      if (!file) { error().textContent = "Choose a CSV file."; return; }
      const body = new FormData();
      body.set("file", file);
      try {
        state.run = await api("/api/kycguard/run", { method: "POST", body });
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
    document.getElementById("kyc-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const applicant = Object.fromEntries(new FormData(event.target).entries());
      try {
        state.run = await api("/api/kycguard/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: "form", applicant }),
        });
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
  }
  if (module === "amlguard") {
    document.getElementById("aml-sample").addEventListener("click", async () => {
      error().textContent = "";
      const button = document.getElementById("aml-sample");
      button.disabled = true;
      button.textContent = "Running AMLGuard on synthetic alerts…";
      const body = new FormData();
      body.set("sample", "1");
      try {
        state.run = await api("/api/amlguard/run", { method: "POST", body });
        state.filter = "ALL";
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
      button.disabled = false;
      button.textContent = "Run synthetic alerts";
    });
    document.getElementById("aml-upload").addEventListener("submit", async (event) => {
      event.preventDefault();
      const body = new FormData(event.target);
      try {
        state.run = await api("/api/amlguard/run", { method: "POST", body });
        paintRun(module);
      } catch (err) { error().textContent = err.message; }
    });
  }
}

async function loadHistory() {
  const data = await api("/api/runs");
  main.innerHTML = `<section class="hero"><h1>Run history</h1><p class="lead">Saved runs stay in this company workspace.</p></section>
    <div class="table-wrap"><table><thead><tr><th>When</th><th>Module</th><th>Title</th><th>Source</th></tr></thead><tbody>
    ${data.runs.map((run) => `<tr>
      <td>${esc(run.created_at)}</td><td>${esc(run.module)}</td>
      <td><a href="/app/${esc(run.module)}?run=${esc(run.id)}">${esc(run.title)}</a></td>
      <td>${run.synthetic ? "SYNTHETIC DATA" : esc(run.source)}</td>
    </tr>`).join("") || `<tr><td colspan="4">No saved runs.</td></tr>`}
    </tbody></table></div>`;
}

async function loadMcp() {
  const data = await api("/api/mcp/tools");
  main.innerHTML = `<section class="hero">
      <p class="badge">MCP SERVER</p>
      <h1>Call the engines from an AI agent</h1>
      <p class="lead">GuardSuite speaks Model Context Protocol over stdio. Claude, Cursor, and other MCP clients can start <code>python -m guardsuite.mcp</code> and call the tools below. Detection stays deterministic.</p>
      <p class="notice"><span class="badge">SYNTHETIC DATA</span> Sample numbers reflect synthetic test data, not a live bank or client.</p>
    </section>
    <section class="card">
      <h2>Connect a client</h2>
      <p>Add this server to Claude Desktop, Cursor, or any MCP client:</p>
      <pre class="code">{
  "mcpServers": {
    "guardsuite": {
      "command": "python",
      "args": ["-m", "guardsuite.mcp"]
    }
  }
}</pre>
      <p class="mute">The catalog is also available at <a href="/api/mcp/tools">/api/mcp/tools</a>. Engine calls from the workspace stay behind sign-in and the existing rate limits.</p>
    </section>
    <div class="table-wrap" style="margin-top:16px"><table><thead><tr><th>Tool</th><th>What it does</th></tr></thead><tbody>
      ${data.tools.map((tool) => `<tr><td><code>${esc(tool.name)}</code></td><td>${esc(tool.description)}</td></tr>`).join("")}
    </tbody></table></div>`;
}

async function loadAudit() {
  const data = await api("/api/audit");
  const ok = data.verification.ok;
  main.innerHTML = `<section class="hero"><h1>Audit trail</h1>
    <p class="${ok ? "ok" : "error"}">${ok ? "Hash chain intact." : "Hash chain broken at entry " + esc(data.verification.broken_at)} · ${esc(data.verification.entries)} entries</p></section>
    <div class="table-wrap"><table><thead><tr><th>Seq</th><th>When</th><th>Actor</th><th>Event</th><th>Item</th></tr></thead><tbody>
    ${data.entries.map((row) => `<tr>
      <td>${esc(row.seq)}</td><td>${esc(row.ts)}</td><td>${esc(row.actor)}</td><td>${esc(row.event)}</td><td>${esc(row.item_id || row.run_id || "")}</td>
    </tr>`).join("")}
    </tbody></table></div>`;
}

async function boot() {
  setNav();
  try {
    const me = await api("/api/me");
    state.company = me.company;
    companyLine.textContent = me.company.name;
  } catch (err) {
    return;
  }
  const route = routeName();
  state.filter = "ALL";
  state.selected = null;
  if (route === "overview") await loadOverview();
  else if (["leakguard", "kycguard", "amlguard"].includes(route)) await loadModule(route);
  else if (route === "history") await loadHistory();
  else if (route === "audit") await loadAudit();
  else if (route === "mcp") await loadMcp();
  else await loadOverview();
}

document.getElementById("logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  location.href = "/";
});

window.addEventListener("popstate", boot);
document.getElementById("nav").addEventListener("click", (event) => {
  const link = event.target.closest("a");
  if (!link) return;
  event.preventDefault();
  history.pushState({}, "", link.href);
  boot();
});

boot();
