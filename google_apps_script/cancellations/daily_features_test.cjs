const vm = require("node:vm");
const assert = require("node:assert/strict");
const props = new Map(), user = new Map(), sent = [];
let sender = "wrong@example.com";
const triggers = new Set(["nimbusWeeklyReport","nimbusDailyReport"]);
let day = 20, hour = 18, status = 200, requests = 0;
const ctx = vm.createContext({
  Session:{getEffectiveUser:()=>({getEmail:()=>sender})},
  MailApp:{sendEmail:opts=>sent.push(opts)},
  console,
  ScriptApp:{
    getProjectTriggers:()=>Array.from(triggers,name=>({getHandlerFunction:()=>name})),
    deleteTrigger:t=>triggers.delete(t.getHandlerFunction()),
    newTrigger:name=>({timeBased(){return this;},everyMinutes(n){assert.equal(n,5);return this;},
      create(){assert(!triggers.has(name));triggers.add(name);}})
  },
  Utilities:{formatDate:(_,zone,fmt)=>{
    assert.equal(zone,"Asia/Jerusalem");
    return fmt==="HH" ? String(hour) : "2026-12-"+day;
  }},
  PropertiesService:{getUserProperties:()=>({getProperty:k=>user.get(k),setProperty:(k,v)=>user.set(k,v),deleteProperty:k=>user.delete(k)}),
    getScriptProperties:()=>({getProperty:k=>props.get(k),setProperty:(k,v)=>props.set(k,v),deleteProperty:k=>props.delete(k)})},
  LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock(){}})},
  UrlFetchApp:{fetch:(url,opts)=>{
    assert.equal(url,"https://multi-services-gilt.vercel.app/api/cron/completed-features");
    assert.equal(opts.headers.Authorization,"Bearer test");
    assert.equal(opts.method,"post");
    requests++;
    return {getResponseCode:()=>status,getBlob:()=>({setName:name=>name,getContentType:()=>"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})};
  }}
});
vm.runInContext(require("node:fs").readFileSync(__dirname+"/DailyFeatures.gs","utf8"),ctx);
assert.throws(()=>ctx.installDailyFeaturesReport(),/support@/);
sender="support@nimbusip.com";
assert.throws(()=>ctx.installDailyFeaturesReport(),/Script Properties/);
props.set("DAILY_FEATURES_TOKEN"," test ");
ctx.installDailyFeaturesReport();
assert(!props.has("DAILY_FEATURES_TOKEN"));
assert.equal(user.get("DAILY_FEATURES_TOKEN"),"test");
ctx.installDailyFeaturesReport();
assert.equal(sent.length,0);
requests=0;
status=502;
assert.deepEqual([...triggers],["nimbusWeeklyReport","dailyFeaturesReport"]);
ctx.dailyFeaturesReport();
assert.equal(requests,0);
hour=19;
assert.throws(()=>ctx.dailyFeaturesReport(),/502/);
status=200;
for (;day<=26;day++) {
  ctx.dailyFeaturesReport();
  ctx.dailyFeaturesReport();
  assert.equal(requests,1+Math.min(day-19,5));
}
assert.equal(sent.length,5);
assert(sent.every(m=>m.to==="Hana.Ohana@hot.net.il" && m.attachments[0]==="Nimbus-Completed-Features-2026-12.xlsx"));
status=204;
ctx.dailyFeaturesReport();
assert.equal(sent.length,6);
assert(!sent[5].attachments);
console.log("Daily features scheduling tests passed");
