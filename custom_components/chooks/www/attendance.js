import { RegistryElement, style, esc, attendance, statusText, time, managementPath } from "./shared.js";
// Decorative profile; accompanying text communicates status without relying on colour.
const statusClass = hen => ["green","yellow","red"].includes(hen.status) ? hen.status : "muted";
const chickenHead = (hen,unknown=false) => `<svg class="chicken-icon ${statusClass(hen)}" viewBox="150 101 330 340" aria-hidden="true" focusable="false">
  <g transform="translate(630 0) scale(-1 1)" stroke="currentColor" stroke-linejoin="round">
    <path d="M238 258 C216 240 200 212 211 181 C216 164 231 168 242 170 C236 143 247 127 265 128 C280 128 291 145 304 144 C326 143 346 120 360 122 C380 123 397 149 389 180 C380 207 365 215 341 221 C306 219 267 221 238 258 Z" fill="var(--card-background-color,#fff)" stroke-width="12"/>
    <path d="M249 429 C260 405 274 385 278 363 C282 348 280 337 274 327 C254 312 243 291 238 272 C239 261 251 248 267 238 C297 218 335 214 369 232 C403 250 426 301 424 375" fill="none" stroke-width="14" stroke-linecap="round"/>
    <path d="M238 272 Q225 290 209 320 Q230 307 255 308 Z" fill="var(--card-background-color,#fff)" stroke-width="9"/>
    <path d="M264 324 C263 339 250 349 250 359 C256 366 267 361 270 351 C273 338 269 331 264 324 Z" fill="currentColor" stroke-width="8"/>
    ${unknown?"":`<path class="chicken-smile" d="M255 310 Q283 348 316 332 Q338 323 347 294" stroke-width="8" fill="none" stroke-linecap="round"/><circle class="chicken-eye" cx="286" cy="273" r="15" fill="currentColor" stroke="none"/><circle cx="282" cy="268" r="4.5" fill="var(--card-background-color,#fff)" stroke="none"/>`}
  </g>
  ${unknown?`<path class="question-mark" d="M289 273 C289 251 324 250 325 271 C326 286 307 290 307 307" stroke="currentColor" stroke-width="13" stroke-linecap="round" fill="none"/><circle cx="307" cy="329" r="7.5" fill="currentColor"/>`:""}
</svg>`;
const cardStatus = hen => '<span class="status '+statusClass(hen)+'">'+esc(statusText(hen.status))+'</span>';

class ChooksAttendance extends RegistryElement {
  setConfig(config) { this.config = config || {}; this.render(); }
  static getStubConfig() { return {type:"custom:chooks-attendance"}; }
  getCardSize() { return 3+Math.ceil((this.rows?.length||0)/2); }
  render() {
    const rows = this.rows || [];
    const seen = rows.filter(x=>x.status==="green").length;
    const overdue = rows.length-seen;
    const sorted = [...rows].sort((a,b)=>({"red":0,"yellow":1,"green":2}[a.status]??3)-({"red":0,"yellow":1,"green":2}[b.status]??3)||a.name.localeCompare(b.name));
    this.shadowRoot.innerHTML = '<style>'+style+`
      ha-card { display:block; padding:18px; }
      header { display:flex;align-items:center;justify-content:space-between;gap:12px; }
      h2 { margin:0;font-size:20px;font-weight:600; }
      .summary { display:flex; flex-wrap:wrap; gap:10px; margin:16px 0; }
      .summary div { flex:1; border-radius:12px; background:var(--secondary-background-color); padding:12px;min-width:85px; }
      .summary strong { font-size:24px; display:block; }
      .hen { display:grid; grid-template-columns:40px minmax(0,1fr) 68px;align-items:center;gap:10px;padding:12px 0;border-top:1px solid var(--divider-color); }
      .chicken-icon { width:40px; height:40px; display:block; }
      .hen strong { display:block;overflow-wrap:anywhere; }
      .details { font-size:12px;margin-top:6px;overflow-wrap:anywhere; }
      .status { font-size:12px;margin:5px 0; }
      .manage { color:var(--primary-color); }
      .empty-state { display:grid; grid-template-columns:40px minmax(0,1fr); align-items:center; gap:14px; padding:24px 0; }
      .empty-state p { margin:0; }
      .empty-state .chicken-icon { width:40px; height:40px; }
    </style><ha-card><header><h2>`+esc(this.config?.title||"Chooks")+'</h2>'+
      (this.hass?.user?.is_admin?'<a class="button manage" href="'+esc(managementPath(this.hass))+'">Manage</a>':'')+'</header>'+
      (this.error?'<p class="error" role="alert">'+esc(this.error)+'</p><button id="retry">Retry</button>':this.rows===null?'<p class="empty">Loading attendance…</p>':
      '<div class="summary"><div><strong>'+rows.length+'</strong><span class="muted">Registered</span></div><div><strong class="green">'+seen+'</strong><span class="muted">Seen within 24h</span></div><div><strong class="'+(overdue?"yellow":"green")+'">'+overdue+'</strong><span class="muted">Overdue</span></div></div>'+
      (rows.length?sorted.map(hen=>'<div class="hen">'+chickenHead(hen)+'<div><strong>'+esc(hen.name)+'</strong>'+cardStatus(hen)+'<div class="muted details">'+esc(time(hen.last_seen))+' · '+esc(hen.last_bay)+'</div></div>'+attendance(hen)+'</div>').join(""):'<div class="empty-state">'+chickenHead({},true)+'<p class="muted">No chickens registered. Scan a tag to get started.</p></div>'))+'</ha-card>';
    this.shadowRoot.getElementById("retry")?.addEventListener("click",()=>this.retry());
  }
}
if (!customElements.get("chooks-attendance")) customElements.define("chooks-attendance",ChooksAttendance);
window.customCards = window.customCards || [];
if (!window.customCards.some(x=>x.type==="chooks-attendance")) window.customCards.push({type:"chooks-attendance",name:"Chooks attendance",description:"See your flock’s attendance and last visit.",preview:true});
