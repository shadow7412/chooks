import { RegistryElement, style, esc, attendance, statusText, time } from "./shared.js";
// Decorative profile; accompanying text communicates status without relying on colour.
const statusClass = hen => ["green","yellow","red"].includes(hen.status) ? hen.status : "muted";
const chickenOutline = "M6.2 6.1C4.9 4.4 5.7 2.5 7.3 2.4c1.1 0 1.8.7 2.1 1.7.2-1.9 1.5-2.9 2.9-2.5 1.2.3 1.7 1.4 1.6 2.8 1.1-1.2 2.8-1 3.4.1.6 1 .2 2.2-.6 3.1a7.4 7.4 0 0 1 2.5 4.4l4 1.8-4.1 2.1c-.5 2.3-2 3.8-4.1 4.9V23H6.6v-3.8a8.8 8.8 0 0 1-.4-13.1Z";
const chickenHead = (hen,unknown=false) => '<svg class="chicken-icon '+statusClass(hen)+'" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" fill-rule="evenodd" d="'+chickenOutline+(unknown?"":"M15.2 9.2a1.15 1.15 0 1 0 0 2.3 1.15 1.15 0 1 0 0-2.3Z")+'"/>'+
  (unknown?'<path class="question-mark" fill="none" stroke="var(--card-background-color,#fff)" stroke-width="1.9" stroke-linecap="round" d="M8.5 10.2a3.3 3.3 0 1 1 5.8 2.3c-.7.8-2.5 1.2-2.5 3.3"/><circle fill="var(--card-background-color,#fff)" cx="11.8" cy="19" r="1"/>':'')+'</svg>';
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
      .hen { display:grid; grid-template-columns:26px minmax(0,1fr) 68px;align-items:center;gap:10px;padding:12px 0;border-top:1px solid var(--divider-color); }
      .chicken-icon { width:26px; height:26px; display:block; }
      .hen strong { display:block;overflow-wrap:anywhere; }
      .details { font-size:12px;margin-top:6px;overflow-wrap:anywhere; }
      .status { font-size:12px;margin:5px 0; }
      .manage { color:var(--primary-color); }
      .empty-state { display:grid; grid-template-columns:40px minmax(0,1fr); align-items:center; gap:14px; padding:24px 0; }
      .empty-state p { margin:0; }
      .empty-state .chicken-icon { width:40px; height:40px; }
    </style><ha-card><header><h2>`+esc(this.config?.title||"Chooks")+'</h2>'+
      (this.hass?.user?.is_admin?'<a class="button manage" href="/chooks">Manage</a>':'')+'</header>'+
      (this.error?'<p class="error" role="alert">'+esc(this.error)+'</p><button id="retry">Retry</button>':this.rows===null?'<p class="empty">Loading attendance…</p>':
      '<div class="summary"><div><strong>'+rows.length+'</strong><span class="muted">Registered</span></div><div><strong class="green">'+seen+'</strong><span class="muted">Seen within 24h</span></div><div><strong class="'+(overdue?"yellow":"green")+'">'+overdue+'</strong><span class="muted">Overdue</span></div></div>'+
      (rows.length?sorted.map(hen=>'<div class="hen">'+chickenHead(hen)+'<div><strong>'+esc(hen.name)+'</strong>'+cardStatus(hen)+'<div class="muted details">'+esc(time(hen.last_seen))+' · '+esc(hen.last_bay)+'</div></div>'+attendance(hen)+'</div>').join(""):'<div class="empty-state">'+chickenHead({},true)+'<p class="muted">No chickens registered. Scan a tag to get started.</p></div>'))+'</ha-card>';
    this.shadowRoot.getElementById("retry")?.addEventListener("click",()=>this.retry());
  }
}
if (!customElements.get("chooks-attendance")) customElements.define("chooks-attendance",ChooksAttendance);
window.customCards = window.customCards || [];
if (!window.customCards.some(x=>x.type==="chooks-attendance")) window.customCards.push({type:"chooks-attendance",name:"Chooks attendance",description:"See your flock’s attendance and last visit.",preview:true});
