(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const columns = [7, 5, 13, 0, 3, 2, 6, 4, 1, 8, 12, 11];
  const size = 30;
  let rows = [], filtered = [], selected = null, page = 0;
  const text = (tag, value, cls = "") => {
    const node = document.createElement(tag);
    node.textContent = value;
    node.className = cls;
    return node;
  };
  const groupValue = (row, key) => key === "agents" ? row.cells[13] : row.feature;
  function ranks(items, key) {
    const counts = new Map();
    items.forEach(row => {
      const label = groupValue(row, key);
      if (!label) return;
      const id = label.toLowerCase().replace(/\s+/g, " ");
      if (!counts.has(id)) counts.set(id, {label, id, count: 0});
      counts.get(id).count++;
    });
    return [...counts.values()].sort((a,b) => b.count-a.count || a.label.localeCompare(b.label,"he"));
  }

  function showRanks(key, list, missing) {
    const host = $(key);
    host.replaceChildren();
    const add = ({label, id, count}, unknown = false) => {
      const button = text("button", "", "cancel-rank");
      button.setAttribute("aria-pressed", String(selected?.key === key && selected.id === id));
      button.style.setProperty("--share", (unknown ? 0 : 100 * count / list[0].count) + "%");
      button.append(text("span", label), text("b", count.toLocaleString("he-IL")));
      if (unknown) button.classList.add("unassigned");
      button.onclick = () => {
        selected = selected?.key === key && selected.id === id ? null : {key, id, label};
        render();
      };
      host.append(button);
    };
    list.forEach(item => add(item));
    if (missing) add({label: key === "agents" ? "ללא מת״ל מזוהה" : "ללא פיצ׳ר", id:"", count:missing}, true);
    if (!host.children.length) host.append(text("p","אין נתונים לתקופה זו"));
  }

  function render() {
    const query = $("query").value.trim().toLowerCase();
    const items = rows.filter(row => row.date.startsWith($("month").value) &&
      (!query || [row.feature,...row.cells].some(cell => cell.toLowerCase().includes(query))));
    const features = ranks(items, "features"), agents = ranks(items,"agents");
    const unknown = items.filter(r => !r.cells[13]).length;
    $("coverage").textContent = `הדירוג מבוסס על ${items.length-unknown} מתוך ${items.length} ביטולים עם מת״ל מזוהה`;
    $("totals").replaceChildren();
    function card(title, value, detail, accent) {
      const node = text("article", "", "kpi-card "+accent);
      node.append(text("span", title, "kpi-label"),text("strong",value.toLocaleString("he-IL")),text("p",detail));
      $("totals").append(node);
    }
    const leader = list => list.filter(item => item.count === list[0].count).map(item => item.label).join(" · ") || "אין נתונים";
    card("סה״כ ביטולים",items.length,"לפי הסינון שנבחר","");
    card("הפיצ׳ר המוביל בביטולים",features[0]?.count || 0,leader(features),"accent-teal");
    card("מת״ל עם הכי הרבה ביטולים",agents[0]?.count || 0,leader(agents),"accent-amber");
    card("ללא מת״ל מזוהה",unknown,"לא נכללו בדירוג המת״לים","accent-slate");
    showRanks("features",features,items.filter(r=>!r.feature).length);
    showRanks("agents",agents,unknown);
    filtered = selected ? items.filter(r=>groupValue(r,selected.key).toLowerCase().replace(/\s+/g," ") === selected.id) : items;
    $("clear-rank").hidden = !selected;
    $("clear-rank").textContent = selected ? selected.label + "  ×" : "";
    page = 0;
    showPage();
  }

  function showPage() {
    const start = page * size, end = Math.min(filtered.length,start+size);
    const body = document.querySelector(".report-table tbody");
    body.replaceChildren();
    for (const row of filtered.slice(start,end)) {
      const tr = body.insertRow();
      for (const i of columns) {
        const cell = tr.insertCell();
        cell.textContent = (i === 5 ? row.feature : row.cells[i]) || "—";
        cell.dir = i === 7 || i === 1 ? "ltr" : "auto";
        if (i === 1) cell.className = "business-id";
      }
    }
    $("prev").disabled = page === 0;
    $("next").disabled = end === filtered.length;
    $("count").textContent = filtered.length ? `${start+1}–${end} מתוך ${filtered.length} ביטולים` : "לא נמצאו ביטולים";
    document.querySelector(".cancel-scroll").scrollTop = 0;
  }

  const mail = $("cancel-mail");
  let dismiss, sending = false;
  if (mail) mail.onsubmit = async event => {
    event.preventDefault();
    if (sending || $("cancel-send").disabled) return;
    sending = true;
    $("cancel-send").setAttribute("aria-busy", "true");
    $("cancel-send").disabled = true;
    const note = $("mail-feedback");
    clearTimeout(dismiss);
    note.textContent = "";
    try {
      const response = await fetch("/feature-cancellations-send", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({email: $("cancel-recipient").value.trim(), month: $("month").value})
      });
      const result = await response.json();
      if (!response.ok || !result.ok) {
        note.className = "mail-error";
        note.textContent = result.message || "נכשל בשליחת מייל";
        return;
      }
      note.className = "mail-ok";
      note.textContent = 'דו"ח נשלח בהצלחה';
      dismiss = setTimeout(() => { note.textContent = ""; }, 3000);
    } catch {
      note.className = "mail-error";
      note.textContent = "נכשל בשליחת מייל";
    } finally {
      sending = false;
      $("cancel-send").removeAttribute("aria-busy");
      $("cancel-send").disabled = $("results").hidden;
    }
  };

  async function load() {
    if (mail) $("cancel-send").disabled = true;
    $("reload").disabled = true;
    $("notice").textContent = "טוען את גיליון הביטולים…";
    $("results").hidden = true;
    try {
      const res = await fetch("/feature-cancellations-data",{cache:"no-store"});
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error();
      rows = data.rows;
      const old = $("month").value;
      $("month").length = 1;
      for (const date of new Set(rows.map(r=>r.date.slice(0,7)).filter(Boolean))) {
        const [y,m] = date.split("-");
        $("month").add(new Option(m+"/"+y,date));
      }
      $("month").value = old;
      if (!$("month").value) $("month").selectedIndex = 0;
      const header = text("tr","");
      for (const i of columns) header.append(text("th",i===5 ? "פיצ׳ר" : data.headers[i]));
      document.querySelector(".report-table thead").replaceChildren(header);
      $("notice").textContent = "לחיצה על שורה בדירוג מסננת את רשימת הביטולים.";
      selected = null;
      render();
      $("results").hidden = false;
      if (mail) $("cancel-send").disabled = sending;
    } catch {
      $("notice").textContent = "טעינת הביטולים נכשלה. נסו לרענן את הדוח.";
    } finally { $("reload").disabled = false; }
  }
  $("prev").onclick = () => { page--; showPage(); };
  $("next").onclick = () => { page++; showPage(); };
  $("clear-rank").onclick = $("month").onchange = $("query").oninput = () => { selected = null; render(); };
  $("reset").onclick = () => { $("query").value = $("month").value = ""; selected = null; render(); };
  $("reload").onclick = load;
  load();
})();
