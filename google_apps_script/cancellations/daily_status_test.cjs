const vm = require("node:vm");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const properties = new Map(), sent = [], triggers = ["dailyFeaturesReport"];
let clock = "2026-12-25 17", sender = "support@nimbusip.com", data, cleanup = 0;
const sheets = new Map();
const ss = {getSheetByName: name => sheets.get(name)};
const tab = {
  setName(){return this;}, setRightToLeft(){}, setFrozenRows(){}, autoResizeColumns(){},
  getRange(){return this;}, setNumberFormat(){return this;}, setValues(rows){data = rows;},
  setColumnWidth(){}, setWrap(){},
  setBackground(){return this;}, setFontColor(){return this;}, setFontWeight(){}, createFilter(){}
};
const ctx = vm.createContext({
  console, Session:{getEffectiveUser:()=>({getEmail:()=>sender})},
  Utilities:{formatDate:(_,zone,format)=>{
    assert.equal(zone,"Asia/Jerusalem");
    assert.equal(format,"yyyy-MM-dd HH");
    return clock;
  }},
  SpreadsheetApp:{getActiveSpreadsheet:()=>ss, flush(){},
    create:()=>({getId:()=>"temp",getSheets:()=>[tab]})},
  ScriptApp:{getOAuthToken:()=>"mock",
    getProjectTriggers:()=>triggers.map(name=>({getHandlerFunction:()=>name})),
    newTrigger:name=>({timeBased(){return this;}, everyMinutes(n){assert.equal(n,1);return this;},
      create(){triggers.push(name);}})},
  PropertiesService:{getScriptProperties:()=>({
    getProperty:key=>properties.get(key), setProperty:(key,value)=>properties.set(key,value)
  })},
  LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock(){}})},
  MailApp:{sendEmail:message=>sent.push(message)},
  DriveApp:{getFileById:id=>({setTrashed(flag){assert.equal(id,"temp");assert(flag);cleanup++;}})},
  UrlFetchApp:{fetch:()=>({getBlob:()=>({
    getContentType:()=>"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    setName:name=>name
  })})}
});
vm.runInContext(fs.readFileSync(__dirname+"/Code.gs","utf8"),ctx);
vm.runInContext(fs.readFileSync(__dirname+"/DailyFeatures.gs","utf8"),ctx);
assert.throws(()=>ctx.installDailyStatusReport(),/גיליון חסר/);
for (const [name] of vm.runInContext("STATUS_REPORT_SHEETS",ctx)) {
  const row = Array(18).fill("");
  const header = Array(18).fill("");
  const site = name==="SMS" ? 14 : name.includes("אולפן") ? 13 : name.includes("אנושי") ? 15 : 17;
  header[site]="מספר אתר";
  Object.assign(row,{0:"=1+1",1:"00123",3:"00456",4:"789",5:"מנהל",6:"05/12/2026",
    7:"ממתין לאישור",8:"נשלחה הודעה",14:"12/06/2026"});
  if (name.includes("אולפן")) row[6]="05.12.2026, 13:20";
  row[site]="00057";
  row[9]="הערת אולפן";
  row[10]="הערה מעמודה K";
  const agent = name.includes("אולפן") ? 10 : name==="SMS" || name.includes("אנושי") ? 11 : 12;
  header[agent] = name==="SMS" || agent===10 ? 'מת"ל' : "מייל מתל";
  row[agent] = agent===10 || name==="SMS" ? "שם בדיקה" : "agent@example.com";
  if (name==="SMS") { header[12]="מייל מתל"; row[12]="other@example.com"; row[7]=""; row[15]="לא להצגה"; }
  const old = row.map((v,i)=>i===6 || i===14 ? "2026-11-30" : v);
  sheets.set(name,{getLastRow:()=>3,getLastColumn:()=>18,getRange:(r,c,n,width)=>({
    getDisplayValues:()=>[header,row,old].map(x=>x.slice(0,width)),
    getValues:()=>[row,old].map(x=>[x[c-1]])
  })});
}
ctx.installDailyStatusReport();
ctx.installDailyStatusReport();
assert.deepEqual(triggers,["dailyFeaturesReport","dailyStatusReport"]);
ctx.dailyStatusReport();
assert.equal(sent.length,0);
clock="2026-12-25 18";
sender="other";
assert.throws(()=>ctx.dailyStatusReport(),/support@/);
sender="support@nimbusip.com";
ctx.dailyStatusReport();
ctx.dailyStatusReport();
assert.equal(sent.length,1);
assert.equal(sent[0].to,"ayelet.potash@gmail.com,hana.Ohana@hot.net.il,Noya.neria@hot.net.il");
assert.equal(sent[0].attachments[0],"Nimbus-Feature-Status-2026-12-25.xlsx");
assert.equal(data.length,8);
assert(sent[0].body.startsWith("שלום,\n"));
assert(data.some(row=>row[1]==="שלוחות מוקלטות"));
assert.equal(data[0][8],'מת"ל');
assert(data.slice(1).every(r=>r[8]===(["הקלטת פתיח","SMS"].includes(r[1]) ? "שם בדיקה" : "agent@example.com")));
assert.equal(data[0][10],"תאריך הזמנה");
assert(data.slice(1).every(r=>r[10]==="05/12/2026"));
assert.equal(data[0][11],"הערות");
assert(data.slice(1).every(r=>r[11]===(r[1]==="הקלטת פתיח" ? "הערת אולפן" : "הערה מעמודה K")));
assert.equal(data[1][0],"06/12/2026");
assert(data.slice(1).every(r=>r.length===12 && r[6]==="00057" && r[2]==="'=1+1" && r[3]==="00123" && r[5]==="00456"));
assert.equal(data.find(r=>r[1]==="SMS")[9],"לא הוגדר");
assert.equal(data.find(r=>r[1]==="הקלטת פתיח")[9],"נשלחה הודעה");
assert.equal(data[1][9],"ממתין לאישור");
clock="2026-12-26 18";
properties.set("dailyStatusRetryAt","0");
ctx.dailyStatusReport();
assert.equal(sent.length,2);
assert.equal(cleanup,2);
assert.equal(ctx.statusReportRows_(ss,"2027-01").length,1);
console.log("Daily status report tests passed");
