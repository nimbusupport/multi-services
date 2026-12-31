// פיצ'רים לאחר ביצוע — כל הביצועים מתחילת החודש
function requireDailySender_() {
  if (Session.getEffectiveUser().getEmail().toLowerCase() !== "support@nimbusip.com")
    throw new Error("יש להריץ מחשבון support@nimbusip.com");
}

function fetchDailyFeatures_(token) {
  if (!token) throw new Error("Run installDailyFeaturesReport");
  const response = UrlFetchApp.fetch("https://multi-services-gilt.vercel.app/api/cron/completed-features", {
    method: "post", headers: {Authorization: "Bearer " + token},
    followRedirects: false, muteHttpExceptions: true
  });
  const code = response.getResponseCode();
  if (code === 204) return null;
  if (code !== 200) throw new Error("Daily features export failed, HTTP " + code);
  const file = response.getBlob();
  if (file.getContentType() !== "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    throw new Error("Expected an Excel file");
  return file;
}

function installDailyFeaturesReport() {
  requireDailySender_();
  const user = PropertiesService.getUserProperties();
  const props = PropertiesService.getScriptProperties();
  const key = "DAILY_FEATURES_TOKEN";
  const pending = props.getProperty(key);
  const token = (pending || user.getProperty(key) || "").trim();
  if (!token) throw new Error("Add DAILY_FEATURES_TOKEN in Project Settings > Script Properties");
  console.log("Checking Excel export...");
  fetchDailyFeatures_(token);
  user.setProperty(key, token);
  if (pending && props.getProperty(key) === pending) props.deleteProperty(key);
  const triggers = ScriptApp.getProjectTriggers();
  // Remove the previous daily cancellations trigger, if installed.
  triggers.filter(t => t.getHandlerFunction() === "nimbusDailyReport")
    .forEach(t => ScriptApp.deleteTrigger(t));
  if (!triggers.some(t => t.getHandlerFunction() === "dailyFeaturesReport"))
    ScriptApp.newTrigger("dailyFeaturesReport").timeBased().everyMinutes(5).create();
  console.log("Daily features trigger ready");
}

function dailyFeaturesReport() {
  const now = new Date();
  const zone = "Asia/Jerusalem";
  if (Number(Utilities.formatDate(now, zone, "HH")) < 19) return;
  const day = Utilities.formatDate(now, zone, "yyyy-MM-dd");
  if (new Date(day + "T00:00:00Z").getUTCDay() > 4) return;
  requireDailySender_();
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty("dailyFeaturesSent") === day) return;
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return;
  try {
    if (props.getProperty("dailyFeaturesSent") === day) return;
    const file = fetchDailyFeatures_(PropertiesService.getUserProperties().getProperty("DAILY_FEATURES_TOKEN"));
    const month = day.slice(0,7);
    const period = month.slice(5) + "/" + month.slice(0,4);
    const message = {
      to: "Hana.Ohana@hot.net.il",
      subject: "Nimbus 360 | דוח פיצ'רים שבוצעו – " + period,
      body: "שלום חנה,\n\n" + (file ? "מצורפת רשימת כל הפיצ'רים שבוצעו מתחילת החודש ועד " + day + "." :
        "אין ביצועים מתחילת החודש.") + "\n\nNimbus 360"
    };
    if (file) message.attachments = [file.setName("Nimbus-Completed-Features-" + month + ".xlsx")];
    MailApp.sendEmail(message);
    props.setProperty("dailyFeaturesSent", day);
  } finally {
    lock.releaseLock();
  }
}

// דוח סטטוס חודשי מכל הגיליונות, כולל שישי ושבת.
const STATUS_REPORT_SHEETS = [
  // שם גיליון, פיצ'ר, עמודת תאריך, עמודת סטטוס, עמודת הערות, חודש לפני יום
  ["SMS", "SMS", 7, 8, 11, false],
  ["הקלטת פתיח - אולפן", "הקלטת פתיח", 7, 9, 10, false],
  ["שירות מענה - בוט", "שירות מענה - בוט", 7, 8, 11, false],
  ["שירות מענה - אנושי", "שירות מענה - אנושי", 15, 8, 11, true],
  ["m2f / f2m", "m2f / f2m", 7, 8, 11, false],
  ["איחסון הקלטות", "איחסון הקלטות", 7, 8, 11, false],
  ["שלוחות מוקלטות", "שלוחות מוקלטות", 7, 8, 11, false]
];

function installDailyStatusReport() {
  requireDailySender_();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  for (const [name] of STATUS_REPORT_SHEETS) {
    if (!ss.getSheetByName(name)) throw new Error("גיליון חסר: " + name);
  }
  const handler = "dailyStatusReport";
  if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === handler))
    ScriptApp.newTrigger(handler).timeBased().everyMinutes(1).create();
  console.log("דוח סטטוס פיצ'רים פעיל בכל יום בשעה 18:00 לפי שעון ישראל");
}

function statusReportDay_(value, monthFirst) {
  const text = value.trim().split(/[T,\s]/)[0];
  let year, month, day;
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    [year, month, day] = text.split("-").map(Number);
  } else {
    if (!/^\d{1,2}[./-]\d{1,2}[./-](\d{2}|\d{4})$/.test(text)) return "";
    [day, month, year] = text.split(/[./-]/).map(Number);
    if (year < 100) year += 2000;
    if (month > 12 || (monthFirst && day <= 12)) [day, month] = [month, day];
  }
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() + 1 !== month || date.getUTCDate() !== day) return "";
  return date.toISOString().slice(0, 10);
}

function orderDate_(value) {
  if (value instanceof Date && isFinite(value.getTime()))
    return Utilities.formatDate(value, NIMBUS_ZONE, "dd/MM/yyyy");
  const iso = statusReportDay_(String(value || ""), false);
  return iso ? iso.split("-").reverse().join("/") : "";
}

function statusReportRows_(ss, month) {
  const rows = [];
  for (const [name, label, dateCol, statusCol, notesCol, monthFirst] of STATUS_REPORT_SHEETS) {
    const sheet = ss.getSheetByName(name);
    if (!sheet) throw new Error("גיליון חסר: " + name);
    const count = sheet.getLastRow() - 1;
    if (count < 1) continue;
    const values = sheet.getRange(1, 1, count + 1, sheet.getLastColumn()).getDisplayValues();
    const headers = values.shift().map(title => title.trim());
    const site = headers.indexOf("מספר אתר");
    const agentColumns = ['מת"ל', 'מת״ל', 'מתל', 'מייל מתל', 'מייל מת"ל', 'מייל מת״ל']
      .map(title => headers.indexOf(title)).filter(i => i >= 0);
    const ordered = sheet.getRange(2, 7, count, 1).getValues();
    for (const [index, row] of values.entries()) {
      const day = statusReportDay_(row[dateCol - 1], monthFirst);
      if (day.slice(0, 7) !== month) continue;
      const agents = agentColumns.map(i => cleanAgent_(row[i])).filter(Boolean);
      const agent = agents.find(value => !value.includes("@")) || agents[0] || "";
      rows.push([day, label, row[0], row[1], row[4], row[3], site < 0 ? "" : row[site].trim(), row[5], agent,
        row[statusCol - 1].trim() || "לא הוגדר", orderDate_(ordered[index][0]), row[notesCol - 1].trim()]);
    }
  }
  rows.sort((a, b) => b[0].localeCompare(a[0]) || b[1].localeCompare(a[1], "he") || b[2].localeCompare(a[2], "he"));
  for (const row of rows) row[0] = row[0].split("-").reverse().join("/");
  rows.unshift(["תאריך", "פיצ'ר", "שם לקוח", "ח.פ לקוח", "מס' הזמנה", "מס' פרויקט", "מספר אתר", "מנהל פרויקט", 'מת"ל', "סטטוס", "תאריך הזמנה", "הערות"]);
  return rows;
}

function statusReportExcel_(rows, day) {
  const file = SpreadsheetApp.create("Nimbus-Feature-Status-" + day, Math.max(2, rows.length), rows[0].length);
  try {
    const tab = file.getSheets()[0].setName("סטטוס פיצ'רים");
    tab.setRightToLeft(true);
    tab.setFrozenRows(1);
    const range = tab.getRange(1, 1, rows.length, rows[0].length);
    range.setNumberFormat("@").setValues(rows.map(row => row.map(v => v.startsWith("=") ? "'" + v : v)));
    tab.getRange(1, 1, 1, rows[0].length).setBackground("#112b48").setFontColor("#ffffff").setFontWeight("bold");
    if (rows.length > 1) range.createFilter();
    tab.autoResizeColumns(1, rows[0].length - 1);
    tab.setColumnWidth(12, 350);
    tab.getRange(1, 12, rows.length, 1).setWrap(true);
    SpreadsheetApp.flush();
    const mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    const url = "https://www.googleapis.com/drive/v3/files/" + file.getId() + "/export?mimeType=" + encodeURIComponent(mime);
    const blob = UrlFetchApp.fetch(url, {headers: {Authorization: "Bearer " + ScriptApp.getOAuthToken()}}).getBlob();
    if (blob.getContentType() !== mime) throw new Error("ייצוא דוח הסטטוסים נכשל");
    return blob.setName("Nimbus-Feature-Status-" + day + ".xlsx");
  } finally {
    DriveApp.getFileById(file.getId()).setTrashed(true);
  }
}

function dailyStatusReport() {
  const now = new Date();
  const local = Utilities.formatDate(now, "Asia/Jerusalem", "yyyy-MM-dd HH");
  if (Number(local.slice(11)) < 18) return;
  const day = local.slice(0, 10);
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty("dailyStatusSent") === day) return;
  requireDailySender_();
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return;
  try {
    if (props.getProperty("dailyStatusSent") === day) return;
    if (Number(props.getProperty("dailyStatusRetryAt")) > now.getTime()) return;
    props.setProperty("dailyStatusRetryAt", String(now.getTime() + 5 * 60000));
    const rows = statusReportRows_(SpreadsheetApp.getActiveSpreadsheet(), day.slice(0, 7));
    const period = day.slice(5, 7) + "/" + day.slice(0, 4);
    MailApp.sendEmail({
      to: "ayelet.potash@gmail.com,hana.Ohana@hot.net.il,Noya.neria@hot.net.il",
      subject: "Nimbus 360 | דוח סטטוס פיצ'רים לחודש " + period + " | " + day,
      body: "שלום,\n\nמצורף דוח סטטוס הפיצ'רים לחודש " + period +
        " נכון ליום " + day.split("-").reverse().join("/") + ".\nמספר הרשומות בדוח: " + (rows.length - 1) + ".\n\nNimbus 360",
      attachments: [statusReportExcel_(rows, day)]
    });
    props.setProperty("dailyStatusSent", day);
  } finally {
    lock.releaseLock();
  }
}
