import { RegistryElement, style, esc, attendance, badge, time } from "./shared.js";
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
      .hen { display:grid; grid-template-columns:minmax(0,1fr) 68px;align-items:center;gap:12px;padding:12px 0;border-top:1px solid var(--divider-color); }
      .hen strong { display:block;overflow-wrap:anywhere; }
      .details { font-size:12px;margin-top:6px;overflow-wrap:anywhere; }
      .status { font-size:12px;margin:5px 0; }
      .manage { color:var(--primary-color); }
    </style><ha-card><header><h2>`+esc(this.config?.title||"Chooks")+'</h2>'+
      (this.hass?.user?.is_admin?'<a class="button manage" href="/chooks">Manage</a>':'')+'</header>'+
      (this.error?'<p class="error" role="alert">'+esc(this.error)+'</p><button id="retry">Retry</button>':this.rows===null?'<p class="empty">Loading attendance…</p>':
      '<div class="summary"><div><strong>'+rows.length+'</strong><span class="muted">Registered</span></div><div><strong class="green">'+seen+'</strong><span class="muted">Seen within 24h</span></div><div><strong class="'+(overdue?"yellow":"green")+'">'+overdue+'</strong><span class="muted">Overdue</span></div></div>'+
      (rows.length?sorted.map(hen=>'<div class="hen"><div><strong>'+esc(hen.name)+'</strong>'+badge(hen)+'<div class="muted details">'+esc(time(hen.last_seen))+' · '+esc(hen.last_bay)+'</div></div>'+attendance(hen)+'</div>').join(""):'<p class="empty">No chickens registered. Scan a tag to get started.</p>'))+'</ha-card>';
    this.shadowRoot.getElementById("retry")?.addEventListener("click",()=>this.retry());
  }
}
if (!customElements.get("chooks-attendance")) customElements.define("chooks-attendance",ChooksAttendance);
window.customCards = window.customCards || [];
if (!window.customCards.some(x=>x.type==="chooks-attendance")) window.customCards.push({type:"chooks-attendance",name:"Chooks attendance",description:"See your flock’s attendance and last visit.",preview:true});
