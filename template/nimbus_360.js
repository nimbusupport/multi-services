(() => {
  const byId = (id) => document.getElementById(id);
  const main = document.querySelector("main");
  const endpoint = main.dataset.endpoint;
  const table = byId("customer-table");
  const customerControls = byId("customer-controls");
  const customerMenu = byId("customer-menu");
  const results = byId("customer-results");
  const rows = byId("customer-rows");
  const searchRows = byId("search-rows");
  const message = byId("results-message");
  const statusMessage = byId("results-status");
  const pagination = byId("pagination");
  const next = byId("next-page");
  const summary = byId("page-summary");
  const retry = byId("retry");
  const search = byId("order-search");
  const input = byId("search-value");
  const searchField = byId("search-field");
  const clear = byId("clear-search");
  const filters = byId("order-filters");
  const technicianFilter = byId("technician-filter");
  const statusFilter = byId("status-filter");
  const scheduledFilter = byId("scheduled-filter");
  const scheduledDate = byId("scheduled-date-filter");
  const scheduledDateField = byId("scheduled-date-field");
  const clearFilters = byId("clear-filters");
  const theme = byId("theme-toggle");
  const domainEditor = byId("domain-editor");
  const themeKey = "nimbus-central-theme";
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/;
  const localDateTime = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;
  const israelDate = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Jerusalem", year: "numeric", month: "2-digit", day: "2-digit",
  });
  const filterOrder = new Intl.Collator("he");
  const shortDate = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", dateStyle: "short" });
  const fullDate = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", dateStyle: "short", timeStyle: "short" });
  const statusLabels = new Map([
    ["pending_installation", "ממתין להתקנה"],
    ["ready_for_scheduling", "מוכן לתיאום"],
    ["customer_signed", "הלקוח חתם"],
    ["signature_completed", "בוצע"],
    ["price_offer", "הצעת מחיר"],
    ["prep_for_scheduling", "הכנה לתיאום"], ["new", "חדש"], ["draft", "טיוטה"],
    ["awaiting_customer_signature", "ממתין לחתימת לקוח"],
    ["completed", "פעיל"], ["pending", "ממתין"], ["scheduled", "מתואם"],
    ["assigned", "שויך לטכנאי"], ["confirmed", "אושר"], ["in_progress", "בטיפול"],
    ["cancelled", "בוטל"], ["canceled", "בוטל"], ["failed", "נכשל"],
  ]);
  const pageSize = 10;
  const defaultPageDelay = 2000;
  const wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
  const listOrders = new Map();
  const renderedOrders = new Map();
  const renderedSearchOrders = new Map();
  const receivedCursors = new Set();
  let listCursor = null;
  let listComplete = false;
  let listLoading = false;
  let listError = null;
  let query = "";
  let queryField = "all";
  let searchRequest;
  let exactMatches = [];
  let searchError = null;
  let searchLimit = pageSize;
  let openedOrderNumber;

  function applyTheme(dark) {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    theme.setAttribute("aria-pressed", String(dark));
    theme.setAttribute("aria-label", dark ? "מעבר למצב בהיר" : "מעבר למצב כהה");
    theme.title = theme.getAttribute("aria-label");
  }

  try {
    applyTheme(localStorage.getItem(themeKey) === "dark");
  } catch {
    applyTheme(false);
  }

  theme.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    applyTheme(dark);
    try {
      localStorage.setItem(themeKey, dark ? "dark" : "light");
    } catch {
      // The theme still works when browser storage is unavailable.
    }
  });

  let feedbackTimer;
  function showFeedback(message, container = main) {
    const feedback = byId("copy-feedback");
    feedback.textContent = message;
    feedback.hidden = false;
    container.append(feedback);
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => { feedback.hidden = true; }, 2500);
  }

  function setupDomainEditor(domainField, { orderId, onSave } = {}) {
    const display = domainField.querySelector("[data-domain-display]");
    const value = domainField.querySelector("[data-domain-value]");
    const edit = domainField.querySelector("[data-domain-edit]");
    const copy = domainField.querySelector("[data-copy-button]");
    const form = domainField.querySelector("[data-domain-form]");
    const input = form.elements.customer_domain;
    const save = form.querySelector('button[type="submit"]');
    const cancel = form.querySelector("[data-domain-cancel]");

    function closeEditor() {
      form.hidden = true;
      display.hidden = false;
      edit.focus();
    }

    edit.addEventListener("click", () => {
      input.value = input.defaultValue;
      display.hidden = true;
      form.hidden = false;
      input.focus();
      input.select();
    });
    form.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !save.disabled) closeEditor();
    });
    cancel?.addEventListener("click", closeEditor);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const domain = input.value.trim();
      save.disabled = true;
      if (cancel) cancel.disabled = true;
      input.readOnly = true;
      try {
        const response = await fetch(form.action, {
          method: "PATCH",
          headers: { Accept: "application/json", "Content-Type": "application/json" },
          body: JSON.stringify({ customer_domain: domain, order_id: orderId }),
        });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.message);
        input.defaultValue = result.customer_domain;
        value.textContent = result.customer_domain || "—";
        value.classList.toggle("card-empty", !result.customer_domain);
        if (result.customer_domain) value.removeAttribute("aria-label");
        else value.setAttribute("aria-label", "אין מידע");
        if (copy) copy.hidden = !result.customer_domain;
        closeEditor();
        onSave?.(result.customer_domain);
        showFeedback("הדומיין נשמר");
      } catch (error) {
        showFeedback(error instanceof SyntaxError || !error.message ? "לא ניתן לעדכן את הדומיין כרגע" : error.message);
        input.focus();
      } finally {
        input.readOnly = false;
        save.disabled = false;
        if (cancel) cancel.disabled = false;
      }
    });
  }

  if (main.hasAttribute("data-customer-card")) {
    setupCustomerCard();
    return;
  }

  function textNode(tag, value, className = "") {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = value ?? "—";
    return node;
  }

  function formattedDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    return (dateOnly.test(value) ? shortDate : fullDate).format(date);
  }

  function statusText(value) {
    const status = String(value ?? "").trim();
    return statusLabels.get(status.toLowerCase()) ?? status;
  }

  function statusBadge(value) {
    const key = String(value ?? "").trim().toLowerCase();
    const badge = textNode("bdi", statusText(value) || "—", "status");
    badge.classList.toggle("is-active", key === "completed" || key === "signature_completed");
    badge.classList.toggle("is-draft", key === "draft");
    return badge;
  }

  function dateKey(value) {
    if (dateOnly.test(value) || localDateTime.test(value)) return value.slice(0, 10);
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const parts = Object.fromEntries(israelDate.formatToParts(date).map(({ type, value }) => [type, value]));
    return `${parts.year}-${parts.month}-${parts.day}`;
  }

  function technicianName(customer) {
    return String(customer.technician_name ?? "").trim();
  }

  function addOption(select, value) {
    if (!value) return;
    for (let index = 1; index < select.options.length; index += 1) {
      const option = select.options[index];
      if (option.value === value) return;
      if (filterOrder.compare(value, option.value) < 0) {
        select.add(new Option(value, value), option);
        return;
      }
    }
    select.add(new Option(value, value));
  }

  function addFilterOptions(customer) {
    if (!technicianFilter.disabled) addOption(technicianFilter, technicianName(customer));
    addOption(statusFilter, statusText(customer.status));
  }

  function matchingCustomers(customers) {
    const technician = technicianFilter.value;
    const status = statusFilter.value;
    const scheduled = scheduledFilter.value === "today" ? dateKey(new Date()) :
      scheduledFilter.value === "calendar" ? scheduledDate.value : "";
    return Array.from(customers).filter((customer) =>
      (!technician || technicianName(customer) === technician) &&
      (!status || statusText(customer.status) === status) &&
      (!scheduled || dateKey(customer.scheduled_date) === scheduled)
    );
  }

  function searchText(value) {
    return String(value ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();
  }

  function searchAddress(value) {
    return searchText(String(value ?? "").replace(/[,\u05be–—-]/g, " "));
  }

  function searchPhone(value) {
    return String(value ?? "").replace(/\D/g, "").replace(/^(?:00972|972)0?(?=\d)/, "0");
  }

  function customerSearch(query, field) {
    const text = searchText(query);
    const address = searchAddress(query);
    const phone = /^[+\d\s().-]+$/.test(query) ? searchPhone(query) : "";
    const fields = {
      order_number: (customer) => searchText(customer.order_number).includes(text),
      business_name: (customer) => searchText(customer.business_name).includes(text),
      business_id: (customer) => searchText(customer.business_id).includes(text),
      phone: (customer) => Boolean(phone && searchPhone(customer.phone).includes(phone)),
      address: (customer) => Boolean(address && searchAddress(customer.address).includes(address)),
      domain_number: (customer) => searchText(customer.domain_number).includes(text),
    };
    const matches = field === "all" ? Object.values(fields) : [fields[field]];
    return (customer) => matches.some((match) => match(customer));
  }

  function setupRecordingPlayer(dialog) {
    const list = dialog.querySelector(".recording-list");
    const status = dialog.querySelector("[data-recordings-status]");
    const template = dialog.querySelector("template");
    let controller;

    dialog.addEventListener("close", () => {
      controller?.abort();
      for (const audio of list.querySelectorAll("audio")) {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
      }
      list.replaceChildren();
    });

    async function addRecording(recording, index) {
      const { signal } = controller;
      const entry = template.content.firstElementChild.cloneNode(true);
      const name = entry.querySelector(".recording-name");
      const audio = entry.querySelector("audio");
      const download = entry.querySelector("a");
      const number = index + 1;
      entry.querySelector(".recording-index").textContent = number;
      name.textContent = recording.name.replace(/\.[^.]+$/, "");
      name.title = recording.name;
      download.href = recording.url + "?download=1";
      download.setAttribute("aria-label", `הורדת הקלטה ${number}`);
      audio.setAttribute("aria-label", `הקלטה ${number} — ${recording.name}`);
      audio.addEventListener("play", () => {
        for (const other of list.querySelectorAll("audio")) {
          if (other !== audio) other.pause();
        }
      });
      list.append(entry);
      const message = entry.querySelector(".recording-error");
      const originalError = message.textContent;
      audio.addEventListener("error", () => {
        if (signal.aborted) return;
        if (audio.src.startsWith("blob:")) {
          audio.src = recording.url;
          audio.preload = "metadata";
          return;
        }
        message.textContent = originalError;
        message.hidden = false;
      });
      if (!recording.preview) {
        audio.src = recording.url;
        return;
      }

      // Fetch short clips once. Seeking then stays local to the player.
      message.textContent = "טוען את קובץ ההקלטה…";
      message.hidden = false;
      try {
        const response = await fetch(recording.url + "?preview=1", { signal, cache: "no-store" });
        if (!response.ok || !response.headers.get("Content-Type")?.startsWith("audio/")) {
          throw new Error("Recording preview unavailable");
        }
        const blob = await response.blob();
        if (signal.aborted) return;
        const url = URL.createObjectURL(blob);
        signal.addEventListener("abort", () => URL.revokeObjectURL(url), { once: true });
        audio.preload = "metadata";
        audio.src = url;
      } catch {
        if (!signal.aborted) audio.src = recording.url;
      } finally {
        message.hidden = true;
      }
    }

    for (const button of main.querySelectorAll("[data-open-recordings]")) {
      button.addEventListener("click", async () => {
        controller = new AbortController();
        const { signal } = controller;
        status.textContent = "טוען הקלטות…";
        dialog.showModal();
        try {
          const featureKey = button.dataset.openRecordings;
          const options = { signal, cache: "no-store" };
          if (featureKey) {
            options.method = "POST";
            options.headers = { "Content-Type": "application/json" };
            options.body = JSON.stringify({ feature_key: featureKey });
          }
          const response = await fetch(dialog.dataset.url, options);
          if (!response.ok) throw new Error();
          const data = await response.json();
          if (signal.aborted) return;
          if (data.completed) {
            const badge = button.closest("tr").querySelector("[data-feature-status]");
            badge.textContent = "בוצע";
            badge.classList.add("is-active");
          }
          status.textContent = data.warning || (data.recordings.length ? "" : "לא נמצאו הקלטות להזמנה זו");
          data.recordings.forEach(addRecording);
        } catch {
          if (!signal.aborted) status.textContent = "לא ניתן לטעון את ההקלטות כרגע. נסו לפתוח את הנגן שוב.";
        }
      });
    }
  }

  function setupPbx(panel) {
    let active, timer, pending;
    const copy = panel.querySelector("[data-pbx-copy]");
    function hide() {
      clearTimeout(timer);
      pending?.abort();
      pending = null;
      if (copy) copy.disabled = false;
      if (!active) return;
      active.parentElement.querySelector("code").textContent = "••••••••";
      active.querySelector("span").textContent = "הצגה";
      active.setAttribute("aria-pressed", "false");
      active.disabled = false;
      active = null;
    }
    const notice = panel.querySelector("[data-pbx-notice]");
    panel.addEventListener("click", async event => {
      const button = event.target.closest("[data-pbx-target], [data-pbx-copy]");
      if (!button || !panel.dataset.url) return;
      const close = active === button;
      hide();
      if (close) return;
      if (button !== copy) active = button;
      notice.textContent = "";
      button.disabled = true;
      const controller = pending = new AbortController();
      try {
        const response = await fetch(panel.dataset.url, {
          method: "POST", cache: "no-store", signal: controller.signal,
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({target: button === copy ? "installer" : button.dataset.pbxTarget, run_id: panel.dataset.runId}),
        });
        const data = await response.json();
        if (controller.signal.aborted || panel.hidden || document.hidden) return;
        if (button === copy && data.error === "missing_password") {
          hide();
          notice.textContent = "לא בוצעה העתקה. חסרה סיסמה לאחת השלוחות.";
          return;
        }
        if (!response.ok || !data.ok) throw new Error();
        if (button === copy) {
          const {order, customer, domain, address} = copy.dataset;
          const lines = Object.entries(data.extensions).map(([number, password]) =>
            "שלוחה: " + number + "\nסיסמה: " + password);
          const message = [
            "🔧 *פרטי התקנת מרכזייה*", "",
            "📦 הזמנה: " + order.replace(/^ORD-\d{4}-/, ""),
            "🏢 לקוח: " + (customer || "—"),
            "🌐 דומיין: " + domain,
            "📍 כתובת: " + (address || "—"), "",
            "📞 *פרטי התחברות*", lines.join("\n\n"), "",
            "בהצלחה בהתקנה 🙏"
          ].join("\n");
          await navigator.clipboard.writeText(message);
          if (controller.signal.aborted) return;
          hide();
          notice.textContent = "פרטי ההתקנה וסיסמאות השלוחות הועתקו. יש לוודא את הנמען לפני ההדבקה.";
          return;
        }
        button.parentElement.querySelector("code").textContent = data.password;
        button.setAttribute("aria-pressed", "true");
        button.querySelector("span").textContent = "הסתרה";
        button.disabled = false;
        timer = setTimeout(hide, 20000);
      } catch {
        if (controller.signal.aborted) return;
        hide();
        notice.textContent = button === copy
          ? "ההעתקה נכשלה. יש לרענן את הכרטיס ולבדוק הרשאות העתקה בדפדפן."
          : "לא ניתן להציג את הסיסמה. יש לרענן את הכרטיס ולבדוק הרשאות.";
      }
    });
    document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
    window.addEventListener("pagehide", hide);
    return hide;
  }

  async function saveCardForm(form, method, fields) {
    const submit = form.querySelector('[type="submit"]');
    if (submit.disabled) return;
    const notice = form.querySelector('[role="status"]');
    submit.disabled = true;
    notice.textContent = "שומר…";
    try {
      const response = await fetch(form.dataset.url, {
        method, cache: "no-store", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({order_id: form.dataset.orderId, ...fields}),
      });
      const data = await response.json();
      if (!response.ok || !data.ok) {
        notice.textContent = data.message || "לא ניתן לשמור את הפרטים";
        submit.disabled = false;
        return;
      }
      if (form.id === "manual-pbx") {
        form.reset();
        history.replaceState(history.state, "", "#card-pbx-body");
      }
      location.reload();
    } catch {
      notice.textContent = "לא ניתן לאמת את השמירה. יש לרענן את הכרטיס";
      submit.disabled = false;
    }
  }

  function setupBusinessEditor(form) {
    const edit = byId("edit-business");
    function toggle(open) {
      form.hidden = !open;
      byId("business-details").hidden = open;
      edit.setAttribute("aria-expanded", String(open));
      form.reset();
      form.querySelector('[role="status"]').textContent = "";
      if (open) form.elements.phone_range.focus();
      else edit.focus();
    }
    edit.addEventListener("click", () => toggle(form.hidden));
    byId("cancel-business").addEventListener("click", () => toggle(false));
    form.addEventListener("submit", event => {
      event.preventDefault();
      const changes = {};
      for (const input of form.querySelectorAll("input")) {
        if (input.value !== input.defaultValue) changes[input.name] = input.value;
      }
      if (!Object.keys(changes).length) return toggle(false);
      saveCardForm(form, "PATCH", {changes, previous: JSON.parse(form.dataset.previous)});
    });
  }

  function setupManualPbx(form) {
    const list = form.querySelector("[data-extension-list]");
    const add = form.querySelector("[data-add-extension]");
    const created = form.elements.created;
    const formatter = new Intl.DateTimeFormat("sv-SE", {
      timeZone: "Asia/Jerusalem", dateStyle: "short", timeStyle: "short",
    });
    let pickedTime = false;
    function setTime() {
      const now = formatter.format(new Date()).replace(" ", "T");
      created.max = now;
      if (!pickedTime) created.value = now;
    }
    created.addEventListener("input", () => { pickedTime = true; });
    byId("card-pbx-toggle").addEventListener("click", setTime);
    setTime();
    const domain = form.elements.domain;
    const username = form.elements.username;
    const password = form.elements.password;
    const firstNumber = form.dataset.leading.split(/[–—]|\s+-\s+|-(?=0\d{7,})/, 1)[0].replace(/[\s()-]/g, "");
    let suggested = "";
    let passwordEdited = false;
    password.addEventListener("input", () => { passwordEdited = true; });
    function suggestLogin() {
      const value = domain.value.trim();
      if (!passwordEdited) {
        password.value = value && /^\+?[0-9]{3,15}$/.test(firstNumber) ? "Aa@" + firstNumber : "";
      }
      if (username.value && username.value !== suggested) return;
      suggested = value ? "cdruser@" + value + ".nimbusip.com" : "";
      username.value = suggested;
    }
    domain.addEventListener("input", suggestLogin);
    window.addEventListener("pageshow", event => {
      if (event.persisted && !password.value) suggestLogin();
    });
    suggestLogin();
    function syncButtons() {
      add.disabled = list.children.length >= 100;
      for (const button of list.querySelectorAll("button")) button.disabled = list.children.length === 1;
    }
    function appendLine(focus) {
      const row = byId("extension-inputs").content.firstElementChild.cloneNode(true);
      row.querySelector("button").addEventListener("click", () => { row.remove(); syncButtons(); });
      list.append(row);
      if (focus) row.querySelector("input").focus();
    }
    const initialRows = Math.min(100, Number(form.dataset.licenses) || 1);
    for (let i = 0; i < initialRows; i++) appendLine(false);
    syncButtons();
    add.addEventListener("click", () => { appendLine(true); syncButtons(); });
    window.addEventListener("pagehide", () => {
      for (const input of form.querySelectorAll('[type="password"]')) input.value = "";
    });
    form.addEventListener("submit", event => {
      event.preventDefault();
      const extensions = Array.from(list.children, row => {
        const [number, password] = row.querySelectorAll("input");
        return {number: number.value.trim(), password: password.value};
      });
      if (new Set(extensions.map(line => line.number)).size !== extensions.length) {
        form.querySelector('[role="status"]').textContent = "מספרי השלוחות חייבים להיות שונים";
        return;
      }
      saveCardForm(form, "POST", {
        domain: domain.value.trim(), username: username.value.trim(), password: form.elements.password.value,
        created: pickedTime ? created.value : "", extensions,
      });
    });
  }

  function setupCustomerCard() {
    if (byId("business-editor")) setupBusinessEditor(byId("business-editor"));
    if (byId("manual-pbx")) setupManualPbx(byId("manual-pbx"));
    const player = byId("recording-player");
    if (player) setupRecordingPlayer(player);
    for (const link of document.querySelectorAll("[data-card-back]")) {
      link.addEventListener("click", (event) => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        if (!document.referrer || history.length < 2) return;
        const previous = new URL(document.referrer);
        const list = new URL(link.href);
        if (previous.origin !== list.origin || previous.pathname !== list.pathname) return;
        event.preventDefault();
        history.back();
      });
    }

    if (!byId("copy-feedback")) return;

    const pbx = byId("card-pbx-body");
    const hidePbx = pbx && setupPbx(pbx);
    const panelButtons = main.querySelectorAll(".card-actions [aria-controls]");
    for (const button of panelButtons) {
      button.addEventListener("click", () => {
        hidePbx?.();
        const wasOpen = button.getAttribute("aria-expanded") === "true";
        for (const panelButton of panelButtons) {
          const open = panelButton === button && !wasOpen;
          panelButton.setAttribute("aria-expanded", String(open));
          byId(panelButton.getAttribute("aria-controls")).hidden = !open;
        }
      });
    }

    if (location.hash === "#card-pbx-body" && pbx) {
      byId("card-pbx-toggle").click();
      history.replaceState(history.state, "", location.pathname + location.search);
    }
    for (const field of main.querySelectorAll('[data-format="date"]')) {
      field.textContent = formattedDate(field.textContent);
    }
    const status = main.querySelector('[data-format="status"]');
    if (status) {
      const badge = statusBadge(status.textContent);
      badge.setAttribute("data-copy-part", "");
      status.replaceWith(badge);
    }

    const domainField = main.querySelector("[data-domain-field]");
    if (domainField) setupDomainEditor(domainField);

    const projectForm = main.querySelector("[data-project-form]");
    if (projectForm) {
      const input = projectForm.elements.project_number;
      const save = projectForm.querySelector("button");
      const hint = main.querySelector("[data-project-status]");
      const retry = main.querySelector("[data-project-retry]");
      retry.addEventListener("click", () => completeProject(true));
      async function completeProject(auto) {
        retry.hidden = true;
        input.disabled = save.disabled = true;
        hint.textContent = auto ? "מחפש פרויקט לפי ח״פ…" : "שומר…";
        try {
          const response = await fetch(projectForm.action, {
            method: "PATCH", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({order_id: projectForm.dataset.orderId, auto,
              project_number: auto ? null : input.value.trim()}),
          });
          const result = await response.json();
          if (!response.ok || !result.ok) throw new Error(result.message);
          if (result.project_number) {
            const value = document.createElement("bdi");
            value.dir = "ltr";
            value.textContent = result.project_number;
            projectForm.replaceWith(value);
            hint.textContent = result.state === "existing" ? " כבר קיים בהזמנה" :
              result.automatic ? " הושלם לפי ח״פ" : " נשמר";
            if (result.studio) {
              hint.textContent += " · " + result.studio.message;
              if (result.studio.ok) {
                for (const button of main.querySelectorAll("[data-recording-export]")) {
                  button.disabled = true;
                  button.textContent = result.studio.added ? "נוסף לגיליון" : "כבר קיים בגיליון";
                }
              }
            }
            return;
          }
          hint.textContent = result.state === "ambiguous" ?
            "נמצאו כמה פרויקטים לח״פ זה. יש להזין מספר ידנית." : "יש להזין מספר פרויקט ידנית.";
        } catch (error) {
          hint.textContent = error instanceof SyntaxError ? "בדיקת הפרויקט נכשלה" : error.message;
          if (auto) {
            retry.hidden = false;
            return;
          }
        }
        projectForm.hidden = false;
        input.disabled = save.disabled = false;
      }
      projectForm.addEventListener("submit", event => {
        event.preventDefault();
        completeProject(false);
      });
      completeProject(true);
    }

    main.addEventListener("click", async (event) => {
      const exportButton = event.target.closest("[data-recording-export]");
      if (exportButton) {
        exportButton.disabled = true;
        try {
          const response = await fetch(exportButton.dataset.recordingExport, {
            method: "POST",
            headers: { Accept: "application/json", "Content-Type": "application/json" },
            body: "{}",
          });
          const result = await response.json();
          if (!response.ok || !result.ok) throw new Error(result.message);
          exportButton.textContent = result.added ? "נוסף לגיליון" : "כבר קיים בגיליון";
          showFeedback(result.message);
        } catch (error) {
          exportButton.disabled = false;
          showFeedback(error instanceof SyntaxError || !error.message ? "לא ניתן לעדכן את גיליון האולפן כרגע" : error.message);
        }
        return;
      }
      const smsButton = event.target.closest("[data-open-sms]");
      if (smsButton) {
        smsButton.nextElementSibling.showModal();
        return;
      }
      const button = event.target.closest("[data-copy-button]");
      if (!button) return;
      let text;
      if (button.hasAttribute("data-copy-all")) {
        const rows = button.closest("table").tBodies[0].rows;
        text = Array.from(rows, (row) => Array.from(row.cells, (cell) =>
          cell.innerText.trim().replace(/\s*\n\s*/g, " ")
        ).join("\t")).join("\n");
      } else {
        const row = button.closest("[data-copy-row]");
        const parts = Array.from(row.querySelectorAll("[data-copy-part]")).filter((part) => part.closest("[data-copy-row]") === row);
        text = parts.map((part) => part.hasAttribute("data-copy-verbatim") ? part.textContent : part.textContent.trim()).filter(Boolean).join("\t");
      }
      if (!text) return;
      try {
        await copyText(text);
        showFeedback("הועתק ללוח", button.closest("dialog") || main);
      } catch {
        showFeedback("ההעתקה נכשלה", button.closest("dialog") || main);
      }
    });
  }

  async function copyText(text) {
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return;
      } catch {
        // Try the selection-based fallback when clipboard access is blocked.
      }
    }
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.className = "visually-hidden";
    const active = document.activeElement;
    document.body.append(textarea);
    textarea.select();
    try {
      if (!document.execCommand("copy")) throw new Error("Copy unavailable");
    } finally {
      textarea.remove();
      active?.focus();
    }
  }

  const customerColumns = [
    ["שם העסק", renderBusiness],
    ["ח.פ", customer => textNode("bdi", customer.business_id, "business-id")],
    ["כתובת", customer => textNode("bdi", customer.address)],
    ["דומיין", renderDomain],
    ["נוצר בתאריך", customer => textNode("bdi", formattedDate(customer.created_at), "table-date")],
    ["תואם בתאריך", customer => textNode("bdi", formattedDate(customer.scheduled_date), "table-date")],
    ["סטטוס", customer => statusBadge(customer.status)],
    ["טכנאי", customer => textNode("bdi", customer.technician_name)],
  ];

  const header = document.createElement("tr");
  for (const [label] of customerColumns) {
    const heading = textNode("th", label);
    heading.scope = "col";
    header.append(heading);
  }
  table.createTHead().replaceChildren(header);

  function renderBusiness(customer, row) {
    const open = textNode("a", customer.business_name || "שם עסק לא זמין");
    open.href = main.dataset.customerUrl.replace("__ORDER__", encodeURIComponent(customer.order_number));
    open.dir = "auto";
    open.addEventListener("click", (event) => {
      if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        openedOrderNumber = customer.order_number;
      }
    });
    row.addEventListener("click", (event) => {
      if (!event.target.closest("a, button, form") && !window.getSelection()?.toString()) open.click();
    });
    const content = document.createDocumentFragment();
    content.append(open, textNode("bdi", customer.order_number, "order-id"));
    return content;
  }

  function renderRow(customer) {
    const row = document.createElement("tr");
    for (const [label, render] of customerColumns) {
      const cell = row.insertCell();
      if (render === renderBusiness) cell.className = "business";
      else cell.dataset.label = label;
      cell.append(render(customer, row));
    }
    return row;
  }

  function renderDomain(customer) {
    const domain = String(customer.domain_number ?? "");
    if (!domainEditor || !customer.order_id) {
      return textNode("bdi", domain || "—", "customer-domain-value");
    }

    const field = document.createElement("div");
    field.className = "customer-domain";
    field.append(domainEditor.content.cloneNode(true));
    field.querySelector("[data-domain-value]").textContent = domain || "—";
    const form = field.querySelector("[data-domain-form]");
    form.action = domainEditor.dataset.action.replace("__ORDER__", encodeURIComponent(customer.order_number));
    form.elements.customer_domain.defaultValue = domain;
    setupDomainEditor(field, {
      orderId: customer.order_id,
      onSave: (savedDomain) => updateCustomerDetails(new Map([[customer.order_id, {domain_number: savedDomain}]])),
    });
    return field;
  }

  async function fetchCustomers(params, signal) {
    const searchParams = new URLSearchParams(params);
    const response = await fetch(searchParams.size ? `${endpoint}?${searchParams}` : endpoint, {
      signal,
      headers: { Accept: "application/json" },
    });
    const data = await response.json();
    if (response.ok) return data;

    const error = new Error(data.message || "טעינת הלקוחות נכשלה");
    error.retryable = response.status === 429 || response.status >= 500;
    if (response.status === 429) {
      const header = response.headers.get("Retry-After") || "60";
      const milliseconds = /^\d+$/.test(header) ? Number(header) * 1000 : Date.parse(header) - Date.now();
      error.retryAfter = Number.isFinite(milliseconds) ? Math.max(milliseconds, 1000) : 60000;
    }
    throw error;
  }

  function errorMessage(error) {
    return typeof error.retryable === "boolean" ? error.message : "טעינת הלקוחות נכשלה";
  }

  function renderOrders(body, rendered, customers) {
    const visibleIds = new Set();
    let position = body.firstElementChild;
    for (const customer of customers) {
      const orderId = customer.order_id ?? customer.order_number;
      const previous = rendered.get(orderId);
      let row = previous?.row;
      if (previous?.customer !== customer) {
        row = renderRow(customer);
        if (previous) {
          const wasFocused = previous.row.contains(document.activeElement);
          if (position === previous.row) position = row;
          previous.row.replaceWith(row);
          if (wasFocused) row.querySelector("a").focus();
        }
        rendered.set(orderId, { customer, row });
      }
      if (row !== position) body.insertBefore(row, position);
      position = row.nextElementSibling;
      visibleIds.add(orderId);
    }
    for (const [orderId, { row }] of rendered) {
      if (visibleIds.has(orderId)) continue;
      row.remove();
      rendered.delete(orderId);
    }
  }

  function filtersActive() {
    return Boolean(technicianFilter.value || statusFilter.value || scheduledFilter.value);
  }

  function updateList() {
    customerMenu.querySelector("span").hidden = !query && !filtersActive();
    if (query) {
      updateSearch();
      return;
    }
    const matches = matchingCustomers(listOrders.values());
    const count = matches.length;
    const initialLoading = listLoading && count === 0;
    renderOrders(rows, renderedOrders, matches);
    rows.hidden = false;
    searchRows.hidden = true;
    table.hidden = count === 0;
    results.setAttribute("aria-busy", String(initialLoading));
    message.hidden = count > 0 && !listError;
    statusMessage.textContent = initialLoading ? "טוען לקוחות…" :
      listError ? errorMessage(listError) :
        filtersActive() ? "לא נמצאו לקוחות שמתאימים לסינון" : "אין לקוחות בעמוד זה";
    retry.hidden = !listError || listError.retryable === false;
    pagination.hidden = count === 0;
    summary.textContent = listLoading && !listComplete ? `${count} לקוחות · טוען לקוחות נוספים…` : `${count} לקוחות`;
    next.hidden = true;
  }

  function revealNextPage() {
    if (!query) return;
    searchLimit += pageSize;
    updateSearch();
  }

  async function loadList() {
    if (listLoading || listComplete) return;
    listError = null;
    listLoading = true;
    updateList();
    try {
      while (!listComplete) {
        let data;
        try {
          data = await fetchCustomers(listCursor ? { after: listCursor } : {});
        } catch (error) {
          if (!error.retryAfter) throw error;
          await wait(error.retryAfter);
          continue;
        }
        const nextCursor = data.next_after;
        if (nextCursor !== null && (typeof nextCursor !== "string" || !nextCursor || receivedCursors.has(nextCursor))) {
          throw new Error("Invalid pagination cursor");
        }
        for (const customer of data.customers) {
          listOrders.set(customer.order_id, customer);
          addFilterOptions(customer);
        }
        listCursor = nextCursor;
        listComplete = nextCursor === null;
        if (nextCursor) receivedCursors.add(nextCursor);
        updateList();
        const nextPageDelay = data.next_page_delay_ms ?? defaultPageDelay;
        if (!listComplete && nextPageDelay > 0) await wait(nextPageDelay);
      }
    } catch (error) {
      listError = error;
    } finally {
      listLoading = false;
      updateList();
    }
  }

  function updateSearch() {
    if (!query) return;
    const usesList = queryField !== "order_number";
    const candidates = new Map(exactMatches.map((customer) => [customer.order_number, customer]));
    if (usesList) {
      const matchesQuery = customerSearch(query, queryField);
      for (const customer of listOrders.values()) {
        if (!candidates.has(customer.order_number) && matchesQuery(customer)) {
          candidates.set(customer.order_number, customer);
        }
      }
    }
    const matches = matchingCustomers(candidates.values());
    const visible = matches.slice(0, searchLimit);
    const count = visible.length;
    const loading = Boolean(searchRequest || (usesList && listLoading));
    const error = searchError || (usesList ? listError : null);
    renderOrders(searchRows, renderedSearchOrders, visible);
    rows.hidden = true;
    searchRows.hidden = false;
    table.hidden = count === 0;
    results.setAttribute("aria-busy", String(loading && count === 0));
    message.hidden = count > 0 && !error;
    const noResults = usesList ? "לא נמצאו תוצאות לחיפוש" : "לא נמצאה הזמנה עם המספר שהוזן";
    statusMessage.textContent = error ? errorMessage(error) : loading ? "טוען לקוחות…" :
      candidates.size && filtersActive() ? "לא נמצאו לקוחות שמתאימים לסינון" : noResults;
    retry.hidden = !error || error.retryable === false;
    pagination.hidden = count === 0;
    next.hidden = matches.length <= count;
    summary.textContent = `תוצאות: ${matches.length}`;
  }

  async function lookupOrder() {
    const controller = new AbortController();
    searchRequest = controller;
    searchError = null;
    updateSearch();

    try {
      const data = await fetchCustomers({ order_number: query }, controller.signal);
      if (searchRequest !== controller) return;
      exactMatches = data.customers;
      exactMatches.forEach(addFilterOptions);
    } catch (error) {
      if (searchRequest === controller) searchError = error;
    } finally {
      if (searchRequest === controller) {
        searchRequest = null;
        updateSearch();
      }
    }
  }

  function updateCustomerDetails(latest) {
    const refresh = customer => latest.has(customer.order_id)
      ? { ...customer, ...latest.get(customer.order_id) } : customer;
    for (const orderId of latest.keys()) {
      const customer = listOrders.get(orderId);
      if (customer) listOrders.set(orderId, refresh(customer));
    }
    exactMatches = exactMatches.map(refresh);
    updateList();
  }

  window.addEventListener("pageshow", async (event) => {
    if (!event.persisted || !openedOrderNumber) return;
    try {
      const data = await fetchCustomers({ order_number: openedOrderNumber });
      updateCustomerDetails(new Map(data.customers.map(customer => [customer.order_id, customer])));
    } catch {
      // A failed refresh leaves the restored list available.
    }
  });

  function toggleCustomerMenu(open) {
    customerMenu.setAttribute("aria-expanded", String(open));
    customerControls.scrollTop = 0;
    if (!open) customerMenu.focus({ preventScroll: true });
  }
  customerMenu.addEventListener("click", () => {
    toggleCustomerMenu(customerMenu.getAttribute("aria-expanded") !== "true");
  });
  customerControls.addEventListener("keydown", event => {
    if (event.key === "Escape" && customerMenu.offsetWidth) toggleCustomerMenu(false);
  });
  search.addEventListener("submit", (event) => {
    event.preventDefault();
    searchRequest?.abort();
    searchRequest = null;
    query = input.value.trim();
    if (query && customerMenu.offsetWidth) toggleCustomerMenu(false);
    customerMenu.querySelector("span").hidden = !query && !filtersActive();
    queryField = searchField.value;
    exactMatches = [];
    searchError = null;
    searchLimit = pageSize;
    clear.hidden = !query;
    const orderNumberFormat = /^(?:ORD-[0-9]{4}-)?[0-9]{1,12}$/i;
    if (query && (queryField === "order_number" || (queryField === "all" && orderNumberFormat.test(query)))) {
      lookupOrder();
    } else {
      updateList();
    }
  });
  function updateFilters() {
    const calendar = scheduledFilter.value === "calendar";
    scheduledDateField.hidden = !calendar;
    if (!calendar) scheduledDate.value = "";
    clearFilters.disabled = !filtersActive();
    searchLimit = pageSize;
    updateList();
  }

  filters.addEventListener("change", updateFilters);
  clearFilters.addEventListener("click", () => {
    technicianFilter.value = "";
    statusFilter.value = "";
    scheduledFilter.value = "";
    technicianFilter.focus();
    updateFilters();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && scheduledFilter.value === "today") {
      updateList();
    }
  });
  input.addEventListener("input", () => {
    if (query && !input.value.trim()) search.requestSubmit();
  });
  clear.addEventListener("click", () => {
    input.value = "";
    input.focus();
    search.requestSubmit();
  });
  next.addEventListener("click", revealNextPage);
  retry.addEventListener("click", () => {
    if (query && searchError) {
      lookupOrder();
    } else {
      loadList();
    }
  });
  window.addEventListener("scroll", () => {
    if (!next.hidden && next.getBoundingClientRect().top <= window.innerHeight + 250) {
      revealNextPage();
    }
  }, { passive: true });
  const controlsObserver = new ResizeObserver(() => {
    table.style.setProperty("--customer-controls-height", `${customerControls.getBoundingClientRect().height}px`);
  });
  controlsObserver.observe(customerControls);
  loadList();
})();
