/* NL2SQL Evaluation Dashboard Frontend */

const state = {
  runs: [],
  activeRun: null,
  dataset: [],
  selectedCaseId: null,
};

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  return res.json();
}

async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function fmtPct(v) {
  if (v === null || v === undefined) return "N/A";
  return `${Number(v).toFixed(1)}%`;
}

function fmtNum(v) {
  if (v === null || v === undefined) return "N/A";
  return Number(v).toFixed(2);
}

function barColor(score) {
  if (score >= 85) return "var(--green)";
  if (score >= 60) return "var(--yellow)";
  return "var(--red)";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderBarRow(label, value, suffix = "%") {
  const pct = Math.max(0, Math.min(100, Number(value || 0)));
  return `
    <div class="bar-row">
      <span>${escapeHtml(label)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${pct}%; background:${barColor(pct)}"></div></div>
      <span style="text-align:right;font-weight:600">${Number(value || 0).toFixed(1)}${suffix}</span>
    </div>
  `;
}

async function init() {
  setupTabs();
  setupFilters();
  setupModal();
  setupLiveExecutor();
  setupCompare();

  const [runsResp, dsResp] = await Promise.all([
    apiGet("/api/runs"),
    apiGet("/api/dataset"),
  ]);
  state.runs = runsResp.runs || [];
  state.dataset = dsResp.questions || [];

  populateQuestionPickers();
  populateRunSelectors();

  if (state.runs.length > 0) {
    await loadRun(state.runs[0].run_id);
  }
  await refreshRecentExecutions();
}

function setupTabs() {
  document.querySelectorAll("#mainTabs .tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#mainTabs .tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

function populateQuestionPickers() {
  const sel = document.getElementById("liveQuestionPick");
  sel.innerHTML = `<option value="">-- Custom Natural Language Question --</option>`;
  state.dataset.forEach((q) => {
    const opt = document.createElement("option");
    opt.value = q.question_id;
    opt.textContent = `[${q.question_id}] (${q.difficulty_level}) ${q.natural_language_question}`;
    sel.appendChild(opt);
  });
  sel.addEventListener("change", () => {
    const q = state.dataset.find((x) => x.question_id === sel.value);
    if (q) {
      document.getElementById("liveQuestionInput").value = q.natural_language_question;
    }
  });
}

function populateRunSelectors() {
  const runSel = document.getElementById("runSelector");
  const befSel = document.getElementById("compareBeforeSelect");
  const aftSel = document.getElementById("compareAfterSelect");

  [runSel, befSel, aftSel].forEach((s) => (s.innerHTML = ""));
  state.runs.forEach((r) => {
    const label = `${r.run_name} [${r.model_name} · ${r.prompt_version}] (${fmtNum(r.summary.overall_composite_score)})`;
    [runSel, befSel, aftSel].forEach((s) => {
      const opt = document.createElement("option");
      opt.value = r.run_id;
      opt.textContent = label;
      s.appendChild(opt);
    });
  });

  if (state.runs.length >= 2) {
    befSel.value = state.runs[state.runs.length - 1].run_id;
    aftSel.value = state.runs[0].run_id;
  }

  runSel.onchange = () => loadRun(runSel.value);
  renderRunsHistoryTable();
}

async function loadRun(runId) {
  const run = await apiGet(`/api/runs/${runId}`);
  state.activeRun = run;
  document.getElementById("runSelector").value = runId;
  renderOverview(run);
  renderQuestionsTable();
  renderRetrievalAndFailures(run);
}

function renderOverview(run) {
  const s = run.summary || {};
  const judgeText =
    s.llm_judge_score !== null && s.llm_judge_score !== undefined
      ? fmtNum(s.llm_judge_score)
      : s.llm_judge_enabled
      ? "Unavailable"
      : "Disabled (Optional)";

  const kpis = [
    {
      label: "Overall Composite Score",
      value: s.composite_computable ? fmtNum(s.overall_composite_score) : "Unavailable",
      sub: "Internal diagnostic metric (0-100)",
      color: s.overall_composite_score >= 85 ? "var(--green)" : s.overall_composite_score >= 60 ? "var(--yellow)" : "var(--red)",
    },
    { label: "Execution Accuracy", value: fmtPct(s.execution_accuracy), sub: `${s.passed_cases_count || 0}/${s.total_questions || 0} passed` },
    { label: "Exact Match Accuracy", value: fmtPct(s.exact_match_accuracy), sub: "Normalized SQL exact match" },
    { label: "Intent Alignment", value: fmtNum(s.intent_alignment), sub: "10-dimension weighted mean" },
    { label: "Retrieval Recall@K", value: fmtPct(s.retrieval_recall), sub: "Reranked table recall" },
    { label: "Column Recall@K", value: fmtPct(s.column_recall), sub: "Reranked column recall" },
    { label: "SQL Validity", value: fmtPct(s.sql_validity), sub: "SQLite EXPLAIN syntax check" },
    { label: "Result Correctness", value: fmtNum(s.result_correctness), sub: "Deterministic value & order match" },
    { label: "LLM Judge Score", value: judgeText, sub: "Separate Gemini semantic judge" },
    { label: "Average Latency", value: `${Number(s.average_latency_ms || 0).toFixed(2)} ms`, sub: "Read-only SQLite snapshot" },
    { label: "Failure Rate", value: fmtPct(s.failure_rate), sub: `${s.failed_cases_count || 0} failed cases` },
  ];

  document.getElementById("kpiGrid").innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card">
        <div class="kpi-label">${escapeHtml(k.label)}</div>
        <div class="kpi-value" ${k.color ? `style="color:${k.color}"` : ""}>${escapeHtml(k.value)}</div>
        <div class="kpi-sub">${escapeHtml(k.sub)}</div>
      </div>`
    )
    .join("");

  const comp = s.component_averages || {};
  const w = s.composite_weights || {};
  const compLabels = [
    ["execution_correctness", "Execution Correctness"],
    ["intent_alignment", "Intent Alignment"],
    ["schema_retrieval_quality", "Schema Retrieval"],
    ["sql_structural_correctness", "SQL Structural"],
    ["result_quality", "Result Quality"],
    ["sql_safety", "SQL Safety"],
  ];
  document.getElementById("compositeBreakdown").innerHTML = compLabels
    .map(([k, lbl]) => renderBarRow(`${lbl} (${Math.round((w[k] || 0) * 100)}%)`, comp[k] || 0, ""))
    .join("");

  const diff = s.by_difficulty || {};
  document.getElementById("difficultyBreakdown").innerHTML = ["easy", "medium", "hard"]
    .map((d) => {
      const info = diff[d] || { count: 0, execution_accuracy: 0, intent_alignment: 0 };
      return `
        <div class="mini-box">
          <div style="text-transform:uppercase;font-size:11px;color:var(--muted);font-weight:700">${d} (${info.count})</div>
          <div style="font-size:18px;font-weight:700;margin-top:4px">${fmtPct(info.execution_accuracy)}</div>
          <div class="muted">Intent: ${fmtNum(info.intent_alignment)}</div>
        </div>`;
    })
    .join("");

  const cats = s.by_category || {};
  document.getElementById("categoryBreakdown").innerHTML = Object.entries(cats)
    .map(([cat, info]) => renderBarRow(`${cat} (${info.count})`, info.execution_accuracy, "%"))
    .join("");
}

function renderRunsHistoryTable() {
  const tbody = document.getElementById("runsHistoryBody");
  tbody.innerHTML = state.runs
    .map((r) => {
      const s = r.summary || {};
      return `
        <tr class="clickable" data-run-id="${r.run_id}">
          <td><strong>${escapeHtml(r.run_name)}</strong></td>
          <td>${escapeHtml(r.model_name)}</td>
          <td>${escapeHtml(r.prompt_version)}</td>
          <td><strong>${fmtNum(s.overall_composite_score)}</strong></td>
          <td>${fmtPct(s.execution_accuracy)}</td>
          <td>${fmtPct(s.exact_match_accuracy)}</td>
          <td>${fmtNum(s.intent_alignment)}</td>
          <td>${fmtPct(s.failure_rate)}</td>
          <td>${Number(s.average_latency_ms || 0).toFixed(2)} ms</td>
          <td class="muted">${new Date(r.created_at).toLocaleString()}</td>
        </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr").forEach((tr) => {
    tr.addEventListener("click", () => loadRun(tr.dataset.runId));
  });
}

function setupFilters() {
  ["filterDifficulty", "filterCategory", "filterStatus", "filterSearch"].forEach((id) => {
    document.getElementById(id).addEventListener("input", renderQuestionsTable);
    document.getElementById(id).addEventListener("change", renderQuestionsTable);
  });
}

function renderQuestionsTable() {
  if (!state.activeRun) return;
  const diff = document.getElementById("filterDifficulty").value;
  const cat = document.getElementById("filterCategory").value;
  const status = document.getElementById("filterStatus").value;
  const search = document.getElementById("filterSearch").value.trim().toLowerCase();

  const filtered = (state.activeRun.cases || []).filter((c) => {
    if (diff !== "all" && c.difficulty_level !== diff) return false;
    if (cat !== "all" && c.evaluation_category !== cat) return false;
    const passed = !c.failure_classification.has_failure;
    if (status === "passed" && !passed) return false;
    if (status === "failed" && passed) return false;
    if (
      search &&
      !c.question_id.toLowerCase().includes(search) &&
      !c.natural_language_question.toLowerCase().includes(search)
    ) {
      return false;
    }
    return true;
  });

  document.getElementById("filteredCount").textContent = `Showing ${filtered.length} of ${(state.activeRun.cases || []).length} cases`;

  const tbody = document.getElementById("questionsTableBody");
  tbody.innerHTML = filtered
    .map((c) => {
      const execOk = c.correctness.execution_accuracy;
      const exact = c.correctness.normalized_exact_match;
      const resScore = c.correctness.result_comparison ? c.correctness.result_comparison.result_correctness_score : 0;
      const failCat = c.failure_classification.primary_category;
      const selectedCls = state.selectedCaseId === c.question_id ? "selected" : "";
      return `
        <tr class="clickable ${selectedCls}" data-qid="${c.question_id}">
          <td><strong>${escapeHtml(c.question_id)}</strong></td>
          <td>${escapeHtml(c.natural_language_question)}</td>
          <td><span class="badge badge-blue">${escapeHtml(c.difficulty_level)}</span></td>
          <td>${escapeHtml(c.evaluation_category)}</td>
          <td>${execOk ? '<span class="badge badge-green">PASS</span>' : '<span class="badge badge-red">FAIL</span>'}</td>
          <td>${exact ? "Yes" : "No"}</td>
          <td>${fmtNum(c.intent.overall_score)}</td>
          <td>${fmtNum(resScore)}</td>
          <td>${fmtNum(c.correctness.structural_similarity)}</td>
          <td><strong>${fmtNum(c.composite.composite_score)}</strong></td>
          <td>${failCat ? `<span class="badge badge-yellow">${escapeHtml(failCat)}</span>` : '<span class="muted">None</span>'}</td>
        </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr").forEach((tr) => {
    tr.addEventListener("click", () => {
      const c = filtered.find((x) => x.question_id === tr.dataset.qid);
      if (c) inspectCase(c);
    });
  });
}

function renderResultTable(resObj) {
  if (!resObj || !resObj.columns || resObj.columns.length === 0) {
    return `<div class="muted">${resObj && resObj.error ? escapeHtml(resObj.error) : "No rows returned."}</div>`;
  }
  const head = resObj.columns.map((col) => `<th>${escapeHtml(col)}</th>`).join("");
  const body = (resObj.rows || [])
    .slice(0, 50)
    .map(
      (row) =>
        `<tr>${row.map((cell) => `<td>${cell === null ? '<em class="muted">NULL</em>' : escapeHtml(cell)}</td>`).join("")}</tr>`
    )
    .join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function inspectCase(c) {
  state.selectedCaseId = c.question_id;
  renderQuestionsTable();

  const panel = document.getElementById("caseInspector");
  panel.classList.remove("hidden");
  document.getElementById("inspectorTitle").textContent = `${c.question_id}: ${c.natural_language_question}`;
  document.getElementById("inspectorSubtitle").textContent = `Intent: ${c.expected_intent.summary || ""}`;

  const passed = !c.failure_classification.has_failure;
  const badge = document.getElementById("inspectorBadge");
  badge.className = `badge ${passed ? "badge-green" : "badge-red"}`;
  badge.textContent = passed ? "PASSED" : `FAILED (${c.failure_classification.primary_category})`;

  const compScore = c.composite.computable ? fmtNum(c.composite.composite_score) : "Unavailable";
  const ts = c.correctness.test_suite_accuracy !== null ? fmtPct(c.correctness.test_suite_accuracy) : "N/A";
  document.getElementById("inspectorMeta").innerHTML = `
    <span class="badge badge-blue">Composite: ${compScore}</span>
    <span class="badge badge-blue">Intent: ${fmtNum(c.intent.overall_score)}</span>
    <span class="badge badge-blue">Structural Sim: ${fmtNum(c.correctness.structural_similarity)}</span>
    <span class="badge badge-blue">Test Suite Acc: ${ts}</span>
    <span class="badge badge-blue">Safety: ${fmtNum(c.correctness.safety ? c.correctness.safety.score : 100)}</span>
    <span class="badge badge-blue">Latency: ${Number(c.correctness.generated_latency_ms || 0).toFixed(2)} ms</span>
  `;

  document.getElementById("inspectorGenSql").textContent = c.generated_sql;
  document.getElementById("inspectorRefSql").textContent = c.reference_sql;

  document.getElementById("genResCount").textContent = `(${c.generated_result.row_count || 0} rows)`;
  document.getElementById("refResCount").textContent = `(${c.expected_result.row_count || 0} rows)`;
  document.getElementById("inspectorGenResult").innerHTML = renderResultTable(c.generated_result);
  document.getElementById("inspectorRefResult").innerHTML = renderResultTable(c.expected_result);

  const rc = c.correctness.result_comparison;
  if (rc) {
    document.getElementById("resultDiffNotes").innerHTML = `
      <h3>Deterministic Result Comparison</h3>
      <div>
        Matched Rows: <strong>${rc.matched_rows}</strong> ·
        Missing Rows: <strong>${rc.missing_rows.length}</strong> ·
        Extra Rows: <strong>${rc.extra_rows.length}</strong> ·
        Duplicate Rows: <strong>${rc.duplicate_rows.length}</strong> ·
        NULL Mismatches: <strong>${rc.null_mismatches}</strong> ·
        Order Relevant: <strong>${rc.order_relevant}</strong>
        ${rc.order_relevant ? ` (Order Matched: <strong>${rc.order_matched}</strong>)` : ""}
      </div>
      ${rc.notes.length ? `<ul style="margin:6px 0 0 18px">${rc.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>` : ""}
    `;
  } else {
    document.getElementById("resultDiffNotes").innerHTML = `<h3>Execution Error</h3><div class="badge badge-red">${escapeHtml(c.correctness.syntax_error || "Execution failed")}</div>`;
  }

  // Intent 10 dimensions + checklist
  const dims = c.intent.dimension_scores || {};
  document.getElementById("intentDimBars").innerHTML = Object.entries(dims)
    .map(([k, v]) => renderBarRow(k.replaceAll("_", " "), v, ""))
    .join("");

  const checklist = c.intent.checklist || [];
  document.getElementById("intentChecklist").innerHTML = `
    <div style="font-weight:600;margin-bottom:6px">Requirement Checklist (${checklist.length} checks)</div>
    <div style="max-height:220px;overflow-y:auto">
      <table>
        <thead><tr><th>Requirement</th><th>Status</th><th>Detail</th></tr></thead>
        <tbody>
          ${checklist
            .map((item) => {
              const cls = item.status === "MET" ? "badge-green" : item.status === "MISSING" ? "badge-yellow" : "badge-red";
              return `<tr><td>${escapeHtml(item.requirement)}</td><td><span class="badge ${cls}">${item.status}</span></td><td class="muted">${escapeHtml(item.detail)}</td></tr>`;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  // Retrieval table for this case
  if (c.retrieval && c.retrieval.strategies) {
    const strats = Object.values(c.retrieval.strategies);
    document.getElementById("caseRetrievalTable").innerHTML = `
      <table>
        <thead><tr><th>Strategy</th><th>Tbl R@K</th><th>Col R@K</th><th>MRR</th><th>NDCG@K</th><th>Join Path</th></tr></thead>
        <tbody>
          ${strats
            .map(
              (st) => `<tr>
                <td><strong>${escapeHtml(st.strategy)}</strong></td>
                <td>${fmtPct(st.table_recall_at_k)}</td>
                <td>${fmtPct(st.column_recall_at_k)}</td>
                <td>${fmtNum(st.mrr)}</td>
                <td>${fmtNum(st.ndcg_at_k)}</td>
                <td>${fmtPct(st.join_path_accuracy)}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  // Failure panel
  const fail = c.failure_classification;
  document.getElementById("caseFailurePanel").innerHTML = fail.has_failure
    ? `<div>${fail.categories.map((cat) => `<span class="badge badge-red" style="margin-right:6px">${escapeHtml(cat)}</span>`).join("")}</div>
       <ul style="margin:6px 0 0 18px">${fail.evidence.map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul>`
    : `<span class="badge badge-green">No failure detected</span>`;

  // LLM Judge panel
  const j = c.llm_judge;
  if (!j) {
    document.getElementById("caseJudgePanel").innerHTML = `<div class="muted">LLM-as-a-Judge disabled for this run (enable in Run Modal with GEMINI_API_KEY).</div>`;
  } else {
    document.getElementById("caseJudgePanel").innerHTML = `
      <div>Status: <span class="badge badge-blue">${escapeHtml(j.status)}</span> · Verdict: <strong>${escapeHtml(j.verdict || "N/A")}</strong> · Score: <strong>${j.score ?? "N/A"}</strong></div>
      ${j.same_model_bias_warning ? '<div class="badge badge-yellow" style="margin-top:4px">Same-model warning: judge equals generator</div>' : ""}
      <ul style="margin:6px 0 0 18px">${(j.reasoning || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
    `;
  }

  panel.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderRetrievalAndFailures(run) {
  const s = run.summary || {};
  const rc = s.retrieval_comparison || {};
  const order = ["bm25", "vector", "rrf", "reranked"];
  document.getElementById("retrievalComparisonBody").innerHTML = order
    .filter((k) => rc[k])
    .map((k) => {
      const m = rc[k];
      return `<tr>
        <td><strong>${k.toUpperCase()}</strong></td>
        <td>${fmtPct(m.table_recall_at_k)}</td>
        <td>${fmtPct(m.table_precision_at_k)}</td>
        <td>${fmtPct(m.column_recall_at_k)}</td>
        <td>${fmtPct(m.column_precision_at_k)}</td>
        <td>${fmtNum(m.mrr)}</td>
        <td>${fmtNum(m.ndcg_at_k)}</td>
        <td>${fmtPct(m.join_path_accuracy)}</td>
      </tr>`;
    })
    .join("");

  const fails = s.failure_categories || [];
  document.getElementById("failureDistribution").innerHTML = fails.length
    ? fails
        .map((f) => renderBarRow(`${f.category} (${f.count})`, f.percentage_of_failures, "%"))
        .join("")
    : `<div class="muted">No failures recorded in this run.</div>`;
}

function setupCompare() {
  document.getElementById("runCompareBtn").addEventListener("click", async () => {
    const beforeId = document.getElementById("compareBeforeSelect").value;
    const afterId = document.getElementById("compareAfterSelect").value;
    if (!beforeId || !afterId) return;
    const cmp = await apiGet(`/api/compare?before=${encodeURIComponent(beforeId)}&after=${encodeURIComponent(afterId)}`);
    renderComparison(cmp);
  });
}

function renderComparison(cmp) {
  const deltas = Object.entries(cmp.metric_deltas || {})
    .map(([k, v]) => {
      const d = v.delta;
      const isFailureOrLatency = k === "failure_rate" || k === "average_latency_ms";
      const positiveGood = isFailureOrLatency ? (d !== null && d < 0) : (d !== null && d > 0);
      const color = d === 0 || d === null ? "var(--muted)" : positiveGood ? "var(--green)" : "var(--red)";
      const sign = d !== null && d > 0 ? "+" : "";
      return `
        <div class="kpi-card">
          <div class="kpi-label">${escapeHtml(k.replaceAll("_", " "))}</div>
          <div class="kpi-value" style="color:${color}">${d !== null ? `${sign}${d}` : "N/A"}</div>
          <div class="kpi-sub">Before: ${v.before ?? "N/A"} → After: ${v.after ?? "N/A"}</div>
        </div>`;
    })
    .join("");

  document.getElementById("compareOutput").innerHTML = `
    <div class="card">
      <div class="card-header">
        <h2>${escapeHtml(cmp.before_run.run_name)} → ${escapeHtml(cmp.after_run.run_name)}</h2>
        <span>
          <span class="badge badge-green">Improved: ${cmp.improved_count}</span>
          <span class="badge badge-red">Regressed: ${cmp.regressed_count}</span>
          <span class="badge badge-blue">Unchanged: ${cmp.unchanged_count}</span>
        </span>
      </div>
      <div class="kpi-grid">${deltas}</div>
    </div>
    <div class="two-col">
      <div class="card">
        <h3>Improved Questions (${cmp.improved_count})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Question</th><th>Before → After</th><th>Composite Δ</th></tr></thead>
            <tbody>
              ${cmp.improved_questions
                .map(
                  (q) => `<tr>
                    <td><strong>${q.question_id}</strong></td>
                    <td>${escapeHtml(q.question)}</td>
                    <td>${q.before_exec ? "PASS" : "FAIL"} → <span class="badge badge-green">${q.after_exec ? "PASS" : "FAIL"}</span></td>
                    <td style="color:var(--green)">+${q.delta_composite}</td>
                  </tr>`
                )
                .join("") || '<tr><td colspan="4" class="muted">None</td></tr>'}
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <h3>Regressed Questions (${cmp.regressed_count})</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>Question</th><th>Before → After</th><th>Composite Δ</th></tr></thead>
            <tbody>
              ${cmp.regressed_questions
                .map(
                  (q) => `<tr>
                    <td><strong>${q.question_id}</strong></td>
                    <td>${escapeHtml(q.question)}</td>
                    <td>${q.before_exec ? "PASS" : "FAIL"} → <span class="badge badge-red">${q.after_exec ? "PASS" : "FAIL"}</span></td>
                    <td style="color:var(--red)">${q.delta_composite}</td>
                  </tr>`
                )
                .join("") || '<tr><td colspan="4" class="muted">None</td></tr>'}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;
}

function setupModal() {
  const modal = document.getElementById("runModal");
  document.getElementById("openRunModalBtn").onclick = () => modal.classList.remove("hidden");
  document.getElementById("closeRunModalBtn").onclick = () => modal.classList.add("hidden");
  document.getElementById("startRunBtn").onclick = async () => {
    const status = document.getElementById("runStatusMsg");
    status.textContent = "Running full 42-question evaluation...";
    try {
      const payload = {
        run_name: document.getElementById("modalRunName").value,
        model_name: document.getElementById("modalModelName").value,
        prompt_version: document.getElementById("modalPromptVersion").value,
        retrieval_k: Number(document.getElementById("modalRetrievalK").value),
        float_abs_tol: Number(document.getElementById("modalFloatTol").value),
        enable_llm_judge: document.getElementById("modalEnableJudge").checked,
      };
      const res = await apiPost("/api/runs", payload);
      modal.classList.add("hidden");
      status.textContent = "";
      const runsResp = await apiGet("/api/runs");
      state.runs = runsResp.runs || [];
      populateRunSelectors();
      await loadRun(res.run_id);
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
    }
  };
}

function setupLiveExecutor() {
  document.getElementById("executeLiveBtn").onclick = async () => {
    const qText = document.getElementById("liveQuestionInput").value.trim();
    const sqlText = document.getElementById("liveSqlInput").value.trim();
    const modelName = document.getElementById("liveModelSelect").value;
    const pickedQid = document.getElementById("liveQuestionPick").value || null;
    if (!qText) return;

    const out = document.getElementById("liveExecOutput");
    out.innerHTML = `<div class="muted">Executing query &amp; evaluating...</div>`;
    try {
      const res = await apiPost("/api/nl2sql/execute", {
        natural_language_question: qText,
        generated_sql: sqlText || null,
        model_name: modelName,
        question_id: pickedQid,
      });
      const ev = res.evaluation;
      out.innerHTML = `
        <div class="subcard">
          <h3>Generated SQL (${escapeHtml(res.model_name)})</h3>
          <pre class="code-box">${escapeHtml(res.generated_sql)}</pre>
        </div>
        <div class="subcard">
          <h3>Execution Output (${res.execution.row_count} rows · ${res.execution.latency_ms} ms)</h3>
          ${renderResultTable(res.execution)}
        </div>
        ${
          ev
            ? `<div class="subcard">
                <h3>Automatic Reference Evaluation Saved (Record #${res.saved_evaluation_id})</h3>
                <div>
                  Composite: <strong>${fmtNum(ev.composite.composite_score)}</strong> ·
                  Execution Accuracy: <strong>${ev.correctness.execution_accuracy}</strong> ·
                  Intent Alignment: <strong>${fmtNum(ev.intent.overall_score)}</strong> ·
                  Primary Failure: <strong>${escapeHtml(ev.failure_classification.primary_category || "None")}</strong>
                </div>
              </div>`
            : `<div class="muted">${escapeHtml(res.note || "")}</div>`
        }
      `;
      await refreshRecentExecutions();
    } catch (err) {
      out.innerHTML = `<div class="badge badge-red">${escapeHtml(err.message)}</div>`;
    }
  };
}

async function refreshRecentExecutions() {
  const resp = await apiGet("/api/executions");
  const list = (resp.executions || []).slice(0, 15);
  document.getElementById("recentExecsBody").innerHTML = list
    .map(
      (ex) => `<tr>
        <td>#${ex.id}</td>
        <td>${escapeHtml(ex.question_id || "-")}</td>
        <td>${escapeHtml(ex.natural_language_question)}</td>
        <td>${ex.execution_accuracy === true ? '<span class="badge badge-green">PASS</span>' : ex.execution_accuracy === false ? '<span class="badge badge-red">FAIL</span>' : "-"}</td>
        <td>${fmtNum(ex.composite_score)}</td>
        <td>${escapeHtml(ex.primary_failure_category || "None")}</td>
        <td>${Number(ex.latency_ms || 0).toFixed(2)} ms</td>
      </tr>`
    )
    .join("");
}

init().catch((err) => {
  console.error(err);
  alert(`Dashboard failed to initialize: ${err.message}`);
});
