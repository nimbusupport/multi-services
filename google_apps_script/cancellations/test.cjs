const vm = require("node:vm");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const script = fs.readFileSync(__dirname+"/Code.gs","utf8");
const calls = [], sent = [], props = new Map();
const tab = new Proxy({}, {get: (_, key) => (...args) => {
  if (key === "getMaxRows") return 1000;
  if (key === "setValues") calls.push(args[0]);
  return tab;
}});
let day = "2026-12-20", hour = "06";
const ctx = vm.createContext({
  console,
  Utilities:{formatDate:(_,tz,fmt)=>{assert.equal(tz,"Asia/Jerusalem");return fmt==="HH" ? hour : day;}},
  LockService:{getDocumentLock:()=>({tryLock:()=>true,waitLock(){},releaseLock(){}})},
  PropertiesService:{getDocumentProperties:()=>({getProperty:k=>props.get(k),setProperty:(k,v)=>props.set(k,v)})},
  DriveApp:{getFileById:()=>({setTrashed(){}})},
  MailApp:{sendEmail:opts=>sent.push(opts)},
  ScriptApp:{getOAuthToken:()=>"mock"},
  UrlFetchApp:{fetch:()=>({getBlob:()=>({setName:name=>name})})},
  SpreadsheetApp:{flush(){},create:()=>({getSheets:()=>[tab],getId:()=>"test"})}
});
vm.runInContext(script,ctx);
vm.runInContext(fs.readFileSync(__dirname+"/DailyFeatures.gs","utf8"),ctx);
assert.equal(ctx.orderDate_(" 5/9/2026 16:30"),"05/09/2026");
assert.equal(ctx.orderDate_("אוגוסט"),"");
assert.equal(ctx.orderDate_("31/02/2026"),"");
{
  let sender = "support@nimbusip.com";
  ctx.Session = {getEffectiveUser: () => ({getEmail: () => sender})};
  const values = ["בתהליך", "", "fax@example.com"];
  const sheet = {getRange: () => ({getValues: () => [values], setValue: v => { values[1] = v; }})};
  ctx.sendPendingF2mRow_(sheet, 2);
  assert.equal(sent.length, 0);
  values[0] = "בוצע";
  sender = "other@example.com";
  assert.throws(() => ctx.sendPendingF2mRow_(sheet, 2));
  sender = "support@nimbusip.com";
  ctx.sendPendingF2mRow_(sheet, 2);
  ctx.sendPendingF2mRow_(sheet, 2);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].to, values[2]);
  assert.match(sent[0].htmlBody, /031234567@fax.tc/);
  assert.ok(values[1]);
  sent.length = 0;
}
ctx.SpreadsheetApp.getActiveSpreadsheet=()=>({getSheetByName:name=>{
  assert.equal(name,"Nimbus_SalesAgents");
  return {getDataRange:()=>({getDisplayValues:()=>[
    ["מס הזמנה נימבוס","מס פרויקט הוט",'מת"ל'],
    ["ORD-2026-00123","123","שם בדיקה"],
    ["ORD-2026-00124","124","א"],
    ["ORD-2025-00124","125","ב"]
  ]})};
}});
const headers={"מס הזמנה נימבוס":1,"מס פרויקט הוט":2,"מייל מתל":3};
assert.equal(ctx.cancellationAgent_("SMS",headers,["123","123"]), "שם בדיקה");
assert.equal(ctx.cancellationAgent_("SMS",headers,["123","999","other@example.com"]), "other@example.com");
assert.equal(ctx.cancellationAgent_("SMS",headers,["124","","other@example.com"]), "other@example.com");
assert.equal(ctx.cancellationAgent_("SMS",headers,["ORD-2025-00124",""]), "ב");
const botHeaders = {'מייל מתל':2,'מייל עבור השירות':1};
assert.equal(ctx.cancellationAgent_("SMS",{'מת"ל':1},["שם מת״ל"]), "שם מת״ל");
assert.equal(ctx.cancellationAgent_("שירות מענה - בוט",botHeaders,["bot@example.com",""]), "");
assert.equal(ctx.cancellationAgent_("שירות מענה - בוט",botHeaders,["bot@example.com","sales@example.com"]), "sales@example.com");
assert.equal(ctx.cancellationAgent_("SMS",botHeaders,["bot@example.com",""]), "");
const row = ["Customer","0005","0501234567","123","00123","","06/12/2026","ממתין","","","","","","","0055","","",""];
row[6] = "01/01/2025";
row[7] = "לא הועבר נוסח";
row[16] = "06/12/2026 00:00";
const today = ctx.smsTimestamp_(day);
assert.equal(ctx.smsTimestamp_(46362), ctx.smsTimestamp_("06/12/2026"));
assert(!ctx.smsDue_(row,today-1));
assert(ctx.smsDue_(row,today+1));
assert.equal(ctx.smsTimeoutNotes_(""), "לא היגיע נוסח משך 14 יום");
const recent = row.slice();
recent[16] = "23/12/2026 21:22";
assert(!ctx.smsDue_(recent,ctx.smsTimestamp_("06/01/2027 21:21:59")));
assert(ctx.smsDue_(recent,ctx.smsTimestamp_("06/01/2027 21:22")));
assert(ctx.smsDue_(row,today));
for(const [index,value] of [[16,"07/12/2026"],[16,"31/02/2026"],[16,""],[7,"ממתין"],[7,"נשלחה הודעה"],[9,"text"],[7,"בוצע"],[8,"01/12/2026"],[4,""]]){
  const sample=row.slice();sample[index]=value;
  assert(!ctx.smsDue_(sample,today));
}
const cancelRows = [vm.runInContext("CANCEL_HEADERS",ctx)];
const source=[Array(18).fill(""),row.slice()];
source[0][10]=source[0][15]="הערות";
source[1][10]="הערת בדיקה";
source[1][15]="אחר";
source[0][12]="מייל מתל";
source[0][4]="מס הזמנה נימבוס";
source[0][3]="מס פרויקט הוט";
source[1][12]="agent@example.com";
const cancel={
  getLastRow:()=>cancelRows.length,getMaxRows:()=>100,
  getDataRange:()=>({getDisplayValues:()=>cancelRows}),
  getRange:(i,col,len,width)=>({
    getValues:()=>cancelRows.slice(i-1,i-1+len).map(r=>r.slice(col-1,col-1+width)),
    getDisplayValues:()=>cancelRows.slice(i-1,i-1+len).map(r=>r.slice(0,width).map(String)),
    setNumberFormat(){},setValues:([r])=>cancelRows.push(r)
  })
};
ctx.nimbusSheets_=()=>({sms:{
  getDataRange:()=>({getValues:()=>source}),
  getRangeList:cells=>({setValue:value=>cells.forEach(cell=>source[Number(cell.slice(1))-1][7]=value)}),
  getRange:i=>({getValues:()=>[source[i-1]],getDisplayValues:()=>[source[i-1]]}),
  deleteRow:i=>source.splice(i-1,1)
},cancel});
assert.equal(ctx.sweepSms_(true).moved,1);
assert.equal(source.length,2);
assert.equal(ctx.sweepSms_(false).moved,1);
assert.equal(source.length,1);
assert.equal(cancelRows[1][3],"00123");
assert.equal(cancelRows[1][4],"לא הועבר נוסח");
assert.equal(cancelRows[0][10],"תאריך הזמנה");
assert.equal(cancelRows[1][10],"01/01/2025");
assert.equal(cancelRows[1][11],"לא היגיע נוסח משך 14 יום\nהערת בדיקה");
assert.equal(cancelRows[1][12],"0055");
assert.equal(cancelRows[0][13],'מת"ל');
assert.equal(cancelRows[1][13],"שם בדיקה");
source.push(row);
assert.equal(ctx.sweepSms_(false).moved,0);
assert.equal(cancelRows.length,2);
ctx.SpreadsheetApp.getActiveSpreadsheet=()=>({getSheetByName:name=>{
  assert.equal(name,"ביטולים");return cancel;
}});
ctx.nimbusWeeklyReport();
assert.equal(sent.length,0);
assert.equal(ctx.weeklyCancellationStart_("2027-05-31"),"2027-02-28");
assert.equal(ctx.weeklyCancellationStart_("2024-05-31"),"2024-02-29");
assert.equal(ctx.weeklyCancellationStart_("2027-01-01"),"2026-10-01");
cancelRows[1][7]="12/11/2026 2:11:47";
for (const date of ["19/09/2026 23:59", "20/09/2026", "20/12/2026 23:59", "21/12/2026", "", "31/11/2026"]) {
  const sample=cancelRows[1].slice();
  sample[7]=date;
  cancelRows.push(sample);
}
hour="07";
ctx.nimbusWeeklyReport();
ctx.nimbusWeeklyReport();
assert.equal(sent.length,1);
assert.equal(sent[0].to,"Soli.Falach@hot.net.il,Anna.Rodimkin@hot.net.il,Sarit.Zuaretz@hot.net.il,Vlada.Ananyev@hot.net.il,Sivan.Michaeli@hot.net.il,Ayelet.Potash@hot.net.il");
assert(sent[0].attachments[0].endsWith(".xlsx"));
assert.equal(calls[0].length,4);
assert.equal(calls[0][1][10],"01/01/2025");
assert.deepEqual(Array.from(calls[0].slice(1),r=>r[7]),["12\\11\\2026","20\\09\\2026","20\\12\\2026"]);
assert.equal(cancelRows[1][7],"12/11/2026 2:11:47");
cancelRows.splice(2);
assert.equal(calls[0][1][13],"שם בדיקה");
day="2026-12-21";
ctx.nimbusWeeklyReport();
assert.equal(sent.length,1);
console.log("SMS sweep and weekly report tests passed");

const botName="שירות מענה - בוט";
assert(ctx.isBotNoAnswer_(botName, " לא עונה 3 "));
assert(!ctx.isBotNoAnswer_(botName, "לא עונה 2"));
assert(!ctx.isBotNoAnswer_("שירות מענה - אנושי", "לא עונה 3"));
const botData=[
  ["שם הלקוח","חפ לקוח","נייד איש קשר","מס פרויקט הוט","מס הזמנה נימבוס","","","סטטוס ","מייל מתל","מספר אתר"],
  ["לקוח","001","050","45","00123","","","לא עונה 3 ","בדיקה","003"],
  ["לקוח","002","050","46","00124","","","לא עונה 2","","004"]
];
const botSheet={
  getName:()=>botName,getLastRow:()=>botData.length,getSheetId:()=>1,
  getLastColumn:()=>10,deleteRow:i=>botData.splice(i-1,1),
  getRange:(i,col,len,width)=>{
    const read=()=>botData.slice(i-1,i-1+len).map(r=>r.slice(col-1,col-1+width));
    return {getValues:read,getDisplayValues:read};
  }
};
ctx.readSettings_=()=>({STATUS_CANCEL_IMMEDIATE:[]});
ctx.ensureCancelSheet_=()=>cancel;
ctx.writeLog_=()=>{};
ctx.PropertiesService.getDocumentProperties=()=>({getProperty:()=>null,setProperty(){},deleteProperty(){}});
const getRange=cancel.getRange;
cancel.getRange=(i,col,len,width)=>col===3 ?
  {getDisplayValues:()=>cancelRows.slice(i-1,i-1+len).map(r=>r.slice(2,6))}:getRange(i,col,len,width);
const botOriginal=botData[1];
ctx.sweepBotNoAnswer_(botSheet);
assert.equal(botData.length,2);
assert.equal(cancelRows.length,3);
assert.equal(cancelRows[2][4],"לא עונה 3");
assert.equal(cancelRows[2][5],botName);
assert.equal(cancelRows[2][6],"לא עונה 3");
assert.equal(cancelRows[2][12],"003");
assert.equal(cancelRows[2][13],"בדיקה");
botData.push(botOriginal);
ctx.sweepBotNoAnswer_(botSheet);
assert.equal(cancelRows.length,3);
console.log("Bot cancellation tests passed");

const agents = {'מת"ל': 1, 'מייל מתל': 2};
assert.equal(ctx.cancellationAgent_("SMS",agents,["30/12/23","sales@example.com"]), "sales@example.com");
assert.equal(ctx.cancellationAgent_("SMS",agents,["30/12/23",""]), "");
assert.equal(ctx.cancellationAgent_("SMS",agents,["שם","sales@example.com"]), "שם");
assert.equal(ctx.cancellationNotes_("הקלטת פתיח - אולפן",{"הערות":10},[...Array(9),"אולפן"]), "אולפן");
const humanName = "שירות מענה - אנושי";
botSheet.getName=()=>humanName;
botSheet.getLastColumn=()=>12;
botData.splice(1);
botData[0].splice(8,2,"תאריך ביצוע","חיפ","הערות","מייל מתל");
for (const [i,status] of ["מבוטל","בוצע","לא מעוניין"].entries())
  botData.push(["שם","1","050","9",String(9000+i),"","",status,"","","הערה","sales@example.com"]);
ctx.sweepHuman_(botSheet);
assert.equal(botData.length,2);
assert.equal(botData[1][7],"בוצע");
assert.deepEqual(cancelRows.slice(-2).map(r=>r[4]),["לא מעוניין","מבוטל"]);
assert.equal(cancelRows.at(-1)[11],"הערה");
assert.equal(cancelRows.at(-1)[13],"sales@example.com");

for (const title of ["שלוחות מוקלטות", "איחסון הקלטות"]) {
  botSheet.getName=()=>title;
  botData.splice(1);
  const before = cancelRows.length;
  for (const [i,status] of ["בוטל","בוצע","לא מעוניין","מבוטל","נשלחה הודעה",""].entries())
    botData.push(["שם","1","050","9",String(9100+i),"","2026-12-19",status,"","2","הערה","sales@example.com"]);
  ctx.sweepRecordingServices_(botSheet);
  ctx.tryMoveToCancel_(botSheet,4,"חוסר תזוזה 7 ימים (סטטוס נשלחה הודעה)");
  assert.deepEqual(botData.slice(1).map(r=>r[7]),["בוצע","מבוטל","נשלחה הודעה",""]);
  assert.deepEqual(cancelRows.slice(before).map(r=>[r[4],r[5]]),[["לא מעוניין",title],["בוטל",title]]);
  assert(cancelRows.slice(before).every(r=>r[10]==="19/12/2026"));
}

for (const alias of [" Nir.Cohen@hot.net.il ", "nir.cohen@hot.net.i", "כהן, ניר", "ניר כהן"])
  assert.equal(ctx.cleanAgent_(alias), "ניר כהן");
assert.equal(ctx.cancellationAgent_("SMS",agents,["30/12/23","Nisim.Abo.Sheh@hot.net.il"]), "ניסים אבו שאח");
assert.equal(ctx.cleanAgent_("other@example.com"), "other@example.com");
assert.equal(ctx.cleanAgent_("בוקובזה, פרדי רז"), "רז בוקובזה");

const statusUpdates = {};
ctx.updateSmsWaitingStatuses_({
  getRangeList:cells=>({setValue:value=>cells.forEach(cell=>statusUpdates[cell]=value)})
}, ["ממתין","לא הועבר נוסח","בוצע","כפילות",""].map((status,i)=>{
  const data=row.slice();
  data[7]=status;
  data[9]=i===1 ? "שלום" : "";
  return data;
}), 2);
for (const cell of ["Q2", "Q3", "Q6"]) {
  assert(Number.isFinite(statusUpdates[cell].getTime()));
  delete statusUpdates[cell];
}
assert.deepEqual(statusUpdates,{H2:"לא הועבר נוסח",H3:"ממתין",H6:"לא הועבר נוסח"});
