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
const toast = document.querySelector("#toast");
const datasetUploadForm = document.querySelector("#dataset-upload-form");
const datasetFileInput = document.querySelector("#dataset-json");
const datasetFileName = document.querySelector("#dataset-file-name");
const datasetUploadButton = document.querySelector("#dataset-upload-button");
const datasetUploadStatus = document.querySelector("#dataset-upload-status");
const apiConnection = document.querySelector("#api-connection");

let workflowRuns = [];
let activeFilter = "all";
let selectedRunId = null;
let toastTimer;
let listError = "";

function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function setApiConnection(connected, message) {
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

  const contentType = response.headers.get("content-type") || "";
  const result = contentType.includes("application/json")
    ? await response.json()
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
  window.clearTimeout(toastTimer);
  toast.textContent = message;
  toast.dataset.state = state;
  toast.classList.add("visible");
  toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 4200);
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

function reviewerMarkup() {
  const container = createElement("span", "reviewers");
  container.setAttribute("aria-label", "LitScope workflow");
  container.append(createElement("span", "reviewer-dot", "LS"));
  return container;
}

function createProjectCard(run) {
  const card = createElement("article", "project-card");
  const top = createElement("div", "project-card-top");
  const category = createElement("span", "project-category", "Clinical literature");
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
    `Run ${run.run_id} · ${run.request.requested_search_scope}`,
  );
  const counts = runCounts(run);
  const progressRow = createElement("div", "project-progress-row");
  progressRow.append(
    createElement("span", "", "Records screened"),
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
      ` records · ${counts.included.toLocaleString()} eligible`,
    ),
  );
  bottom.append(meta, reviewerMarkup());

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
  document.querySelector("#workspace-summary").textContent =
    `${workflowRuns.length} screening${workflowRuns.length === 1 ? "" : "s"} · ` +
    `${pendingReviews} awaiting human review · ${counts.records} records retrieved.`;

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
}

async function refreshRuns() {
  const runs = await apiRequest("/api/v1/screenings");
  if (!Array.isArray(runs)) {
    throw new Error("The API returned an invalid screening list.");
  }
  workflowRuns = runs;
  listError = "";
  renderProjects();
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
          ? "Revision requested. The workflow is preparing a new review."
          : decision === "approve"
            ? "Review approved."
            : "Review rejected.",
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
      );
    });
    workflowDetail.append(executeButton);
  }

  if (run.retrieval?.source_statuses?.length) {
    const sources = createElement("div", "source-status-grid");
    run.retrieval.source_statuses.forEach((source) => {
      const sourceName = source.source_type === "live" ? "PubMed" : "Synthetic Qdrant";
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

  const counts = runCounts(run);
  appendSection(
    workflowDetail,
    "Screening results",
    `${counts.records} records retrieved · ${counts.decided} eligibility decisions · ${counts.included} included.`,
  );

  if (run.critic) {
    const criticItems = [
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
    appendSection(
      workflowDetail,
      "Review version",
      `Version ${payload.version_id} · SHA-256 ${payload.payload_hash}`,
    );
    renderDecisionControls(workflowDetail, run, payload);
  } else if (run.draft?.summary) {
    appendSection(workflowDetail, "Draft summary", run.draft.summary);
  }

  if (run.eligibility?.decisions?.length) {
    const decisions = createElement("div", "eligibility-list");
    run.eligibility.decisions.forEach((decision) => {
      const row = createElement("article", "eligibility-row");
      row.append(
        createElement(
          "strong",
          "",
          `${decision.record_id} · ${decision.status.replaceAll("_", " ")}`,
        ),
        createElement("p", "", decision.applied_rule),
      );
      if (decision.missing_details?.length) {
        row.append(
          createElement(
            "p",
            "evidence-metadata",
            `Missing details: ${decision.missing_details.join("; ")}`,
          ),
        );
      }
      decisions.append(row);
    });
    appendSection(workflowDetail, "Eligibility decisions", decisions);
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
      if (!window.confirm("Send this currently approved review to its approved recipient?")) {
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

async function performWorkflowAction(action, successMessage) {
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
  if (!workflowDialog.open) workflowDialog.showModal();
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
  document.querySelector("#screening-scope").value = DEFAULT_SEARCH_SCOPE;
  screeningDialog.showModal();
  document.querySelector("#screening-question").focus();
}

function setDatasetUploadStatus(message, state = "idle") {
  datasetUploadStatus.textContent = message;
  datasetUploadStatus.dataset.state = state;
}

async function refreshDatasetStatus() {
  try {
    const status = await apiRequest("/api/v1/datasets/synthetic/status");
    if (status.ready) {
      setDatasetUploadStatus(
        `${status.records_indexed} records are indexed in Qdrant. Ready to screen.`,
        "success",
      );
    } else {
      setDatasetUploadStatus("No dataset indexed yet. Upload a JSON file to begin.");
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not read dataset status.";
    setDatasetUploadStatus(message, "error");
  }
}

document.querySelectorAll("[data-open-new]").forEach((button) => {
  button.addEventListener("click", openNewScreening);
});
document.querySelectorAll("[data-close-dialog]").forEach((button) => {
  button.addEventListener("click", () => screeningDialog.close());
});
document.querySelector("#close-workflow-dialog").addEventListener("click", () => {
  workflowDialog.close();
});
screeningDialog.addEventListener("click", (event) => {
  if (event.target === screeningDialog) screeningDialog.close();
});
workflowDialog.addEventListener("click", (event) => {
  if (event.target === workflowDialog) workflowDialog.close();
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
document.addEventListener("keydown", (event) => {
  if (
    event.key === "/" &&
    !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)
  ) {
    event.preventDefault();
    projectSearch.focus();
  }
});

screeningForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(screeningForm);
  const request = {
    title: String(formData.get("title") || "").trim(),
    question: String(formData.get("question") || "").trim(),
    requested_search_scope: String(
      formData.get("requested_search_scope") || "",
    ).trim(),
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
    screeningDialog.close();
    showToast("Screening created. Review its details and run the workflow.");
    openRun(created.run_id);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not create screening.";
    showToast(message, "error");
  } finally {
    submitButton.disabled = false;
  }
});

datasetFileInput.addEventListener("change", () => {
  const file = datasetFileInput.files && datasetFileInput.files[0];
  datasetFileName.textContent = file ? file.name : "Choose a JSON file";
  const invalidType = file && !file.name.toLowerCase().endsWith(".json");
  const tooLarge = file && file.size > 5 * 1024 * 1024;
  datasetUploadButton.disabled = !file || Boolean(invalidType || tooLarge);
  setDatasetUploadStatus(
    invalidType
      ? "Please choose a .json file."
      : tooLarge
        ? "Dataset file must be 5 MB or smaller."
        : file
          ? "File selected. Upload to validate and index it in Qdrant."
          : "No dataset indexed yet. Upload a JSON file to begin.",
    invalidType || tooLarge ? "error" : "idle",
  );
});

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

  const upload = new FormData();
  upload.append("file", file);
  datasetFileInput.disabled = true;
  datasetUploadButton.disabled = true;
  setDatasetUploadStatus(
    "Validating the JSON and indexing records in Qdrant. First-time setup may take a little longer.",
    "working",
  );
  try {
    const result = await apiRequest("/api/v1/datasets/synthetic/upload", {
      method: "POST",
      body: upload,
    });
    datasetFileInput.value = "";
    datasetFileName.textContent = "Choose a JSON file";
    setDatasetUploadStatus(
      `${result.records_indexed} records indexed in Qdrant. Ready to screen.`,
      "success",
    );
    await refreshDatasetStatus();
    showToast("Synthetic dataset indexed successfully.");
  } catch (error) {
    const message = error instanceof Error ? error.message : "Dataset upload failed.";
    setDatasetUploadStatus(message, "error");
  } finally {
    datasetFileInput.disabled = false;
    datasetUploadButton.disabled = !(
      datasetFileInput.files && datasetFileInput.files.length > 0
    );
  }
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
  await refreshDatasetStatus();
}

renderProjects();
initializeDashboard();
