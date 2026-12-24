let pendingBotDone = null;
let loadingBotCustomers = false;
let activeWarning = null;
let hideHistoryTimer;
const historyPanel = document.getElementById("did-history");
const copyIcon = `
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
    <rect x="8" y="8" width="13" height="13" rx="2"/>
    <path d="M15 5V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h1"/>
  </svg>`;

function hideHistory() {
  clearTimeout(hideHistoryTimer);
  activeWarning?.setAttribute("aria-expanded", "false");
  activeWarning = null;
  historyPanel.hidden = true;
}

function scheduleHideHistory() {
  clearTimeout(hideHistoryTimer);
  hideHistoryTimer = setTimeout(hideHistory, 200);
}

function usableDomain(value) {
  const domain = String(value || "").trim();
  return /^(accepted|missing|#N\/A|#REF!|-)$/i.test(domain) ? "" : domain;
}

async function previousDomain(business) {
  const saved = usableDomain(business.domain);
  if (saved) return saved;
  const order = String(business.order_number || "").trim();
  if (!/^\d{1,12}$/.test(order)) return "";
  try {
    // Reuse the lookup if the warning is reopened before the next table refresh.
    business.lookup ??= fetch("/domain-by-order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_id: order }),
    }).then(async response => {
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error("Domain lookup failed");
      return usableDomain(data.domain);
    });
    return await business.lookup;
  } catch {
    delete business.lookup;
    return "";
  }
}

function showHistory(warning, businesses) {
  clearTimeout(hideHistoryTimer);
  if (activeWarning === warning) return;
  hideHistory();
  activeWarning = warning;
  warning.setAttribute("aria-expanded", "true");
  const list = historyPanel.querySelector(".did-businesses");
  list.replaceChildren();
  if (!businesses.length) list.textContent = "לא נמצא עסק קודם בגיליון";
  for (const business of businesses) {
    const { name, row } = business;
    const entry = document.createElement("div");
    entry.innerHTML = `
      <div><bdi></bdi><div class="previous-domain">דומיין עסק: <bdi>בבדיקה…</bdi></div></div><small></small>
      <button type="button" class="copy-business" title="העתקת שם העסק">
        ${copyIcon}
      </button>`;
    entry.querySelector("bdi").textContent = name;
    const feedback = entry.querySelector("small");
    previousDomain(business).then(domain => {
      const line = entry.querySelector(".previous-domain");
      if (!domain) {
        line.remove();
        return;
      }
      line.querySelector("bdi").textContent = domain;
      if (!feedback.textContent) feedback.textContent = `שורה ${row}`;
    });
    const copy = entry.querySelector("button");
    copy.setAttribute("aria-label", `העתקת שם העסק ${name}`);
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(name);
        feedback.textContent = "הועתק ✓";
      } catch {
        feedback.textContent = "ההעתקה נכשלה";
      }
    };
    list.append(entry);
  }
  historyPanel.hidden = false;
  const rect = warning.getBoundingClientRect();
  const { offsetWidth: width, offsetHeight: height } = historyPanel;
  const left = Math.min(rect.right - width, window.innerWidth - width - 8);
  const top = rect.bottom + height + 8 <= window.innerHeight ? rect.bottom : rect.top - height;
  historyPanel.style.left = Math.max(8, left) + "px";
  historyPanel.style.top = Math.max(8, top) + "px";
}

historyPanel.onmouseenter = () => clearTimeout(hideHistoryTimer);
historyPanel.onmouseleave = scheduleHideHistory;
historyPanel.addEventListener("focusin", () => clearTimeout(hideHistoryTimer));
historyPanel.addEventListener("focusout", scheduleHideHistory);
document.addEventListener("keydown", event => {
  if (!activeWarning) return;
  if (event.key === "Escape") {
    activeWarning.focus({ preventScroll: true });
    hideHistory();
  } else if (event.key === "Tab" && !event.shiftKey && event.target === activeWarning) {
    const firstCopy = historyPanel.querySelector("button");
    if (firstCopy) {
      event.preventDefault();
      firstCopy.focus();
    }
  }
});
window.addEventListener("resize", hideHistory);
document.addEventListener("scroll", event => {
  if (event.target !== historyPanel) hideHistory();
}, true);

function sortBotRows(tbody) {
  const rows = Array.from(tbody.rows);
  rows.sort((a, b) => Number(b.hasDomain) - Number(a.hasDomain) || a.sheetRow - b.sheetRow);
  rows.forEach((row, index) => {
    if (tbody.rows[index] !== row) tbody.insertBefore(row, tbody.rows[index]);
  });
}

function filterBotRows() {
  const term = document.getElementById("search").value.toLowerCase();
  document.querySelectorAll("#customers-body tr").forEach((tr) => {
    tr.hidden = !tr.textContent.toLowerCase().includes(term);
  });
}

async function loadBotCustomers() {
  if (loadingBotCustomers || pendingBotDone || activeWarning) return;
  loadingBotCustomers = true;
  try {
    await refreshBotCustomers();
  } finally {
    loadingBotCustomers = false;
  }
}

async function refreshBotCustomers() {
  const res = await fetch("/bot-data");
  const data = await res.json();
  if (pendingBotDone || activeWarning) return;

  const tbody = document.getElementById("customers-body");
  const count = document.getElementById("waiting-count");
  const empty = document.getElementById("empty-message");

  tbody.innerHTML = "";
  count.innerText = data.count;

  if (data.count === 0) {
    empty.style.display = "block";
    return;
  }

  empty.style.display = "none";

  data.customers.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td></td>
      <td class="bot-domain"></td>
      <td><span class="bot-did" dir="ltr">
        <bdi dir="ltr"></bdi>
        <button class="copy-did" type="button" title="העתקת מספר DID">${copyIcon}</button>
      </span></td>
      <td>
        <button class="status-btn waiting" data-row="${c.row}">
          בוצע
        </button>
      </td>
    `;

    tr.sheetRow = c.row;
    tr.cells[0].textContent = c.name;
    tr.querySelector("bdi").textContent = c.did;
    const copyDid = tr.querySelector(".copy-did");
    copyDid.setAttribute("aria-label", `העתקת מספר DID ${c.did}`);
    let resetCopy;
    copyDid.onclick = async () => {
      try {
        await navigator.clipboard.writeText(c.did);
        copyDid.textContent = "✓";
        clearTimeout(resetCopy);
        resetCopy = setTimeout(() => { copyDid.innerHTML = copyIcon; }, 1500);
      } catch {
        alert("העתקת המספר נכשלה. אפשר לסמן את המספר ולהעתיק ידנית.");
      }
    };
    if (c.did_in_use) {
      const warning = document.createElement("button");
      warning.type = "button";
      warning.className = "did-warning";
      warning.textContent = "⚠ המספר בשימוש בדומיין אחר";
      warning.setAttribute("aria-controls", "did-history");
      warning.setAttribute("aria-expanded", "false");
      warning.onmouseenter = warning.onfocus = warning.onclick =
        () => showHistory(warning, c.previous_businesses || []);
      warning.onmouseleave = warning.onblur = scheduleHideHistory;
      tr.cells[2].append(warning);
    }
    tbody.appendChild(tr);
    const cell = tr.querySelector(".bot-domain");
    const domain = String(c.domain || "").trim();
    tr.hasDomain = Boolean(domain);
    cell.textContent = domain || "—";
    if (!domain && c.client_id) loadDomain(c.client_id, cell);

    tr.querySelector(".status-btn").addEventListener("click", function () {
      hideHistory();
      pendingBotDone = { row: c.row, buttonEl: this };
      const warning = document.getElementById("bot-confirm-warning");
      warning.hidden = !c.did_in_use;
      warning.textContent = c.did_in_use
        ? `⚠ המספר ${c.did} מסומן בשימוש בדומיין אחר. האם הסרת אותו מהדומיין הקודם לפני ההטמעה אצל ${c.name}?`
        : "";
      document.getElementById("bot-confirm-modal").style.display = "flex";
    });
  });
  sortBotRows(tbody);
  filterBotRows();
}

async function confirmBotDone() {
  const task = pendingBotDone;
  pendingBotDone = null;
  document.getElementById("bot-confirm-modal").style.display = "none";
  if (!task) return;

  const btn = task.buttonEl;
  btn.classList.remove("waiting");
  btn.classList.add("done");
  btn.innerText = "בוצע";

  await fetch("/bot-done", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ row: task.row }),
  });

  setTimeout(() => {
    btn.closest("tr").remove();
  }, 500);
}

async function loadDomain(client_id, cell) {
  cell.textContent = "...";
  try {
    const res = await fetch("/fireberry-by-id", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ idnumber: client_id }),
    });

    const data = await res.json();
    const domain = data.ok ? String(data.domain || "").trim() : "";
    cell.textContent = domain || "—";
    if (domain && cell.isConnected) {
      cell.parentElement.hasDomain = true;
      sortBotRows(cell.closest("tbody"));
    }
  } catch (e) {
    cell.textContent = "—";
    console.log("Domain lookup failed", e);
  }
  if (cell.isConnected) filterBotRows();
}

document.getElementById("search").addEventListener("input", filterBotRows);

document.getElementById("bot-confirm-no").addEventListener("click", () => {
  pendingBotDone = null;
  document.getElementById("bot-confirm-modal").style.display = "none";
});

document.getElementById("bot-confirm-yes").addEventListener("click", async () => {
  await confirmBotDone();
});

loadBotCustomers();
setInterval(loadBotCustomers, 20000);
