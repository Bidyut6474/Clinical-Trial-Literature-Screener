const API_BASE_URL = "http://127.0.0.1:8000";
const DEFAULT_SEARCH_SCOPE =
  "metformin cardiovascular outcomes in adults with type 2 diabetes";

const projectGrid = document.querySelector("#project-grid");
const projectSearch = document.querySelector("#project-search");
const emptyState = document.querySelector("#empty-state");
const screeningDialog = document.querySelector("#screening-dialog");
const screeningForm = document.querySelector("#screening-form");
const workflowDialog = document.querySelector("#workflow-dialog");
const workflowDetail = document.querySelector("#workflow-detail");
const workflowDialogTitle = document.querySelector("#workflow-dialog-title");
const studyDialog = document.querySelector("#study-dialog");
const studyDetail = document.querySelector("#study-detail");
const studyDialogTitle = document.querySelector("#study-dialog-title");
const toast = document.querySelector("#toast");
const datasetUploadForm = document.querySelector("#dataset-upload-form");
const datasetFileInput = document.querySelector("#dataset-json");
const datasetFileName = document.querySelector("#dataset-file-name");
const datasetUploadButton = document.querySelector("#dataset-upload-button");
const datasetUploadStatus = document.querySelector("#dataset-upload-status");
const apiConnection = document.querySelector("#api-connection");
const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatSendButton = document.querySelector("#chat-send-button");
const chatMessagesContainer = document.querySelector("#chat-messages");
const chatDatasetBadge = document.querySelector("#chat-dataset-badge");
const chatHelper = document.querySelector("#chat-helper");
const chatClearButton = document.querySelector("#chat-clear-button");
const newChatButton = document.querySelector("#new-chat-button");
const chatSessionList = document.querySelector("#chat-session-list");
const chatAttachButton = document.querySelector("#chat-attach-button");
const chatAttachInput = document.querySelector("#chat-attach-input");
const auditTableBody = document.querySelector("#audit-table-body");
const auditEmptyState = document.querySelector("#audit-empty-state");
const auditSearch = document.querySelector("#audit-search");
const settingsGrid = document.querySelector("#settings-grid");
const settingsRefreshButton = document.querySelector("#settings-refresh-button");
const evalMetricsGrid = document.querySelector("#eval-metrics-grid");
const evalRunsBody = document.querySelector("#eval-runs-body");
const evalRunsEmpty = document.querySelector("#eval-runs-empty");
const evalScenariosBody = document.querySelector("#eval-scenarios-body");
const evalMonitoringPanel = document.querySelector("#eval-monitoring-panel");
const evalScenariosPanel = document.querySelector("#eval-scenarios-panel");

let workflowRuns = [];
let activeFilter = "all";
let activeAuditFilter = "all";
let selectedRunId = null;
let latestSettingsState = null;
let toastTimer;
let listError = "";
let datasetReady = false;
let chatBusy = false;
let nextChatCounter = 2;
let chatSessions = [{ id: "chat-1", title: "New chat", messages: [] }];
let activeChatSessionId = "chat-1";

function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function setApiConnection(connected, message) {
  if (!apiConnection) return;
  apiConnection.dataset.state = connected ? "connected" : "disconnected";
  apiConnection.textContent = message;
}

async function apiRequest(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, options);
  } catch {
    throw new Error("Cannot reach the LitScope API. Start the backend and retry.");
  }

  const rawText = response.status === 204 ? "" : await response.text();
  const contentType = response.headers.get("content-type") || "";
  const result =
    rawText && contentType.includes("application/json")
      ? JSON.parse(rawText)
      : null;
  if (!response.ok) {
    const detail = result && typeof result.detail === "string"
      ? result.detail
      : `Request failed (${response.status}).`;
    throw new Error(detail);
  }
  return result;
}

function jsonOptions(method, body) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

function showToast(message, state = "success") {
  if (window.LitScopeUI?.toast) {
    window.LitScopeUI.toast(message, state);
    return;
  }
  window.clearTimeout(toastTimer);
  toast.textContent = message;
  toast.dataset.state = state;
  toast.classList.add("visible");
  toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 4200);
}

async function confirmDialog(options) {
  if (window.LitScopeUI?.confirm) {
    return window.LitScopeUI.confirm(options);
  }
  return window.confirm(options.description || options.title || "Are you sure?");
}

function runTitle(run) {
  return run.request.title || run.request.question || "Untitled screening";
}

function runStatusLabel(status) {
  const labels = {
    created: "Ready to run",
    retrieval_complete: "Retrieval complete",
    draft_ready: "No eligible evidence",
    approved_for_human_review: "Awaiting human review",
    human_approved: "Approved to send",
    rejected: "Rejected",
    changes_requested: "Revising review",
    revision_required: "Critic requested revision",
    delivery_uncertain: "Delivery uncertain",
    completed: "Email sent",
    failed: "Workflow failed",
  };
  return labels[status] || status.replaceAll("_", " ");
}

function projectFilterState(run) {
  if (["created", "retrieval_complete", "changes_requested"].includes(run.status)) {
    return "in-progress";
  }
  return "ready";
}

function runCounts(run) {
  const decisions = run.eligibility?.decisions || [];
  return {
    records: (run.records || []).length,
    included: decisions.filter((decision) => decision.status === "include").length,
    decided: decisions.length,
  };
}

function projectActionLabel(status) {
  if (status === "created") return "Run screening →";
  if (status === "approved_for_human_review") return "Review & approve →";
  if (status === "human_approved") return "Send email →";
  return "View details →";
}

function createProjectCard(run) {
  const card = createElement("article", "project-card");
  const top = createElement("div", "project-card-top");
  const scopeLabel = [run.request.intervention, run.request.population]
    .filter(Boolean)
    .join(" · ");
  const category = createElement(
    "span",
    "project-category",
    scopeLabel || "Clinical literature",
  );
  const status = createElement(
    "span",
    `project-status${run.status === "completed" ? " ready" : ""}`,
    runStatusLabel(run.status),
  );
  top.append(category, status);

  const title = createElement("h3", "project-title", runTitle(run));
  title.title = runTitle(run);
  const question = createElement(
    "p",
    "project-question",
    run.request.question || run.request.requested_search_scope,
  );
  const counts = runCounts(run);
  const progressRow = createElement("div", "project-progress-row");
  progressRow.append(
    createElement("span", "", "Studies screened"),
    createElement("strong", "", `${counts.decided} / ${counts.records}`),
  );
  const track = createElement("div", "progress-track");
  const fill = createElement("div", "progress-fill");
  fill.style.width = `${counts.records
    ? Math.min(100, Math.round((counts.decided / counts.records) * 100))
    : 0}%`;
  track.append(fill);

  const bottom = createElement("div", "project-card-bottom");
  const meta = createElement("span", "project-meta");
  meta.append(
    createElement("strong", "", counts.records.toLocaleString()),
    document.createTextNode(
      ` studies · ${counts.included.toLocaleString()} included · ${formatDate(run.search_date)}`,
    ),
  );
  const ctaGroup = createElement("div", "project-card-actions");
  const deleteBtn = createElement(
    "button",
    "button button-outline project-delete-btn",
    "Delete",
  );
  deleteBtn.type = "button";
  deleteBtn.setAttribute("aria-label", `Delete screening: ${runTitle(run)}`);
  deleteBtn.setAttribute("data-tooltip", "Delete this screening");
  deleteBtn.addEventListener("click", async (event) => {
    event.stopPropagation();
    const confirmed = await confirmDialog({
      title: "Delete screening?",
      description: `Permanently remove "${runTitle(run)}" and its review history?`,
      confirmLabel: "Delete screening",
      cancelLabel: "Cancel",
      destructive: true,
    });
    if (!confirmed) return;
    deleteBtn.disabled = true;
    try {
      await apiRequest(`/api/v1/screenings/${run.run_id}`, { method: "DELETE" });
      if (selectedRunId === run.run_id && !document.querySelector("#screening-detail-page")?.hidden) {
        navigateToPage("projects");
      }
      await refreshRuns();
      showToast("Screening deleted.");
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Could not delete screening.";
      showToast(message, "error");
      deleteBtn.disabled = false;
    }
  });
  const cta = createElement(
    "span",
    "project-card-cta",
    projectActionLabel(run.status),
  );
  ctaGroup.append(deleteBtn, cta);
  bottom.append(meta, ctaGroup);

  card.append(top, title, question, progressRow, track, bottom);
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.setAttribute("aria-label", `Open screening: ${runTitle(run)}`);
  card.addEventListener("click", () => openRun(run.run_id));
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openRun(run.run_id);
    }
  });
  return card;
}

function renderSnapshotSummary() {
  const summaryEl = document.querySelector("#workspace-summary");
  const chartsEl = document.querySelector("#snapshot-charts");
  const periodEl = document.querySelector("#snapshot-period");
  if (!summaryEl) return;
  const period = periodEl?.value || "month";
  const now = Date.now();
  const filtered = workflowRuns.filter((run) => {
    if (period === "all") return true;
    const ts = new Date(run.search_date).getTime();
    if (Number.isNaN(ts)) return true;
    const maxAgeDays = period === "week" ? 7 : 30;
    return now - ts <= maxAgeDays * 24 * 60 * 60 * 1000;
  });

  let included = 0;
  let excluded = 0;
  let needsReview = 0;
  let retrieved = 0;
  const stageCounts = {
    Ready: 0,
    "In Review": 0,
    Approved: 0,
    Sent: 0,
    Failed: 0,
  };

  filtered.forEach((run) => {
    const decisions = run.eligibility?.decisions || [];
    const counts = runCounts(run);
    retrieved += Number(counts.records) || 0;
    included += decisions.filter((d) => d.status === "include").length;
    excluded += decisions.filter((d) => d.status === "exclude").length;
    needsReview += decisions.filter((d) => d.status === "needs_review").length;
    if (run.status === "approved_for_human_review") stageCounts["In Review"] += 1;
    else if (run.status === "human_approved") stageCounts.Approved += 1;
    else if (run.status === "completed") stageCounts.Sent += 1;
    else if (run.status === "failed" || run.status === "rejected") stageCounts.Failed += 1;
    else stageCounts.Ready += 1;
  });

  const pending = stageCounts["In Review"];
  summaryEl.textContent =
    `${filtered.length} screening${filtered.length === 1 ? "" : "s"} · ` +
    `${pending} awaiting human review · ${retrieved} records retrieved.`;

  if (!chartsEl) return;
  chartsEl.replaceChildren();

  const kpiRow = createElement("div", "snapshot-kpis");
  [
    ["Screenings", filtered.length],
    ["Retrieved", retrieved],
    ["Included", included],
    ["Needs review", needsReview],
    ["Sent", stageCounts.Sent],
  ].forEach(([label, val]) => {
    const box = createElement("div", "snapshot-kpi");
    box.append(createElement("span", "", label), createElement("strong", "", String(val)));
    kpiRow.append(box);
  });

  const totalDecisions = included + excluded + needsReview;
  const outcomeCard = createElement("div", "snapshot-chart-box");
  outcomeCard.append(
    createElement("div", "snapshot-chart-title", "Eligibility breakdown"),
  );
  const segBar = createElement("div", "snapshot-seg-bar");
  if (totalDecisions > 0) {
    [
      ["included", included],
      ["needs-review", needsReview],
      ["excluded", excluded],
    ].forEach(([cls, count]) => {
      if (count <= 0) return;
      const seg = createElement("span", `snapshot-seg ${cls}`);
      seg.style.width = `${(count / totalDecisions) * 100}%`;
      segBar.append(seg);
    });
  } else {
    segBar.append(createElement("span", "snapshot-seg empty"));
  }
  const legend = createElement("div", "snapshot-legend");
  [
    ["included", "Included", included],
    ["needs-review", "Needs review", needsReview],
    ["excluded", "Excluded", excluded],
  ].forEach(([cls, label, count]) => {
    const item = createElement("span", "snapshot-legend-item");
    item.append(
      createElement("i", `snapshot-dot ${cls}`),
      document.createTextNode(`${label} (${count})`),
    );
    legend.append(item);
  });
  outcomeCard.append(segBar, legend);

  const stageCard = createElement("div", "snapshot-chart-box");
  stageCard.append(
    createElement("div", "snapshot-chart-title", "Workflow stage distribution"),
  );
  const maxStage = Math.max(1, ...Object.values(stageCounts));
  const barsWrap = createElement("div", "snapshot-stage-bars");
  Object.entries(stageCounts).forEach(([label, count]) => {
    const col = createElement("div", "snapshot-stage-col");
    const countEl = createElement("span", "snapshot-stage-val", String(count));
    const track = createElement("div", "snapshot-stage-track");
    const fill = createElement("div", "snapshot-stage-fill");
    fill.style.height = `${count === 0 ? 6 : Math.max(14, Math.round((count / maxStage) * 100))}%`;
    if (count === 0) fill.classList.add("zero");
    track.append(fill);
    const lbl = createElement("span", "snapshot-stage-lbl", label);
    col.append(countEl, track, lbl);
    barsWrap.append(col);
  });
  stageCard.append(barsWrap);

  const chartsGrid = createElement("div", "snapshot-charts-grid");
  chartsGrid.append(outcomeCard, stageCard);
  chartsEl.append(kpiRow, chartsGrid);
}

document.querySelector("#snapshot-period")?.addEventListener("change", () => {
  renderSnapshotSummary();
});

function updateDashboardSummary() {
  const counts = workflowRuns.reduce(
    (total, run) => {
      const current = runCounts(run);
      total.records += current.records;
      total.included += current.included;
      return total;
    },
    { records: 0, included: 0 },
  );
  const pendingReviews = workflowRuns.filter(
    (run) => run.status === "approved_for_human_review",
  ).length;

  document.querySelector("#records-screened-count").textContent =
    counts.records.toLocaleString();
  document.querySelector("#hero-records-count").textContent =
    counts.records.toLocaleString();
  document.querySelector("#included-count").textContent =
    counts.included.toLocaleString();
  document.querySelector("#hero-included-count").textContent =
    counts.included.toLocaleString();
  document.querySelector("#pending-review-count").textContent =
    pendingReviews.toLocaleString();
  renderSnapshotSummary();

  const activityList = document.querySelector("#recent-activity-list");
  const recentRuns = [...workflowRuns]
    .sort((left, right) => new Date(right.search_date) - new Date(left.search_date))
    .slice(0, 3);
  activityList.replaceChildren();
  if (!recentRuns.length) {
    activityList.append(
      createElement("p", "activity-empty", "No screening activity yet."),
    );
    return;
  }
  recentRuns.forEach((run) => {
    const item = createElement("div", "activity-item");
    const avatar = createElement("span", "activity-avatar mint", "LS");
    const copy = createElement("p");
    copy.append(
      createElement("strong", "", runStatusLabel(run.status)),
      document.createTextNode(" — "),
      createElement("b", "", runTitle(run)),
      createElement(
        "small",
        "",
        `${runCounts(run).records} records · ${formatDate(run.search_date)}`,
      ),
    );
    const status = createElement("span", "activity-status", run.status);
    item.append(avatar, copy, status);
    activityList.append(item);
  });
}

function renderProjects() {
  const query = projectSearch.value.trim().toLocaleLowerCase();
  const visibleRuns = workflowRuns.filter((run) => {
    const matchesFilter =
      activeFilter === "all" || projectFilterState(run) === activeFilter;
    const matchesQuery =
      `${runTitle(run)} ${run.request.requested_search_scope} ${run.run_id}`
        .toLocaleLowerCase()
        .includes(query);
    return matchesFilter && matchesQuery;
  });

  projectGrid.replaceChildren(...visibleRuns.map(createProjectCard));
  emptyState.hidden = visibleRuns.length > 0;
  emptyState.textContent = listError
    ? `Could not load screenings: ${listError}`
    : workflowRuns.length
      ? "No screenings match your search or filter."
      : "No screenings yet. Start one to run the literature workflow.";
  document.querySelector("#project-count").textContent = workflowRuns.length;
  document.querySelector("#heading-count").textContent = String(
    workflowRuns.length,
  ).padStart(2, "0");
  document.querySelector("#all-count").textContent = workflowRuns.length;
  document.querySelector("#in-progress-count").textContent = workflowRuns.filter(
    (run) => projectFilterState(run) === "in-progress",
  ).length;
  document.querySelector("#ready-count").textContent = workflowRuns.filter(
    (run) => projectFilterState(run) === "ready",
  ).length;
  updateDashboardSummary();
  renderDeliveryHistory();
  renderEvaluationMonitoring();
}

function auditPillTone(status) {
  if (["approved", "sent"].includes(status)) return "success";
  if (["rejected", "failed", "uncertain"].includes(status)) return "danger";
  if (["change_requested", "awaiting_review", "approved_pending_send"].includes(status)) {
    return "warning";
  }
  return "";
}

function buildAuditEntries(runs) {
  const entries = [];
  runs.forEach((run) => {
    const approvals = run.approval_records || [];
    const latestApproval = approvals[approvals.length - 1] || null;
    const deliveries = run.delivery_records || [];

    if (deliveries.length) {
      deliveries.forEach((delivery) => {
        const matchedApproval =
          approvals.find(
            (item) => item.review_version_id === delivery.approved_version_id,
          ) || latestApproval;
        entries.push({
          runId: run.run_id,
          recipient:
            delivery.recipient ||
            matchedApproval?.recipient ||
            run.review_payload?.recipient ||
            run.request.recipient ||
            "—",
          subject:
            delivery.subject ||
            matchedApproval?.subject ||
            run.review_payload?.subject ||
            run.request.subject ||
            runTitle(run),
          approvalStatus: matchedApproval?.decision || "approved",
          deliveryStatus: delivery.status,
          timestamp:
            delivery.sent_at ||
            matchedApproval?.decided_at ||
            run.search_date,
          errorMessage: delivery.error || "—",
        });
      });
      return;
    }

    if (latestApproval) {
      entries.push({
        runId: run.run_id,
        recipient:
          latestApproval.recipient ||
          run.review_payload?.recipient ||
          run.request.recipient ||
          "—",
        subject:
          latestApproval.subject ||
          run.review_payload?.subject ||
          run.request.subject ||
          runTitle(run),
        approvalStatus: latestApproval.decision,
        deliveryStatus:
          run.status === "human_approved" ? "approved_pending_send" : "not_requested",
        timestamp: latestApproval.decided_at || run.search_date,
        errorMessage: "—",
      });
      return;
    }

    entries.push({
      runId: run.run_id,
      recipient: run.review_payload?.recipient || run.request.recipient || "—",
      subject: run.review_payload?.subject || run.request.subject || runTitle(run),
      approvalStatus:
        run.status === "approved_for_human_review" ? "awaiting_review" : "pending",
      deliveryStatus: run.status === "failed" ? "failed" : "not_requested",
      timestamp: run.search_date,
      errorMessage:
        run.status === "failed"
          ? run.warnings?.[0] || "Workflow failed"
          : "—",
    });
  });

  return entries.sort(
    (left, right) => new Date(right.timestamp) - new Date(left.timestamp),
  );
}

function matchesAuditFilter(entry, filter) {
  if (filter === "sent") return entry.deliveryStatus === "sent";
  if (filter === "approved") {
    return (
      entry.approvalStatus === "approved" ||
      entry.deliveryStatus === "approved_pending_send"
    );
  }
  if (filter === "rejected") return entry.approvalStatus === "rejected";
  if (filter === "failed") {
    return ["failed", "uncertain"].includes(entry.deliveryStatus);
  }
  return true;
}

function renderDeliveryHistory() {
  const allEntries = buildAuditEntries(workflowRuns);
  const query = auditSearch.value.trim().toLocaleLowerCase();
  const visibleEntries = allEntries.filter((entry) => {
    if (!matchesAuditFilter(entry, activeAuditFilter)) return false;
    if (!query) return true;
    return `${entry.runId} ${entry.recipient} ${entry.subject} ${entry.errorMessage}`
      .toLocaleLowerCase()
      .includes(query);
  });

  document.querySelector("#audit-count").textContent = allEntries.length;
  document.querySelector("#audit-heading-count").textContent = String(
    allEntries.length,
  ).padStart(2, "0");
  document.querySelector("#audit-all-count").textContent = allEntries.length;
  document.querySelector("#audit-sent-count").textContent = allEntries.filter((e) =>
    matchesAuditFilter(e, "sent"),
  ).length;
  document.querySelector("#audit-approved-count").textContent = allEntries.filter(
    (e) => matchesAuditFilter(e, "approved"),
  ).length;
  document.querySelector("#audit-rejected-count").textContent = allEntries.filter(
    (e) => matchesAuditFilter(e, "rejected"),
  ).length;
  document.querySelector("#audit-failed-count").textContent = allEntries.filter((e) =>
    matchesAuditFilter(e, "failed"),
  ).length;

  auditTableBody.replaceChildren(
    ...visibleEntries.map((entry) => {
      const tr = createElement("tr");

      const idCell = createElement("td", "audit-run-id", entry.runId);
      const recipientCell = createElement("td", "", entry.recipient);
      const subjectCell = createElement("td", "audit-subject", entry.subject);
      subjectCell.title = entry.subject;

      const approvalCell = createElement("td");
      approvalCell.append(
        createElement(
          "span",
          `audit-pill ${auditPillTone(entry.approvalStatus)}`.trim(),
          entry.approvalStatus.replaceAll("_", " "),
        ),
      );

      const deliveryCell = createElement("td");
      deliveryCell.append(
        createElement(
          "span",
          `audit-pill ${auditPillTone(entry.deliveryStatus)}`.trim(),
          entry.deliveryStatus.replaceAll("_", " "),
        ),
      );

      const timeCell = createElement("td", "", formatDate(entry.timestamp));
      const errorCell = createElement(
        "td",
        entry.errorMessage !== "—" ? "audit-error-text" : "",
        entry.errorMessage,
      );

      const actionCell = createElement("td");
      const viewButton = createElement(
        "button",
        "button button-outline audit-view-button",
        "View details",
      );
      viewButton.type = "button";
      viewButton.addEventListener("click", () => openRun(entry.runId));
      actionCell.append(viewButton);

      tr.append(
        idCell,
        recipientCell,
        subjectCell,
        approvalCell,
        deliveryCell,
        timeCell,
        errorCell,
        actionCell,
      );
      return tr;
    }),
  );

  auditEmptyState.hidden = visibleEntries.length > 0;
  auditEmptyState.textContent = allEntries.length
    ? "No approval or delivery records match your filter."
    : "No screening runs or delivery records yet.";
}

function renderReportsPage() {
  const tbody = document.querySelector("#reports-table-body");
  const emptyState = document.querySelector("#reports-empty-state");
  if (!tbody || !emptyState) return;

  const reportRuns = workflowRuns.filter(
    (run) => Boolean(run.review_payload || run.draft),
  );
  tbody.replaceChildren(
    ...reportRuns.map((run) => {
      const tr = document.createElement("tr");
      const source = run.review_payload || run.draft;
      const titleCell = createElement("td", "audit-subject", runTitle(run));
      const statusCell = document.createElement("td");
      statusCell.append(
        createElement(
          "span",
          `audit-pill ${
            run.status === "completed" || run.status === "human_approved"
              ? "success"
              : run.status === "rejected" || run.status === "failed"
                ? "danger"
                : "warning"
          }`,
          runStatusLabel(run.status),
        ),
      );
      const evidenceCell = createElement(
        "td",
        "",
        `${source?.evidence?.length || 0} cited`,
      );
      const criticCell = createElement(
        "td",
        "",
        run.critic?.approved ? "Approved" : run.critic ? "Revision required" : "—",
      );
      const dateCell = createElement("td", "", formatDate(run.search_date));
      const actionsCell = createElement("td", "reports-actions-cell");
      const viewBtn = createElement(
        "button",
        "button button-outline audit-view-button",
        "View",
      );
      viewBtn.type = "button";
      viewBtn.addEventListener("click", () => openRun(run.run_id));
      const exportBtn = createElement(
        "button",
        "button button-outline audit-view-button",
        "Export .md",
      );
      exportBtn.type = "button";
      exportBtn.setAttribute("data-tooltip", "Download Markdown report");
      exportBtn.addEventListener("click", () => exportSynthesisReport(run));
      actionsCell.append(viewBtn, exportBtn);

      tr.append(
        titleCell,
        statusCell,
        evidenceCell,
        criticCell,
        dateCell,
        actionsCell,
      );
      return tr;
    }),
  );

  emptyState.hidden = reportRuns.length > 0;
}

async function refreshRuns() {
  const runs = await apiRequest("/api/v1/screenings");
  if (!Array.isArray(runs)) {
    throw new Error("The API returned an invalid screening list.");
  }
  workflowRuns = runs;
  listError = "";
  renderProjects();
  renderReportsPage();
  return runs;
}

function formatDate(value) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Date unavailable"
    : date.toLocaleString();
}

function appendSection(parent, title, content) {
  const section = createElement("section", "workflow-section");
  section.append(createElement("h3", "", title));
  if (typeof content === "string") {
    section.append(createElement("p", "workflow-copy", content));
  } else {
    section.append(content);
  }
  parent.append(section);
  return section;
}

function appendList(parent, items, className = "workflow-list") {
  const list = createElement("ul", className);
  items.forEach((item) => list.append(createElement("li", "", item)));
  parent.append(list);
  return list;
}

function renderEvidence(parent, payload) {
  if (!payload.evidence?.length) {
    appendSection(parent, "Evidence", "No eligible evidence rows were produced.");
    return;
  }
  const section = createElement("section", "workflow-section");
  section.append(createElement("h3", "", `Evidence (${payload.evidence.length})`));
  payload.evidence.forEach((row) => {
    const article = createElement("article", "evidence-card");
    const heading = createElement(
      "h4",
      "",
      `${row.record_id} · ${row.source_type === "synthetic" ? "Synthetic test data" : "Live evidence"}`,
    );
    article.append(heading);
    if (row.source_type === "synthetic") {
      article.append(
        createElement(
          "p",
          "synthetic-warning",
          "Fictional test data, not medical evidence.",
        ),
      );
    }
    article.append(
      createElement("p", "", row.findings),
      createElement(
        "p",
        "evidence-metadata",
        [
          row.study_design,
          row.publication_year,
          row.population,
          row.intervention,
          row.comparator && `Comparator: ${row.comparator}`,
          row.outcome,
          row.sample_size && `N=${row.sample_size}`,
        ]
          .filter(Boolean)
          .join(" · "),
      ),
      createElement("p", "evidence-citation", row.citation),
    );
    if (typeof row.url === "string" && /^https?:\/\//i.test(row.url)) {
      const link = createElement("a", "evidence-link", "Open source");
      link.href = row.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      article.append(link);
    }
    section.append(article);
  });
  parent.append(section);
}

function formatReviewEmailBody(review) {
  const lines = [
    "Clinical literature review",
    "",
    "Summary",
    review.summary || "",
    "",
  ];

  [
    ["synthetic", "Synthetic evidence", review.synthetic_summary],
    ["live", "Live PubMed evidence", review.live_summary],
  ].forEach(([sourceType, title, sourceSummary]) => {
    if (sourceSummary) {
      lines.push(title, sourceSummary, "");
    }
    const sourceRows = (review.evidence || []).filter(
      (row) => row.source_type === sourceType,
    );
    if (sourceRows.length) {
      lines.push(`${title} - evidence`);
      sourceRows.forEach((row) => {
        lines.push(
          `Record: ${row.record_id}`,
          `Publication year: ${row.publication_year ?? "Not reported"}`,
          `Study design: ${row.study_design}`,
          `Population: ${row.population}`,
          `Intervention: ${row.intervention}`,
          `Comparator: ${row.comparator || "Not reported"}`,
          `Outcome: ${row.outcome}`,
          `Sample size: ${row.sample_size ?? "Not reported"}`,
          `Findings: ${row.findings}`,
          `Citation: ${row.citation}`,
          `Source URL: ${row.url || "Not provided"}`,
          "",
        );
      });
    }
  });

  if (review.limitations?.length) {
    lines.push("Limitations", ...review.limitations.map((item) => `- ${item}`), "");
  }
  if (review.search_date) {
    lines.push(`Search date: ${review.search_date}`);
  }
  if (review.recent_period) {
    lines.push(`Recent window: ${review.recent_period}`);
  }
  lines.push(`Critic status: ${review.critic_status}`);
  if (review.warnings?.length) {
    lines.push("Warnings", ...review.warnings.map((item) => `- ${item}`));
  }

  return lines.join("\n");
}

function exportSynthesisReport(run) {
  const source = run.review_payload || run.draft;
  if (!source) return;

  const lines = [
    `# ${runTitle(run)}`,
    "",
    `- **Run ID:** ${run.run_id}`,
    `- **Status:** ${runStatusLabel(run.status)}`,
    `- **Question:** ${run.request.question}`,
    `- **Search Scope:** ${run.request.requested_search_scope}`,
    `- **Search Date:** ${formatDate(run.search_date)}`,
    "",
    "## Summary",
    source.summary || "",
    "",
  ];

  if (source.live_summary) {
    lines.push("## Live PubMed Evidence", source.live_summary, "");
  }
  if (source.synthetic_summary) {
    lines.push(
      "## Synthetic Evidence (Test Data)",
      `${source.synthetic_summary} (Fictional test data, not medical evidence.)`,
      "",
    );
  }

  const evidence = source.evidence || [];
  if (evidence.length) {
    lines.push(
      "## Included Evidence",
      "| Record ID | Source | Year | Design | Population | Intervention | Outcome | Sample Size | Citation |",
      "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
      ...evidence.map(
        (row) =>
          `| ${row.record_id} | ${row.source_type} | ${row.publication_year ?? "—"} | ${row.study_design} | ${row.population} | ${row.intervention} | ${row.outcome} | ${row.sample_size ?? "—"} | ${row.citation} |`,
      ),
      "",
    );
  }

  if (source.limitations?.length) {
    lines.push("## Limitations", ...source.limitations.map((item) => `- ${item}`), "");
  }
  const warnings = source.warnings || run.warnings || [];
  if (warnings.length) {
    lines.push("## Warnings", ...warnings.map((item) => `- ${item}`), "");
  }

  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `litscope-report-${run.run_id}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  showToast("Research report exported.");
}

function buildEmailPreviewCard(payload, run) {
  const card = createElement("div", "email-preview-card");
  const meta = createElement("div", "email-preview-meta");

  const toRow = createElement("div", "email-preview-row");
  const toVal = createElement(
    "strong",
    "",
    payload.recipient || "Not set (required before sending)",
  );
  toVal.id = "email-preview-recipient";
  toRow.append(createElement("span", "", "To"), toVal);

  const subjectRow = createElement("div", "email-preview-row");
  const subjectVal = createElement("strong", "", payload.subject || "—");
  subjectVal.id = "email-preview-subject";
  subjectRow.append(createElement("span", "", "Subject"), subjectVal);

  const statusRow = createElement("div", "email-preview-row");
  statusRow.append(
    createElement("span", "", "Approval status"),
    createElement(
      "span",
      `audit-pill ${
        run.status === "human_approved" || run.status === "completed"
          ? "success"
          : run.status === "rejected"
            ? "danger"
            : "warning"
      }`,
      runStatusLabel(run.status),
    ),
  );

  meta.append(toRow, subjectRow, statusRow);
  const body = createElement("pre", "email-preview-body", formatReviewEmailBody(payload));
  card.append(meta, body);
  return card;
}

function renderDecisionControls(parent, run, payload) {
  if (run.status !== "approved_for_human_review") return;

  const editForm = createElement("form", "workflow-edit-form");
  editForm.append(createElement("h3", "", "Review email details"));
  const recipientLabel = createElement("label", "field-label", "Recipient");
  const recipientInput = createElement("input", "form-input");
  recipientInput.type = "email";
  recipientInput.maxLength = 254;
  recipientInput.value = payload.recipient || "";
  recipientLabel.append(recipientInput);
  const subjectLabel = createElement("label", "field-label", "Subject");
  const subjectInput = createElement("input", "form-input");
  subjectInput.maxLength = 200;
  subjectInput.value = payload.subject || "";
  subjectLabel.append(subjectInput);
  const saveButton = createElement("button", "button button-outline", "Save email details");
  saveButton.type = "submit";
  recipientInput.addEventListener("input", () => {
    const target = document.querySelector("#email-preview-recipient");
    if (target) target.textContent = recipientInput.value.trim() || "Not set (required before sending)";
  });
  subjectInput.addEventListener("input", () => {
    const target = document.querySelector("#email-preview-subject");
    if (target) target.textContent = subjectInput.value.trim() || payload.subject || "—";
  });
  editForm.append(recipientLabel, subjectLabel, saveButton);
  editForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    await performWorkflowAction(
      () =>
        apiRequest(
          `/api/v1/screenings/${run.run_id}/review`,
          jsonOptions("PATCH", {
            recipient: recipientInput.value.trim() || null,
            subject: subjectInput.value.trim() || null,
          }),
        ),
      "Review details saved as a new version. Approve that version before sending.",
    );
  });
  parent.append(editForm);

  const decisionForm = createElement("div", "workflow-decisions");
  decisionForm.append(createElement("h3", "", "Human decision"));
  const commentsLabel = createElement("label", "field-label", "Comments");
  const comments = createElement("textarea", "form-input form-textarea");
  comments.maxLength = 1000;
  comments.placeholder = "Required when requesting changes";
  commentsLabel.append(comments);
  decisionForm.append(commentsLabel);

  [
    ["approve", "Approve"],
    ["reject", "Reject"],
    ["request_changes", "Request changes"],
  ].forEach(([decision, label]) => {
    const button = createElement(
      "button",
      decision === "approve" ? "button button-primary" : "button button-outline",
      label,
    );
    button.type = "button";
    button.addEventListener("click", async () => {
      const note = comments.value.trim();
      if (decision === "request_changes" && !note) {
        comments.setCustomValidity("Add specific comments before requesting changes.");
        comments.reportValidity();
        return;
      }
      comments.setCustomValidity("");
      await performWorkflowAction(
        () =>
          apiRequest(
            `/api/v1/screenings/${run.run_id}/decision`,
            jsonOptions("POST", {
              version_id: payload.version_id,
              payload_hash: payload.payload_hash,
              decision,
              comments: note || null,
            }),
          ),
        decision === "request_changes"
          ? "Fix and retry complete. A revised review version is ready."
          : decision === "approve"
            ? "Review approved."
            : "Review rejected.",
        decision === "request_changes"
          ? {
              liveMode: "retry",
              pendingTitle: "Fix and retry in progress",
              pendingDetail:
                "Summarizer is revising the draft from your comments and Critic is re-verifying it.",
              pendingSteps: [
                "Human comments",
                "Summarizer revising",
                "Critic verifying",
                "New review version",
              ],
            }
          : {},
      );
    });
    decisionForm.append(button);
  });
  parent.append(decisionForm);
}

function renderRunDetails(run) {
  workflowDetail.replaceChildren();
  workflowDialogTitle.textContent = runTitle(run);
  const overview = createElement("div", "workflow-overview");
  overview.append(
    createElement("span", "project-status", runStatusLabel(run.status)),
    createElement("p", "workflow-copy", `Run ID: ${run.run_id}`),
    createElement("p", "workflow-copy", run.request.question),
    createElement(
      "p",
      "workflow-copy",
      `Requested search scope: ${run.request.requested_search_scope}`,
    ),
  );
  workflowDetail.append(overview);

  if (run.status === "created") {
    const executeButton = createElement(
      "button",
      "button button-primary workflow-primary-action",
      "Run screening workflow",
    );
    executeButton.addEventListener("click", async () => {
      await performWorkflowAction(
        () => apiRequest(`/api/v1/screenings/${run.run_id}/execute`, { method: "POST" }),
        "Screening workflow finished.",
        {
          liveMode: "execute",
          pendingTitle: "Running multi-agent screening workflow…",
          pendingDetail:
            "Search, Eligibility, Summarizer, and Critic agents are processing this request.",
          pendingSteps: [
            "Search Agent",
            "Eligibility Agent",
            "Summarizer Agent",
            "Critic Agent",
          ],
        },
      );
    });
    workflowDetail.append(executeButton);
  }

  const agentSection = appendSection(
    workflowDetail,
    "Agent workflow / live run",
    buildAgentWorkflowPanel(run),
  );
  agentSection.id = "agent-workflow-section";

  if (run.retrieval?.source_statuses?.length) {
    const sources = createElement("div", "source-status-grid");
    run.retrieval.source_statuses.forEach((source) => {
      const sourceName = source.source_type === "live" ? "PubMed" : "Uploaded Clinical Abstracts";
      const sourceCard = createElement("div", "source-status-card");
      sourceCard.append(
        createElement("strong", "", sourceName),
        createElement(
          "span",
          "",
          `${source.status} · ${source.result_count} records` +
            (source.error_type ? ` · ${source.error_type}` : ""),
        ),
      );
      sources.append(sourceCard);
    });
    appendSection(workflowDetail, "Retrieval sources", sources);
  }

  if ((run.records || []).length || (run.eligibility?.decisions || []).length) {
    appendSection(
      workflowDetail,
      "Study screening results",
      buildStudyScreeningSection(run),
    );
  } else {
    appendSection(
      workflowDetail,
      "Study screening results",
      "No records retrieved yet. Run the screening workflow to inspect studies.",
    );
  }

  if (run.critic) {
    const criticItems = [
      ...(run.critic.unsupported_claims || []).map(
        (item) => `Unsupported claim: ${item}`,
      ),
      ...(run.critic.corrections || []).map((item) => `Correction: ${item}`),
      ...(run.critic.issues || []),
      ...(run.critic.unresolved_issues || []),
      ...(run.critic.revision_instructions || []),
    ];
    appendSection(
      workflowDetail,
      `Critic: ${run.critic.approved ? "approved" : "revision required"}`,
      criticItems.length
        ? appendList(createElement("div"), criticItems)
        : "No unresolved critic issues.",
    );
  }

  const changeRequests = (run.approval_records || []).filter(
    (record) => record.decision === "change_requested",
  );
  if (
    run.revision_count > 0 ||
    changeRequests.length > 0 ||
    run.status === "changes_requested" ||
    run.status === "revision_required"
  ) {
    const retryBox = createElement("div", "retry-progress-card");
    const steps = createElement("div", "retry-steps");
    const stepLabels = [
      ["Summarizer revised", run.revision_count > 0 || Boolean(run.draft)],
      [
        `Critic ${run.critic?.approved ? "approved" : "checked"}`,
        Boolean(run.critic?.approved),
      ],
      [
        `Review v${run.review_payload?.version_id || "—"}`,
        Boolean(run.review_payload),
      ],
    ];
    stepLabels.forEach(([label, done]) => {
      steps.append(
        createElement(
          "span",
          `retry-step ${done ? "done" : "pending"}`,
          `${done ? "✓ " : ""}${label}`,
        ),
      );
    });
    retryBox.append(
      createElement(
        "p",
        "retry-summary",
        `Revision ${run.revision_count || 0} · ${
          run.critic?.approved
            ? "Critic approved the revised draft for human review."
            : "Waiting on revision or critic approval."
        }`,
      ),
      steps,
    );
    if (changeRequests.length) {
      const latest = changeRequests[changeRequests.length - 1];
      if (latest.comments) {
        retryBox.append(
          createElement(
            "p",
            "evidence-metadata",
            `Latest requested change: "${latest.comments}"`,
          ),
        );
      }
    }
    appendSection(workflowDetail, "Fix and retry status", retryBox);
  }

  if (run.review_payload) {
    const payload = run.review_payload;
    appendSection(workflowDetail, "Evidence summary", payload.summary);
    if (payload.live_summary) {
      appendSection(workflowDetail, "Live evidence summary", payload.live_summary);
    }
    if (payload.synthetic_summary) {
      appendSection(
        workflowDetail,
        "Synthetic evidence summary",
        `${payload.synthetic_summary} Synthetic records are fictional test data, not medical evidence.`,
      );
    }
    if (payload.limitations?.length) {
      appendSection(
        workflowDetail,
        "Limitations",
        appendList(createElement("div"), payload.limitations),
      );
    }
    if (payload.warnings?.length) {
      appendSection(
        workflowDetail,
        "Workflow warnings",
        appendList(createElement("div"), payload.warnings),
      );
    }
    renderEvidence(workflowDetail, payload);
    const exportWrap = createElement("div", "workflow-export-actions");
    const exportButton = createElement(
      "button",
      "button button-outline",
      "Export report (.md)",
    );
    exportButton.type = "button";
    exportButton.addEventListener("click", () => exportSynthesisReport(run));
    exportWrap.append(exportButton);
    workflowDetail.append(exportWrap);

    appendSection(
      workflowDetail,
      "Review version",
      `Version ${payload.version_id} · SHA-256 ${payload.payload_hash}`,
    );
    appendSection(
      workflowDetail,
      "Email preview",
      buildEmailPreviewCard(payload, run),
    );
    renderDecisionControls(workflowDetail, run, payload);
  } else if (run.draft?.summary) {
    appendSection(workflowDetail, "Draft summary", run.draft.summary);
    const exportWrap = createElement("div", "workflow-export-actions");
    const exportButton = createElement(
      "button",
      "button button-outline",
      "Export report (.md)",
    );
    exportButton.type = "button";
    exportButton.addEventListener("click", () => exportSynthesisReport(run));
    exportWrap.append(exportButton);
    workflowDetail.append(exportWrap);
  }

  if (run.eligibility?.decisions?.length) {
    const buildEligibilityRow = (decision, { leftOut = false } = {}) => {
      const row = createElement(
        "article",
        leftOut ? "eligibility-row left-out-row" : "eligibility-row",
      );
      const header = createElement("div", "eligibility-row-head");
      header.append(createElement("strong", "", decision.record_id));
      const badge = createElement(
        "span",
        `eligibility-badge ${leftOut ? "left-out" : decision.status}`.trim(),
        leftOut ? "Left out" : decision.status.replaceAll("_", " "),
      );
      header.append(badge);
      row.append(
        header,
        createElement(
          "p",
          leftOut ? "left-out-reason" : "",
          leftOut ? `Reason: ${decision.applied_rule}` : decision.applied_rule,
        ),
      );
      if (decision.supporting_quote) {
        row.append(
          createElement(
            "blockquote",
            "eligibility-quote",
            decision.supporting_quote,
          ),
        );
      }
      if (decision.missing_detail) {
        row.append(
          createElement(
            "p",
            "evidence-metadata",
            `Missing detail: ${decision.missing_detail}`,
          ),
        );
      }
      return row;
    };

    const keptDecisions = run.eligibility.decisions.filter(
      (decision) => decision.status !== "exclude",
    );
    const leftOutDecisions = run.eligibility.decisions.filter(
      (decision) => decision.status === "exclude",
    );

    if (keptDecisions.length) {
      const decisions = createElement("div", "eligibility-list");
      keptDecisions.forEach((decision) =>
        decisions.append(buildEligibilityRow(decision)),
      );
      appendSection(
        workflowDetail,
        `Eligibility decisions (${keptDecisions.length})`,
        decisions,
      );
    }

    const leftOutPanel = createElement("div", "left-out-panel");
    if (leftOutDecisions.length) {
      leftOutPanel.append(
        createElement(
          "p",
          "left-out-intro",
          "Excluded during screening — each record's exclusion reason and supporting quote are shown below.",
        ),
      );
      leftOutDecisions.forEach((decision) =>
        leftOutPanel.append(buildEligibilityRow(decision, { leftOut: true })),
      );
    } else {
      leftOutPanel.append(
        createElement("p", "left-out-intro", "No records were left out."),
      );
    }
    appendSection(
      workflowDetail,
      `Left out — Reason (${leftOutDecisions.length})`,
      leftOutPanel,
    );
  }

  if (run.warnings?.length && !run.review_payload?.warnings?.length) {
    appendSection(
      workflowDetail,
      "Workflow warnings",
      appendList(createElement("div"), run.warnings),
    );
  }

  if (run.delivery_records?.length) {
    const deliveries = createElement("div", "delivery-list");
    run.delivery_records.forEach((delivery) => {
      deliveries.append(
        createElement(
          "p",
          "",
          `${delivery.status} · ${delivery.recipient || "No recipient"} · ` +
            `${delivery.error || delivery.message_id || "No additional details"}`,
        ),
      );
    });
    appendSection(workflowDetail, "Email delivery", deliveries);
  }

  if (
    run.status === "human_approved" ||
    run.status === "delivery_uncertain" ||
    (run.status === "completed" && run.delivery_records?.some((item) => item.status !== "sent"))
  ) {
    const sendButton = createElement(
      "button",
      "button button-primary workflow-primary-action",
      "Send approved review by email",
    );
    sendButton.addEventListener("click", async () => {
      const confirmed = await confirmDialog({
        title: "Send approved review?",
        description:
          "This will send the exact currently approved review to its approved recipient via Gmail.",
        confirmLabel: "Send email",
        cancelLabel: "Cancel",
        destructive: false,
      });
      if (!confirmed) {
        return;
      }
      await performWorkflowAction(
        () => apiRequest(`/api/v1/screenings/${run.run_id}/send`, { method: "POST" }),
        "Email delivery request completed. Check the delivery record below.",
      );
    });
    workflowDetail.append(sendButton);
  }
}

function buildStudyRows(run) {
  const records = run.records || [];
  const decisions = run.eligibility?.decisions || [];
  const evidence =
    run.review_payload?.evidence || run.draft?.evidence || [];

  const recordById = new Map(records.map((item) => [item.source_id, item]));
  const decisionById = new Map(decisions.map((item) => [item.record_id, item]));
  const evidenceById = new Map(evidence.map((item) => [item.record_id, item]));

  const allIds = [];
  const seen = new Set();
  records.forEach((item) => {
    if (!seen.has(item.source_id)) {
      seen.add(item.source_id);
      allIds.push(item.source_id);
    }
  });
  decisions.forEach((item) => {
    if (!seen.has(item.record_id)) {
      seen.add(item.record_id);
      allIds.push(item.record_id);
    }
  });

  return allIds.map((id) => {
    const rec = recordById.get(id);
    const dec = decisionById.get(id);
    const ev = evidenceById.get(id);
    const meta = rec?.metadata && typeof rec.metadata === "object" ? rec.metadata : {};
    const year = rec?.publication_year ?? ev?.publication_year ?? null;
    const sampleSize =
      ev?.sample_size ?? (typeof meta.sample_size === "number" ? meta.sample_size : null);
    const status = dec?.status || "pending";

    return {
      studyId: id,
      title: rec?.title || ev?.citation || id,
      year,
      studyDesign: ev?.study_design || meta.study_design || "—",
      population: ev?.population || meta.population || "—",
      sampleSize,
      intervention: ev?.intervention || meta.intervention || "—",
      outcome: ev?.outcome || meta.outcome || "—",
      status,
      reason: dec?.applied_rule || "Pending screening",
      source: rec?.source_type === "live"
        ? "PubMed"
        : rec?.source_type === "synthetic"
          ? "Uploaded Clinical Abstracts"
          : ev?.source_type === "live"
            ? "PubMed"
            : "Uploaded Clinical Abstracts",
    };
  });
}

function buildStudyScreeningSection(run) {
  const rows = buildStudyRows(run);
  const panel = createElement("div", "scr04-panel");

  const summaryGrid = createElement("div", "scr04-summary-grid");
  [
    ["Total", rows.length],
    ["Included", rows.filter((r) => r.status === "include").length],
    ["Excluded", rows.filter((r) => r.status === "exclude").length],
    ["Needs Review", rows.filter((r) => r.status === "needs_review").length],
  ].forEach(([label, value]) => {
    const card = createElement("div", "scr04-summary-card");
    card.append(createElement("span", "", label), createElement("strong", "", String(value)));
    summaryGrid.append(card);
  });
  panel.append(summaryGrid);

  let statusFilter = "all";
  let searchQuery = "";
  let sortBy = "default";

  const toolbar = createElement("div", "scr04-toolbar");
  const filterGroup = createElement("div", "filter-tabs");
  filterGroup.setAttribute("role", "group");
  filterGroup.setAttribute("aria-label", "Filter study results");
  [
    ["all", "All"],
    ["include", "Included"],
    ["exclude", "Excluded"],
    ["needs_review", "Needs Review"],
  ].forEach(([key, label]) => {
    const btn = createElement(
      "button",
      `filter-tab${key === "all" ? " selected" : ""}`,
      label,
    );
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(key === "all"));
    btn.addEventListener("click", () => {
      statusFilter = key;
      filterGroup.querySelectorAll("button").forEach((tab) => {
        const selected = tab === btn;
        tab.classList.toggle("selected", selected);
        tab.setAttribute("aria-pressed", String(selected));
      });
      renderRows();
    });
    filterGroup.append(btn);
  });

  const controls = createElement("div", "scr04-controls");
  const searchWrap = createElement("label", "search-box scr04-search");
  const searchInput = createElement("input");
  searchInput.type = "search";
  searchInput.placeholder = "Search ID, title, reason";
  searchInput.setAttribute("aria-label", "Search study screening results");
  searchInput.addEventListener("input", () => {
    searchQuery = searchInput.value.trim().toLocaleLowerCase();
    renderRows();
  });
  searchWrap.append(searchInput);

  const sortSelect = createElement("select", "scr04-select");
  sortSelect.setAttribute("aria-label", "Sort study screening results");
  [
    ["default", "Sort: Default"],
    ["year_desc", "Year: Newest"],
    ["year_asc", "Year: Oldest"],
    ["sample_desc", "Sample size: Largest"],
    ["sample_asc", "Sample size: Smallest"],
  ].forEach(([value, label]) => {
    const option = createElement("option", "", label);
    option.value = value;
    sortSelect.append(option);
  });
  sortSelect.addEventListener("change", () => {
    sortBy = sortSelect.value;
    renderRows();
  });

  controls.append(searchWrap, sortSelect);
  toolbar.append(filterGroup, controls);
  panel.append(toolbar);

  const tableWrap = createElement("div", "audit-table-wrap");
  const table = createElement("table", "audit-table scr04-table");
  const thead = createElement("thead");
  const headRow = createElement("tr");
  [
    "Study ID",
    "Study Title",
    "Publication Year",
    "Study Design",
    "Population",
    "Sample Size",
    "Intervention",
    "Outcome",
    "Eligibility Status",
    "Screening Reason",
    "Source",
  ].forEach((heading) => {
    const th = createElement("th", "", heading);
    th.scope = "col";
    headRow.append(th);
  });
  thead.append(headRow);
  const tbody = createElement("tbody");
  table.append(thead, tbody);
  tableWrap.append(table);
  const emptyNote = createElement(
    "p",
    "empty-state",
    "No studies match your filter or search.",
  );
  emptyNote.hidden = true;
  const hint = createElement(
    "p",
    "scr04-hint",
    "Click any study row to inspect its full retrieved abstract, metadata, and screening rationale.",
  );
  panel.append(hint, tableWrap, emptyNote);

  function renderRows() {
    let filtered = rows.filter((row) => {
      if (statusFilter !== "all" && row.status !== statusFilter) return false;
      if (!searchQuery) return true;
      return `${row.studyId} ${row.title} ${row.reason}`
        .toLocaleLowerCase()
        .includes(searchQuery);
    });

    if (sortBy === "year_desc") {
      filtered = [...filtered].sort((a, b) => (b.year || 0) - (a.year || 0));
    } else if (sortBy === "year_asc") {
      filtered = [...filtered].sort((a, b) => (a.year || 9999) - (b.year || 9999));
    } else if (sortBy === "sample_desc") {
      filtered = [...filtered].sort(
        (a, b) => (b.sampleSize || 0) - (a.sampleSize || 0),
      );
    } else if (sortBy === "sample_asc") {
      filtered = [...filtered].sort(
        (a, b) => (a.sampleSize || 999999) - (b.sampleSize || 999999),
      );
    }

    tbody.replaceChildren(
      ...filtered.map((row) => {
        const tr = createElement("tr", "scr04-row-clickable");
        tr.tabIndex = 0;
        tr.setAttribute("role", "button");
        tr.setAttribute("aria-label", `Inspect study ${row.studyId}`);
        tr.addEventListener("click", () => openStudyViewer(run, row.studyId));
        tr.addEventListener("keydown", (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openStudyViewer(run, row.studyId);
          }
        });

        const statusCell = createElement("td");
        const pillClass =
          row.status === "include"
            ? "success"
            : row.status === "exclude"
              ? "danger"
              : "warning";
        const statusLabel =
          row.status === "include"
            ? "Included"
            : row.status === "exclude"
              ? "Excluded"
              : row.status === "needs_review"
                ? "Needs Review"
                : "Pending";
        statusCell.append(
          createElement("span", `audit-pill ${pillClass}`, statusLabel),
        );

        tr.append(
          createElement("td", "audit-run-id", row.studyId),
          createElement("td", "scr04-title-cell", row.title),
          createElement("td", "", row.year ? String(row.year) : "—"),
          createElement("td", "", String(row.studyDesign)),
          createElement("td", "", String(row.population)),
          createElement("td", "", row.sampleSize ? String(row.sampleSize) : "—"),
          createElement("td", "", String(row.intervention)),
          createElement("td", "", String(row.outcome)),
          statusCell,
          createElement("td", "scr04-reason-cell", row.reason),
          createElement("td", "", row.source),
        );
        return tr;
      }),
    );
    emptyNote.hidden = filtered.length > 0;
  }

  renderRows();
  return panel;
}

function openStudyViewer(run, studyId) {
  const rec = (run.records || []).find((item) => item.source_id === studyId);
  const dec = (run.eligibility?.decisions || []).find(
    (item) => item.record_id === studyId,
  );
  const ev = (run.review_payload?.evidence || run.draft?.evidence || []).find(
    (item) => item.record_id === studyId,
  );
  const meta = rec?.metadata && typeof rec.metadata === "object" ? rec.metadata : {};

  studyDetail.replaceChildren();
  studyDialogTitle.textContent = rec?.title || ev?.citation || studyId;

  const metaGrid = createElement("div", "study-meta-grid");
  [
    ["Study ID", studyId],
    [
      "Source",
      rec?.source_type === "live" || ev?.source_type === "live"
        ? "PubMed (live)"
        : "Uploaded Clinical Abstracts (test data)",
    ],
    ["Publication year", rec?.publication_year ?? ev?.publication_year ?? "—"],
    ["Publication date", rec?.publication_date || ev?.publication_date || "—"],
    ["Study design", ev?.study_design || meta.study_design || "—"],
    ["Sample size", ev?.sample_size ?? meta.sample_size ?? "—"],
    ["Population", ev?.population || meta.population || "—"],
    ["Intervention", ev?.intervention || meta.intervention || "—"],
    ["Comparator", ev?.comparator || meta.comparator || "—"],
    ["Outcome", ev?.outcome || meta.outcome || "—"],
  ].forEach(([label, value]) => {
    const item = createElement("div", "study-meta-item");
    item.append(createElement("span", "", label), createElement("strong", "", String(value)));
    metaGrid.append(item);
  });
  appendSection(studyDetail, "Study metadata", metaGrid);

  const sourceUrl = rec?.url || ev?.url;
  if (typeof sourceUrl === "string" && /^https?:\/\//i.test(sourceUrl)) {
    const link = createElement("a", "evidence-link", "Open original source");
    link.href = sourceUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    studyDetail.append(link);
  }

  appendSection(
    studyDetail,
    "Retrieved abstract",
    createElement(
      "p",
      "study-abstract-box",
      rec?.source_text || "Full abstract text is not available for this record.",
    ),
  );

  if (dec) {
    const decBox = createElement("div", "eligibility-row");
    decBox.append(
      createElement(
        "strong",
        "",
        `Decision: ${dec.status.replaceAll("_", " ")}`,
      ),
      createElement("p", "", `Rule / Rationale: ${dec.applied_rule}`),
    );
    if (dec.supporting_quote) {
      decBox.append(
        createElement("blockquote", "eligibility-quote", dec.supporting_quote),
      );
    }
    if (dec.missing_detail) {
      decBox.append(
        createElement("p", "evidence-metadata", `Missing detail: ${dec.missing_detail}`),
      );
    }
    appendSection(studyDetail, "Eligibility & screening rationale", decBox);
  }

  if (ev) {
    const evBox = createElement("div", "evidence-card");
    if (ev.source_type === "synthetic") {
      evBox.append(
        createElement(
          "p",
          "synthetic-warning",
          "Fictional test data, not medical evidence.",
        ),
      );
    }
    evBox.append(
      createElement("p", "", ev.findings),
      createElement("p", "evidence-citation", ev.citation),
    );
    appendSection(studyDetail, "Extracted evidence & citation", evBox);
  }

  if (!studyDialog.open) studyDialog.showModal();
}

function deriveAgentStatuses(run, liveMode = null) {
  const sources = run.retrieval?.source_statuses || [];
  const allSourcesFailed =
    sources.length > 0 && sources.every((item) => item.status === "failed");
  const hasDecisions = Boolean(run.eligibility?.decisions?.length);
  const hasDraft = Boolean(run.draft);
  const criticApproved = Boolean(run.critic?.approved);

  if (liveMode === "execute") {
    return [
      ["Orchestrator", "running", "Coordinating 4-agent pipeline"],
      ["Search Agent", "running", "Searching PubMed & Uploaded Clinical Abstracts"],
      ["Eligibility Agent", "running", "Applying screening rules"],
      ["Summarizer Agent", "running", "Drafting cited synthesis"],
      ["Critic Agent", "running", "Verifying claims & citations"],
    ];
  }
  if (liveMode === "retry") {
    return [
      ["Orchestrator", "retrying", `Revision ${(run.revision_count || 0) + 1}`],
      ["Search Agent", "completed", `${(run.records || []).length} records cached`],
      ["Eligibility Agent", "completed", `${(run.eligibility?.decisions || []).length} decisions`],
      ["Summarizer Agent", "retrying", "Revising from human feedback"],
      ["Critic Agent", "retrying", "Re-checking revised draft"],
    ];
  }

  return [
    [
      "Orchestrator",
      run.status === "failed"
        ? "failed"
        : run.status === "created"
          ? "pending"
          : run.status === "changes_requested"
            ? "retrying"
            : "completed",
      runStatusLabel(run.status),
    ],
    [
      "Search Agent",
      !run.retrieval
        ? "pending"
        : allSourcesFailed
          ? "failed"
          : "completed",
      run.retrieval
        ? `${(run.records || []).length} records retrieved`
        : "Waiting to run",
    ],
    [
      "Eligibility Agent",
      hasDecisions
        ? "completed"
        : run.status === "failed" && run.retrieval
          ? "failed"
          : "pending",
      hasDecisions
        ? `${run.eligibility.decisions.length} decisions`
        : "Waiting for records",
    ],
    [
      "Summarizer Agent",
      run.status === "changes_requested"
        ? "retrying"
        : hasDraft
          ? "completed"
          : run.status === "failed" && hasDecisions
            ? "failed"
            : "pending",
      hasDraft
        ? `${run.draft.evidence?.length || 0} cited rows`
        : "No draft yet",
    ],
    [
      "Critic Agent",
      run.status === "revision_required"
        ? "retrying"
        : criticApproved
          ? "completed"
          : run.critic
            ? "failed"
            : "pending",
      run.critic
        ? criticApproved
          ? "Approved draft"
          : "Revision required"
        : "Waiting for draft",
    ],
  ];
}

function buildAgentWorkflowPanel(run, liveMode = null) {
  const panel = createElement("div", "agent-workflow-panel");
  panel.id = "agent-workflow-panel";

  const grid = createElement("div", "agent-status-grid");
  deriveAgentStatuses(run, liveMode).forEach(([name, state, note]) => {
    const card = createElement("article", "agent-card");
    card.append(
      createElement("strong", "", name),
      createElement("span", `agent-state-pill ${state}`, state),
      createElement("small", "", note),
    );
    grid.append(card);
  });
  panel.append(grid);

  const decisions = run.eligibility?.decisions || [];
  const countsStrip = createElement("div", "agent-counts-strip");
  [
    ["Retrieved", (run.records || []).length],
    ["Included", decisions.filter((d) => d.status === "include").length],
    ["Excluded", decisions.filter((d) => d.status === "exclude").length],
    ["Needs review", decisions.filter((d) => d.status === "needs_review").length],
  ].forEach(([label, value]) => {
    const chip = createElement("div", "agent-count-chip");
    chip.append(createElement("span", "", label), createElement("strong", "", String(value)));
    countsStrip.append(chip);
  });
  panel.append(countsStrip);

  const logs = [`Run initialized (${formatDate(run.search_date)}).`];
  if (liveMode === "execute") {
    logs.push("Orchestrator started Search, Eligibility, Summarizer, and Critic agents.");
  } else if (liveMode === "retry") {
    logs.push("Orchestrator triggered Summarizer & Critic retry from human comments.");
  }
  if (run.retrieval) {
    logs.push(
      `Search Agent finished with ${(run.records || []).length} record(s).`,
    );
  }
  if (decisions.length) {
    logs.push(`Eligibility Agent evaluated ${decisions.length} study record(s).`);
  }
  if (run.draft) {
    logs.push(
      `Summarizer Agent produced synthesis with ${run.draft.evidence?.length || 0} cited row(s).`,
    );
  }
  if (run.critic) {
    logs.push(
      `Critic Agent verdict: ${run.critic.approved ? "approved" : "revision required"}.`,
    );
  }
  if (run.revision_count > 0) {
    logs.push(`Completed ${run.revision_count} bounded revision(s).`);
  }
  (run.approval_records || []).forEach((item) => {
    logs.push(
      `Human review: ${item.decision.replaceAll("_", " ")} (${formatDate(item.decided_at)}).`,
    );
  });
  (run.delivery_records || []).forEach((item) => {
    logs.push(
      `Email delivery ${item.status}${item.error ? `: ${item.error}` : ""}.`,
    );
  });
  (run.warnings || []).forEach((warning) => {
    logs.push(`Warning: ${warning}`);
  });

  const logList = createElement("ul", "agent-activity-log");
  logs.forEach((entry) => logList.append(createElement("li", "", entry)));
  panel.append(logList);

  return panel;
}

async function performWorkflowAction(
  action,
  successMessage,
  {
    liveMode = null,
    pendingTitle = "Updating workflow…",
    pendingDetail = "",
    pendingSteps = [],
  } = {},
) {
  workflowDetail
    .querySelectorAll(".action-error, .workflow-progress-banner")
    .forEach((el) => el.remove());

  if (liveMode) {
    const activeRun = workflowRuns.find((item) => item.run_id === selectedRunId);
    const existingPanel = document.querySelector("#agent-workflow-panel");
    if (activeRun && existingPanel) {
      existingPanel.replaceWith(buildAgentWorkflowPanel(activeRun, liveMode));
    }
  }

  const banner = createElement("div", "workflow-progress-banner");
  banner.setAttribute("role", "status");
  banner.setAttribute("aria-live", "polite");
  const head = createElement("div", "workflow-progress-head");
  head.append(
    createElement("span", "progress-spinner"),
    createElement("strong", "", pendingTitle),
  );
  banner.append(head);
  if (pendingDetail) {
    banner.append(createElement("p", "workflow-progress-detail", pendingDetail));
  }
  if (pendingSteps.length) {
    const stepsWrap = createElement("div", "retry-steps");
    pendingSteps.forEach((step, index) => {
      stepsWrap.append(
        createElement(
          "span",
          `retry-step ${index === 0 ? "done" : "active"}`,
          step,
        ),
      );
    });
    banner.append(stepsWrap);
  }
  workflowDetail.prepend(banner);

  workflowDetail
    .querySelectorAll("button, input, textarea")
    .forEach((control) => (control.disabled = true));
  try {
    await action();
    await refreshRuns();
    const updatedRun = workflowRuns.find((run) => run.run_id === selectedRunId);
    if (updatedRun) renderRunDetails(updatedRun);
    showToast(successMessage);
  } catch (error) {
    banner.remove();
    const message = error instanceof Error ? error.message : "The workflow action failed.";
    const alert = createElement("p", "action-error", message);
    workflowDetail.prepend(alert);
    workflowDetail
      .querySelectorAll("button, input, textarea")
      .forEach((control) => (control.disabled = false));
    showToast(message, "error");
  }
}

async function openRun(runId) {
  selectedRunId = runId;
  const run = workflowRuns.find((item) => item.run_id === runId);
  if (!run) return;
  renderRunDetails(run);
  navigateToPage("screening-detail");
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (!run.review_payload) return;
  try {
    const review = await apiRequest(`/api/v1/screenings/${runId}/review`);
    const currentRun = workflowRuns.find((item) => item.run_id === runId);
    if (currentRun) {
      currentRun.review_payload = review;
      renderRunDetails(currentRun);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load review details.";
    workflowDetail.prepend(createElement("p", "action-error", message));
  }
}

function openNewScreening() {
  screeningForm.reset();
  navigateToPage("new-screening");
  document.querySelector("#screening-question").focus();
}

function setDatasetUploadStatus(message, state = "idle") {
  datasetUploadStatus.textContent = message;
  datasetUploadStatus.dataset.state = state;
}

const uploadedFileCard = document.querySelector("#uploaded-file-card");
const uploadedFileLabel = document.querySelector("#uploaded-file-label");
const uploadedFileMeta = document.querySelector("#uploaded-file-meta");
const datasetDeleteButton = document.querySelector("#dataset-delete-button");

function renderUploadedDatasetCard(ready, filename, recordCount) {
  if (!uploadedFileCard) return;
  uploadedFileCard.hidden = !ready;
  if (ready) {
    uploadedFileLabel.textContent = filename || "Uploaded dataset (.json)";
    uploadedFileMeta.textContent = `${recordCount} record${recordCount === 1 ? "" : "s"}`;
  }
}

async function refreshDatasetStatus() {
  try {
    const status = await apiRequest("/api/v1/datasets/synthetic/status");
    if (status.ready) {
      setDatasetUploadStatus("", "idle");
      renderUploadedDatasetCard(true, status.filename, status.records_indexed);
      setChatDatasetState(true, status.records_indexed);
    } else {
      setDatasetUploadStatus("No dataset uploaded yet.");
      renderUploadedDatasetCard(false, null, 0);
      setChatDatasetState(false, 0);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not read dataset status.";
    setDatasetUploadStatus(message, "error");
    renderUploadedDatasetCard(false, null, 0);
    setChatDatasetState(false, 0);
  }
}

if (datasetDeleteButton) {
  datasetDeleteButton.setAttribute("data-tooltip", "Remove uploaded clinical abstracts");
  datasetDeleteButton.addEventListener("click", async () => {
    const confirmed = await confirmDialog({
      title: "Delete uploaded abstracts?",
      description:
        "This removes the indexed clinical abstracts from your library until you upload a new JSON file.",
      confirmLabel: "Delete dataset",
      cancelLabel: "Cancel",
      destructive: true,
    });
    if (!confirmed) return;
    datasetDeleteButton.disabled = true;
    try {
      await apiRequest("/api/v1/datasets/synthetic", { method: "DELETE" });
      renderUploadedDatasetCard(false, null, 0);
      setDatasetUploadStatus("No dataset uploaded yet.");
      setChatDatasetState(false, 0);
      await refreshSettings();
      showToast("Uploaded dataset deleted.");
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not delete dataset.";
      showToast(message, "error");
    } finally {
      datasetDeleteButton.disabled = false;
    }
  });
}

document.querySelectorAll("[data-open-new]").forEach((button) => {
  button.addEventListener("click", openNewScreening);
});
document.querySelectorAll("[data-close-dialog]").forEach((button) => {
  button.addEventListener("click", () => navigateToPage("projects"));
});
document.querySelector("#close-workflow-dialog").addEventListener("click", () => {
  navigateToPage("projects");
});
document.querySelector("#close-study-dialog").addEventListener("click", () => {
  studyDialog.close();
});
studyDialog.addEventListener("click", (event) => {
  if (event.target === studyDialog) studyDialog.close();
});

document.querySelectorAll("[data-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    activeFilter = button.dataset.filter;
    document.querySelectorAll("[data-filter]").forEach((tab) => {
      const selected = tab === button;
      tab.classList.toggle("selected", selected);
      tab.setAttribute("aria-pressed", String(selected));
    });
    renderProjects();
  });
});
projectSearch.addEventListener("input", renderProjects);
document.querySelectorAll("[data-audit-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    activeAuditFilter = button.dataset.auditFilter;
    document.querySelectorAll("[data-audit-filter]").forEach((tab) => {
      const selected = tab === button;
      tab.classList.toggle("selected", selected);
      tab.setAttribute("aria-pressed", String(selected));
    });
    renderDeliveryHistory();
  });
});
auditSearch.addEventListener("input", renderDeliveryHistory);
document.addEventListener("keydown", (event) => {
  if (
    event.key === "/" &&
    !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)
  ) {
    event.preventDefault();
    projectSearch.focus();
  }
});

const screeningDataSource = document.querySelector("#screening-data-source");
const screeningSyntheticToggle = document.querySelector("#screening-synthetic-toggle");

screeningDataSource.addEventListener("change", () => {
  screeningSyntheticToggle.checked = screeningDataSource.value !== "pubmed";
});
screeningSyntheticToggle.addEventListener("change", () => {
  if (!screeningSyntheticToggle.checked && screeningDataSource.value !== "pubmed") {
    screeningDataSource.value = "pubmed";
  } else if (screeningSyntheticToggle.checked && screeningDataSource.value === "pubmed") {
    screeningDataSource.value = "both";
  }
});

screeningForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(screeningForm);
  const yearValue = Number.parseInt(String(formData.get("publication_year_minimum") || "2015"), 10);
  const sampleValue = Number.parseInt(
    String(formData.get("minimum_total_sample_size_exclusive") || "50"),
    10,
  );
  const dataSource = String(formData.get("data_source") || "both");
  const request = {
    title: String(formData.get("title") || "").trim(),
    question: String(formData.get("question") || "").trim(),
    requested_search_scope:
      String(formData.get("requested_search_scope") || "").trim() || undefined,
    population: String(formData.get("population") || "").trim() || undefined,
    intervention: String(formData.get("intervention") || "").trim() || undefined,
    outcome: String(formData.get("outcome") || "").trim() || undefined,
    study_type: String(formData.get("study_type") || "").trim() || undefined,
    publication_year_minimum: Number.isNaN(yearValue) ? 2015 : yearValue,
    minimum_total_sample_size_exclusive: Number.isNaN(sampleValue) ? 50 : sampleValue,
    data_source: dataSource,
    include_synthetic: Boolean(screeningSyntheticToggle.checked),
    recipient: String(formData.get("recipient") || "").trim() || null,
    subject: String(formData.get("subject") || "").trim() || null,
  };
  const submitButton = screeningForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  try {
    const created = await apiRequest(
      "/api/v1/screenings",
      jsonOptions("POST", request),
    );
    await refreshRuns();
    navigateToPage("projects");
    showToast("Screening created. Review its details and run the workflow.");
    openRun(created.run_id);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not create screening.";
    showToast(message, "error");
  } finally {
    submitButton.disabled = false;
  }
});

const datasetDropzone = document.querySelector("#dataset-dropzone");

function updateDatasetFileSelection(file) {
  datasetFileName.textContent = file ? file.name : "Drop your JSON file here, or browse";
  const invalidType = file && !file.name.toLowerCase().endsWith(".json");
  const tooLarge = file && file.size > 5 * 1024 * 1024;
  datasetUploadButton.disabled = !file || Boolean(invalidType || tooLarge);
  setDatasetUploadStatus(
    invalidType
      ? "Please choose a .json file."
      : tooLarge
        ? "Dataset file must be 5 MB or smaller."
        : file
          ? "File selected. Click Upload abstracts to prepare your library."
          : "No dataset uploaded yet. Choose a JSON file to begin.",
    invalidType || tooLarge ? "error" : "idle",
  );
}

datasetFileInput.addEventListener("change", () => {
  const file = datasetFileInput.files && datasetFileInput.files[0];
  updateDatasetFileSelection(file);
});

if (datasetDropzone) {
  datasetDropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    datasetDropzone.classList.add("drag-over");
  });
  datasetDropzone.addEventListener("dragleave", () => {
    datasetDropzone.classList.remove("drag-over");
  });
  datasetDropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    datasetDropzone.classList.remove("drag-over");
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    datasetFileInput.files = transfer.files;
    updateDatasetFileSelection(file);
  });
}

datasetUploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = datasetFileInput.files && datasetFileInput.files[0];
  if (
    !file ||
    !file.name.toLowerCase().endsWith(".json") ||
    file.size > 5 * 1024 * 1024
  ) {
    setDatasetUploadStatus(
      "Choose a valid .json file no larger than 5 MB before uploading.",
      "error",
    );
    return;
  }

  const uploadProgress = document.querySelector("#upload-progress");
  const upload = new FormData();
  upload.append("file", file);
  datasetFileInput.disabled = true;
  datasetUploadButton.disabled = true;
  if (uploadProgress) uploadProgress.hidden = false;
  setDatasetUploadStatus(
    "Validating and preparing your abstracts. First-time setup may take a moment.",
    "working",
  );
  try {
    const uploadedName = file.name;
    const result = await apiRequest("/api/v1/datasets/synthetic/upload", {
      method: "POST",
      body: upload,
    });
    datasetFileInput.value = "";
    datasetFileName.textContent = "Drop your JSON file here, or browse";
    setDatasetUploadStatus("", "idle");
    await Promise.all([refreshDatasetStatus(), refreshSettings()]);
    addChatMessage({
      role: "system",
      text: `Loaded ${result.records_indexed} records from ${uploadedName}. Ask a question below.`,
    });
    showToast("Dataset uploaded successfully.");
  } catch (error) {
    const message = error instanceof Error ? error.message : "Dataset upload failed.";
    setDatasetUploadStatus(message, "error");
  } finally {
    if (uploadProgress) uploadProgress.hidden = true;
    datasetFileInput.disabled = false;
    datasetUploadButton.disabled = !(
      datasetFileInput.files && datasetFileInput.files.length > 0
    );
  }
});

function activeChatSession() {
  let session = chatSessions.find((item) => item.id === activeChatSessionId);
  if (!session) {
    session = chatSessions[0];
    activeChatSessionId = session.id;
  }
  return session;
}

function renderChatSessions() {
  if (!chatSessionList) return;
  chatSessionList.replaceChildren(
    ...chatSessions.map((session) => {
      const btn = createElement(
        "button",
        `chat-session-item${session.id === activeChatSessionId ? " active" : ""}`,
        session.title,
      );
      btn.type = "button";
      btn.title = session.title;
      btn.addEventListener("click", () => {
        if (chatBusy) return;
        activeChatSessionId = session.id;
        renderChatSessions();
        renderChatMessages();
      });
      return btn;
    }),
  );
}

function setChatDatasetState(ready, recordCount = 0) {
  datasetReady = Boolean(ready);
  if (chatDatasetBadge) {
    chatDatasetBadge.dataset.ready = String(datasetReady);
    chatDatasetBadge.textContent = datasetReady
      ? `Ready to help · ${recordCount} records loaded`
      : "Upload a JSON file to begin";
  }
  if (chatHelper) {
    chatHelper.textContent = datasetReady
      ? "Ask a question about the indexed abstracts. Press Enter to send."
      : "Upload a JSON dataset to start asking questions.";
  }
  updateChatSendState();
  if (!activeChatSession().messages.length) renderChatMessages();
}

function updateChatSendState() {
  const hasQuestion = chatInput.value.trim().length > 0;
  chatSendButton.disabled = !datasetReady || chatBusy || !hasQuestion;
  chatInput.disabled = chatBusy;
}

function renderCitationCard(citation, index) {
  const card = createElement("article", "citation-card");
  const header = createElement("div", "citation-header");
  header.append(
    createElement("span", "citation-badge", `[${index + 1}]`),
    createElement("span", "citation-id", citation.record_id),
    createElement(
      "span",
      `citation-source-tag ${citation.source_type === "synthetic" ? "synthetic" : ""}`.trim(),
      citation.source_type === "synthetic" ? "Synthetic JSON" : "Live",
    ),
  );
  if (citation.publication_year) {
    header.append(createElement("span", "citation-year", String(citation.publication_year)));
  }
  card.append(
    header,
    createElement("p", "citation-title", citation.title),
    createElement("blockquote", "citation-excerpt", citation.excerpt),
  );
  if (typeof citation.url === "string" && /^https?:\/\//i.test(citation.url)) {
    const link = createElement("a", "citation-link", "Open source");
    link.href = citation.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    card.append(link);
  }
  return card;
}

function renderChatMessages() {
  const session = activeChatSession();
  const messages = session.messages;
  chatMessagesContainer.replaceChildren();
  chatClearButton.hidden = messages.length === 0;
  renderChatSessions();

  if (!messages.length) {
    const emptyText = datasetReady
      ? "Ready to help. Ask a question about your uploaded abstracts to get an answer with citations."
      : "Upload a JSON file using the paperclip button below (or the Upload page), then ask a question here.";
    chatMessagesContainer.append(createElement("p", "chat-empty", emptyText));
    return;
  }

  messages.forEach((entry) => {
    const classes = ["chat-message", entry.role];
    if (entry.loading) classes.push("loading");
    const bubble = createElement("article", classes.join(" "));

    if (entry.role === "user" || entry.role === "assistant") {
      bubble.append(
        createElement(
          "span",
          "chat-message-role",
          entry.role === "user" ? "You" : "LitScope assistant",
        ),
      );
    }

    bubble.append(createElement("p", "chat-message-body", entry.text));

    if (entry.role === "assistant" && Array.isArray(entry.citations) && entry.citations.length) {
      const citationsWrap = createElement("div", "chat-citations");
      citationsWrap.append(
        createElement(
          "p",
          "chat-citations-heading",
          `Citations (${entry.citations.length})`,
        ),
      );
      entry.citations.forEach((citation, index) => {
        citationsWrap.append(renderCitationCard(citation, index));
      });
      bubble.append(citationsWrap);
    }

    chatMessagesContainer.append(bubble);
  });

  chatMessagesContainer.scrollTop = chatMessagesContainer.scrollHeight;
}

function addChatMessage(message) {
  const session = activeChatSession();
  session.messages.push(message);
  renderChatMessages();
  return session.messages.length - 1;
}

async function submitChatQuestion() {
  const question = chatInput.value.trim();
  if (!question || !datasetReady || chatBusy) return;

  const session = activeChatSession();
  if (session.title === "New chat") {
    session.title = question;
  }

  addChatMessage({ role: "user", text: question });
  chatInput.value = "";
  chatBusy = true;
  updateChatSendState();

  const loadingIndex = addChatMessage({
    role: "assistant",
    text: "Searching your uploaded abstracts and preparing an answer with citations…",
    loading: true,
  });

  try {
    const response = await apiRequest(
      "/api/v1/chat",
      jsonOptions("POST", { question }),
    );
    session.messages[loadingIndex] = {
      role: "assistant",
      text: response.answer,
      citations: response.citations || [],
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not answer question.";
    session.messages[loadingIndex] = {
      role: "error",
      text: message,
    };
    showToast(message, "error");
  } finally {
    chatBusy = false;
    renderChatMessages();
    updateChatSendState();
    chatInput.focus();
  }
}

newChatButton.addEventListener("click", () => {
  if (chatBusy) return;
  const newId = `chat-${nextChatCounter++}`;
  chatSessions.unshift({ id: newId, title: "New chat", messages: [] });
  activeChatSessionId = newId;
  renderChatMessages();
  chatInput.focus();
});

chatAttachButton.addEventListener("click", () => {
  if (!chatBusy) chatAttachInput.click();
});

chatAttachInput.addEventListener("change", async () => {
  const file = chatAttachInput.files && chatAttachInput.files[0];
  chatAttachInput.value = "";
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".json") || file.size > 5 * 1024 * 1024) {
    showToast("Choose a valid .json file no larger than 5 MB.", "error");
    return;
  }
  const upload = new FormData();
  upload.append("file", file);
  const loadingIndex = addChatMessage({
    role: "system",
    text: `Uploading and preparing ${file.name}…`,
  });
  try {
    const result = await apiRequest("/api/v1/datasets/synthetic/upload", {
      method: "POST",
      body: upload,
    });
    activeChatSession().messages[loadingIndex] = {
      role: "system",
      text: `Loaded ${result.records_indexed} records from ${file.name}. Ask a question below.`,
    };
    await Promise.all([refreshDatasetStatus(), refreshSettings()]);
    showToast("Dataset uploaded and ready for chat.");
  } catch (error) {
    const message = error instanceof Error ? error.message : "Upload failed.";
    activeChatSession().messages[loadingIndex] = {
      role: "error",
      text: message,
    };
    showToast(message, "error");
  } finally {
    renderChatMessages();
  }
});

chatInput.addEventListener("input", updateChatSendState);
chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    submitChatQuestion();
  }
});
chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  submitChatQuestion();
});
chatClearButton.addEventListener("click", () => {
  if (chatBusy) return;
  const session = activeChatSession();
  session.messages = [];
  session.title = "New chat";
  renderChatMessages();
});

function createSettingsCard(title, badgeText, badgeTone, rows) {
  const card = createElement("article", "settings-card");
  const head = createElement("div", "settings-card-head");
  head.append(
    createElement("h3", "", title),
    createElement("span", `audit-pill ${badgeTone}`.trim(), badgeText),
  );
  const list = createElement("dl", "settings-meta-list");
  rows.forEach(([label, value]) => {
    const row = createElement("div", "settings-meta-row");
    row.append(
      createElement("dt", "", label),
      createElement("dd", "", String(value)),
    );
    list.append(row);
  });
  card.append(head, list);
  return card;
}

function renderSettings(config) {
  settingsGrid.replaceChildren(
    createSettingsCard(
      "Gmail OAuth",
      config.gmail.status_label,
      config.gmail.connected ? "success" : "warning",
      [
        ["Credentials file", config.gmail.credentials_present ? "Present" : "Missing"],
        ["OAuth token", config.gmail.token_present ? "Present" : "Missing"],
        ["Delivery gate", "Human approval required"],
      ],
    ),
    createSettingsCard(
      "PubMed source",
      config.pubmed.configured ? "Configured" : "Email unset",
      config.pubmed.configured ? "success" : "warning",
      [
        ["NCBI email", config.pubmed.configured ? "Configured" : "Not set"],
        ["API key", config.pubmed.api_key_configured ? "Configured" : "Not set"],
        ["Result limit", `${config.pubmed.result_limit} records`],
        ["Timeout", `${config.pubmed.timeout_seconds}s`],
      ],
    ),
    createSettingsCard(
      "AI model",
      config.llm.api_key_configured ? "Ready" : "Key missing",
      config.llm.api_key_configured ? "success" : "danger",
      [
        ["Provider", config.llm.provider],
        ["Model", config.llm.model],
        ["API key", config.llm.api_key_configured ? "Configured" : "Missing"],
        ["Timeout", `${config.llm.timeout_seconds}s`],
      ],
    ),
    createSettingsCard(
      "Local abstract index",
      config.vector_db.records_indexed > 0 ? "Ready" : "Empty",
      config.vector_db.records_indexed > 0 ? "success" : "warning",
      [
        ["Library", config.vector_db.collection],
        ["Records loaded", config.vector_db.records_indexed],
        ["Text matching", config.vector_db.embedding_model],
        ["Results per search", config.vector_db.top_k],
      ],
    ),
    createSettingsCard(
      "Observability",
      config.observability.tracing_enabled ? "Tracing on" : "Tracing off",
      config.observability.tracing_enabled ? "success" : "",
      [
        ["Provider", config.observability.provider],
        ["Project", config.observability.project],
        [
          "API key",
          config.observability.api_key_configured ? "Configured" : "Not set",
        ],
      ],
    ),
    createSettingsCard(
      "Agent & retry settings",
      `Max ${config.agents.revision_limit} retry`,
      "success",
      [
        ["Revision limit", `${config.agents.revision_limit} bounded revision`],
        ["Environment", config.agents.environment],
      ],
    ),
  );
}

async function refreshSettings() {
  try {
    const config = await apiRequest("/api/v1/settings");
    latestSettingsState = config;
    renderSettings(config);
    renderEvaluationMonitoring();
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "Could not load integration settings.";
    settingsGrid.replaceChildren(createElement("p", "action-error", message));
  }
}

settingsRefreshButton.addEventListener("click", async () => {
  settingsRefreshButton.disabled = true;
  await refreshSettings();
  settingsRefreshButton.disabled = false;
  showToast("Integration status refreshed.");
});

const EVALUATION_SCENARIOS = [
  ["Normal synthetic run", "Retrieve synthetic evidence, screen, synthesize, critic-approve, and create human-review payload.", "Passed", "test_normal_synthetic_run_reaches_human_review"],
  ["Normal live PubMed run (mock)", "PubMed records are returned and mocked-live run reaches human review.", "Passed", "test_normal_live_pubmed_run_reaches_human_review"],
  ["Real live PubMed run", "Perform a real NCBI search and inspect its trace/evidence.", "Pending external", "Requires real network/NCBI credentials"],
  ["Ambiguous or weak draft", "Ambiguous input stays inspectable; weak critic output enters bounded revision.", "Passed", "Ambiguous-question & critic revision tests"],
  ["No PubMed/RAG results", "Workflow discloses empty sources without inventing evidence.", "Passed", "test_orchestrator_returns_disclosed_empty_retrieval_result"],
  ["Temporary API failure, retry", "Transient failure retries within bounds and succeeds.", "Passed", "PubMed transient transport/status retry tests"],
  ["Persistent API failure", "Failure beyond retry limit is surfaced cleanly without secrets.", "Passed", "Persistent PubMed failure test"],
  ["Human approval", "Approval binds to exact payload hash/version and permits single send.", "Passed", "Approval & Gmail single-send tests"],
  ["Human rejection", "Rejection records state and creates no send evidence.", "Passed", "Rejection & zero-send verification test"],
  ["Gmail success (mock)", "Approved payload is sent once and Gmail message ID is stored.", "Passed", "Mock Gmail success, concurrency & retry tests"],
  ["Gmail uncertainty (mock)", "Ambiguous result is stored and never retried automatically.", "Passed", "Mock uncertain-result fail-closed test"],
];

function createEvalMetricCard(label, value, note) {
  const card = createElement("article", "eval-metric-card");
  card.append(
    createElement("span", "", label),
    createElement("strong", "", value),
    createElement("small", "", note),
  );
  return card;
}

function sourceStatusText(run, sourceType) {
  const source = run.retrieval?.source_statuses?.find(
    (item) => item.source_type === sourceType,
  );
  if (!source) return "—";
  return `${source.status} (${source.result_count})`;
}

function renderEvaluationMonitoring() {
  const criticRuns = workflowRuns.filter((run) => Boolean(run.critic));
  const criticApproved = criticRuns.filter((run) => run.critic.approved).length;
  const criticRate = criticRuns.length
    ? `${Math.round((criticApproved / criticRuns.length) * 100)}%`
    : "—";

  const totalRevisions = workflowRuns.reduce(
    (sum, run) => sum + (run.revision_count || 0),
    0,
  );

  const allSources = workflowRuns.flatMap(
    (run) => run.retrieval?.source_statuses || [],
  );
  const completedSources = allSources.filter(
    (item) => item.status === "completed",
  ).length;
  const retrievalRate = allSources.length
    ? `${completedSources}/${allSources.length}`
    : "—";

  const tracedRuns = workflowRuns.filter((run) => Boolean(run.trace_id)).length;
  const tracingLabel = latestSettingsState?.observability?.tracing_enabled
    ? "Enabled"
    : "Disabled";

  evalMetricsGrid.replaceChildren(
    createEvalMetricCard(
      "Critic pass rate",
      criticRate,
      `${criticApproved} of ${criticRuns.length} critic-checked runs`,
    ),
    createEvalMetricCard(
      "Bounded revisions",
      String(totalRevisions),
      `Across ${workflowRuns.length} screening run${workflowRuns.length === 1 ? "" : "s"}`,
    ),
    createEvalMetricCard(
      "Retrieval sources OK",
      retrievalRate,
      "Completed PubMed & Local Library checks",
    ),
    createEvalMetricCard(
      "LangSmith tracing",
      tracingLabel,
      `${tracedRuns} run${tracedRuns === 1 ? "" : "s"} with trace ID`,
    ),
  );

  const sortedRuns = [...workflowRuns].sort(
    (left, right) => new Date(right.search_date) - new Date(left.search_date),
  );
  evalRunsBody.replaceChildren(
    ...sortedRuns.map((run) => {
      const tr = createElement("tr");
      const statusPill = createElement(
        "span",
        `audit-pill ${
          run.status === "failed"
            ? "danger"
            : ["completed", "human_approved", "approved_for_human_review"].includes(run.status)
              ? "success"
              : "warning"
        }`,
        runStatusLabel(run.status),
      );
      const statusCell = createElement("td");
      statusCell.append(statusPill);

      const criticCell = createElement("td");
      if (run.critic) {
        criticCell.append(
          createElement(
            "span",
            `audit-pill ${run.critic.approved ? "success" : "warning"}`,
            run.critic.approved ? "approved" : "revision required",
          ),
        );
      } else {
        criticCell.textContent = "—";
      }

      const actionCell = createElement("td");
      const btn = createElement(
        "button",
        "button button-outline audit-view-button",
        "View details",
      );
      btn.type = "button";
      btn.addEventListener("click", () => openRun(run.run_id));
      actionCell.append(btn);

      tr.append(
        createElement("td", "audit-run-id", run.run_id),
        statusCell,
        createElement("td", "", sourceStatusText(run, "live")),
        createElement("td", "", sourceStatusText(run, "synthetic")),
        criticCell,
        createElement("td", "", String(run.revision_count || 0)),
        createElement("td", "audit-run-id", run.trace_id || "—"),
        actionCell,
      );
      return tr;
    }),
  );
  evalRunsEmpty.hidden = sortedRuns.length > 0;

  evalScenariosBody.replaceChildren(
    ...EVALUATION_SCENARIOS.map(([name, expected, status, evidence]) => {
      const tr = createElement("tr");
      const badgeCell = createElement("td");
      badgeCell.append(
        createElement(
          "span",
          `audit-pill ${status === "Passed" ? "success" : "warning"}`,
          status,
        ),
      );
      tr.append(
        createElement("td", "", name),
        createElement("td", "", expected),
        badgeCell,
        createElement("td", "audit-run-id", evidence),
      );
      return tr;
    }),
  );
}

document.querySelectorAll("[data-eval-tab]").forEach((button) => {
  button.addEventListener("click", () => {
    const tabName = button.dataset.evalTab;
    document.querySelectorAll("[data-eval-tab]").forEach((tab) => {
      const selected = tab === button;
      tab.classList.toggle("selected", selected);
      tab.setAttribute("aria-pressed", String(selected));
    });
    evalMonitoringPanel.hidden = tabName !== "monitoring";
    evalScenariosPanel.hidden = tabName !== "scenarios";
  });
});

const PAGE_TITLES = {
  overview: "Overview",
  upload: "Upload",
  "evidence-chat": "Evidence chat",
  projects: "Projects",
  "new-screening": "New screening",
  "screening-detail": "Screening details",
  "evidence-library": "Evidence library",
  reports: "Reports",
  "delivery-history": "Delivery history",
  settings: "Settings",
  evaluation: "Evaluation",
};

function resolvePageId(rawPath, rawHash = "") {
  const path = String(rawPath || "")
    .replace(/^\/+|\/+$/g, "")
    .toLowerCase();
  if (PAGE_TITLES[path]) return path;
  if (path === "" || path === "index.html") {
    const hashCleaned = String(rawHash || "").replace(/^#/, "").trim();
    if (PAGE_TITLES[hashCleaned]) return hashCleaned;
    return "overview";
  }
  return "overview";
}

function navigateToPage(pageId, { pushUrl = true } = {}) {
  const activePage = PAGE_TITLES[pageId] ? pageId : "overview";
  const navPage = activePage === "screening-detail" ? "projects" : activePage;

  document.querySelectorAll(".nav-link[data-page]").forEach((link) => {
    const isCurrent = link.dataset.page === navPage;
    link.classList.toggle("active", isCurrent);
    if (isCurrent) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });

  const breadcrumbCurrent = document.querySelector("#breadcrumb-current");
  if (breadcrumbCurrent) {
    breadcrumbCurrent.textContent = PAGE_TITLES[activePage];
  }

  document.querySelectorAll("[data-pages]").forEach((section) => {
    const pages = section.dataset.pages.split(/\s+/);
    section.hidden = !pages.includes(activePage);
  });

  const bottomGrid = document.querySelector(".bottom-grid");
  if (bottomGrid) {
    const visibleChildren = Array.from(bottomGrid.children).filter(
      (child) => !child.hidden,
    ).length;
    bottomGrid.classList.toggle("single-panel", visibleChildren === 1);
  }

  const pageFooter = document.querySelector(".page-footer");
  if (pageFooter) {
    pageFooter.hidden = activePage === "evidence-chat";
  }

  const targetUrl = activePage === "overview" ? "/" : `/${activePage}`;
  if (pushUrl && window.location.pathname !== targetUrl) {
    window.history.pushState({ page: activePage }, "", targetUrl);
  } else if (!pushUrl && window.location.hash) {
    window.history.replaceState({ page: activePage }, "", targetUrl);
  }
  window.scrollTo({ top: 0, behavior: "auto" });
}

document.querySelectorAll("[data-page], [data-page-link]").forEach((link) => {
  link.addEventListener("click", (event) => {
    event.preventDefault();
    const targetPage = link.dataset.page || link.dataset.pageLink;
    navigateToPage(targetPage);
  });
});

window.addEventListener("popstate", () => {
  navigateToPage(
    resolvePageId(window.location.pathname, window.location.hash),
    { pushUrl: false },
  );
});

async function initializeDashboard() {
  try {
    const health = await apiRequest("/api/v1/health");
    setApiConnection(true, `${health.service} API connected`);
  } catch (error) {
    const message = error instanceof Error ? error.message : "API unavailable.";
    setApiConnection(false, "API unavailable");
    listError = message;
  }

  try {
    await refreshRuns();
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load screenings.";
    listError = message;
    renderProjects();
  }
  await Promise.all([refreshDatasetStatus(), refreshSettings()]);
}

const THEME_STORAGE_KEY = "litscope-theme";
const themeToggleButton = document.querySelector("#theme-toggle");
const themeColorMeta = document.querySelector('meta[name="theme-color"]');

function applyTheme(theme) {
  const isDark = theme === "dark";
  document.documentElement.dataset.theme = isDark ? "dark" : "light";
  if (themeToggleButton) {
    themeToggleButton.setAttribute("aria-pressed", String(isDark));
    themeToggleButton.title = isDark ? "Switch to light mode" : "Switch to dark mode";
  }
  if (themeColorMeta) {
    themeColorMeta.setAttribute("content", isDark ? "#0f141a" : "#f3f5f7");
  }
}

function getPreferredTheme() {
  const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
  if (saved === "dark" || saved === "light") return saved;
  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

if (themeToggleButton) {
  themeToggleButton.addEventListener("click", () => {
    const nextTheme =
      document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    window.localStorage.setItem(THEME_STORAGE_KEY, nextTheme);
    applyTheme(nextTheme);
  });
}

applyTheme(getPreferredTheme());
navigateToPage(
  resolvePageId(window.location.pathname, window.location.hash),
  { pushUrl: false },
);
renderProjects();
renderChatMessages();
renderEvaluationMonitoring();
initializeDashboard();
