/** Chooks frontend helpers, no external dependencies. */
export const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
}[c]));
export const time = value => {
  if (!value) return "Never";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown" : date.toLocaleString();
};
export const statusText = value => ({green:"Seen today", yellow:"No visit for 24h", red:"No visit for 7 days"})[value] || "Unknown";
// Only return to a known same-origin Home Assistant dashboard, never arbitrary URLs.
export function dashboardPath(value, hass, location=window.location) {
  if (!value || !location) return null;
  try {
    const url = new URL(value, location.origin);
    if (url.origin !== location.origin || url.username || url.password || url.pathname.startsWith("//")) return null;
    const route = url.pathname.split("/")[1];
    if (route !== "lovelace" && !route.startsWith("dashboard-") &&
        !(Object.hasOwn(hass?.panels || {}, route) && hass.panels[route]?.component_name === "lovelace")) return null;
    return url.pathname + url.search + url.hash;
  } catch { return null; }
}
export function managementPath(hass) {
  const from = dashboardPath(window.location?.href, hass);
  return "/chooks" + (from ? "?return=" + encodeURIComponent(from) : "");
}
export function dashboardReturnPath(hass) {
  const from = window.location ? new URLSearchParams(window.location.search).get("return") : null;
  return dashboardPath(from, hass) || (!from && dashboardPath(document.referrer, hass)) || "/";
}
export const style = `
  :host { color:var(--primary-text-color); font-family:var(--paper-font-body1_-_font-family,inherit); }
  * { box-sizing:border-box; }
  button,.button { font:inherit; cursor:pointer; color:var(--primary-text-color); background:var(--secondary-background-color); border:1px solid var(--divider-color); border-radius:9px; padding:10px 14px; text-decoration:none; display:inline-flex; align-items:center; justify-content:center; }
  button:hover,.button:hover { background:var(--divider-color); }
  button:focus-visible,.button:focus-visible,input:focus-visible { outline:2px solid var(--primary-color); outline-offset:2px; }
  button:disabled { opacity:.5; cursor:default; }
  .muted { color:var(--secondary-text-color); }
  .green { color:var(--success-color,#2e9e55); } .yellow { color:var(--warning-color,#ce9329); } .red { color:var(--error-color,#db4545); }
  .status { display:inline-flex; align-items:center; gap:6px; }
  .status span { width:10px;height:10px;display:inline-block;background:currentColor;border-radius:50%; }
  .error { color:var(--error-color,#db4545); }
  .empty { padding:24px 12px; text-align:center;color:var(--secondary-text-color); }
  .bar { height:6px; border-radius:5px; background:var(--divider-color); overflow:hidden; }
  .bar i { display:block;height:100%;background:var(--primary-color); }
`;
export const attendance = hen => {
  const value = Math.min(100,Math.max(0,Number(hen.attendance)||0));
  return '<div><strong>'+esc(value)+'%</strong><div class="bar" role="meter" aria-label="Attendance" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+value+'"><i style="width:'+value+'%"></i></div></div>';
};
export const badge = hen => '<span class="status '+(["green","yellow","red"].includes(hen.status)?hen.status:"")+'"><span></span>'+esc(statusText(hen.status))+'</span>';

export class RegistryElement extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.rows = null; this.error = null; this.connection = null; this.generation = 0;
  }
  set hass(hass) {
    this._hass = hass;
    if (this.isConnected && hass?.connection !== this.connection) this.connect();
  }
  get hass() { return this._hass; }
  connectedCallback() { this.render(); if (this._hass) this.connect(); }
  disconnectedCallback() { this.disconnect(); }
  disconnect() {
    this.generation++;
    this.connection = null;
    this.loading = false; this.pending = false;
    if (this.unsubscribe) { this.unsubscribe(); this.unsubscribe = null; }
  }
  async connect() {
    this.disconnect();
    const connection = this._hass?.connection;
    if (!connection) return;
    this.connection = connection;
    const epoch = this.generation;
    try {
      const unsub = await connection.subscribeMessage(() => this.refresh(), {type:"chooks/subscribe"});
      if (epoch !== this.generation) { unsub(); return; }
      this.unsubscribe = unsub;
      await this.refresh();
    } catch (err) {
      if (epoch !== this.generation) return;
      this.error = err.message || "Cannot connect to Chooks";
      this.render();
    }
  }
  call(type, fields={}) { return this._hass.callWS({type, ...fields}); }
  async refresh() {
    if (!this.connection) return;
    if (this.loading) { this.pending = true; return; }
    const epoch = this.generation;
    this.loading = true;
    try {
      const rows = await this.call("chooks/snapshot");
      if (epoch !== this.generation) return;
      this.rows = rows; this.error = null; this.render();
    } catch (err) {
      if (epoch === this.generation) { this.error = err.message || "Could not load Chooks"; this.render(); }
    } finally {
      if (epoch === this.generation) {
        this.loading = false;
        if (this.pending) { this.pending = false; this.refresh(); }
      }
    }
  }
  retry() { this.connect(); }
}
