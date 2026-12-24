import { RegistryElement, style, esc, attendance, badge, time, dashboardReturnPath } from "./shared.js";
class ChooksManage extends RegistryElement {
  constructor() { super(); this.selected = null; this.editing = false; this.visits = []; this.nextOffset = null; this.message = ""; this.problem = ""; this.busy = false; this.tab = "flock"; this.reportKind = "events"; this.reportData = null; this.readerData = null; this.automaticUpdates = false; this.reportBusy = false; this.readerDraft = {}; this.readerResults = {}; }
  render() {
    if (this.editing && this.shadowRoot.getElementById("edit")) return;
    const rows = this.rows || [];
    const hen = rows.find(item=>item.tag===this.selected);
    const sorted = [...rows].sort((a,b)=>a.name.localeCompare(b.name));
    this.shadowRoot.innerHTML = '<style>'+style+`
      main { padding:24px; max-width:1200px; margin:auto; }
      header { display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap; }
      .heading { display:flex;align-items:center;gap:12px;flex-wrap:wrap; }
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
      .save { background:var(--primary-color); border-color:var(--primary-color); color:var(--md-sys-color-on-primary,var(--mdc-theme-on-primary,var(--text-primary-color,#fff))); }
      .save:hover:not(:disabled) { background:var(--primary-color); filter:brightness(.94); }
      .danger { color:var(--error-color,#db4545); }
      .stats { display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:18px 0; }
      .stats div { background:var(--secondary-background-color);padding:12px;border-radius:9px;overflow-wrap:anywhere; }
      .stats strong { display:block;margin-top:3px; }
      .visit { border-top:1px solid var(--divider-color);padding:12px 0;display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px; }
      .notice { padding:10px 0; }
      nav { display:flex;gap:8px;flex-wrap:wrap;margin:16px 0; }
      nav .active {border-color:var(--primary-color);color:var(--primary-color)}
      .report-controls {display:flex;gap:12px;flex-wrap:wrap;align-items:end}
      .report-controls input {width:auto}
      .scroll {overflow:auto;max-width:100%;margin:15px 0}
      table {border-collapse:collapse;white-space:nowrap;width:100%}
      th,td {border-bottom:1px solid var(--divider-color);padding:10px;text-align:left}
      th {background:var(--secondary-background-color)}
      td:first-child,th:first-child {position:sticky;left:0;background:var(--card-background-color)}
      .seen {background:color-mix(in srgb,var(--success-color,#2e9e55) 20%,transparent)}
      .reader {margin:12px 0}
      .rfid { overflow-wrap:anywhere;word-break:break-word; }
      @media(max-width:720px){main{padding:14px}.layout{grid-template-columns:1fr}.stats{grid-template-columns:1fr 1fr}section{padding:14px}}
    </style><main><header><div class="heading"><button id="back" type="button" aria-label="Back to dashboard">← Back</button><div><h1>Chooks</h1><p class="muted">Manage your flock and visit history</p></div></div><span>`+rows.length+' registered</span></header>'+
      (this.error?'<p class="error" role="alert">'+esc(this.error)+'</p><button id="retry">Retry</button>':'')+
      (this.message?'<p class="notice" role="status">'+esc(this.message)+'</p>':'')+
      (this.problem?'<p class="error" role="alert">'+esc(this.problem)+'</p>':'')+
      '<nav aria-label="Chooks sections">'+[["flock","Flock"],["retired","Retired"],["readers","Readers"],["reports","Reports"]].map(([id,label])=>'<button data-tab="'+id+'" class="'+(this.tab===id?'active':'')+'">'+label+'</button>').join("")+'</nav>'+
      (this.tab==="readers"?this.readerView():this.tab==="reports"?this.reportView():this.tab==="retired"?this.retiredView():
      '<div class="layout"><section><h2>Flock</h2>'+
      (this.rows===null?'<p class="empty">Loading…</p>':!rows.length?'<p class="empty">Scan a tag to register a chicken.</p>':sorted.map(x=>'<button class="hen '+(x.tag===this.selected?'active':'')+'" data-tag="'+esc(x.tag)+'"><span><b>'+esc(x.name)+'</b><small class="muted">'+esc(x.printed_tag||x.tag)+'</small><small>'+badge(x)+'</small></span><b>'+esc(x.attendance)+'%</b></button>').join(""))+
      '</section><section>'+(hen?this.details(hen):'<p class="empty">Choose a chicken to edit its details and see its visits.</p>')+'</section></div>')+'</main>';
    const byId = id=>this.shadowRoot.getElementById(id);
    // Replace the management entry so browser Back does not reopen the hidden panel.
    byId("back")?.addEventListener("click",()=>window.location.replace(dashboardReturnPath(this.hass)));
    this.shadowRoot.querySelectorAll("button[data-tab]").forEach(button=>button.addEventListener("click",()=>this.selectTab(button.dataset.tab)));
    byId("reader-refresh")?.addEventListener("click",()=>this.loadReaders());
    byId("automatic-updates")?.addEventListener("change",event=>this.readerPolicy(event.target.checked));
    this.shadowRoot.querySelectorAll("button[data-update-reader]").forEach(button=>button.addEventListener("click",()=>{
      if(window.confirm("Update this reader to the matching Chooks release? It will reboot."))this.readerUpdate(button.dataset.updateReader,{update:true});
    }));
    this.shadowRoot.querySelectorAll("button[data-measure]").forEach(button=>button.addEventListener("click",async()=>{
      try { await this.hass.callService("button","press",{entity_id:button.dataset.measure}); await this.loadReaders(); }
      catch(err){this.problem=err.message||"Could not measure frequency";this.render();}
    }));
    this.shadowRoot.querySelectorAll("form[data-emulate]").forEach(form=>{
      const id=form.dataset.emulate;
      const tag=form.querySelector('[name=tag]'), record=form.querySelector('[name=record]');
      const draft=this.readerDraft[id]||={tag:"",record:false};
      tag.addEventListener("input",()=>draft.tag=tag.value);
      record.addEventListener("change",()=>draft.record=record.checked);
      form.addEventListener("submit",event=>{event.preventDefault();this.emulate(id,draft.tag,draft.record);});
    });
    this.shadowRoot.querySelectorAll("button[data-recover-reader]").forEach(button=>button.addEventListener("click",()=>{
      if(window.confirm("Have you checked Device Builder? Clear the uncertain update only if no job is still active."))this.readerUpdate(button.dataset.recoverReader,{recover:true});
    }));
    byId("report-form")?.addEventListener("submit",e=>{e.preventDefault();this.startDate=byId("start-date").value;this.endDate=byId("end-date").value;this.reportKind=byId("report-kind").value;this.loadReport(0);});
    byId("report-more")?.addEventListener("click",()=>this.loadReport(this.reportData.next_offset));
    byId("report-export")?.addEventListener("click",()=>this.exportReport());
    this.shadowRoot.querySelectorAll("button[data-tag]").forEach(button=>button.addEventListener("click",()=>this.select(button.dataset.tag)));
    byId("retry")?.addEventListener("click",()=>this.retry());
    byId("edit")?.addEventListener("submit",e=>{e.preventDefault();this.save(hen,byId("name").value,byId("printed").value,byId("birthday").value);});
    byId("name")?.addEventListener("input",()=>this.editing=true);
    byId("birthday")?.addEventListener("input",()=>{this.editing=true;});
    byId("printed")?.addEventListener("input",()=>this.editing=true);
    byId("cancel")?.addEventListener("click",()=>{this.editing=false;this.render();});
    byId("retire")?.addEventListener("click",()=>this.retire(hen));
    byId("delete")?.addEventListener("click",()=>this.permanentDelete(hen));
    this.shadowRoot.querySelectorAll("button[data-delete-id]").forEach(button=>button.addEventListener("click",()=>this.permanentDelete(this.retiredData.find(row=>row.id===Number(button.dataset.deleteId)))));

    byId("more")?.addEventListener("click",()=>this.loadHistory(this.nextOffset));
  }
  selectTab(tab) {
    if(this.busy || (this.editing && !window.confirm("Discard unsaved changes?")))return;
    clearTimeout(this.readerTimer);this.editing=false;this.tab=tab;this.problem="";this.message="";
    if(tab==="readers")this.loadReaders();
    else if(tab==="retired")this.loadRetired();
    else if(tab==="reports") {
      if(!this.startDate) {
        const zone=this.hass?.config?.time_zone;
        const date=new Date(), previous=new Date(date.getTime()-13*86400000);
        const day=d=>new Intl.DateTimeFormat("en-CA",{year:"numeric",month:"2-digit",day:"2-digit",timeZone:zone}).format(d);
        this.startDate=day(previous); this.endDate=day(date);
      }
      this.loadReport(0);
    }
    this.render();
  }
  async loadRetired() {
    try { this.retiredData=await this.call("chooks/retired");this.problem=""; }
    catch(err){this.problem=err.message||"Could not load retired chickens";}
    this.render();
  }
  retiredView() {
    return '<section><h2>Retired chickens</h2><p class="muted">History is kept in reports. RFID tags can be reused.</p>'+
      (!this.retiredData?'<p>Loading…</p>':!this.retiredData.length?'<p class="empty">No retired chickens.</p>':
      this.retiredData.map(row=>'<div class="visit"><span><strong>'+esc(row.name)+'</strong><br><span class="muted">'+esc(row.printed_tag||row.tag)+' · Retired '+esc(time(row.retired_at))+(row.birthday?' · Born '+esc(row.birthday):'')+'</span></span><button class="danger" data-delete-id="'+esc(row.id)+'">Delete permanently</button></div>').join(""))+'</section>';
  }
  async permanentDelete(hen) {
    if(!hen||this.busy||!window.confirm("Permanently delete "+hen.name+" and all of its history? This cannot be undone."))return;
    this.busy=true;this.editing=false;this.problem="";this.render();
    try {
      await this.call("chooks/delete",{chicken_id:hen.id,confirm:hen.id});
      this.message="Chicken permanently deleted";this.selected=null;this.visits=[];
      if(this.tab==="retired")await this.loadRetired();else await this.refresh();
    }catch(err){this.problem=err.message||"Could not delete chicken";}
    finally{this.busy=false;this.render();}
  }
  async readerPolicy(enabled) {
    if(enabled&&!window.confirm("Automatically compile and update all current and future Chooks readers to the installed integration release when safe?")) {
      this.render();return;
    }
    try { await this.call("chooks/reader_policy",{automatic_updates:enabled}); await this.loadReaders(); }
    catch(err){this.problem=err.message||"Could not save automatic update policy";this.render();}
  }
  async readerUpdate(id, params) {
    try { await this.call("chooks/reader_update",{reader_id:id,...params}); await this.loadReaders(); }
    catch(err){this.problem=err.message||"Could not schedule reader update";this.render();}
  }
  async loadReaders() {
    try {
      const state=await this.call("chooks/readers");
      this.readerData=state.readers;this.automaticUpdates=state.automatic_updates;
      for(const row of this.readerData){
        const result=this.readerResults[row.id];
        if(result?.event_id&&!result.complete){
          const actual=await this.call("chooks/emulation_status",{event_id:result.event_id});
          if(actual.status){result.status=actual.status;result.complete=true;}
          else if(!row.online)result.status="Reader offline; acknowledgment unverified";
          else if(Number(row.diagnostics.pending)===0)result.status="Reader queue empty; waiting for matching receipt";
        }
      }
    }
    catch(err){this.problem=err.message||"Could not load readers";}
    this.render();
    clearTimeout(this.readerTimer);
    if(this.tab==="readers"&&this.isConnected)this.readerTimer=setTimeout(()=>this.loadReaders(),10000);
  }
  async emulate(id, tag, record) {
    if(this.readerResults[id]?.sending)return;
    if(record&&!window.confirm("Record this emulated tag as an actual visit? It may register a new chicken and change attendance."))return;
    this.readerResults[id]={sending:true,status:"Sending scan…"};
    this.problem="";this.render();
    try {
      this.readerResults[id]=await this.call("chooks/emulate",{reader_id:id,tag,record});
      await this.loadReaders();
    } catch(err){
      this.readerResults[id]={status:err.message||"Scan not queued",complete:true};
      this.render();
    }
  }
  emulateView(r) {
    const draft=this.readerDraft[r.id]||{};
    const latest=this.readerResults[r.id];
    if(!r.actions.emulate)return '<p class="muted">Emulation requires version-aware firmware.</p>';
    const disabled=!r.online||!r.allow_actions||latest?.sending?' disabled':'';
    return '<form data-emulate="'+esc(r.id)+'"><h3>Emulate a scan</h3><p class="muted">Send a tag through this reader’s actual ESPHome queue. Diagnostic mode does not change the flock or attendance.</p>'+
      '<label>RFID tag<input name="tag" required pattern="[0-9]{3}_[0-9]{12}" placeholder="999_000000000001" value="'+esc(draft.tag||"")+'"'+disabled+'></label>'+
      '<label><input name="record" type="checkbox" style="width:auto"'+(draft.record?' checked':'')+disabled+'> Record as visit (changes real attendance)</label>'+
      '<button type="submit"'+disabled+'>Emulate scan</button></form>'+
      (latest?'<p role="status">'+esc(latest.status)+'</p>':'')+
      (latest?.event_id&&!latest.complete?'<small class="muted rfid">Request ID: '+esc(latest.event_id)+'</small>':'');
  }
  firmwareView(r) {
    const fw=r.firmware;
    if(!fw)return "";
    const active=["preparing","submitting_compile","compiling","ready","submitting_upload","uploading","verifying","uncertain"].includes(fw.status);
    const canUpdate=fw.eligible&&!active;
    const display=marker=>marker?esc(marker.replace(/\+fw\.([a-f0-9]{12})[a-f0-9]+$/," · $1")):"Unknown";
    return '<div class="stats"><div>Chooks firmware<strong>'+display(fw.current)+'</strong></div><div>Target firmware<strong>'+display(fw.target)+'</strong></div></div><p role="status" class="muted">'+esc(fw.message||fw.status)+'</p><div class="actions">'+
      (canUpdate?'<button data-update-reader="'+esc(r.id)+'">Update to matching release</button>':'')+(active?'<button data-recover-reader="'+esc(r.id)+'">Resolve or abandon update</button>':'')+'</div>';
  }
  readerView() {
    const row=this.readerData;
    return '<section><header><h2>ESPHome readers</h2><button id="reader-refresh">Refresh</button></header>'+
      '<label><input type="checkbox" style="width:auto" id="automatic-updates"'+(this.automaticUpdates?' checked':'')+(row===null?' disabled':'')+'> Automatically update all Chooks readers</label>'+
      '<p class="muted">Applies to current and future identified Chooks readers only. Each updates separately after its queue is empty; other ESPHome devices are untouched.</p>'+
      (row===null?'<p>Loading…</p>':!row.length?'<p class="empty">Add a Chooks reader through the ESPHome integration.</p>':row.map(r=>'<div class="reader"><h2>'+esc(r.name)+' · Bay '+esc(r.bay)+'</h2><span class="'+(r.online?'green':'red')+'">'+(r.online?'Online':'Offline')+'</span> · '+(r.allow_actions?'Actions enabled':'Enable HA actions in ESPHome settings')+
      '<div class="stats"><div>Wi-Fi<strong>'+esc(r.diagnostics.signal??"Unknown")+' dBm</strong></div><div>Pending scans<strong>'+esc(r.diagnostics.pending??"Unknown")+'</strong></div><div>Antenna frequency<strong>'+esc(r.diagnostics.frequency??"Unknown")+' kHz</strong></div><div>Uptime<strong>'+esc(r.diagnostics.uptime??"Unknown")+' s</strong></div></div><div class="actions"><a class="button" href="/config/devices/device/'+encodeURIComponent(r.id)+'">Manage device</a>'+
      (r.actions.measure&&r.online?'<button data-measure="'+esc(r.actions.measure)+'">Measure antenna</button>':'')+'</div>'+this.firmwareView(r)+this.emulateView(r)+'</div>').join(""))+'</section>';
  }
  reportView() {
    const data=this.reportData;
    return '<section><h2>Reports</h2><form id="report-form" class="report-controls"><div><label for="report-kind">View</label><select id="report-kind"><option value="events"'+(this.reportKind==="events"?' selected':'')+'>Event log</option><option value="attendance"'+(this.reportKind==="attendance"?' selected':'')+'>Daily attendance</option></select></div><div><label for="start-date">From</label><input type="date" id="start-date" required value="'+esc(this.startDate||"")+'"></div><div><label for="end-date">To</label><input type="date" id="end-date" required value="'+esc(this.endDate||"")+'"></div><button type="submit"'+(this.reportBusy?' disabled':'')+'>Apply</button><button type="button" id="report-export"'+(!data||this.reportBusy?' disabled':'')+'>Export CSV</button></form>'+
      (this.reportBusy?'<p class="muted">Loading…</p>':'')+
      (data?'<p class="muted">'+(this.reportKind==="events"?'One row per visit. Timestamps are UTC. Retired chickens remain included.':'Visit counts per local day and bay. Retired chickens remain included.')+'</p><div class="scroll"><table><thead><tr>'+data.columns.map(c=>'<th>'+esc(c)+'</th>').join("")+'</tr></thead><tbody>'+data.rows.map(row=>'<tr>'+row.map((cell,i)=>'<td'+(this.reportKind==="attendance"&&/^\d{4}-\d{2}-\d{2}$/.test(data.columns[i])&&Number(cell)>0?' class="seen"':'')+'>'+esc(cell)+'</td>').join("")+'</tr>').join("")+'</tbody></table></div>'+
      (!data.rows.length?'<p class="empty">No records in this date range.</p>':'')+
      (data.next_offset!==null?'<button id="report-more"'+(this.reportBusy?' disabled':'')+'>Load more</button>':''):'')+'</section>';
  }
  async loadReport(offset) {
    if(this.reportBusy)return;
    this.reportBusy=true;this.problem="";
    if(offset===0)this.reportData=null;
    this.render();
    try {
      const result=await this.call("chooks/report",{kind:this.reportKind,start:this.startDate,end:this.endDate,offset,export:false});
      this.reportData=offset===0?result:{...result,rows:[...this.reportData.rows,...result.rows]};
    } catch(err){this.problem=err.message||"Could not load report";}
    finally{this.reportBusy=false;this.render();}
  }
  async exportReport() {
    try {
      const result=await this.call("chooks/report",{kind:this.reportKind,start:this.startDate,end:this.endDate,offset:0,export:true});
      const blob=new Blob(["\ufeff",result.csv],{type:"text/csv;charset=utf-8"});
      const url=URL.createObjectURL(blob),link=document.createElement("a");
      link.href=url;link.download="chooks-"+this.reportKind+"-"+this.startDate+"-"+this.endDate+".csv";
      link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch(err){this.problem=err.message||"Could not export report";this.render();}
  }
  details(hen) {
    const disabled=this.busy?' disabled':'';
    return '<h2>'+esc(hen.name)+'</h2><div class="muted rfid">RFID · '+esc(hen.tag)+'</div><form id="edit"><label for="name">Name</label><input id="name" maxlength="64" value="'+esc(hen.name)+'"'+disabled+'><label for="printed">Printed tag</label><input id="printed" value="'+esc(hen.printed_tag||"")+'" placeholder="Optional printed identifier"'+disabled+'><label for="birthday">Birthday (optional)</label><input id="birthday" type="date" value="'+esc(hen.birthday||"")+'"'+disabled+'><div class="actions"><button type="submit" class="save"'+disabled+'>Save</button><button type="button" id="cancel"'+disabled+'>Cancel</button><button type="button" id="retire"'+disabled+'>Retire chicken</button><button type="button" class="danger" id="delete"'+disabled+'>Delete permanently</button></div></form>'+
      '<div class="stats"><div class="muted">Attendance '+attendance(hen)+'</div><div class="muted">Visits<strong>'+esc(hen.scans)+'</strong></div><div class="muted">Last seen<strong>'+esc(time(hen.last_seen))+'</strong></div><div class="muted">Last bay<strong>'+esc(hen.last_bay)+'</strong></div></div><h2>Visit history</h2>'+
      (this.visits.length?this.visits.map(v=>'<div class="visit"><span><strong>'+esc(time(v.arrived_at))+'</strong><br><span class="muted">Last detected: '+esc(time(v.last_detected_at))+'</span></span><span>'+esc(v.bay)+'<br><span class="muted">'+esc(v.observation_count)+' observations · '+esc(v.source||'physical')+'</span></span></div>').join(""):'<p class="empty">No visits loaded.</p>')+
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
  async save(hen,name,printed_tag,birthday) {
    if(this.busy)return;this.busy=true;this.problem="";this.editing=false;this.render();
    try { await this.call("chooks/edit",{tag:hen.tag,name,printed_tag,birthday:birthday||null});this.message="Saved";await this.refresh(); }
    catch(err) {this.problem=err.message||"Could not save";this.render();const n=this.shadowRoot.getElementById("name"),p=this.shadowRoot.getElementById("printed"),b=this.shadowRoot.getElementById("birthday");if(n&&p&&b){n.value=name;p.value=printed_tag;b.value=birthday||"";this.editing=true;}}
    finally {this.busy=false;if(this.editing){this.shadowRoot.querySelectorAll("#edit input,#edit button").forEach(el=>el.disabled=false);}else this.render();}
  }
  async retire(hen) {
    if(this.busy||!window.confirm("Retire "+hen.name+"? Its history remains in reports and this RFID can be reused."))return;
    this.busy=true;this.editing=false;this.problem="";this.render();
    try {await this.call("chooks/retire",{tag:hen.tag,confirm:hen.tag});this.selected=null;this.visits=[];this.message="Chicken retired";await this.refresh();}
    catch(err){this.problem=err.message||"Could not retire";}
    finally{this.busy=false;this.render();}
  }
}
if (!customElements.get("chooks-manage")) customElements.define("chooks-manage",ChooksManage);
