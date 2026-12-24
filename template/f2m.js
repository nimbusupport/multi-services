let pendingF2mDone = null;
let savingF2m = false;
const domainRequests = new Map();

function f2mDomain(value) {
  const text = String(value || "").trim();
  return /^(accepted|missing|#N\/A|#REF!|-)$/i.test(text) ? "" : text;
}

function sortF2mRows(tbody) {
  const rows = Array.from(tbody.rows);
  rows.sort((a, b) => Number(b.hasDomain) - Number(a.hasDomain) || a.sheetRow - b.sheetRow);
  rows.forEach((row, index) => {
    if (tbody.rows[index] !== row) tbody.insertBefore(row, tbody.rows[index]);
  });
}

async function loadFallbackDomain(number, cell) {
  if (!domainRequests.has(number)) {
    domainRequests.set(number, fetch("/domain-by-order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_id: number }),
    }).then(res => res.json()).catch(() => null));
    setTimeout(() => domainRequests.delete(number), 60000);
  }
  const result = await domainRequests.get(number);
  const value = result?.ok && f2mDomain(result.domain);
  if (value && cell.isConnected) {
    cell.textContent = value;
    cell.classList.remove("missing");
    cell.parentElement.hasDomain = true;
    sortF2mRows(cell.closest("tbody"));
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function loadF2mCustomers() {
  if (pendingF2mDone || savingF2m) return;
  const res = await fetch("/f2m-data");
  const data = await res.json();
  if (pendingF2mDone || savingF2m) return;

  const tbody = document.getElementById("customers-body");
  const count = document.getElementById("waiting-count");
  const empty = document.getElementById("empty-message");

  tbody.innerHTML = "";
  count.innerText = data.count || 0;

  if (!data.count) {
    empty.style.display = "block";
    return;
  }

  empty.style.display = "none";

  data.customers.forEach((c) => {
    const domain = f2mDomain(c.domain);
    const tr = document.createElement("tr");
    tr.sheetRow = Number(c.row);
    tr.hasDomain = Boolean(domain);
    tr.innerHTML = `
      <td class="name-cell">${escapeHtml(c.name)}<br><small>${escapeHtml(c.order_id)}</small></td>
      <td class="domain-cell ${domain ? "" : "missing"}">${escapeHtml(domain || "MISSING")}</td>
      <td class="email-cell">
        <span class="email-wrap">
          <span class="email-text">${escapeHtml(c.email || "נדרשת כתובת מייל לשירות")}</span>
          <button class="copy-email-btn" type="button" data-email="${escapeHtml(c.email)}" title="העתקת מייל">
            <i class="fa-regular fa-copy"></i>
          </button>
        </span>
      </td>
      <td>
        <button class="status-btn waiting" data-row="${Number(c.row)}" ${c.can_complete === false ? "disabled" : ""}>
          בוצע
        </button>
      </td>
    `;

    tbody.appendChild(tr);
    if (!domain && c.lookup_domain) loadFallbackDomain(c.order_id, tr.querySelector(".domain-cell"));
    tr.querySelector(".status-btn").addEventListener("click", function () {
      pendingF2mDone = { row: c.row, order_id: c.order_id, email: c.email, buttonEl: this };
      document.querySelector("#f2m-confirm-modal p").textContent =
        `האם לסמן את השירות עבור ${c.name} כבוצע? כתובת המייל לקבלת ההוראות היא ${c.email}`;
      document.getElementById("f2m-confirm-modal").style.display = "flex";
    });
  });

  sortF2mRows(tbody);
  document.querySelectorAll(".copy-email-btn").forEach((btn) => {
    btn.addEventListener("click", async function () {
      await copyEmail(this.dataset.email || "", this);
    });
  });
}

async function copyEmail(email, buttonEl) {
  if (!email) return;

  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(email);
    } else {
      const input = document.createElement("input");
      input.value = email;
      document.body.appendChild(input);
      input.select();
      document.execCommand("copy");
      input.remove();
    }

    buttonEl.classList.add("copied");
    buttonEl.innerHTML = '<i class="fa-solid fa-check"></i>';
    setTimeout(() => {
      buttonEl.classList.remove("copied");
      buttonEl.innerHTML = '<i class="fa-regular fa-copy"></i>';
    }, 1200);
  } catch (err) {
    alert("שגיאה בהעתקת מייל: " + err.message);
  }
}

async function confirmF2mDone() {
  const task = pendingF2mDone;
  pendingF2mDone = null;
  document.getElementById("f2m-confirm-modal").style.display = "none";
  if (!task) return;

  const btn = task.buttonEl;
  savingF2m = true;
  btn.disabled = true;

  try {
    const res = await fetch("/f2m-done", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ row: task.row, order_id: task.order_id, email: task.email }),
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
      loadF2mCustomers();
    }, 500);
  } catch (err) {
    btn.disabled = false;
    alert("שגיאה בעדכון סטטוס: " + err.message);
  } finally {
    savingF2m = false;
  }
}

document.getElementById("search").addEventListener("input", function () {
  const term = this.value.toLowerCase();
  document.querySelectorAll("#customers-body tr").forEach((tr) => {
    tr.style.display = tr.innerText.toLowerCase().includes(term) ? "" : "none";
  });
});

document.getElementById("f2m-confirm-no").addEventListener("click", () => {
  pendingF2mDone = null;
  document.getElementById("f2m-confirm-modal").style.display = "none";
});

document.getElementById("f2m-confirm-yes").addEventListener("click", async () => {
  await confirmF2mDone();
});

document.querySelectorAll(".instruction-thumb").forEach((thumb) => {
  thumb.addEventListener("click", function () {
    const modal = document.getElementById("image-preview-modal");
    const image = document.getElementById("image-preview");
    image.src = this.dataset.previewSrc || "";
    modal.style.display = "flex";
  });
});

function closeImagePreview() {
  const modal = document.getElementById("image-preview-modal");
  const image = document.getElementById("image-preview");
  modal.style.display = "none";
  image.src = "";
}

document.getElementById("image-preview-close").addEventListener("click", closeImagePreview);
document.getElementById("image-preview-modal").addEventListener("click", (event) => {
  if (event.target.id === "image-preview-modal") {
    closeImagePreview();
  }
});

loadF2mCustomers();
setInterval(loadF2mCustomers, 20000);
