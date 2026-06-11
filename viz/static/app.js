const state = { macro: null, orders: null, meta: null, planners: [] };

const $ = (sel) => document.querySelector(sel);

async function api(path, { timeoutMs = 300000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res;
  try {
    res = await fetch(path, { signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }

  const ctype = res.headers.get("content-type") || "";
  const text = await res.text();
  if (!ctype.includes("application/json")) {
    if (text.trimStart().startsWith("<!DOCTYPE") || text.trimStart().startsWith("<html")) {
      throw new Error(
        "Server returned HTML instead of JSON. Stop any old server and restart: python -m viz",
      );
    }
    throw new Error(`Expected JSON from ${path}, got ${ctype || "unknown content type"}`);
  }

  const data = JSON.parse(text);
  if (!res.ok) throw new Error(data.error || data.hint || res.statusText);
  return data;
}

function fmtQty(n) {
  if (n == null) return "—";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (Math.abs(n) >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 });
}

function fmtDate(d) {
  if (!d) return "—";
  return String(d).slice(0, 10);
}

function fmtId(v) {
  if (v == null || v === "") return "—";
  const n = Number(v);
  if (!Number.isNaN(n) && Number.isFinite(n) && Math.trunc(n) === n) {
    return String(Math.trunc(n));
  }
  return String(v).replace(/(\.\d*?)0+$/, "$1").replace(/\.0+$/, "");
}

function slipLabel(days) {
  if (days == null) return "—";
  if (days === 0) return "0d";
  return `${days > 0 ? "+" : ""}${days}d`;
}

function renderMeta(recovery) {
  const material = recovery.filter_material;
  $("#meta-scope").textContent = material ? `Part ${material}` : "All parts";
  const truthEl = $("#meta-truth");
  if (recovery?.has_truth_schedule) {
    truthEl.textContent = "Yes";
    truthEl.style.color = "var(--ok)";
    $("#truth-callout").hidden = true;
  } else {
    truthEl.textContent = "SAP proxy";
    truthEl.style.color = "var(--warn)";
    $("#truth-callout").hidden = false;
  }
}

function renderKpis(summary, recovery) {
  $("#kpi-demand").textContent = fmtQty(summary.total_demand_qty);
  $("#kpi-recovered").textContent = fmtQty(summary.total_recovered_qty);
  $("#kpi-shortage").textContent = fmtQty(summary.total_shortage_qty);
  $("#kpi-lines").textContent = (summary.lines_total ?? 0).toLocaleString();
  $("#kpi-ontime-truth").textContent = `${summary.pct_on_time_truth ?? 0}%`;
  const backlog = recovery.backlog_truth_qty;
  $("#kpi-backlog").textContent = fmtQty(backlog?.[backlog.length - 1] ?? 0);
}

function chartScale(seriesList, height = 220) {
  const flat = seriesList.flat().filter((v) => v != null);
  const max = Math.max(...flat, 1);
  return { max, height };
}

function renderGroupedBars(container, months, series, labels, colors) {
  if (!months.length) {
    container.innerHTML = '<div class="hint">No data for selected filters</div>';
    return;
  }
  const { max, height } = chartScale(series);
  const n = months.length;
  const groupW = Math.max(10, Math.min(32, 800 / Math.max(n, 1)));
  const barW = Math.max(3, (groupW - 4) / series.length);
  const width = Math.max(800, n * (groupW + 6) + 48);

  let svg = `<svg viewBox="0 0 ${width} ${height + 40}" class="macro-chart" xmlns="http://www.w3.org/2000/svg">`;
  months.forEach((m, i) => {
    const gx = 40 + i * (groupW + 6);
    series.forEach((s, j) => {
      const v = s[i] || 0;
      const h = (v / max) * (height - 10);
      const x = gx + j * barW;
      const y = height - h;
      svg += `<rect x="${x}" y="${y}" width="${barW}" height="${h}" fill="${colors[j]}" opacity="0.9" />`;
      svg += `<title>${labels[j]} ${m}: ${fmtQty(v)}</title>`;
    });
    if (i % Math.max(1, Math.ceil(n / 14)) === 0 || i === n - 1) {
      svg += `<text x="${gx}" y="${height + 18}" fill="var(--text-dim)" font-size="9">${m}</text>`;
    }
  });
  svg += `<line x1="36" y1="${height}" x2="${width - 8}" y2="${height}" stroke="var(--stroke)" />`;
  svg += `<text x="4" y="12" fill="var(--text-dim)" font-size="9">units</text>`;
  svg += "</svg>";
  container.innerHTML = svg;
}

function renderLineChart(container, months, series, labels, colors) {
  if (!months.length) {
    container.innerHTML = "";
    return;
  }
  const { max, height } = chartScale(series);
  const n = months.length;
  const width = Math.max(720, n * 14 + 48);
  const xStep = (width - 56) / Math.max(n - 1, 1);

  let svg = `<svg viewBox="0 0 ${width} ${height + 40}" class="macro-chart" xmlns="http://www.w3.org/2000/svg">`;
  series.forEach((s, j) => {
    const pts = s.map((v, i) => {
      const x = 40 + i * xStep;
      const y = height - ((v || 0) / max) * (height - 10);
      return `${x},${y}`;
    });
    svg += `<polyline fill="none" stroke="${colors[j]}" stroke-width="2" points="${pts.join(" ")}" />`;
  });
  months.forEach((m, i) => {
    if (i % Math.ceil(n / 12) === 0 || i === n - 1) {
      svg += `<text x="${40 + i * xStep}" y="${height + 18}" fill="var(--text-dim)" font-size="9">${m}</text>`;
    }
  });
  svg += `<line x1="36" y1="${height}" x2="${width - 8}" y2="${height}" stroke="var(--stroke)" />`;
  svg += "</svg>";
  const leg = labels.map((l, j) => `<span style="color:${colors[j]}">${l}</span>`).join(" · ");
  container.innerHTML = svg + `<div class="chart-legend-inline">${leg}</div>`;
}

function renderSlipBars(container, months, slip) {
  if (!months.length) {
    container.innerHTML = "";
    return;
  }
  const max = Math.max(...slip.map(Math.abs), 1);
  const height = 180;
  const n = months.length;
  const barW = Math.max(4, Math.min(18, 640 / Math.max(n, 1)));
  const width = Math.max(720, n * (barW + 3) + 48);

  let svg = `<svg viewBox="0 0 ${width} ${height + 40}" class="macro-chart" xmlns="http://www.w3.org/2000/svg">`;
  const zero = height / 2;
  months.forEach((m, i) => {
    const v = slip[i] || 0;
    const h = (Math.abs(v) / max) * (height / 2 - 8);
    const x = 40 + i * (barW + 3);
    const y = v >= 0 ? zero - h : zero;
    const fill = v >= 0 ? "var(--truth)" : "var(--ok)";
    svg += `<rect x="${x}" y="${y}" width="${barW}" height="${h || 1}" fill="${fill}" />`;
  });
  svg += `<line x1="36" y1="${zero}" x2="${width - 8}" y2="${zero}" stroke="var(--stroke)" />`;
  svg += "</svg>";
  container.innerHTML = svg;
}

function renderMacroTable(recovery) {
  const tbody = $("#macro-table");
  tbody.innerHTML = "";
  recovery.months.forEach((m, i) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${m}</td>
      <td class="num">${fmtQty(recovery.demand_qty[i])}</td>
      <td class="num">${fmtQty(recovery.sap_recovery_qty[i])}</td>
      <td class="num">${fmtQty(recovery.truth_recovery_qty[i])}</td>
      <td class="num">${fmtQty(recovery.slip_qty[i])}</td>
      <td class="num">${fmtQty(recovery.backlog_truth_qty[i])}</td>
    `;
    tbody.appendChild(tr);
  });
}

function renderDetailTable(recovery) {
  const tbody = $("#detail-table");
  const material = recovery.filter_material;
  const total = recovery.detail_total ?? 0;
  const shown = recovery.details?.length ?? 0;

  if (!material) {
    $("#detail-title").textContent = "Requirement detail";
    $("#detail-caption").textContent = "Enter a part number in the sidebar to see requirement lines";
    tbody.innerHTML = `<tr><td colspan="10" class="empty-row">No part selected — filter by material to load lines.</td></tr>`;
    return;
  }

  $("#detail-title").textContent = `Requirement detail — ${material}`;
  $("#detail-caption").textContent =
    total > shown ? `Showing ${shown.toLocaleString()} of ${total.toLocaleString()} lines` : `${total.toLocaleString()} lines`;

  if (!shown) {
    tbody.innerHTML = `<tr><td colspan="10" class="empty-row">No requirement lines found for part ${material}.</td></tr>`;
    return;
  }

  tbody.innerHTML = "";
  recovery.details.forEach((line) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${fmtId(line.order_number)}</td>
      <td>${fmtId(line.reservation)}</td>
      <td>${fmtDate(line.requirements_date)}</td>
      <td class="num">${line.requirement_quantity ?? "—"}</td>
      <td>${fmtDate(line.net_available_date)}</td>
      <td>${fmtDate(line.constrained_available_date)}</td>
      <td class="num">${slipLabel(line.truth_slip_days)}</td>
      <td>${line.line_status || "—"}</td>
      <td>${line.binding_constraint || "—"}</td>
      <td title="${line.replenishment_number || ""}">${truncate(line.replenishment_number, 28)}</td>
    `;
    tbody.appendChild(tr);
  });
}

function truncate(s, n) {
  if (!s) return "—";
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

function renderDashboard(payload) {
  const recovery = payload.recovery;
  const orders = payload.orders;
  const material = recovery.filter_material;

  state.macro = recovery;
  state.orders = orders;

  renderMeta(recovery);
  renderKpis(recovery.summary || {}, recovery);

  $("#chart-title").textContent = material
    ? `Monthly recovery — part ${material}`
    : "Monthly demand vs supply recovery";
  $("#chart-caption").textContent = material
    ? `${(recovery.summary?.lines_total ?? 0).toLocaleString()} requirement lines for this part`
    : "Plant-wide · qty by calendar month";

  renderGroupedBars(
    $("#chart-recovery"),
    recovery.months,
    [recovery.demand_qty, recovery.sap_recovery_qty, recovery.truth_recovery_qty],
    ["Demand", "SAP recovery", "Real recovery"],
    ["var(--need)", "var(--sap)", "var(--truth)"],
  );

  renderDetailTable(recovery);

  renderLineChart(
    $("#chart-cumulative"),
    recovery.months,
    [recovery.cum_demand_qty, recovery.cum_sap_recovery_qty, recovery.cum_truth_recovery_qty],
    ["Cum demand", "Cum SAP", "Cum real"],
    ["var(--need)", "var(--sap)", "var(--truth)"],
  );

  renderLineChart(
    $("#chart-backlog"),
    recovery.months,
    [recovery.backlog_sap_qty, recovery.backlog_truth_qty],
    ["SAP backlog", "Real backlog"],
    ["var(--sap)", "var(--truth)"],
  );

  const ordersPanel = $("#orders-panel");
  if (material || !orders.months?.length) {
    ordersPanel.hidden = true;
    $("#chart-orders").innerHTML = "";
  } else {
    ordersPanel.hidden = false;
    renderGroupedBars(
      $("#chart-orders"),
      orders.months,
      [orders.sap_ctb_orders, orders.truth_ctb_orders],
      ["SAP CTB orders", "Truth CTB orders"],
      ["var(--sap)", "var(--truth)"],
    );
  }

  renderSlipBars($("#chart-slip"), recovery.months, recovery.slip_qty);
  renderMacroTable(recovery);
}

function populatePlanners(planners, start, end) {
  if (planners?.length) state.planners = planners;
  const sel = $("#planner-filter");
  const current = sel.value;
  sel.innerHTML = '<option value="">All planners</option>';
  (state.planners || []).forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p;
    sel.appendChild(opt);
  });
  if (current) sel.value = current;
  if (start && !$("#start-month").value) $("#start-month").value = start;
  if (end && !$("#end-month").value) $("#end-month").value = end;
}

let _loadTimer = null;

function startLoadingMessage(base) {
  const started = Date.now();
  const tick = () => {
    const sec = Math.floor((Date.now() - started) / 1000);
    $("#loading").textContent = `${base} (${sec}s)`;
  };
  tick();
  if (_loadTimer) clearInterval(_loadTimer);
  _loadTimer = setInterval(tick, 1000);
}

function stopLoadingMessage() {
  if (_loadTimer) clearInterval(_loadTimer);
  _loadTimer = null;
}

async function loadMacro({ allowPlantWide = false } = {}) {
  const planner = $("#planner-filter").value;
  const material = $("#material-filter").value.trim();
  const start = $("#start-month").value || null;
  const end = $("#end-month").value || null;

  if (!material && !allowPlantWide) {
    $("#idle-state").hidden = false;
    $("#idle-state").innerHTML =
      "Enter a <strong>part number</strong> and click Apply, or use <strong>Load plant-wide</strong> (~1 min).";
    $("#dashboard").hidden = true;
    return;
  }

  $("#idle-state").hidden = true;
  $("#loading").hidden = false;
  $("#dashboard").hidden = true;

  const params = new URLSearchParams();
  if (planner) params.set("planner", planner);
  if (material) params.set("material", material);
  if (start) params.set("start", start);
  if (end) params.set("end", end);

  const label = material
    ? `Loading part ${material}`
    : "Scanning 3.6M lines for plant-wide recovery — please wait";
  startLoadingMessage(label);

  try {
    const payload = await api(`/api/macro/monthly?${params}`);
    if (!state.planners.length && payload.recovery.planners?.length) {
      state.planners = payload.recovery.planners;
    }
    populatePlanners(state.planners, payload.recovery.month_start, payload.recovery.month_end);
    renderDashboard(payload);
    $("#loading").hidden = true;
    $("#dashboard").hidden = false;
  } finally {
    stopLoadingMessage();
  }
}

async function boot() {
  state.meta = await api("/api/meta");
  $("#apply-btn").addEventListener("click", () => loadMacro().catch(showError));
  $("#load-all-btn").addEventListener("click", () =>
    loadMacro({ allowPlantWide: true }).catch(showError),
  );
  $("#clear-part-btn").addEventListener("click", () => {
    $("#material-filter").value = "";
    $("#dashboard").hidden = true;
    $("#idle-state").hidden = false;
    $("#idle-state").textContent = "Enter a part number (e.g. 81105197) and click Apply.";
  });
  $("#material-filter").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      loadMacro().catch(showError);
    }
  });

  const params = new URLSearchParams(location.search);
  const part = params.get("material") || params.get("part");
  if (part) {
    $("#material-filter").value = part;
    await loadMacro();
  }
}

function showError(err) {
  stopLoadingMessage();
  $("#loading").hidden = false;
  $("#loading").textContent = `Failed: ${err.message}`;
  $("#dashboard").hidden = true;
  $("#idle-state").hidden = true;
}

boot().catch(showError);
