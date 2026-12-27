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
