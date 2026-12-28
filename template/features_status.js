const form = document.getElementById("feature-status-form");
const monthInput = document.getElementById("status-month-input");
const queryTypeSelect = document.getElementById("query-type-select");
const queryInput = document.getElementById("query-input");
const queryTextField = document.getElementById("query-text-field");
const statusFilterSelect = document.getElementById("status-filter-select");
const projectManagerQueryField = document.getElementById("project-manager-query-field");
const projectManagerFilterSelect = document.getElementById("project-manager-filter-select");
const button = document.getElementById("lookup-submit-btn");
const resetButton = document.getElementById("lookup-reset-btn");
const message = document.getElementById("lookup-message");
const statusCounterGrid = document.getElementById("status-counter-grid");
const summaryGrid = document.getElementById("feature-status-summary");
const results = document.getElementById("feature-status-results");
const toolbarSurface = document.querySelector(".toolbar-surface");
const summarySurface = document.querySelector(".summary-surface");
const resultsSurface = document.querySelector(".results-surface");
const summaryTotalCount = document.getElementById("summary-total-count");
const summaryMonthLabel = document.getElementById("summary-month-label");
const summaryDoneCount = document.getElementById("summary-done-count");
const summaryWaitingCount = document.getElementById("summary-waiting-count");
const summaryServicesCount = document.getElementById("summary-services-count");
const activeFilterLabel = document.getElementById("active-filter-label");
const resultsCountLabel = document.getElementById("results-count-label");
const resultsExportActions = document.getElementById("results-export-actions");
const resultsExportHint = document.getElementById("results-export-hint");
const exportButtons = Array.from(document.querySelectorAll("[data-export-format]"));

let currentPayload = null;

function looksLikeBrokenHebrew(value) {
  const text = String(value || "");
  return /[-]/.test(text) || (text.match(/׳/g) || []).length >= 2;
}

function repairBrokenHebrew(value) {
  const text = String(value || "");
  if (!looksLikeBrokenHebrew(text)) {
    return text;
  }
  const chars = [];
  for (const ch of text) {
    const code = ch.charCodeAt(0);
    chars.push(code <= 0xFF ? String.fromCharCode(code) : ch);
  }
  try {
    return decodeURIComponent(escape(chars.join("")));
  } catch {
    return text;
  }
}

function normalizeLegacyHebrewData(value) {
  if (Array.isArray(value)) {
    return value.map(normalizeLegacyHebrewData);
  }
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, normalizeLegacyHebrewData(item)]));
  }
  if (typeof value === "string") {
    return repairBrokenHebrew(value);
  }
  return value;
}

function currentMonthValue() {
  const parts = new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Jerusalem", year: "numeric", month: "2-digit",
  }).formatToParts(new Date());
  return ["year", "month"].map(type => parts.find(p => p.type === type).value).join("-");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function normalizeStatusClass(status) {
  const value = String(status || "").trim();
  if (value === "בוצע") return "done";
  if (value === "ממתין") return "waiting";
  return "other";
}

function statusCounterTone(label) {
  const value = String(label || "").trim();
  if (value === "בוצע") return "tone-done";
  if (value === "ממתין") return "tone-waiting";
  if (value === "נשלחה הודעה") return "tone-sent";
  if (value === "לא הוגדר") return "tone-undefined";
  if (value === "טעות במספר") return "tone-error";
  if (value === "סטטוס אחר") return "tone-other";
  return "tone-neutral";
}

function setMessage(text, isError = false) {
  message.textContent = text;
  message.classList.toggle("error", isError);
}

function syncQueryMode() {
  const isProjectManagerMode = queryTypeSelect.value === "project_manager";
  queryTextField?.classList.toggle("hidden", isProjectManagerMode);
  projectManagerQueryField?.classList.toggle("hidden", !isProjectManagerMode);
  if (isProjectManagerMode) {
    queryInput.value = "";
    return;
  }
  projectManagerFilterSelect.value = "";
}

function buildRequestParams() {
  const queryType = queryTypeSelect.value;
  const projectManagerValue = projectManagerFilterSelect.value;
  const queryValue = queryType === "project_manager" ? projectManagerValue : queryInput.value.trim();
  return new URLSearchParams({
    source: "sheets",
    month: monthInput.value || currentMonthValue(),
    query: queryValue,
    query_type: queryType,
    status: statusFilterSelect.value,
    project_manager: queryType === "project_manager" ? "" : projectManagerValue,
  });
}

function activeProjectManagerValue(payload) {
  if (!payload) {
    return "";
  }
  if (payload.query_type === "project_manager") {
    return String(payload.query || "").trim();
  }
  return String(payload.project_manager_filter || "").trim();
}

function syncExportState(payload) {
  currentPayload = payload;
  const canExport = Boolean(activeProjectManagerValue(payload)) && Number(payload?.summary?.total_entries || 0) > 0;
  resultsExportActions?.classList.toggle("hidden", !canExport);
  resultsExportHint?.classList.toggle("hidden", canExport);
  exportButtons.forEach((buttonElement) => {
    buttonElement.disabled = !canExport;
  });
}

function setLoadingState(isLoading) {
  button.disabled = isLoading;
  if (resetButton) {
    resetButton.disabled = isLoading;
  }
  toolbarSurface?.classList.toggle("is-loading", isLoading);
  summarySurface?.classList.toggle("is-loading", isLoading);
  resultsSurface?.classList.toggle("is-loading", isLoading);
}

function syncStatusFilterOptions(statuses, selectedValue) {
  const normalizedStatuses = Array.isArray(statuses) ? [...statuses] : [];
  if (selectedValue === "סטטוס אחר" && !normalizedStatuses.includes("סטטוס אחר")) {
    normalizedStatuses.push("סטטוס אחר");
  }
  const options = ['<option value="">הכל</option>']
    .concat(normalizedStatuses.map((status) => `
      <option value="${escapeHtml(status)}" ${selectedValue === status ? "selected" : ""}>${escapeHtml(status)}</option>
    `));
  statusFilterSelect.innerHTML = options.join("");
}

function syncProjectManagerFilterOptions(managers, selectedValue) {
  const options = ['<option value="">הכל</option>']
    .concat((managers || []).map((manager) => `
      <option value="${escapeHtml(manager)}" ${selectedValue === manager ? "selected" : ""}>${escapeHtml(manager)}</option>
    `));
  projectManagerFilterSelect.innerHTML = options.join("");
}

function renderStatusCounters(payload) {
  const activeStatus = String(payload.status_filter || "");
  const counters = Array.isArray(payload.status_counts) ? payload.status_counts : [];
  statusCounterGrid.innerHTML = counters.map((item) => `
    <button
      type="button"
      class="status-counter-btn ${statusCounterTone(item.label)}${activeStatus === item.label ? " is-active" : ""}"
      data-status-counter="${escapeHtml(item.label)}"
      aria-pressed="${activeStatus === item.label ? "true" : "false"}"
    >
      <strong>${escapeHtml(item.count ?? 0)}</strong>
      <span>${escapeHtml(item.label || "")}</span>
    </button>
  `).join("");
}

function renderTopSummary(payload) {
  const summary = payload.summary || {};
  summaryTotalCount.textContent = summary.total_entries || 0;
  summaryMonthLabel.textContent = payload.all_months ? payload.month_display : `חודש ${payload.month_display || "--/----"}`;
  document.querySelector('label[for="status-month-input"]').classList.toggle("hidden", Boolean(payload.all_months));
  summaryTotalCount.previousElementSibling.textContent = payload.all_months ? 'סה"כ פיצ\'רים בחיפוש' : 'סה"כ פיצ\'רים בחודש';
  summaryDoneCount.textContent = summary.done_count || 0;
  summaryWaitingCount.textContent = summary.waiting_count || 0;
  summaryServicesCount.textContent = summary.services_count || 0;
  document.getElementById("summary-services-scope").textContent = payload.all_months ? "שירותים עם תוצאות בחיפוש" : "שירותים עם תוצאות בחודש";
  document.getElementById("results-period").textContent = payload.all_months ? "" : payload.month_display || "";

  const filterParts = [payload.status_filter || "כל הסטטוסים"];
  if (payload.query_type === "project_manager" && payload.query) {
    filterParts.push(payload.query);
  } else if (payload.project_manager_filter) {
    filterParts.push(payload.project_manager_filter);
  }
  activeFilterLabel.textContent = filterParts.join(" • ");
}

function renderSummary(payload) {
  const searchValue = payload.query || "ללא";

  summaryGrid.innerHTML = `
    <article class="summary-tile">
      <span>חיפוש פעיל</span>
      <strong>${escapeHtml(searchValue)}</strong>
    </article>
    <article class="summary-tile">
      <span>סוג חיפוש</span>
      <strong>${escapeHtml(queryTypeSelect.options[queryTypeSelect.selectedIndex]?.text || "כללי")}</strong>
    </article>
    <article class="summary-tile">
      <span>חודש מוצג</span>
      <strong>${escapeHtml(payload.month_display || "--/----")}</strong>
    </article>
    <article class="summary-tile">
      <span>מנהל פרויקט</span>
      <strong>${escapeHtml(payload.project_manager_filter || (payload.query_type === "project_manager" ? payload.query || "הכל" : "הכל"))}</strong>
    </article>
  `;
}

const reportFeature = document.getElementById("report-feature");
const reportSearch = document.getElementById("report-search");
const reportRows = document.getElementById("report-rows");
const reportPrev = document.getElementById("report-prev");
const reportNext = document.getElementById("report-next");
const reportCount = document.getElementById("report-count");
const mailForm = document.getElementById("status-mail");
const mailButton = document.getElementById("status-send");
const mailEmail = document.getElementById("status-email");
const mailFeedback = document.getElementById("status-feedback");
let sendingStatus = false;

function syncStatusMail() {
  if (!mailForm) return;
  const monthly = currentPayload && !currentPayload.all_months;
  mailForm.classList.toggle("hidden", !monthly);
  mailButton.disabled = sendingStatus || !monthly || !!currentPayload.stale_since || !currentPayload.entries.length;
  reportFeature.disabled = mailEmail.disabled = sendingStatus;
  document.getElementById("report-filter-note").textContent = monthly
    ? "קובץ ה־Excel כולל את כל העמודים לפי הפיצ'ר והמסננים שנבחרו. החיפוש בטבלה משפיע על התצוגה בלבד."
    : "הסינון בטבלה משפיע על התצוגה בלבד.";
}

mailForm?.addEventListener("submit", async event => {
  event.preventDefault();
  if (sendingStatus || mailButton.disabled || !currentPayload || currentPayload.all_months) return;
  const report = currentPayload;
  const params = {
    email: mailEmail.value.trim(), month: report.month, feature: reportFeature.value,
    status: report.status_filter, project_manager: activeProjectManagerValue(report),
  };
  sendingStatus = true;
  syncStatusMail();
  mailButton.setAttribute("aria-busy", "true");
  mailFeedback.className = "";
  mailFeedback.textContent = "שולח…";
  try {
    const response = await fetch("/features-status-send", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(params),
    });
    const result = await response.json();
    if (report !== currentPayload) return;
    if (!response.ok || !result.ok) {
      mailFeedback.className = "error";
      mailFeedback.textContent = result.message || "שליחת הדוח נכשלה";
    } else {
      mailFeedback.textContent = "הדוח נשלח בהצלחה";
    }
  } catch {
    if (report === currentPayload) {
      mailFeedback.className = "error";
      mailFeedback.textContent = "שליחת הדוח נכשלה";
    }
  } finally {
    sendingStatus = false;
    mailButton.removeAttribute("aria-busy");
    syncStatusMail();
  }
});
mailEmail?.addEventListener("input", () => { mailFeedback.textContent = ""; });
const pageSize = 30;
let filteredEntries = [];
let reportPage = 0;

function reportValues(entry) {
  return [entry.date_display, entry.service_label, entry.business_name, entry.customer_id,
    entry.order_id, entry.project_number, entry.site_number, entry.project_manager || entry.project_manager_raw,
    entry.sales_agent, entry.status || "לא הוגדר", entry.notes];
}

function renderReportPage() {
  const start = reportPage * pageSize;
  const end = Math.min(start + pageSize, filteredEntries.length);
  reportRows.replaceChildren();
  for (const entry of filteredEntries.slice(start, end)) {
    const row = reportRows.insertRow();
    reportValues(entry).forEach((value, index) => {
      const cell = row.insertCell();
      if (index === 9) {
        const badge = document.createElement("span");
        badge.className = "status-chip " + normalizeStatusClass(entry.status_category);
        badge.textContent = value;
        cell.append(badge);
      } else {
        cell.dir = "auto";
        cell.textContent = value || "—";
      }
    });
  }
  if (!filteredEntries.length) {
    const empty = reportRows.insertRow().insertCell();
    empty.colSpan = 11;
    empty.textContent = "לא נמצאו פיצ'רים התואמים לסינון.";
  }
  resultsCountLabel.textContent = filteredEntries.length;
  reportCount.textContent = filteredEntries.length
    ? `${start + 1}–${end} מתוך ${filteredEntries.length}` : "אין תוצאות";
  reportPrev.disabled = start === 0;
  reportNext.disabled = end >= filteredEntries.length;
  results.querySelector(".report-scroll").scrollTop = 0;
}

function filterReport() {
  const query = reportSearch.value.trim().toLowerCase();
  filteredEntries = currentPayload.entries.filter(entry =>
    (!reportFeature.value || entry.service_key === reportFeature.value) &&
    (!query || reportValues(entry).some(value => String(value ?? "").toLowerCase().includes(query))));
  reportPage = 0;
  renderReportPage();
}

function renderResults(payload) {
  reportSearch.value = "";
  reportFeature.length = 1;
  reportFeature.value = "";
  const features = new Map(payload.entries.map(entry => [entry.service_key, entry.service_label]));
  for (const [key, label] of features) reportFeature.add(new Option(label, key));
  if (mailFeedback) mailFeedback.textContent = "";
  syncStatusMail();
  filterReport();
  results.classList.remove("hidden");
}

reportFeature.addEventListener("change", () => {
  if (mailFeedback) mailFeedback.textContent = "";
  filterReport();
});
reportSearch.addEventListener("input", filterReport);
reportPrev.addEventListener("click", () => { reportPage--; renderReportPage(); });
reportNext.addEventListener("click", () => { reportPage++; renderReportPage(); });

let activeLoad;
const submitLabel = button.innerHTML;

async function loadFeatureStatuses() {
  activeLoad?.abort();
  const controller = new AbortController();
  activeLoad = controller;
  const month = monthInput.value || currentMonthValue();
  monthInput.value = month;
  setLoadingState(true);
  button.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i><span>טוען...</span>';
  setMessage("טוען את נתוני סטטוס הפיצ'רים...");
  results.classList.add("hidden");
  resultsCountLabel.textContent = "…";
  syncExportState(null);

  try {
    const params = buildRequestParams();
    const res = await fetch(`/features-status-data?${params.toString()}`, {signal: controller.signal});
    const data = normalizeLegacyHebrewData(await res.json().catch(() => ({})));
    if (controller.signal.aborted) return;

    if (!res.ok || !data.ok) {
      throw new Error(data.message || "אירעה שגיאה בטעינת נתוני הפיצ'רים");
    }

    syncStatusFilterOptions(data.available_statuses || [], data.status_filter || "");
    const selectedProjectManager = data.query_type === "project_manager"
      ? (data.query || "")
      : (data.project_manager_filter || "");
    syncProjectManagerFilterOptions(data.available_project_managers || [], selectedProjectManager);
    renderTopSummary(data);
    renderStatusCounters(data);
    renderSummary(data);
    syncExportState(data);
    renderResults(data);
    if (data.stale_since) {
      setMessage(`עקב מגבלת קריאה זמנית של Google Sheets מוצגים נתונים שנשמרו ב־${data.stale_since}. אפשר לרענן בעוד דקה.`, true);
    } else {
      setMessage(data.all_months ? "תוצאות החיפוש מוצגות מכל החודשים." : "הנתונים נטענו בהצלחה.");
    }
  } catch (err) {
    if (controller.signal.aborted) return;
    statusCounterGrid.innerHTML = "";
    summaryGrid.innerHTML = "";
    resultsCountLabel.textContent = "0";
    syncExportState(null);
    setMessage(err.message || "אירעה שגיאה בטעינת נתוני הפיצ'רים", true);
  } finally {
    if (activeLoad === controller) {
      setLoadingState(false);
      button.innerHTML = submitLabel;
    }
  }
}

function resetFeatureStatusFilters() {
  monthInput.value = currentMonthValue();
  queryTypeSelect.value = "all";
  queryInput.value = "";
  statusFilterSelect.value = "";
  projectManagerFilterSelect.value = "";
  syncQueryMode();
  setMessage("המסננים אופסו ונטענו מחדש.");
  loadFeatureStatuses();
}


monthInput.value = currentMonthValue();
syncQueryMode();

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  await loadFeatureStatuses();
});

monthInput?.addEventListener("change", loadFeatureStatuses);
statusFilterSelect?.addEventListener("change", loadFeatureStatuses);
projectManagerFilterSelect?.addEventListener("change", loadFeatureStatuses);
queryTypeSelect?.addEventListener("change", () => {
  syncQueryMode();
  if (queryTypeSelect.value === "project_manager" && currentPayload && !currentPayload.all_months) return;
  loadFeatureStatuses();
});
resetButton?.addEventListener("click", resetFeatureStatusFilters);

exportButtons.forEach((buttonElement) => {
  buttonElement.addEventListener("click", () => {
    if (!currentPayload) {
      return;
    }
    const format = String(buttonElement.dataset.exportFormat || "pdf").toLowerCase();
    const params = buildRequestParams();
    params.set("format", format);
    window.location.href = `/features-status-export?${params.toString()}`;
  });
});

statusCounterGrid?.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-status-counter]");
  if (!trigger) {
    return;
  }
  const nextValue = String(trigger.dataset.statusCounter || "");
  statusFilterSelect.value = statusFilterSelect.value === nextValue ? "" : nextValue;
  loadFeatureStatuses().then(() => {
    resultsSurface?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
});

syncExportState(null);
loadFeatureStatuses();
