// DOM-only fixture test: never connects to an installed Home Assistant or reader.
import assert from "node:assert/strict";
import {createRequire} from "node:module";
const {parseHTML}=createRequire(import.meta.url)("linkedom");
const {window,document}=parseHTML("<!doctype html><html><body></body></html>");
for(const key of ["HTMLElement","customElements","document","window"])globalThis[key]=window[key];
let confirm=true;
let replaced;
window.location={origin:"https://ha.example",href:"https://ha.example/lovelace/chooks?view=1#flock",search:"",replace:path=>replaced=path};
window.confirm=()=>confirm;
await import("../custom_components/chooks/www/manage.js");
await import("../custom_components/chooks/www/attendance.js");
const calls=[];
let auto=false, status="idle", online=true, registered=0, receiptDelayed=false;
const firmware=()=>({target:"0.2.0b6+fw."+"a".repeat(64),current:"0.2.0b3",status,message:status,eligible:status==="idle"&&online});
const replies=new Map();
const panel=document.createElement("chooks-manage");
panel._hass={async callWS(msg){
  calls.push(msg);
  if(msg.type==="chooks/readers")return {automatic_updates:auto,readers:[
    {id:"bay1",bay:1,name:"Chooks Bay 1",online,allow_actions:true,diagnostics:{pending:0},actions:{emulate:"esphome.fixture"},firmware:firmware()},
    {id:"bay2",bay:2,name:"Chooks Bay 2",online:false,allow_actions:true,diagnostics:{pending:0},actions:{},firmware:{...firmware(),eligible:false}}
  ]};
  if(msg.type==="chooks/reader_policy"){auto=msg.automatic_updates;return;}
  if(msg.type==="chooks/reader_update"){if(msg.update)status="compiling";return;}
  if(msg.type==="chooks/emulate"){
    const id="fake"+replies.size;
    if(msg.record)registered++;
    replies.set(id,msg.record?"emulated visit recorded":"diagnostic acknowledged");
    return {event_id:id,status:"Queued"};
  }
  if(msg.type==="chooks/edit"){panel.rows[0].birthday=msg.birthday;return;}
  if(msg.type==="chooks/emulation_status")return {status:receiptDelayed?null:replies.get(msg.event_id)};
  throw Error(msg.type);
}};
panel.rows=[];
panel.tab="readers";
document.body.append(panel);
await panel.loadReaders();
const query=selector=>panel.shadowRoot.querySelector(selector);
assert.ok(panel.shadowRoot.textContent===null || panel.shadowRoot.innerHTML.includes("Chooks Bay 1"));
assert.ok(query("[data-update-reader]"));
assert.match(panel.shadowRoot.innerHTML,/Target firmware/);
assert.match(panel.shadowRoot.innerHTML,/0\.2\.0b6 · aaaaaaaaaaaa/);
assert.doesNotMatch(panel.shadowRoot.innerHTML,/a{13}/);
assert.equal(panel.shadowRoot.querySelectorAll("#automatic-updates").length,1);
assert.equal(panel.shadowRoot.querySelectorAll("[data-auto]").length,0);
assert.equal(query("[name=record]").checked??false,false);
query("[name=tag]").value="999_000000000005";
query("[name=tag]").dispatchEvent(new window.Event("input"));
await panel.loadReaders();
assert.equal(query("[name=tag]").value,"999_000000000005");
await panel.emulate("bay1","999_000000000005",false);
assert.match(panel.shadowRoot.innerHTML,/diagnostic acknowledged/);
assert.equal(registered,0);
confirm=false;
await panel.emulate("bay1","999_000000000005",true);
assert.equal(registered,0);
confirm=true;
receiptDelayed=true;
await panel.emulate("bay1","999_000000000005",true);
assert.match(panel.shadowRoot.innerHTML,/waiting for matching receipt/);
assert.match(panel.shadowRoot.innerHTML,/Request ID: fake1/);
receiptDelayed=false;
await panel.loadReaders();
assert.match(panel.shadowRoot.innerHTML,/emulated visit recorded/);
assert.doesNotMatch(panel.shadowRoot.innerHTML,/Request ID: fake1/);
assert.equal(registered,1);
confirm=false;
await panel.readerPolicy(true);
assert.equal(auto,false);
confirm=true;
await panel.readerPolicy(true);
assert.equal(auto,true);
assert.equal(calls.filter(c=>c.type==="chooks/reader_policy").length,1);
assert.equal(Object.hasOwn(calls.find(c=>c.type==="chooks/reader_policy"),"reader_id"),false);
await panel.readerPolicy(false);
assert.equal(auto,false);
await panel.readerUpdate("bay1",{update:true});
assert.equal(status,"compiling");
assert.equal(query("[data-update-reader]"),null);
online=false;
await panel.loadReaders();
assert.equal(query("form[data-emulate] button").disabled,true);
clearTimeout(panel.readerTimer);
panel.tab="flock";
panel.rows=[{tag:"999_000000000001",name:"Hen",printed_tag:"A1",status:"green",attendance:100,scans:1,last_seen:null,last_bay:"Bay 1"}];
panel.selected=panel.rows[0].tag;
panel.render();
assert.equal(query("#edit button[type=submit]").className,"save");
assert.equal(query("#edit button[type=submit]").textContent,"Save");
assert.equal(panel.shadowRoot.querySelectorAll("button.save").length,1);
assert.equal(query("#cancel").classList.contains("save"),false);
assert.equal(query("#retire").classList.contains("save"),false);
assert.equal(query("#delete").classList.contains("danger"),true);
assert.equal(query("#birthday").getAttribute("type"),"date");
assert.equal(query("#birthday").getAttribute("value"),"");
await panel.save(panel.rows[0],"Hen","A1","2024-02-29");
assert.equal(calls.at(-1).birthday,"2024-02-29");
assert.equal(query("#birthday").getAttribute("value"),"2024-02-29");
await panel.save(panel.rows[0],"Hen","A1","");
assert.equal(calls.at(-1).birthday,null);
assert.equal(query("#birthday").getAttribute("value"),"");
panel.tab="reports";
panel.reportKind="attendance";
panel.reportData={columns:["Chicken","RFID","Printed tag","Chicken ID","Retired","2026-12-22","Days seen","Visits","Birthday"],rows:[["Hen","999_000000000001","A1",1,"",2,1,2,"2024-02-29"]],next_offset:null};
panel.render();
assert.equal(panel.shadowRoot.querySelectorAll("td.seen").length,1);
assert.equal(query("td.seen").textContent,"2");
panel.tab="flock";panel.render();
assert.match(query("style").textContent,/\.save \{ background:var\(--primary-color\);/);
assert.match(query("style").textContent,/color:var\(--md-sys-color-on-primary,var\(--mdc-theme-on-primary,var\(--text-primary-color,#fff\)\)\)/);
panel.remove();
const card=document.createElement("chooks-attendance");
card._hass={user:{is_admin:true}};
card.setConfig({});
card.rows=["green","yellow","red"].map((status,i)=>({name:"Hen "+i,status,attendance:90,last_seen:null,last_bay:"Bay 1"}));
card.render();
const icons=[...card.shadowRoot.querySelectorAll(".chicken-icon")];
assert.equal(icons.length,3);
assert.equal(icons.every(icon=>icon.getAttribute("aria-hidden")==="true" && icon.getAttribute("focusable")==="false"),true);
for (const icon of icons) {
  assert.equal(icon.getAttribute("viewBox"),"150 101 330 340");
  assert.equal(icon.querySelector("g").getAttribute("transform"),"translate(630 0) scale(-1 1)");
  assert.equal(icon.querySelector("g").getAttribute("stroke"),"currentColor");
  assert.equal(icon.querySelector(".chicken-eye").getAttribute("fill"),"currentColor");
  assert.equal(icon.querySelector(".chicken-smile").getAttribute("fill"),"none");
  assert.equal(icon.querySelector('path[stroke-width="12"]').getAttribute("fill"),"var(--card-background-color,#fff)");
  assert.equal(icon.querySelector(".question-mark"),null);
}
for(const status of ["green","yellow","red"]){
  assert.equal(card.shadowRoot.querySelectorAll(".chicken-icon."+status).length,1);
  assert.equal(card.shadowRoot.querySelectorAll(".status."+status).length,1);
}
assert.match(card.shadowRoot.innerHTML,/Seen today/);
assert.match(card.shadowRoot.innerHTML,/No visit for 24h/);
assert.match(card.shadowRoot.innerHTML,/No visit for 7 days/);
assert.equal(card.shadowRoot.querySelectorAll(".status span").length,0);
assert.equal(card.shadowRoot.querySelector("a.manage").getAttribute("href"),"/chooks?return="+encodeURIComponent("/lovelace/chooks?view=1#flock"));
card._hass={user:{is_admin:false}};
card.render();
assert.equal(card.shadowRoot.querySelector("a.manage"),null);

// Clean install: no invented chickens, attendance percentages, or statuses.
card._hass={user:{is_admin:true}};
card.rows=[];
card.render();
assert.deepEqual([...card.shadowRoot.querySelectorAll(".summary strong")].map(el=>el.textContent),["0","0","0"]);
assert.equal(card.shadowRoot.querySelectorAll(".hen,[role=meter],.chicken-icon.green,.chicken-icon.yellow,.chicken-icon.red").length,0);
assert.equal(card.shadowRoot.querySelectorAll(".empty-state .chicken-icon.muted").length,1);
assert.equal(card.shadowRoot.querySelectorAll(".empty-state .question-mark").length,1);
const emptyIcon=card.shadowRoot.querySelector(".empty-state .chicken-icon");
assert.equal(emptyIcon.querySelector(".question-mark").parentElement,emptyIcon); // question mark is not mirrored
assert.equal(emptyIcon.querySelector(".question-mark").getAttribute("stroke"),"currentColor");
assert.equal(emptyIcon.querySelector(".chicken-eye,.chicken-smile"),null);
assert.equal(emptyIcon.getAttribute("focusable"),"false");
assert.equal(card.shadowRoot.querySelector(".empty-state .chicken-icon").getAttribute("aria-hidden"),"true");
assert.equal(card.shadowRoot.querySelector(".empty-state").firstElementChild.tagName.toLowerCase(),"svg");
assert.match(card.shadowRoot.innerHTML,/No chickens registered. Scan a tag to get started./);
assert.equal(card.shadowRoot.querySelector("a.manage").getAttribute("href"),"/chooks?return="+encodeURIComponent("/lovelace/chooks?view=1#flock"));
console.log("Reader controls, delayed ACK, chicken icons, hidden Manage link and empty attendance state pass");

const navigationPanel=document.createElement("chooks-manage");
navigationPanel._hass={panels:{"farm":{component_name:"lovelace"}}};
navigationPanel.render();
const back=navigationPanel.shadowRoot.querySelector("#back");
assert.equal(back.getAttribute("aria-label"),"Back to dashboard");
const testReturn=(value,expected)=>{
  window.location.search=value===null?"":"?return="+encodeURIComponent(value);
  back.dispatchEvent(new window.Event("click"));
  assert.equal(replaced,expected);
};
testReturn("/lovelace/chooks?view=1#flock","/lovelace/chooks?view=1#flock");
testReturn("/farm/chickens","/farm/chickens");
testReturn("/dashboard-farm/chickens","/dashboard-farm/chickens");
testReturn("https://evil.example/lovelace/chooks","/");
testReturn("//evil.example/lovelace","/");
testReturn("/chooks","/");
testReturn("/auth/logout","/");
testReturn(null,"/");
console.log("Management Back navigation and safe direct-link fallback pass");
