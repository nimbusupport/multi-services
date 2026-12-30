let pendingRecordingStorageDone = null;
const loadedDomains = new Map();

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function loadDomainByOrder(orderId, row) {
  const cell = document.getElementById("domain-" + row);
  if (!cell) return;

  if (loadedDomains.has(row)) {
    const domain = loadedDomains.get(row);
    cell.innerText = domain || "MISSING";
    cell.classList.toggle("missing", !domain);
    return;
  }

  if (!orderId) {
    loadedDomains.set(row, "");
    cell.innerText = "MISSING";
    cell.classList.add("missing");
    return;
  }

  try {
    const res = await fetch("/domain-by-order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_id: orderId }),
    });
    const data = await res.json();
    const domain = data.ok && data.domain ? data.domain : "";
    loadedDomains.set(row, domain);
    cell.innerText = domain || "MISSING";
    cell.classList.toggle("missing", !domain);
  } catch (err) {
    loadedDomains.set(row, "");
    cell.innerText = "MISSING";
    cell.classList.add("missing");
  }
}

async function loadRecordingStorageCustomers() {
  const tbody = document.getElementById("customers-body");
  const count = document.getElementById("waiting-count");
  const empty = document.getElementById("empty-message");

  const res = await fetch("/recording-storage-data");
  if (!res.ok) {
    tbody.innerHTML = "";
    count.innerText = "0";
    empty.style.display = "block";
    empty.innerText = "שגיאה בטעינת לקוחות";
    return;
  }

  const data = await res.json();
  tbody.innerHTML = "";
  count.innerText = data.count || 0;

  if (!data.count) {
    empty.style.display = "block";
    return;
  }

  empty.style.display = "none";

  const lookups = [];
  data.customers.forEach((customer) => {
    const tr = document.createElement("tr");
    const key = customer.service + "-" + customer.row;
    const extensions = customer.service === "call_recording";
    tr.innerHTML = `
      <td>${escapeHtml(customer.name)}<br><small>הזמנה ${escapeHtml(customer.order_id)}</small></td>
      <td class="domain-cell" id="domain-${escapeHtml(key)}">${escapeHtml(customer.domain || "...")}</td>
      <td>${extensions ? "שלוחות מוקלטות" : "אחסון הקלטות"}<br>
        ${escapeHtml(extensions ? customer.detail || "—" : customer.storage_size)}</td>
      <td>
        <button class="status-btn waiting" type="button" data-row="${Number(customer.row)}">
          ${escapeHtml(customer.status || "ממתין")}
        </button>
      </td>
    `;
    tbody.appendChild(tr);
    if (!customer.domain) lookups.push([customer.order_id, key]);
    const btn = tr.querySelector(".status-btn");
    btn.addEventListener("click", function () {
      pendingRecordingStorageDone = {
        customer,
        buttonEl: this,
      };
      document.getElementById("recording-storage-selection").textContent =
        [customer.name, customer.order_id, extensions ? "שלוחות מוקלטות" : "אחסון הקלטות", customer.detail]
          .filter(Boolean).join(" · ");
      document.getElementById("recording-storage-confirm-modal").style.display = "flex";
    });
  });
  // Bound requests to the CRM even when many legacy rows have no domain.
  async function loadNextDomain() {
    while (lookups.length) await loadDomainByOrder(...lookups.shift());
  }
  await Promise.all(Array.from({length: 4}, loadNextDomain));
}

async function confirmRecordingStorageDone() {
  const task = pendingRecordingStorageDone;
  pendingRecordingStorageDone = null;
  document.getElementById("recording-storage-confirm-modal").style.display = "none";
  if (!task) return;

  const btn = task.buttonEl;
  btn.disabled = true;

  try {
    const res = await fetch("/recording-storage-done", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(task.customer),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      throw new Error(data.message || "Update failed");
    }

    btn.classList.remove("waiting");
    btn.classList.add("done");
    btn.innerText = "בוצע";
    setTimeout(() => {
      btn.closest("tr").remove();
      const remaining = document.getElementById("customers-body").rows.length;
      document.getElementById("waiting-count").innerText = remaining;
      if (!remaining) document.getElementById("empty-message").style.display = "block";
    }, 500);
  } catch (err) {
    btn.disabled = false;
    alert("שגיאה בעדכון סטטוס: " + err.message);
  }
}

document.getElementById("search").addEventListener("input", function () {
  const term = this.value.toLowerCase();
  document.querySelectorAll("#customers-body tr").forEach((tr) => {
    tr.style.display = tr.innerText.toLowerCase().includes(term) ? "" : "none";
  });
});

document.getElementById("recording-storage-confirm-no").addEventListener("click", () => {
  pendingRecordingStorageDone = null;
  document.getElementById("recording-storage-confirm-modal").style.display = "none";
});

document.getElementById("recording-storage-confirm-yes").addEventListener("click", async () => {
  await confirmRecordingStorageDone();
});

loadRecordingStorageCustomers();
