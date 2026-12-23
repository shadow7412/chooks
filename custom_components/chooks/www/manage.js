import { RegistryElement, style, esc, attendance, badge, time } from "./shared.js";
class ChooksManage extends RegistryElement {
  constructor() { super(); this.selected = null; this.editing = false; this.visits = []; this.nextOffset = null; this.message = ""; this.problem = ""; this.busy = false; }
  render() {
    if (this.editing && this.shadowRoot.getElementById("edit")) return;
    const rows = this.rows || [];
    const hen = rows.find(item=>item.tag===this.selected);
    const sorted = [...rows].sort((a,b)=>a.name.localeCompare(b.name));
    this.shadowRoot.innerHTML = '<style>'+style+`
      main { padding:24px; max-width:1200px; margin:auto; }
      header { display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap; }
      h1 { font-size:26px;margin:0; } h2 { margin:0 0 14px;font-size:20px; }
      .layout { display:grid;grid-template-columns:minmax(230px,1fr) minmax(300px,1.4fr);gap:20px;margin-top:20px;align-items:start; }
      section { padding:18px;border:1px solid var(--divider-color);border-radius:14px;background:var(--card-background-color);min-width:0; }
      .hen { width:100%;text-align:left;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;margin:8px 0;background:transparent; }
      .hen.active { border-color:var(--primary-color);background:var(--secondary-background-color); }
      .hen b,.hen small { display:block;overflow-wrap:anywhere; }
      .hen small { margin-top:5px; }
      label { display:block;margin:14px 0 5px; font-weight:600; }
      input { width:100%;padding:12px;background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:8px;font:inherit; }
      .actions { display:flex;gap:8px;flex-wrap:wrap;margin-top:14px; }
      .danger { color:var(--error-color,#db4545); }
      .stats { display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:18px 0; }
      .stats div { background:var(--secondary-background-color);padding:12px;border-radius:9px;overflow-wrap:anywhere; }
      .stats strong { display:block;margin-top:3px; }
      .visit { border-top:1px solid var(--divider-color);padding:12px 0;display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px; }
      .notice { padding:10px 0; }
      .rfid { overflow-wrap:anywhere;word-break:break-word; }
      @media(max-width:720px){main{padding:14px}.layout{grid-template-columns:1fr}.stats{grid-template-columns:1fr 1fr}section{padding:14px}}
    </style><main><header><div><h1>Chooks</h1><p class="muted">Manage your flock and visit history</p></div><span>`+rows.length+' registered</span></header>'+
      (this.error?'<p class="error" role="alert">'+esc(this.error)+'</p><button id="retry">Retry</button>':'')+
      (this.message?'<p class="notice" role="status">'+esc(this.message)+'</p>':'')+
      (this.problem?'<p class="error" role="alert">'+esc(this.problem)+'</p>':'')+
      '<div class="layout"><section><h2>Flock</h2>'+
      (this.rows===null?'<p class="empty">Loading…</p>':!rows.length?'<p class="empty">Scan a tag to register a chicken.</p>':sorted.map(x=>'<button class="hen '+(x.tag===this.selected?'active':'')+'" data-tag="'+esc(x.tag)+'"><span><b>'+esc(x.name)+'</b><small class="muted">'+esc(x.printed_tag||x.tag)+'</small><small>'+badge(x)+'</small></span><b>'+esc(x.attendance)+'%</b></button>').join(""))+
      '</section><section>'+(hen?this.details(hen):'<p class="empty">Choose a chicken to edit its details and see its visits.</p>')+'</section></div></main>';
    const byId = id=>this.shadowRoot.getElementById(id);
    this.shadowRoot.querySelectorAll("button[data-tag]").forEach(button=>button.addEventListener("click",()=>this.select(button.dataset.tag)));
    byId("retry")?.addEventListener("click",()=>this.retry());
    byId("edit")?.addEventListener("submit",e=>{e.preventDefault();this.save(hen,byId("name").value,byId("printed").value);});
    byId("name")?.addEventListener("input",()=>this.editing=true);
    byId("printed")?.addEventListener("input",()=>this.editing=true);
    byId("cancel")?.addEventListener("click",()=>{this.editing=false;this.render();});
    byId("delete")?.addEventListener("click",()=>this.remove(hen));
    byId("more")?.addEventListener("click",()=>this.loadHistory(this.nextOffset));
  }
  details(hen) {
    const disabled=this.busy?' disabled':'';
    return '<h2>'+esc(hen.name)+'</h2><div class="muted rfid">RFID · '+esc(hen.tag)+'</div><form id="edit"><label for="name">Name</label><input id="name" maxlength="64" value="'+esc(hen.name)+'"'+disabled+'><label for="printed">Printed tag</label><input id="printed" value="'+esc(hen.printed_tag||"")+'" placeholder="Optional printed identifier"'+disabled+'><div class="actions"><button type="submit"'+disabled+'>Save</button><button type="button" id="cancel"'+disabled+'>Cancel</button><button type="button" class="danger" id="delete"'+disabled+'>Delete chicken</button></div></form>'+
      '<div class="stats"><div class="muted">Attendance '+attendance(hen)+'</div><div class="muted">Visits<strong>'+esc(hen.scans)+'</strong></div><div class="muted">Last seen<strong>'+esc(time(hen.last_seen))+'</strong></div><div class="muted">Last bay<strong>'+esc(hen.last_bay)+'</strong></div></div><h2>Visit history</h2>'+
      (this.visits.length?this.visits.map(v=>'<div class="visit"><span><strong>'+esc(time(v.arrived_at))+'</strong><br><span class="muted">Last detected: '+esc(time(v.last_detected_at))+'</span></span><span>'+esc(v.bay)+'<br><span class="muted">'+esc(v.observation_count)+' observations</span></span></div>').join(""):'<p class="empty">No visits loaded.</p>')+
      (this.nextOffset!==null?'<button id="more">Load more visits</button>':'');
  }
  select(tag) { if(this.busy)return; if(this.editing && !window.confirm("Discard unsaved changes?"))return; this.editing=false;this.selected=tag;this.visits=[];this.nextOffset=null;this.message="";this.problem="";this.render();this.loadHistory(0); }
  async loadHistory(offset) {
    const tag=this.selected;
    if(this.historyLoading || offset===null || !tag)return;
    this.historyLoading=true;
    try {
      const page=await this.call("chooks/history",{tag,offset});
      if(tag!==this.selected)return;
      this.visits=offset===0?page.visits:[...this.visits,...page.visits];this.nextOffset=page.next_offset;
    } catch(err) { if(tag===this.selected)this.problem=err.message||"Could not load history"; }
    finally {this.historyLoading=false;this.render();if(tag!==this.selected && this.selected)this.loadHistory(0);}
  }
  async save(hen,name,printed_tag) {
    if(this.busy)return;this.busy=true;this.problem="";this.editing=false;this.render();
    try { await this.call("chooks/edit",{tag:hen.tag,name,printed_tag});this.message="Saved";await this.refresh(); }
    catch(err) {this.problem=err.message||"Could not save";this.render();const n=this.shadowRoot.getElementById("name"),p=this.shadowRoot.getElementById("printed");if(n&&p){n.value=name;p.value=printed_tag;this.editing=true;}}
    finally {this.busy=false;if(this.editing){this.shadowRoot.querySelectorAll("#edit input,#edit button").forEach(el=>el.disabled=false);}else this.render();}
  }
  async remove(hen) {
    if(this.busy||!window.confirm("Permanently delete "+hen.name+" and its recorded visit history? A new RFID scan will register it again."))return;
    this.busy=true;this.editing=false;this.problem="";this.render();
    try {await this.call("chooks/delete",{tag:hen.tag,confirm:hen.tag});this.selected=null;this.visits=[];this.message="Chicken deleted";await this.refresh();}
    catch(err){this.problem=err.message||"Could not delete";}
    finally{this.busy=false;this.render();}
  }
}
if (!customElements.get("chooks-manage")) customElements.define("chooks-manage",ChooksManage);
