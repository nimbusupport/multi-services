
/***********************
 * Nimbus – מערכת ביטולים (גרסה דינמית עם טאב "הגדרות")
 * דרישות: מעבר מיידי לביטולים לפי סטטוס, סריקה יומית X ימים, דוח חודשי.
 * אין התראות/וובהוקים למכירות.
 ***********************/

/** ===== קונפיג ברירת מחדל (נדרסים ע"י טאב "הגדרות") ===== */
const DEFAULTS = {
  RELEVANT_SHEETS: [
    "SMS",
    "שלוחות מוקלטות",
    "m2f / f2m",
    "איחסון הקלטות",
    "שירות מענה - בוט",
    "שירות מענה - אנושי",
    "הקלטת פתיח - אולפן",
    "whatsapp"
  ],
  STATUS_INSTALLED: ["בוצע"],              // אפשר להרחיב ב"הגדרות"
  STATUS_CANCEL_IMMEDIATE: ["לא מעוניין", "לא הועבר נוסח"],
  DAILY_SWEEP_DAYS: 7,                     // מספר ימים ללא שינוי סטטוס
  MONTHLY_REPORT_RECIPIENTS: ["billing@example.com"],
  MONTHLY_REPORT_SUBJECT: "דו\"ח ביטולים חודשי",
  MONTHLY_REPORT_SENDER_NAME: "Nimbus Backoffice",
  DAILY_SWEEP_TIME: "02:15",               // אינפורמטיבי בלבד
  MONTHLY_REPORT_DAY: 1,                   // יום בחודש
  MONTHLY_REPORT_HOUR: 8                   // שעה בחודש
};

const CANCEL_SHEET_NAME = "ביטולים";
const SETTINGS_SHEET_NAME = "הגדרות";
const STATUS_HEADER = "סטטוס";
const STATUS_CHANGED_AT_HEADER = "תאריך שינוי סטטוס";

const CANCEL_HEADERS = [
  "שם לקוח",
  "חפ לקוח",
  "מס פרויקט הוט",
  "מס הזמנה נימבוס",
  "סטטוס",
  "מקור גיליון",
  "סיבת ביטול",
  "תאריך ביטול",
  "נייד איש קשר",
  "סטטוס בק אופיס הוט",
  "תאריך הזמנה",
  "הערות",
  "מספר אתר",
  'מת"ל'
];
  /**
 * Runs every 1 minutes to check for new "בוצע" statuses and send emails.
 * Call this from a time-based trigger.
 */

const F2M_SENDER = "support@nimbusip.com";

function requireF2mSender_() {
  if (Session.getEffectiveUser().getEmail().toLowerCase() !== F2M_SENDER)
    throw new Error("יש להתקין את טריגר F2M מחשבון " + F2M_SENDER);
}

function installF2mTrigger() {
  requireF2mSender_();
  if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === "checkAndSendPendingEmails"))
    ScriptApp.newTrigger("checkAndSendPendingEmails").timeBased().everyMinutes(1).create();
}

function checkAndSendPendingEmails() {
  requireF2mSender_();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName("m2f / f2m");
  if (!sheet) return;
  const lastRow = sheet.getLastRow();
  if (lastRow <= 1) return;
  const data = sheet.getRange(2, 1, lastRow - 1, 10).getValues();
  for (let i = 0; i < data.length; i++) {
    const row = i + 2;
    const status = data[i][7];
    const sentDate = data[i][8];
    const email = data[i][9];
    if (status === "בוצע" && !sentDate && email) {
      sendPendingF2mRow_(sheet, row);
    }
  }
}

function sendPendingF2mRow_(sheet, row) {
  requireF2mSender_();
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(5000)) return;
  try {
    const [status, sent, address] = sheet.getRange(row, 8, 1, 3).getValues()[0];
    const email = String(address || "").trim();
    if (status !== "בוצע" || sent || !/^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$/.test(email)) return;
    sendFaxInstructionEmailHTML_(email, row);
    sheet.getRange(row, 9).setValue(Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy HH:mm"));
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
}
// זיהוי שדות עיקריים במקורות (best-effort)
const SOURCE_FIELD_CANDIDATES = {
  "שם לקוח": ["שם לקוח","שם הלקוח","לקוח"],
  "חפ לקוח": ["חפ לקוח","ח.פ","ח.פ לקוח","ת.ז/ח.פ"],
  "מס פרויקט הוט": ["מס פרויקט הוט","מס פרויקט","פרויקט הוט"],
  "מס הזמנה נימבוס": ["מס הזמנה נימבוס","מס הזמנה","הזמנה נימבוס"],
  "סטטוס": [STATUS_HEADER],
  "מספר אתר": ["מספר אתר","מס אתר","מס׳ אתר","מספר_אתר","Site Number","SiteID"] // כינויים אפשריים
};

/** ===== לוג פעולות ===== */
const LOG_SHEET_NAME = "LOGS";
const LOG_HEADERS = [
  "תאריך/שעה",      // A
  "פעולה",          // B
  "פרטים",          // C (JSON דחוס / טקסט)
  "גיליון",         // D
  "שורה",           // E
  "משתמש",          // F
  "הקשר/מקור"       // G
];

function ensureLogsSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(LOG_SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(LOG_SHEET_NAME);
    sh.getRange(1, 1, 1, LOG_HEADERS.length).setValues([LOG_HEADERS]);
    sh.setFrozenRows(1);
  } else {
    const lastCol = sh.getLastColumn();
    const hdr = lastCol ? sh.getRange(1, 1, 1, lastCol).getValues()[0] : [];
    if (!arraysEqual_(hdr.slice(0, LOG_HEADERS.length), LOG_HEADERS)) {
      sh.clear();
      sh.getRange(1, 1, 1, LOG_HEADERS.length).setValues([LOG_HEADERS]);
      sh.setFrozenRows(1);
    }
  }
  return sh;
}

/**
 * רישום לוג כללי.
 * @param {string} action
 * @param {Object|string} details
 * @param {string?} sheetName
 * @param {number?} rowNumber
 * @param {string?} context
 */
function writeLog_(action, details, sheetName, rowNumber, context) {
  try {
    const sh = ensureLogsSheet_();
    const user = (function(){
      try { return Session.getActiveUser().getEmail() || ""; } catch(e) { return ""; }
    })();

    const text = (typeof details === "string")
      ? details
      : safeStringify_(details);

    sh.appendRow([
      new Date(),
      String(action || ""),
      text,
      String(sheetName || ""),
      rowNumber || "",
      user,
      String(context || "")
    ]);
  } catch (e) {
    Logger.log("writeLog_ error: " + e);
  }
}

/** המרת אובייקט ל־JSON דחוס */
function safeStringify_(obj, maxLen=3000) {
  let s = "";
  try { s = JSON.stringify(obj, replacerCyclic_(), 0) || ""; }
  catch (e) { s = String(obj); }
  if (s.length > maxLen) s = s.slice(0, maxLen) + "…";
  return s;
}

/** טיפול בהפניות מעגליות */
function replacerCyclic_() {
  const seen = new WeakSet();
  return function(key, value) {
    if (typeof value === "object" && value !== null) {
      if (seen.has(value)) return "[Circular]";
      seen.add(value);
    }
    return value;
  };
}

/** ===== עזר: קריאת הגדרות מהטאב ===== */
function ensureSettingsSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SETTINGS_SHEET_NAME);
  if (sh) return sh;

  sh = ss.insertSheet(SETTINGS_SHEET_NAME);
  sh.getRange(1,1,1,3).setValues([["מפתח","ערך","הערות"]]);
  const seed = [
    ["רשימת לשוניות רלוונטיות", DEFAULTS.RELEVANT_SHEETS.join(";"), "שמות גיליונות מופרדים ;"],
    ["סטטוס הותקן", DEFAULTS.STATUS_INSTALLED.join(";"), "סטטוסים שנחשבים 'הותקן'"],
    ["סטטוס ביטול מיידי", DEFAULTS.STATUS_CANCEL_IMMEDIATE.join(";"), "סטטוסים שמעבירים מיד לביטולים"],
    ["ימי סף ללא שינוי", String(DEFAULTS.DAILY_SWEEP_DAYS), "מספר ימים ללא שינוי סטטוס"],
    ["רשימת תפוצה דו\"ח", DEFAULTS.MONTHLY_REPORT_RECIPIENTS.join(";"), "מיילים מופרדים ;"],
    ["נושא דו\"ח חודשי", DEFAULTS.MONTHLY_REPORT_SUBJECT, ""],
    ["שם שולח דו\"ח", DEFAULTS.MONTHLY_REPORT_SENDER_NAME, ""],
    ["שעת סריקה יומית", DEFAULTS.DAILY_SWEEP_TIME, "hh:mm (אינפורמטיבי)"],
    ["יום דו\"ח חודשי", String(DEFAULTS.MONTHLY_REPORT_DAY), "מספר יום בחודש"],
    ["שעת דו\"ח חודשי", String(DEFAULTS.MONTHLY_REPORT_HOUR), "0-23"]
  ];
  sh.getRange(2,1,seed.length,3).setValues(seed);
  sh.setFrozenRows(1);
  return sh;
}

function getConfigValue_(key) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SETTINGS_SHEET_NAME);
  if (!sh) return null;
  const last = sh.getLastRow();
  if (last < 2) return null;
  const data = sh.getRange(2,1,last-1,2).getValues();
  for (const [k,v] of data) {
    if (String(k).trim() === key) return String(v).trim();
  }
  return null;
}

function getConfigList_(key, delimiter=";") {
  const v = getConfigValue_(key);
  if (!v) return [];
  return v.split(delimiter).map(s => s.trim()).filter(Boolean);
}

function readSettings_() {
  ensureSettingsSheet_();
  return {
    RELEVANT_SHEETS: getConfigList_("רשימת לשוניות רלוונטיות").length
      ? getConfigList_("רשימת לשוניות רלוונטיות") : DEFAULTS.RELEVANT_SHEETS,
    STATUS_INSTALLED: getConfigList_("סטטוס הותקן").length
      ? getConfigList_("סטטוס הותקן") : DEFAULTS.STATUS_INSTALLED,
    STATUS_CANCEL_IMMEDIATE: getConfigList_("סטטוס ביטול מיידי").length
      ? getConfigList_("סטטוס ביטול מיידי") : DEFAULTS.STATUS_CANCEL_IMMEDIATE,
    DAILY_SWEEP_DAYS: parseInt(getConfigValue_("ימי סף ללא שינוי") || DEFAULTS.DAILY_SWEEP_DAYS, 10),
    MONTHLY_REPORT_RECIPIENTS: getConfigList_("רשימת תפוצה דו\"ח").length
      ? getConfigList_("רשימת תפוצה דו\"ח") : DEFAULTS.MONTHLY_REPORT_RECIPIENTS,
    MONTHLY_REPORT_SUBJECT: getConfigValue_("נושא דו\"ח חודשי") || DEFAULTS.MONTHLY_REPORT_SUBJECT,
    MONTHLY_REPORT_SENDER_NAME: getConfigValue_("שם שולח דו\"ח") || DEFAULTS.MONTHLY_REPORT_SENDER_NAME,
    MONTHLY_REPORT_DAY: parseInt(getConfigValue_("יום דו\"ח חודשי") || DEFAULTS.MONTHLY_REPORT_DAY, 10),
    MONTHLY_REPORT_HOUR: parseInt(getConfigValue_("שעת דו\"ח חודשי") || DEFAULTS.MONTHLY_REPORT_HOUR, 10)
  };
}

/** ===== תפריט ===== */
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("ניהול ביטולים")
    .addItem("התקן סריקת SMS ודוח ביטולים שבועי", "installNimbusAutomation")
    .addItem("בדיקת ביטולי SMS ללא שינוי", "previewNimbusCancellations")
    .addItem("התקן טריגרים", "installTriggers")
    .addItem("סריקה יומית עכשיו", "timeDailySweep")
    .addItem("שלח דוח חודשי עכשיו", "timeMonthlyReport")
    .addItem('העבר "תאריך שינוי סטטוס" לסוף בכל הלשוניות', "addStatusChangeAtEndAll")
    .addItem('צור/עדכן טאב "הגדרות"', "ensureSettingsSheet_")
    .addToUi();

  ensureCancelSheet_();
  ensureSettingsSheet_();
  ensureLogsSheet_(); // חדש: ודא טאב לוגים קיים
  writeLog_("פתיחת קובץ", {sheetsReady:true}, null, null, "onOpen");
}

/** ===== טריגרים ===== */
function installTriggers() {
  // ניקוי טריגרים ישנים
  ScriptApp.getProjectTriggers().forEach(t => {
    if (["handleOnEdit","timeDailySweep","timeMonthlyReport"].includes(t.getHandlerFunction())) ScriptApp.deleteTrigger(t);
  });

  // onEdit
  ScriptApp.newTrigger("handleOnEdit")
    .forSpreadsheet(SpreadsheetApp.getActive())
    .onEdit()
    .create();

  // יומי (02:15)
  ScriptApp.newTrigger("timeDailySweep")
    .timeBased()
    .atHour(2).nearMinute(15)
    .everyDays(1)
    .create();

  // חודשי (ללא everyMonths!)
  const s = readSettings_();
  const day = isFinite(s.MONTHLY_REPORT_DAY) && s.MONTHLY_REPORT_DAY >= 1 && s.MONTHLY_REPORT_DAY <= 28
    ? s.MONTHLY_REPORT_DAY : DEFAULTS.MONTHLY_REPORT_DAY;
  const hour = isFinite(s.MONTHLY_REPORT_HOUR) && s.MONTHLY_REPORT_HOUR >= 0 && s.MONTHLY_REPORT_HOUR <= 23
    ? s.MONTHLY_REPORT_HOUR : DEFAULTS.MONTHLY_REPORT_HOUR;

  ScriptApp.newTrigger("timeMonthlyReport")
    .timeBased()
    .onMonthDay(day)
    .atHour(hour)
    .create();

  SpreadsheetApp.getUi().alert("טריגרים הותקנו: onEdit + יומי + חודשי");
  writeLog_("התקנת טריגרים", {installed:["onEdit","daily","monthly"], day, hour}, null, null, "installTriggers");
}

/** ===== onEdit מותקן ===== */
const BOT_CANCEL_SHEET = "שירות מענה - בוט";
const BOT_NO_ANSWER = "לא עונה 3";

function isBotNoAnswer_(name, value) {
  return name === BOT_CANCEL_SHEET && String(value || "").trim().replace(/\s+/g, " ") === BOT_NO_ANSWER;
}

function sweepBotNoAnswer_(sheet, first = 2, last = sheet.getLastRow()) {
  if (last < first || sheet.getName() !== BOT_CANCEL_SHEET) return;
  const col = getHeaderMap_(sheet)[STATUS_HEADER];
  if (!col) return;
  const statuses = sheet.getRange(first,col,last-first+1,1).getDisplayValues();
  for (let i=statuses.length-1; i>=0; i--) {
    if (isBotNoAnswer_(sheet.getName(), statuses[i][0]))
      tryMoveToCancel_(sheet,first+i,BOT_NO_ANSWER);
  }
}

const HUMAN_SHEET = "שירות מענה - אנושי";
const HUMAN_STATUSES = ["מבוטל", "לא מעוניין"];

function sweepHuman_(sheet, first = 2, last = sheet.getLastRow()) {
  if (last < first || sheet.getName() !== HUMAN_SHEET || getHeaderMap_(sheet)[STATUS_HEADER] !== 8) return;
  const statuses = sheet.getRange(first,8,last-first+1,1).getDisplayValues();
  for (let i=statuses.length-1; i>=0; i--) {
    const status = statuses[i][0].trim();
    if (HUMAN_STATUSES.includes(status)) tryMoveToCancel_(sheet,first+i,status);
  }
}

const RECORDING_SERVICES = ["שלוחות מוקלטות", "איחסון הקלטות"];
const RECORDING_CANCEL_STATUSES = ["בוטל", "לא מעוניין"];

function sweepRecordingServices_(sheet, first = 2, last = sheet.getLastRow(), edited = false) {
  if (!RECORDING_SERVICES.includes(sheet.getName()) || last < first) return;
  const headers = getHeaderMap_(sheet);
  if (headers[STATUS_HEADER] !== 8 || headers["מס הזמנה נימבוס"] !== 5) return;
  const rows = sheet.getRange(first, 5, last - first + 1, 4).getDisplayValues();
  const now = new Date();
  for (let i = rows.length - 1; i >= 0; i--) {
    const status = rows[i][3].trim();
    if (!rows[i][0].trim()) continue;
    const row = first + i;
    if (RECORDING_CANCEL_STATUSES.includes(status)) {
      tryMoveToCancel_(sheet, row, status);
    } else if (edited) {
      if (headers[STATUS_CHANGED_AT_HEADER] === 17) sheet.getRange(row, 17).setValue(now);
      if (status === "בוצע" && headers["תאריך ביצוע"] === 9) {
        const date = sheet.getRange(row, 9);
        if (!date.getValue()) date.setNumberFormat("dd/MM/yyyy").setValue(now);
      }
    }
  }
}

function handleOnEdit(e) {
  if (!e || !e.range) return;

  const sheet = e.range.getSheet();
  const name = sheet.getName();
  if (RECORDING_SERVICES.includes(name)) {
    if (e.range.getColumn() <= 8 && e.range.getLastColumn() >= 8)
      sweepRecordingServices_(sheet, Math.max(2, e.range.getRow()), Math.min(sheet.getLastRow(), e.range.getLastRow()), true);
    return;
  }
  if (name === HUMAN_SHEET && e.range.getColumn() <= 8 && e.range.getLastColumn() >= 8 &&
      (e.range.getNumRows() > 1 || e.range.getColumn() !== 8 || HUMAN_STATUSES.includes(String(e.range.getValue()).trim()))) {
    sweepHuman_(sheet, Math.max(2,e.range.getRow()), e.range.getLastRow());
    return;
  }
  if (name === BOT_CANCEL_SHEET && e.range.getColumn() <= 8 && e.range.getLastColumn() >= 8) {
    if (e.range.getNumRows() > 1 || e.range.getColumn() !== 8 || isBotNoAnswer_(name,e.range.getValue())) {
      sweepBotNoAnswer_(sheet, Math.max(2,e.range.getRow()), e.range.getLastRow());
      // A bulk edit may move rows. Do not process a shifted row as a new edit.
      return;
    }
  }
  const s = readSettings_();

  const row = e.range.getRow();
  if (row <= 1) return; // header

  if (name === "SMS") {
    const last = Math.min(e.range.getLastRow(), sheet.getLastRow());
    if (last >= row) {
      if (sheet.getRange(1,17).getDisplayValue().trim() !== STATUS_CHANGED_AT_HEADER)
        throw new Error("יש לבדוק את כותרת עמודה Q בגיליון SMS");
      const rows = sheet.getRange(row,1,last-row+1,17).getValues();
      if (e.range.getColumn() <= 8 && e.range.getLastColumn() >= 8 &&
          e.range.getLastColumn() < 17 &&
          (last > row || e.range.getNumColumns() > 1 || String(e.oldValue || "").trim() !== String(rows[0][7]).trim())) {
        sheet.getRange(row,17,last-row+1,1).setValue(new Date());
      }
      updateSmsWaitingStatuses_(sheet, rows, row);
    }
    handleSmsNoTextEmailOnEdit_(e);
  }
  // ⛔ Only after that → filter relevant sheets
  if (!s.RELEVANT_SHEETS.includes(name)) return;

  const headers = getHeaderMap_(sheet);

  // ודא שקיימת העמודה ואז שים תאריך התחלתי אם חסר
  ensureStatusChangedAtColumn_(sheet, headers);
  setInitialStatusChangedDateIfNeeded_(sheet, row, headers);

  // לוג על העריכה
  writeLog_("עריכה", {
    rangeA1: e.range.getA1Notation(),
    oldValue: e.oldValue,
    value: e.value
  }, name, row, "handleOnEdit");

  const editedCol = e.range.getColumn();
  const statusCol = headers[STATUS_HEADER];

  // אם נערך הסטטוס: עדכן תאריך ושקול מעבר מיידי לביטולים
  if (statusCol && editedCol === statusCol) {
    const statusVal = getCell_(sheet, row, statusCol);
    if (name !== SMS_SHEET_NAME) sheet.getRange(row, headers[STATUS_CHANGED_AT_HEADER]).setValue(new Date());
    writeLog_("עדכון סטטוס", {status: String(statusVal)}, name, row, "handleOnEdit");
    if (name === "SMS" && String(statusVal).trim() === NIMBUS_NO_TEXT) return;
    if (s.STATUS_CANCEL_IMMEDIATE.includes(String(statusVal).trim())) {
      tryMoveToCancel_(sheet, row, "ביטול מיידי לפי סטטוס");
    }
  }
    // 🔔 אם מדובר בגיליון m2f / f2m – הפעל שליחת מייל אוטומטית
  if (name === "m2f / f2m") {
    handleM2FEmailOnEdit_(e);   // קריאה לפונקציה שתשלח מייל
  }
}

/** חותמת זמן ראשונית לשורה חדשה אם חסר "תאריך שינוי סטטוס" */
function setInitialStatusChangedDateIfNeeded_(sheet, row, headers) {
  const changedCol = headers[STATUS_CHANGED_AT_HEADER];
  if (!changedCol) {
    ensureStatusChangedAtColumn_(sheet, headers);
  }
  const col = headers[STATUS_CHANGED_AT_HEADER];
  const curr = sheet.getRange(row, col).getValue();
  if (curr) return; // כבר יש תאריך

  const lastCol = sheet.getLastColumn();
  if (lastCol <= 1) return;

  const rowVals = sheet.getRange(row, 1, 1, lastCol).getValues()[0];
  let hasContent = false;
  for (let c = 1; c <= lastCol; c++) {
    if (c === col) continue;
    const v = rowVals[c - 1];
    if (v !== "" && v !== null) { hasContent = true; break; }
  }
  if (!hasContent) return;

  sheet.getRange(row, col).setValue(new Date());
}

/** ===== סריקה יומית: כלל 2 ===== */
function timeDailySweep() {
  const started = new Date();
  let moved = 0, touched = 0;

  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const s = readSettings_();
    const days = Math.max(1, parseInt(s.DAILY_SWEEP_DAYS || DEFAULTS.DAILY_SWEEP_DAYS, 10));
    const thresholdMs = days * 24 * 60 * 60 * 1000;
    const now = Date.now();

    s.RELEVANT_SHEETS.forEach(shName => {
      if (RECORDING_SERVICES.includes(shName)) return;
      const sh = ss.getSheetByName(shName);
      if (!sh) return;

      const headers = getHeaderMap_(sh);
      ensureStatusChangedAtColumn_(sh, headers);

      const lastRow = sh.getLastRow();
      if (lastRow <= 1) return;

      const statusCol = headers[STATUS_HEADER];
      const changedAtCol = headers[STATUS_CHANGED_AT_HEADER];
      if (!statusCol || !changedAtCol) return;

      const rng = sh.getRange(2, 1, lastRow - 1, sh.getLastColumn());
      const values = rng.getValues();

      // מלמטה למעלה
      for (let i = values.length - 1; i >= 0; i--) {
        const rowIdx1 = i + 2;
        const statusVal = String(values[i][statusCol - 1] || "").trim();

        // "הותקן"? לא נוגעים
        if (s.STATUS_INSTALLED.includes(statusVal)) continue;

        const changedAt = values[i][changedAtCol - 1];
        if (!changedAt) {
          sh.getRange(rowIdx1, changedAtCol).setValue(new Date());
          continue;
        }

        const ts = (changedAt instanceof Date) ? changedAt.getTime() : Date.parse(changedAt);
        if (!isFinite(ts)) {
          sh.getRange(rowIdx1, changedAtCol).setValue(new Date());
          continue;
        }

        // ✅ Delete only if status == "נשלחה הודעה" and unchanged for 7+ days
        if (now - ts >= thresholdMs) {
         const statusText = String(values[i][statusCol - 1] || "").trim();
        if (statusText === "נשלחה הודעה") {
         moved++;
         tryMoveToCancel_(sh, rowIdx1, `חוסר תזוזה ${days} ימים (סטטוס נשלחה הודעה)`);
        }
}

        touched++;
      }
    });
  } finally {
    lock.releaseLock();
    writeLog_("סריקה יומית", {started, moved, touched}, null, null, "timeDailySweep");
  }
}

/** ===== דוח חודשי ===== */
function timeMonthlyReport() {
  const sh = ensureCancelSheet_();
  const headers = getHeaderMap_(sh);
  const s = readSettings_();

  const cancelDateCol = headers["תאריך ביטול"];
  if (!cancelDateCol) {
    SpreadsheetApp.getUi().alert("חסר שדה 'תאריך ביטול' בגיליון ביטולים");
    writeLog_("דוח חודשי", {error:"חסר שדה תאריך ביטול"}, "ביטולים", null, "timeMonthlyReport");
    return;
  }

  const lastRow = sh.getLastRow();
  if (lastRow <= 1) {
    writeLog_("דוח חודשי", {count:0, note:"אין רשומות"}, "ביטולים", null, "timeMonthlyReport");
    return;
  }

  // טווח החודש הקודם
  const now = new Date();
  const firstOfThisMonth = new Date(now.getFullYear(), now.getMonth(), 1);
  const firstOfPrev = new Date(firstOfThisMonth);
  firstOfPrev.setMonth(firstOfPrev.getMonth() - 1);
  const endOfPrev = new Date(firstOfThisMonth - 1);

  const rows = sh.getRange(2, 1, lastRow - 1, sh.getLastColumn()).getValues();
  const hdrRow = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0];

  const selected = [hdrRow];
  rows.forEach(r => {
    const d = r[cancelDateCol - 1];
    const ts = d instanceof Date ? +d : Date.parse(d);
    if (!isFinite(ts)) return;
    const dt = new Date(ts);
    if (dt >= firstOfPrev && dt <= endOfPrev) {
      r[10] = orderDate_(r[10]);
      r[13] = cleanAgent_(r[13]);
      selected.push(r);
    }
  });

  if (selected.length <= 1) {
    MailApp.sendEmail({
      to: s.MONTHLY_REPORT_RECIPIENTS.join(","),
      subject: s.MONTHLY_REPORT_SUBJECT + " – אין ביטולים בחודש הקודם",
      htmlBody: `<p style="font-family:Arial">אין ביטולים לתקופת ${formatDate_(firstOfPrev)} – ${formatDate_(endOfPrev)}.</p>`,
      name: s.MONTHLY_REPORT_SENDER_NAME
    });
    writeLog_("דוח חודשי", {count:0, note:"אין ביטולים בחודש הקודם"}, "ביטולים", null, "timeMonthlyReport");
    return;
  }

  const csv = selected.map(row => row.map(cell => toCsvCell_(cell)).join(",")).join("\n");
  const blob = Utilities.newBlob(csv, "text/csv", "cancellations_last_month.csv");

  MailApp.sendEmail({
    to: s.MONTHLY_REPORT_RECIPIENTS.join(","),
    subject: s.MONTHLY_REPORT_SUBJECT,
    htmlBody: `<p style="font-family:Arial">מצ״ב דו״ח ביטולים עבור התקופה ${formatDate_(firstOfPrev)} – ${formatDate_(endOfPrev)}.</p>`,
    attachments: [blob],
    name: s.MONTHLY_REPORT_SENDER_NAME
  });

  writeLog_("דוח חודשי", {count: selected.length - 1}, "ביטולים", null, "timeMonthlyReport");
}

/** ===== מעבר לביטולים ===== */

function tryMoveToCancel_(sourceSheet, row1Based, reason) {
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) return;

  const props = PropertiesService.getDocumentProperties();
  const guardKey = `moving_${sourceSheet.getSheetId()}_${row1Based}`;
  try {
    if (props.getProperty(guardKey)) return;
    props.setProperty(guardKey, "1");

    const srcHeaders = getHeaderMap_(sourceSheet);
    const sourceRange = sourceSheet.getRange(row1Based, 1, 1, sourceSheet.getLastColumn());
    const rowVals = sourceRange.getDisplayValues()[0];
    const statusCol = srcHeaders["סטטוס"];
    const statusVal = statusCol ? String(rowVals[statusCol - 1]).trim() : "";

    const sheetName = sourceSheet.getName();
    const botCancellation = isBotNoAnswer_(sheetName,statusVal);
    if (reason === BOT_NO_ANSWER && !botCancellation) return;
    if (botCancellation) reason = BOT_NO_ANSWER;
    let allowedStatuses = [];
    let allowByInactivity = false;

    if (sheetName === "SMS" && statusVal === NIMBUS_NO_TEXT) return;
    // 🔹 Custom logic per sheet
    switch (sheetName) {
      case "שלוחות מוקלטות":
      case "איחסון הקלטות":
        if (statusCol !== 8 || !RECORDING_CANCEL_STATUSES.includes(statusVal) || statusVal !== reason) return;
        allowedStatuses = RECORDING_CANCEL_STATUSES;
        break;
      case HUMAN_SHEET:
        if (statusCol !== 8 || (HUMAN_STATUSES.includes(reason) && reason !== statusVal)) return;
        allowedStatuses = HUMAN_STATUSES;
        reason = statusVal;
        break;

      case "SMS":
        allowedStatuses = ["לא מעוניין", "לא הועבר נוסח"];
        allowByInactivity = false; // never by inactivity
        break;

      case "הקלטת פתיח - אולפן":
        allowedStatuses = ["לא מעוניין", "לא הועבר נוסח"];
        allowByInactivity = true; // also move "ממתין" after 7+ days
        break;

      default:
        // fallback to config defaults
        const s = readSettings_();
        allowedStatuses = s.STATUS_CANCEL_IMMEDIATE || ["לא מעוניין", "לא הועבר נוסח"];
        allowByInactivity = true;
    }

    const isInactivityMove = allowByInactivity && reason && reason.includes("סטטוס נשלחה הודעה");

    // ❌ skip if not one of the allowed statuses or inactivity condition
    if (!botCancellation && !allowedStatuses.includes(statusVal) && !isInactivityMove) {
      writeLog_("דילוג על מחיקה", {status: statusVal, reason, note: "לא עומד בתנאי מחיקה"},
        sheetName, row1Based, "tryMoveToCancel_");
      return;
    }

    const outputRow = CANCEL_HEADERS.map(hName => {
  switch (hName) {
    case "שם לקוח":
      return pickFirstAvailable_(srcHeaders, rowVals, SOURCE_FIELD_CANDIDATES["שם לקוח"]);

    case "חפ לקוח":
      return pickFirstAvailable_(srcHeaders, rowVals, SOURCE_FIELD_CANDIDATES["חפ לקוח"]);

    case "מס פרויקט הוט":
      return pickFirstAvailable_(srcHeaders, rowVals, SOURCE_FIELD_CANDIDATES["מס פרויקט הוט"]);

    case "מס הזמנה נימבוס":
      return pickFirstAvailable_(srcHeaders, rowVals, SOURCE_FIELD_CANDIDATES["מס הזמנה נימבוס"]);

    case "סטטוס":
      return botCancellation ? BOT_NO_ANSWER : statusVal;

    case "מקור גיליון":
      return sheetName;

    case "סיבת ביטול":
      return reason;

    case "תאריך ביטול":
      return new Date();

    case "תאריך הזמנה":
      return orderDate_(sourceRange.getValues()[0][6]);

    case "נייד איש קשר":
      return pickFirstAvailable_(srcHeaders, rowVals, ["נייד איש קשר","טלפון","נייד","מספר טלפון"]);

    case "הערות":
      return cancellationNotes_(sheetName, srcHeaders, rowVals);


    case 'מת"ל':
      return cancellationAgent_(sheetName, srcHeaders, rowVals);

    case "מספר אתר":
      return pickFirstAvailable_(srcHeaders, rowVals, SOURCE_FIELD_CANDIDATES["מספר אתר"]);

    default:
      return "";
  }
});


    const cancelSheet = ensureCancelSheet_();
    const key = nimbusOrderKey_(outputRow[3]);
    if (!key && (botCancellation || RECORDING_SERVICES.includes(sheetName))) return;
    const last = cancelSheet.getLastRow();
    if ((botCancellation || sheetName === HUMAN_SHEET || RECORDING_SERVICES.includes(sheetName)) && key && last > 1 && cancelSheet.getRange(2,3,last-1,4).getDisplayValues().some(
      ([project,order,,source]) => source.trim() === sheetName && nimbusOrderKey_(order) === key &&
        (!project || !outputRow[2] || project.trim() === String(outputRow[2]).trim())
    )) return;
    if (last === cancelSheet.getMaxRows()) cancelSheet.insertRowAfter(last);
    const target = cancelSheet.getRange(last+1,1,1,CANCEL_HEADERS.length);
    target.setNumberFormat("@");
    cancelSheet.getRange(last+1,8).setNumberFormat("dd/MM/yyyy HH:mm");
    target.setValues([outputRow.map(v => typeof v === "string" && v.startsWith("=") ? "'"+v : v)]);
    SpreadsheetApp.flush();
    const written = target.getDisplayValues()[0];
    if (!written[7] || outputRow.some((v,i)=>i!==7 && String(v)!==written[i]))
      throw new Error("לא ניתן לאמת את שורת הביטול");
    if (!arraysEqual_(sourceRange.getDisplayValues()[0],rowVals)) return;
    writeLog_("הועבר לביטולים", {reason, output: outputRow}, sheetName, row1Based, "tryMoveToCancel_");

    // delete original row
    sourceSheet.deleteRow(row1Based);

  } finally {
    try { props.deleteProperty(guardKey); } catch (e) {}
    try { lock.releaseLock(); } catch (e) {}
  }
}




/** ===== עמודת "תאריך שינוי סטטוס" לסוף בכל הטאבים ===== */
function addStatusChangeAtEndAll() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const s = readSettings_();
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    s.RELEVANT_SHEETS.forEach(name => {
      const sh = ss.getSheetByName(name);
      if (!sh) return;
      ensureStatusChangedAtEnd_(sh);
    });
    SpreadsheetApp.getUi().alert('הושלם: "תאריך שינוי סטטוס" בסוף כל הלשוניות הרלוונטיות.');
  } finally {
    lock.releaseLock();
    writeLog_('יישור "תאריך שינוי סטטוס"', {result:"done"}, null, null, "addStatusChangeAtEndAll");
  }
}

function ensureStatusChangedAtEnd_(sheet) {
  if (["SMS","הקלטת פתיח - אולפן","שירות מענה - בוט"].includes(sheet.getName())) return;
  const headers = getHeaderMap_(sheet);
  const lastCol = sheet.getLastColumn();

  if (lastCol === 0) {
    sheet.getRange(1, 1).setValue(STATUS_CHANGED_AT_HEADER);
    sheet.setFrozenRows(1);
    writeLog_("וידוא עמודת תאריך שינוי סטטוס", {created:true}, sheet.getName(), 1, "ensureStatusChangedAtEnd_");
    return;
  }
  const existCol = headers[STATUS_CHANGED_AT_HEADER];
  if (!existCol) {
    const targetCol = lastCol + 1;
    sheet.getRange(1, targetCol).setValue(STATUS_CHANGED_AT_HEADER);
    sheet.setFrozenRows(1);
    writeLog_("וידוא עמודת תאריך שינוי סטטוס", {addedAt: targetCol}, sheet.getName(), 1, "ensureStatusChangedAtEnd_");
    return;
  }
  if (existCol === lastCol) {
    writeLog_("וידוא עמודת תאריך שינוי סטטוס", {alreadyLast:true}, sheet.getName(), 1, "ensureStatusChangedAtEnd_");
    return;
  }

  const targetCol = lastCol + 1;
  sheet.insertColumnAfter(lastCol);
  sheet.getRange(1, targetCol).setValue(STATUS_CHANGED_AT_HEADER);

  if (sheet.getLastRow() > 1) {
    const numRows = sheet.getLastRow() - 1;
    const srcRange = sheet.getRange(2, existCol, numRows, 1);
    const dstRange = sheet.getRange(2, targetCol, numRows, 1);
    dstRange.setValues(srcRange.getValues());
  }
  sheet.deleteColumn(existCol);
  writeLog_("וידוא עמודת תאריך שינוי סטטוס", {movedFrom: existCol, movedTo: targetCol}, sheet.getName(), 1, "ensureStatusChangedAtEnd_");
}

/** ===== עזרים כלליים ===== */
function ensureCancelSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(CANCEL_SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(CANCEL_SHEET_NAME);
    sh.getRange(1, 1, 1, CANCEL_HEADERS.length).setValues([CANCEL_HEADERS]);
    sh.setFrozenRows(1);
  } else {
    const lastCol = sh.getLastColumn();
    const hdr = lastCol ? sh.getRange(1, 1, 1, lastCol).getValues()[0] : [];
    const equal = arraysEqual_(hdr.slice(0, CANCEL_HEADERS.length), CANCEL_HEADERS);
    if (!equal) throw new Error("כותרות ביטולים השתנו. יש לבדוק את מיקום העמודות");
  }
  return sh;
}

function getHeaderMap_(sheet) {
  const lastCol = sheet.getLastColumn();
  if (!lastCol) return {};
  const hdr = sheet.getRange(1, 1, 1, lastCol).getValues()[0];
  const map = {};
  for (let i = 0; i < hdr.length; i++) {
    const name = String(hdr[i] || "").trim();
    if (name) map[name] = i + 1;
  }
  return map;
}

function ensureStatusChangedAtColumn_(sheet, headers) {
  if (!headers[STATUS_CHANGED_AT_HEADER]) {
    const col = sheet.getLastColumn() + 1;
    sheet.getRange(1, col).setValue(STATUS_CHANGED_AT_HEADER);
    sheet.setFrozenRows(1);
    headers[STATUS_CHANGED_AT_HEADER] = col;
    writeLog_("הוספת עמודת תאריך שינוי סטטוס", {col}, sheet.getName(), 1, "ensureStatusChangedAtColumn_");
  }
}

let nimbusAgentsByOrder_;
function nimbusAgentIndex_() {
  if (nimbusAgentsByOrder_) return nimbusAgentsByOrder_;
  const index = new Map();
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName("Nimbus_SalesAgents");
  if (sheet) {
    const [header,...rows] = sheet.getDataRange().getDisplayValues();
    if (!arraysEqual_(header,["מס הזמנה נימבוס","מס פרויקט הוט",'מת"ל']))
      throw new Error("כותרות גיליון המת״לים השתנו");
    for (const [order,project,agent] of rows) {
      const key = nimbusOrderKey_(order);
      if (!key) continue;
      if (!index.has(key)) index.set(key,[]);
      index.get(key).push({order,project,agent});
    }
  }
  nimbusAgentsByOrder_ = index;
  return index;
}

function cancellationNotes_(sheetName, headers, row) {
  // SMS has another notes column in P. The cancellation note is in K.
  const col = sheetName === "SMS" ? 11 : headers["הערות"];
  return String(row[col-1] || "");
}

const CANCELLATION_AGENT_ALIASES = new Map([
  ["avi.josef@hot.net.il","אבי יוסף"],
  ["nir.cohen@hot.net.i","ניר כהן"],
  ["nir.cohen@hot.net.il","ניר כהן"],
  ["כהן,ניר","ניר כהן"],
  ["ariel.vashdi@hot.net.il","אריאל ושדי"],
  ["elyasaf.kimhi@hot.net.il","אליאסף קמחי"],
  ["hezi.sharabi@hot.net.il","שרעבי חזי"],
  ["khouri.imtanes@hot.net.il","חורי מטאנס"],
  ["nisim.abo.sheh@hot.net.il","ניסים אבו שאח"],
  ["בוקובזה,פרדי רז","רז בוקובזה"],
  ["raz.bokobza@hot.net.il","רז בוקובזה"]
]);

function cleanAgent_(value) {
  const text = String(value || "").trim();
  const key = text.toLowerCase().replace(/\s*,\s*/g, ",");
  if (CANCELLATION_AGENT_ALIASES.has(key)) return CANCELLATION_AGENT_ALIASES.get(key);
  if (/^[^@\s=,;]+@[^@\s,;]+\.[^@\s,;]+$/.test(text)) return text;
  return /^[^=#]/.test(text) && !/[@\d]/.test(text) && /[a-zא-ת]/i.test(text) ? text : "";
}

function cancellationAgent_(sheetName, headers, row) {
  const fields = ['מת"ל','מת״ל','מתל','מייל מתל','מייל מת"ל','מייל מת״ל','דוא"ל מת"ל'];
  const values = fields.map(field => cleanAgent_(row[headers[field]-1])).filter(Boolean);
  const direct = values.find(v => !v.includes("@"));
  if (direct) return direct;
  const read = name => String(pickFirstAvailable_(headers,row,SOURCE_FIELD_CANDIDATES[name])).trim();
  const order = read("מס הזמנה נימבוס").toUpperCase();
  const project = read("מס פרויקט הוט");
  const key = nimbusOrderKey_(order);
  if (key) {
    const matches = (nimbusAgentIndex_().get(key) || []).filter(item =>
      (!order.startsWith("ORD-") || item.order === order) &&
      (!project || !item.project || project === item.project));
    if (matches.length === 1) {
      const agent = cleanAgent_(matches[0].agent);
      if (agent && !agent.includes("@")) return agent;
      if (agent) values.push(agent);
    }
  }
  return values[0] || "";
}

function pickFirstAvailable_(headerMap, rowVals, candidates) {
  for (const name of candidates) {
    const col = headerMap[name];
    if (col) {
      const v = rowVals[col - 1];
      if (v !== "" && v !== null && v !== undefined) return v;
    }
  }
  return "";
}

function arraysEqual_(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (String(a[i]) !== String(b[i])) return false;
  return true;
}

function getCell_(sheet, row, col) {
  return sheet.getRange(row, col).getValue();
}

function toCsvCell_(val) {
  const s = val === null || val === undefined ? "" :
            val instanceof Date ? Utilities.formatDate(val, Session.getScriptTimeZone(), "yyyy-MM-dd HH:mm:ss") :
            String(val);
  if (s.includes(",") || s.includes("\"") || s.includes("\n")) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

function formatDate_(d) {
  return Utilities.formatDate(d, Session.getScriptTimeZone(), "yyyy-MM-dd");
}
/****************************************************
 * Nimbus – שליחת מייל HTML כאשר סטטוס = "בוצע"
 * גיליון: "m2f / f2m"
 * בנוסף: כותב תאריך בעמודה I
 ****************************************************/

function handleM2FEmailOnEdit_(e) {
  try {
    if (!e || !e.range) return;

    const sheet = e.range.getSheet();
    const name = sheet.getName();

    if (name !== "m2f / f2m") return;

    const row = e.range.getRow();
    const col = e.range.getColumn();

    // דלג על כותרת
    if (row <= 1) return;

    const STATUS_COL = 8; // H

    // רק אם נערכת עמודת הסטטוס
    if (col !== STATUS_COL) return;

    if (Session.getEffectiveUser().getEmail().toLowerCase() === F2M_SENDER)
      sendPendingF2mRow_(sheet, row);

  } catch (err) {
    console.error("שגיאה ב-onEdit:", err);
  }
}


/**
 * שולח את הודעת השירות בפורמט HTML
 */
function sendFaxInstructionEmailHTML_(recipient, row) {
  requireF2mSender_();
  const subject = "Nimbus - הצטרפת לשירות מייל 2 פקס";
  const htmlBody = `
  <div dir="rtl" style="font-family:Arial, sans-serif; color:#333; line-height:1.6; font-size:15px;">
    <p>אנו שמחים לעדכן כי צורפת לשירות <b>מייל 2 פקס</b>. כעת ניתן לשלוח פקסים ישירות מהאימייל שלך.</p>

    <h3 style="color:#0072C6;">הוראות שליחת פקס:</h3>
    <ol>
      <li>נא לפתוח את תיבת המייל שלך.</li>
      <li>בשדה <b>To:</b> יש להזין את כתובת הפקס בצורה הבאה:<br>
          <code>fax_number@fax.tc</code><br>
          כאשר במקום <b>fax_number</b> יש להכניס את מספר הפקס אליו תרצו לשלוח.</li>
      <li>לדוגמה: אם תרצו לשלוח פקס למספר <b>031234567</b>, כתובת המייל תיראה כך:<br>
          <code>031234567@fax.tc</code></li>
      <li><i>(שימו לב: המספר צריך להופיע בצד השמאלי של הסימן @)</i></li>
      <li>בשדה <b>Subject:</b> ניתן לכתוב מידע לתיעוד עצמי בלבד – הטקסט הזה לא יישלח בפקס.</li>
      <li>בגוף המייל ניתן לכתוב טקסט חופשי או לצרף קובץ – רק אחד מהם יישלח (ולא שניהם).</li>
      <li>ההמלצה היא לצרף קובץ <b>PDF</b>, אך ניתן לשלוח גם פורמטים נוספים.</li>
      <li>לאחר מספר דקות תקבלו מייל חוזר עם אישור האם הפקס נשלח בהצלחה.</li>
    </ol>

    <p style="margin-top:20px;">בברכה,<br><b>צוות השירות</b></p>
    <hr style="border:none;border-top:1px solid #ccc;margin-top:20px;">
    <p style="font-size:12px; color:#777;">נשלח אוטומטית ממערכת Nimbus עבור שורה ${row}</p>
  </div>
  `;

  try {
    MailApp.sendEmail({
      to: recipient,
      subject: subject,
      body: "הצטרפת לשירות מייל 2 פקס. יש לשלוח את המסמך אל מספר הפקס ואחריו @fax.tc",
      replyTo: F2M_SENDER,
      htmlBody: htmlBody,
      name: "Nimbus שירות מייל 2 פקס"
    });
    console.log(`✅ נשלח מייל אל ${recipient} עבור שורה ${row}`);
  } catch (err) {
    console.error(`❌ שגיאה בשליחת מייל אל ${recipient}:`, err);
    throw err;
  }
}
function handleSmsNoTextEmailOnEdit_(e) {
  if (!e || !e.range) return;

  const sheet = e.range.getSheet();
  if (sheet.getName() !== "SMS") return;

  const row = e.range.getRow();
  if (row <= 1) return;

  const smsText = String(sheet.getRange(row, 10).getValue() || "").trim(); // J
  if (smsText.length >= 5) return;

  const recipient = getConfigValue_("מייל לשליחת הודעות על SMS ללא טקסט");
  if (!recipient) {
    writeLog_("SMS ללא טקסט - לא נשלח", {
      reason: "לא נמצא מייל בטאב הגדרות",
      setting: "מייל לשליחת הודעות על SMS ללא טקסט"
    }, "SMS", row, "handleSmsNoTextEmailOnEdit_");
    return;
  }

  sendSmsNoTextNotificationEmail_(recipient, sheet, row);

  writeLog_("SMS ללא טקסט - נשלח מייל", {
    recipient,
    smsTextLength: smsText.length
  }, "SMS", row, "handleSmsNoTextEmailOnEdit_");
}

function sendSmsNoTextNotificationEmail_(recipient, sheet, row) {
  const columnsToSend = [1, 2, 4, 5, 6]; // A,B,D,E,F
  const headers = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0];
  const rowValues = sheet.getRange(row, 1, 1, sheet.getLastColumn()).getValues()[0];

  const rowsHtml = columnsToSend.map(col => {
    const title = String(headers[col - 1] || `עמודה ${col}`).trim();
    const value = rowValues[col - 1] === null || rowValues[col - 1] === undefined
      ? ""
      : String(rowValues[col - 1]);

    return `
      <tr>
        <td style="border:1px solid #ddd;padding:8px;font-weight:bold;">${escapeHtml_(title)}</td>
        <td style="border:1px solid #ddd;padding:8px;">${escapeHtml_(value)}</td>
      </tr>
    `;
  }).join("");

  const subject = `התראה: SMS ללא טקסט / טקסט קצר - שורה ${row}`;

  const htmlBody = `
    <div dir="rtl" style="font-family:Arial,sans-serif;color:#333;font-size:14px;line-height:1.6;">
      <p>נוספה או עודכנה שורה בטאב <b>SMS</b> כאשר בעמודה J אין טקסט או שיש פחות מ־5 תווים.</p>
      <p><b>מספר שורה:</b> ${row}</p>

      <table style="border-collapse:collapse;width:100%;max-width:700px;">
        ${rowsHtml}
      </table>

      <p style="font-size:12px;color:#777;margin-top:20px;">
        נשלח אוטומטית ממערכת Nimbus.
      </p>
    </div>
  `;

  MailApp.sendEmail({
    to: recipient,
    subject,
    htmlBody,
    name: "Nimbus SMS Alerts"
  });
}

function escapeHtml_(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}


// Nimbus 360 • SMS וביטולים. התקנה פעם אחת מתוך הגיליון.
const SMS_SHEET_NAME = "SMS";
const NIMBUS_ZONE = "Asia/Jerusalem";
const NIMBUS_WEEKLY_TO = [
  "Soli.Falach@hot.net.il", "Anna.Rodimkin@hot.net.il", "Sarit.Zuaretz@hot.net.il",
  "Vlada.Ananyev@hot.net.il", "Sivan.Michaeli@hot.net.il", "Ayelet.Potash@hot.net.il"
].join(",");
const NIMBUS_NO_TEXT = "לא הועבר נוסח";
const SMS_TIMEOUT_NOTE = "לא היגיע נוסח משך 14 יום";

function nimbusSheets_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sms = ss.getSheetByName(SMS_SHEET_NAME);
  const cancel = ss.getSheetByName(CANCEL_SHEET_NAME);
  if (!sms || !cancel || ss.getSpreadsheetTimeZone() !== NIMBUS_ZONE)
    throw new Error("יש לבדוק את שמות הגיליונות ואת אזור הזמן Asia/Jerusalem");
  const headers = sms.getRange(1,1,1,18).getDisplayValues()[0].map(v => v.trim());
  const target = cancel.getRange(1,1,1,CANCEL_HEADERS.length).getDisplayValues()[0].map(v => v.trim());
  if (headers[4] !== "מס הזמנה נימבוס" || headers[6] !== "תאריך הזמנה" ||
      headers[7] !== "סטטוס" || headers[9] !== "טקסט לSMS" || headers[14] !== "מספר אתר" ||
      headers[16] !== STATUS_CHANGED_AT_HEADER || !arraysEqual_(target, CANCEL_HEADERS)) throw new Error("כותרות SMS או ביטולים אינן תואמות");
  return {sms, cancel};
}

function installNimbusAutomation() {
  const {sms} = nimbusSheets_();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const managed = ["smsNightlyMaintenance", "nimbusWeeklyReport"];
  if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === "handleOnEdit"))
    ScriptApp.newTrigger("handleOnEdit").forSpreadsheet(ss).onEdit().create();
  ScriptApp.getProjectTriggers().forEach(t => {
    if (managed.includes(t.getHandlerFunction())) ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger("smsNightlyMaintenance").timeBased().everyDays(1)
    .atHour(2).nearMinute(30).inTimezone(NIMBUS_ZONE).create();
  ScriptApp.newTrigger("nimbusWeeklyReport").timeBased().everyMinutes(5).create();
  if (!ss.getRangeByName("NimbusSmsReady")) ss.setNamedRange("NimbusSmsReady",sms.getRange("A1"));
  ss.toast("הותקנו סריקת SMS יומית ודוח ביטולים שבועי");
}

// Local wall time in Israel, including the time of day stored in Q.
function smsTimestamp_(value) {
  if (value instanceof Date && isFinite(value.getTime()))
    value = Utilities.formatDate(value, NIMBUS_ZONE, "yyyy-MM-dd HH:mm:ss.SSS");
  if (typeof value === "number")
    return value > 30000 && value < 100000 ? Math.round((value-25569)*86400000) : null;
  const raw = String(value || "").trim();
  const match = raw.match(/^(\d{1,4})[.\/-](\d{1,2})[.\/-](\d{1,4})(?:[ T,]+(\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{3}))?)?)?$/);
  if (!match) return null;
  const [first,m,last,h,min,sec,ms] = match.slice(1).map(v=>Number(v || 0));
  const [y,d] = match[1].length === 4 ? [first,last] : [last,first];
  if (y < 1900 || h > 23 || min > 59 || sec > 59) return null;
  const date = new Date(Date.UTC(y,m-1,d,h,min,sec,ms));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== m-1 || date.getUTCDate() !== d) return null;
  return date.getTime();
}

function nimbusOrderKey_(value) {
  const m = String(value || "").trim().match(/^(?:ORD-\d{4}-)?(\d{1,12})$/i);
  return m && Number(m[1]) ? String(Number(m[1])) : "";
}

function updateSmsWaitingStatuses_(sheet, rows, first) {
  const missing = [], pending = [], changed = [];
  rows.forEach((r, i) => {
    const status = String(r[7] || "").trim();
    if (!nimbusOrderKey_(r[4]) || r[8] || !["", "ממתין", NIMBUS_NO_TEXT].includes(status)) return;
    const hasText = String(r[9] || "").replace(/[\s\u200b\ufeff]/g, "");
    const next = hasText ? "ממתין" : NIMBUS_NO_TEXT;
    if (status !== next || !r[16]) changed.push("Q" + (first+i));
    if (status !== next) (hasText ? pending : missing).push("H" + (first+i));
  });
  if (changed.length) sheet.getRangeList(changed).setValue(new Date());
  if (missing.length) sheet.getRangeList(missing).setValue(NIMBUS_NO_TEXT);
  if (pending.length) sheet.getRangeList(pending).setValue("ממתין");
}

function smsDue_(r, at) {
  if (!nimbusOrderKey_(r[4]) || String(r[7] || "").trim() !== NIMBUS_NO_TEXT ||
      String(r[8] || "").trim() || String(r[9] || "").replace(/[\s\u200b\ufeff]/g, "")) return false;
  const changed = smsTimestamp_(r[16]);
  return changed !== null && at - changed >= 14 * 86400000;
}

function smsTimeoutNotes_(note) {
  return note ? SMS_TIMEOUT_NOTE + "\n" + note : SMS_TIMEOUT_NOTE;
}

function previewNimbusCancellations() {
  const result = sweepSms_(true);
  SpreadsheetApp.getActiveSpreadsheet().toast("להעברה: " + result.moved + " | לבדיקה ידנית: " + result.conflicts);
  return result;
}

function smsNightlyMaintenance() {
  for (const name of RECORDING_SERVICES) {
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(name);
    if (sheet) sweepRecordingServices_(sheet);
  }
  const bot = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(BOT_CANCEL_SHEET);
  if (bot) sweepBotNoAnswer_(bot);
  const human = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(HUMAN_SHEET);
  if (human) sweepHuman_(human);
  return sweepSms_(false);
}

function sweepSms_(preview) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    const {sms,cancel} = nimbusSheets_();
    const scanTime = smsTimestamp_(new Date());
    const data = sms.getDataRange().getValues();
    const headers = {};
    data[0].forEach((title,i)=>{headers[String(title).trim()]=i+1;});
    if (!preview) updateSmsWaitingStatuses_(sms, data.slice(1), 2);
    const seen = new Set();
    cancel.getDataRange().getDisplayValues().slice(1).forEach(r => {
      if (String(r[5] || "").trim() === SMS_SHEET_NAME) seen.add(nimbusOrderKey_(r[3]));
    });
    const counts = new Map();
    for (const row of data.slice(1)) {
      const k = nimbusOrderKey_(row[4]);
      counts.set(k,(counts.get(k)||0)+1);
    }
    let moved = 0, conflicts = 0;
    for (let i=data.length-1; i>0; i--) {
      if (!smsDue_(data[i],scanTime)) continue;
      const key = nimbusOrderKey_(data[i][4]);
      if (seen.has(key) || counts.get(key)!==1) { conflicts++; continue; }
      if (preview) { moved++; continue; }
      const range = sms.getRange(i+1,1,1,18);
      const row = range.getValues()[0];
      if (!smsDue_(row,scanTime) || nimbusOrderKey_(row[4]) !== key) continue;
      const v = range.getDisplayValues()[0];
      const now = new Date();
      const output = [v[0],v[1],v[3],v[4],NIMBUS_NO_TEXT,SMS_SHEET_NAME,NIMBUS_NO_TEXT,now,
                      v[2],"",orderDate_(row[6]),smsTimeoutNotes_(cancellationNotes_(SMS_SHEET_NAME,headers,v)),v[14],cancellationAgent_(SMS_SHEET_NAME,headers,v)];
      const dest = cancel.getLastRow()+1;
      if (dest>cancel.getMaxRows()) cancel.insertRowsAfter(dest-1,1);
      const target = cancel.getRange(dest,1,1,CANCEL_HEADERS.length);
      target.setNumberFormat("@");
      cancel.getRange(dest,8).setNumberFormat("dd/MM/yyyy HH:mm");
      target.setValues([output.map(x=>typeof x==="string" && x.startsWith("=") ? "'"+x : x)]);
      SpreadsheetApp.flush();
      const written = target.getDisplayValues()[0];
      if (![0,1,2,3,4,5,6,8,10,11,12,13].every(j => written[j]===output[j]) || !written[7])
        throw new Error("לא ניתן לאמת את שורת הביטול");
      seen.add(key);
      const current=range.getValues()[0];
      if (nimbusOrderKey_(current[4])!==key || !smsDue_(current,scanTime) ||
          !arraysEqual_(range.getDisplayValues()[0],v)) {
        conflicts++;
        continue;
      }
      sms.deleteRow(i+1);
      moved++;
    }
    console.log(JSON.stringify({preview,moved,conflicts}));
    return {preview,moved,conflicts};
  } finally { lock.releaseLock(); }
}

function weeklyCancellationStart_(day) {
  const [year, month, date] = day.split("-").map(Number);
  const last = new Date(Date.UTC(year, month - 3, 0));
  // Clamp to the last day when the target month is shorter.
  last.setUTCDate(Math.min(date, last.getUTCDate()));
  return last.toISOString().slice(0, 10);
}

function weeklyCancellationRows_(sheet, day) {
  const first = weeklyCancellationStart_(day);
  const count = sheet.getLastRow();
  const rows = sheet.getRange(1, 1, count, CANCEL_HEADERS.length).getDisplayValues();
  if (!arraysEqual_(rows[0].map(x => x.trim()), CANCEL_HEADERS)) throw new Error("כותרות ביטולים השתנו");
  const data = [rows[0]];
  if (count === 1) return data;
  const dates = sheet.getRange(2, 8, count - 1, 1).getValues();
  dates.forEach(([value], i) => {
    // Read the underlying date, independent of the sheet's display locale.
    let date;
    if (value instanceof Date && isFinite(value.getTime())) {
      date = Utilities.formatDate(value, NIMBUS_ZONE, "yyyy-MM-dd");
    } else {
      const stamp = smsTimestamp_(value);
      if (stamp === null) return;
      date = new Date(stamp).toISOString().slice(0, 10);
    }
    if (date < first || date > day) return;
    const row = rows[i + 1];
    row[7] = date.split("-").reverse().join("\\");
    row[10] = orderDate_(row[10]);
    row[13] = cleanAgent_(row[13]);
    data.push(row);
  });
  return data;
}

function nimbusWeeklyReport() {
  const now = new Date();
  const day = Utilities.formatDate(now,NIMBUS_ZONE,"yyyy-MM-dd");
  if (new Date(day+"T00:00:00Z").getUTCDay()!==0 ||
      Number(Utilities.formatDate(now,NIMBUS_ZONE,"HH"))<7) return;
  const lock=LockService.getDocumentLock();
  if (!lock.tryLock(10000)) return;
  try {
    const props=PropertiesService.getDocumentProperties();
    if (props.getProperty("nimbusWeeklySent")===day) return;
    const sheet=SpreadsheetApp.getActiveSpreadsheet().getSheetByName(CANCEL_SHEET_NAME);
    if (!sheet) throw new Error("גיליון ביטולים חסר");
    const data = weeklyCancellationRows_(sheet, day);
    const file=SpreadsheetApp.create("Nimbus cancellations "+day);
    try {
      const tab=file.getSheets()[0].setName(CANCEL_SHEET_NAME);
      if (data.length>tab.getMaxRows()) tab.insertRowsAfter(tab.getMaxRows(),data.length-tab.getMaxRows());
      tab.setRightToLeft(true);
      tab.setFrozenRows(1);
      tab.getRange(1,1,data.length,CANCEL_HEADERS.length).setNumberFormat("@").setValues(
        data.map(row=>row.map(v=>v.startsWith("=") ? "'"+v : v)));
      tab.getRange(1,1,1,CANCEL_HEADERS.length).setFontWeight("bold").setBackground("#153964").setFontColor("#ffffff");
      tab.autoResizeColumns(1,CANCEL_HEADERS.length);
      SpreadsheetApp.flush();
      const mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
      const url="https://www.googleapis.com/drive/v3/files/"+file.getId()+"/export?mimeType="+encodeURIComponent(mime);
      const response=UrlFetchApp.fetch(url,{headers:{Authorization:"Bearer "+ScriptApp.getOAuthToken()}});
      const attachment=response.getBlob().setName("Nimbus-Cancellations-"+day+".xlsx");
      MailApp.sendEmail({to:NIMBUS_WEEKLY_TO, subject:"Nimbus 360 | דוח ביטולים שבועי "+day,
        body:"שלום לכולן,\n\nמצורף דוח הביטולים לשלושת החודשים האחרונים, נכון ליום "+day.split("-").reverse().join("\\")+".\n\nNimbus 360",
        attachments:[attachment]});
      props.setProperty("nimbusWeeklySent",day);
    } finally { DriveApp.getFileById(file.getId()).setTrashed(true); }
  } finally { lock.releaseLock(); }
}
