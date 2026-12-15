// Balkendiagramm für die Google-Kosten (KI-Vibe-Coding-Dashboard) – umschaltbar zwischen täglich und monatlich.
// Konfiguration: type: custom:essensplaner-kosten-card, entity: sensor.…_google_kosten_diesen_monat, title (optional)
const MONATE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const euro = (x) => (x || 0).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";

class EssensplanerKostenCard extends HTMLElement {
  setConfig(config) {
    if (!config.entity) throw new Error("entity fehlt");
    this._config = { title: "Kosten", tage: 31, ...config };
    this._modus = config.modus === "monat" ? "monat" : "tag";
    this._sig = null;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    const st = hass.states[this._config.entity];
    const a = (st && st.attributes) || {};
    const sig = JSON.stringify([a.tage, a.monate, a.fehler, this._modus]);
    if (sig === this._sig) return;
    this._sig = sig;
    this._attr = a;
    this._zeichnen();
  }

  getCardSize() { return 5; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  connectedCallback() {
    if (this._ro) return;
    this._ro = new ResizeObserver(() => {
      const b = Math.round(this.clientWidth || 0);
      if (b && Math.abs(b - (this._breite || 0)) > 8) { this._breite = b; this._sig = null; if (this._attr) this._zeichnen(); }
    });
    this._ro.observe(this);
  }
  disconnectedCallback() { this._ro && this._ro.disconnect(); this._ro = null; }

  _reihe() {
    const a = this._attr || {};
    if (this._modus === "monat") {
      const g = a.monate || {}, gem = a.monate_gemini || {};
      return Object.keys(g).sort().slice(-13).map((m) => ({
        schluessel: m, label: `${MONATE[+m.slice(4, 6) - 1]} ${m.slice(2, 4)}`, lang: `${MONATE[+m.slice(4, 6) - 1]} ${m.slice(0, 4)}`,
        gesamt: g[m] || 0, gemini: gem[m] || 0,
      }));
    }
    const g = a.tage || {}, gem = a.tage_gemini || {};
    const aus = [];
    const heute = new Date();
    for (let i = this._config.tage - 1; i >= 0; i--) {
      const d = new Date(heute.getFullYear(), heute.getMonth(), heute.getDate() - i);
      const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      aus.push({ schluessel: k, label: `${d.getDate()}.`, lang: `${d.getDate()}.${d.getMonth() + 1}.${d.getFullYear()}`, gesamt: g[k] || 0, gemini: gem[k] || 0, montag: d.getDay() === 1 });
    }
    return aus;
  }

  _zeichnen() {
    const a = this._attr || {};
    const daten = this._reihe();
    const max = Math.max(0.01, ...daten.map((d) => d.gesamt));
    const summe = daten.reduce((s, d) => s + d.gesamt, 0);
    const summeGem = daten.reduce((s, d) => s + d.gemini, 0);
    const B = Math.max(300, (this._breite || 600) - 32), H = 200, OBEN = 30, UNTEN = 22;
    const breite = B / Math.max(1, daten.length);
    const balken = daten.map((d, i) => {
      const x = i * breite + breite * 0.15, w = breite * 0.7;
      const hG = (d.gesamt / max) * (H - OBEN - UNTEN), hGem = (d.gemini / max) * (H - OBEN - UNTEN);
      const yG = H - UNTEN - hG;
      const zeigeLabel = this._modus === "monat" || d.montag || i === daten.length - 1 || d.gesamt > 0;
      return `<g><title>${d.lang}: ${euro(d.gesamt)}${d.gemini ? ` (Gemini ${euro(d.gemini)})` : ""}</title>
        <rect x="${x}" y="${yG}" width="${w}" height="${Math.max(0, hG - hGem)}" rx="2" class="rest"/>
        <rect x="${x}" y="${H - UNTEN - hGem}" width="${w}" height="${hGem}" rx="2" class="gemini"/>
        ${d.gesamt ? `<text x="${x + w / 2}" y="${yG - 4}" class="wert">${d.gesamt.toFixed(2).replace(".", ",")} €</text>` : ""}
        ${zeigeLabel ? `<text x="${x + w / 2}" y="${H - 6}" class="achse${d.gesamt ? " fett" : ""}">${d.label}</text>` : ""}</g>`;
    }).join("");
    const hinweis = a.fehler ? `<div class="hinweis">${a.fehler}</div>` : "";
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 14px 16px 10px; }
        .kopf { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
        .titel { font-size: 16px; font-weight: 500; }
        .umschalter { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 18px; overflow: hidden; }
        .umschalter button { border: 0; background: none; color: var(--primary-text-color); padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
        .umschalter button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); }
        .summe { font-size: 13px; color: var(--secondary-text-color); margin-bottom: 4px; }
        .summe b { color: var(--primary-text-color); font-size: 15px; }
        svg { width: 100%; height: 200px; display: block; }
        .rest { fill: var(--primary-color); opacity: .85; }
        .gemini { fill: #9c6ade; }
        .achse { font-size: 11px; fill: var(--secondary-text-color); text-anchor: middle; }
        .wert { font-size: 11px; fill: var(--primary-text-color); text-anchor: middle; font-weight: 600; }
        .fett { fill: var(--primary-text-color); font-weight: 600; }
        .linie { stroke: var(--divider-color); }
        .legende { display: flex; gap: 14px; font-size: 12px; color: var(--secondary-text-color); margin-top: 4px; }
        .legende i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: -1px; }
        .hinweis { font-size: 13px; color: var(--secondary-text-color); font-style: italic; margin: 6px 0; }
      </style>
      <ha-card>
        <div class="kopf"><span class="titel">${this._config.title}</span>
          <span class="umschalter"><button data-m="tag" class="${this._modus === "tag" ? "an" : ""}">Täglich</button><button data-m="monat" class="${this._modus === "monat" ? "an" : ""}">Monatlich</button></span></div>
        ${hinweis}
        <div class="summe">${this._modus === "tag" ? `Letzte ${this._config.tage} Tage` : "Pro Monat"}: <b>${euro(summe)}</b>${summeGem ? ` · davon Gemini ${euro(summeGem)}` : ""}</div>
        <svg viewBox="0 0 ${B} ${H}" role="img" aria-label="Kosten ${this._modus === "tag" ? "pro Tag" : "pro Monat"}">
          <line x1="0" x2="${B}" y1="${H - UNTEN}" y2="${H - UNTEN}" class="linie"/>
          <text x="2" y="11" class="achse" style="text-anchor:start">max. ${euro(max)}</text>
          ${balken}
        </svg>
        <div class="legende"><span><i style="background:var(--primary-color)"></i>Firebase & sonstige</span><span><i style="background:#9c6ade"></i>Gemini</span></div>
      </ha-card>`;
    this.shadowRoot.querySelectorAll(".umschalter button").forEach((b) => b.addEventListener("click", () => {
      this._modus = b.dataset.m; this._sig = null; this._zeichnen();
    }));
  }
}
customElements.define("essensplaner-kosten-card", EssensplanerKostenCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "essensplaner-kosten-card", name: "Essensplaner Kosten", description: "Google-Kosten pro Tag oder Monat" });


// ------------------------------------------------------------------ Lesezugriffe mit Grenzlinie (freies Kontingent)
// type: custom:essensplaner-zugriffe-card, entity: sensor.…_firestore_lesezugriffe_heute, grenze: 50000, stunden: 168
const zahl = (x) => Math.round(x || 0).toLocaleString("de-DE");
const TAGE = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
class EssensplanerZugriffeCard extends HTMLElement {
  setConfig(config) {
    if (!config.entity) throw new Error("entity fehlt");
    this._config = { title: "Lesezugriffe (7 Tage)", grenze: 50000, grenze_text: "Kostenloses Kontingent", stunden: 168, ...config };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._punkte = null; this._geholt = 0;
  }
  set hass(hass) {
    this._hass = hass;
    const st = hass.states[this._config.entity];
    const jetzt = Date.now();
    if (st && this._punkte) {
      const w = Number(st.state);
      if (Number.isFinite(w)) { const l = this._punkte[this._punkte.length - 1]; if (!l || l[1] !== w) { this._punkte.push([jetzt, w]); this._zeichnen(); } }
    }
    if (jetzt - this._geholt > 300000) { this._geholt = jetzt; this._holen(); }
  }
  getCardSize() { return 5; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }
  connectedCallback() {
    if (this._ro) return;
    this._ro = new ResizeObserver(() => { const b = Math.round(this.clientWidth || 0); if (b && Math.abs(b - (this._breite || 0)) > 8) { this._breite = b; this._zeichnen(); } });
    this._ro.observe(this);
  }
  disconnectedCallback() { this._ro && this._ro.disconnect(); this._ro = null; }
  async _holen() {
    try {
      const start = new Date(Date.now() - this._config.stunden * 3600000).toISOString();
      const r = await this._hass.callWS({ type: "history/history_during_period", start_time: start, entity_ids: [this._config.entity], minimal_response: true, no_attributes: true });
      const liste = (r && r[this._config.entity]) || [];
      this._punkte = liste.map((x) => [(x.lu || x.lc) * 1000 || Date.parse(x.last_updated || x.last_changed), Number(x.s ?? x.state)]).filter((p) => Number.isFinite(p[1]) && Number.isFinite(p[0]));
      this._fehler = null;
    } catch (e) { this._fehler = String(e && e.message || e); }
    this._zeichnen();
  }
  _zeichnen() {
    if (!this.shadowRoot) return;
    const c = this._config, pk = this._punkte || [];
    const B = Math.max(300, (this._breite || 600) - 32), H = 220, L = 54, R = 8, O = 14, U = 22;
    const ende = Date.now(), anfang = ende - c.stunden * 3600000;
    const max = Math.max(c.grenze * 1.25, ...pk.map((p) => p[1])) * 1.05;
    const x = (t) => L + ((t - anfang) / (ende - anfang)) * (B - L - R), y = (v) => O + (1 - v / max) * (H - O - U);
    // Treppenkurve: Wert bleibt bis zur nächsten Änderung stehen
    let d = "";
    pk.forEach((p, i) => { const px = x(Math.max(p[0], anfang)), py = y(p[1]); d += i ? `H${px.toFixed(1)}V${py.toFixed(1)}` : `M${px.toFixed(1)} ${py.toFixed(1)}`; });
    if (pk.length) d += `H${x(ende).toFixed(1)}`;
    const schritt = max > 150000 ? 50000 : max > 60000 ? 20000 : 10000;
    let raster = "";
    for (let v = 0; v <= max; v += schritt) raster += `<line x1="${L}" x2="${B - R}" y1="${y(v)}" y2="${y(v)}" class="raster"/><text x="${L - 6}" y="${y(v) + 4}" class="achse" text-anchor="end">${zahl(v)}</text>`;
    let tage = "";
    const t0 = new Date(anfang); t0.setHours(24, 0, 0, 0);
    for (let t = t0.getTime(); t < ende; t += 86400000) { const dt = new Date(t); tage += `<line x1="${x(t)}" x2="${x(t)}" y1="${O}" y2="${H - U}" class="raster"/><text x="${x(t) + 3}" y="${H - 6}" class="achse">${TAGE[dt.getDay()]} ${dt.getDate()}.</text>`; }
    const gy = y(c.grenze);
    const aktuell = pk.length ? pk[pk.length - 1][1] : null;
    const ueber = aktuell != null && aktuell > c.grenze;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 14px 16px 10px; }
        .kopf { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
        .titel { font-size: 16px; font-weight: 500; }
        .wert { font-size: 13px; color: var(--secondary-text-color); } .wert b { font-size: 16px; color: ${ueber ? "#db4437" : "var(--primary-text-color)"}; }
        svg { width: 100%; height: ${H}px; display: block; margin-top: 6px; }
        .raster { stroke: var(--divider-color); stroke-width: 1; opacity: .6; }
        .achse { font-size: 11px; fill: var(--secondary-text-color); }
        .kurve { fill: none; stroke: var(--primary-color); stroke-width: 2; }
        .flaeche { fill: var(--primary-color); opacity: .12; }
        .grenze { stroke: #db4437; stroke-width: 2; stroke-dasharray: 6 4; }
        .grenztext { font-size: 12px; font-weight: 600; fill: #db4437; paint-order: stroke; stroke: var(--card-background-color, var(--ha-card-background, #1c1c1c)); stroke-width: 4px; stroke-linejoin: round; }
        .zeiger { stroke: var(--secondary-text-color); stroke-width: 1; }
        .info { position: absolute; pointer-events: none; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 6px; padding: 3px 7px; font-size: 12px; white-space: nowrap; display: none; }
        .box { position: relative; }
        .hinweis { font-size: 13px; color: var(--secondary-text-color); font-style: italic; }
      </style>
      <ha-card>
        <div class="kopf"><span class="titel">${c.title}</span>${aktuell != null ? `<span class="wert">Aktueller Tag: <b>${zahl(aktuell)}</b></span>` : ""}</div>
        ${this._fehler ? `<div class="hinweis">Verlauf nicht ladbar: ${this._fehler}</div>` : ""}
        <div class="box">
          <svg viewBox="0 0 ${B} ${H}" role="img" aria-label="${c.title}">
            ${raster}${tage}
            ${d ? `<path d="${d}V${y(0)}H${x(Math.max(pk[0][0], anfang))}Z" class="flaeche"/><path d="${d}" class="kurve"/>` : ""}
            <line x1="${L}" x2="${B - R}" y1="${gy}" y2="${gy}" class="grenze"/>
            <text x="${B - R - 4}" y="${gy - 6}" text-anchor="end" class="grenztext">${c.grenze_text} (${zahl(c.grenze)})</text>
            <line class="zeiger" y1="${O}" y2="${H - U}" x1="-10" x2="-10"/>
          </svg>
          <div class="info"></div>
        </div>
        ${!pk.length && !this._fehler ? `<div class="hinweis">Lade Verlauf …</div>` : ""}
      </ha-card>`;
    const svg = this.shadowRoot.querySelector("svg"), info = this.shadowRoot.querySelector(".info"), zeiger = this.shadowRoot.querySelector(".zeiger");
    const weg = () => { info.style.display = "none"; zeiger.setAttribute("x1", -10); zeiger.setAttribute("x2", -10); };
    const zeigen = (ev) => {
      const r = svg.getBoundingClientRect(); const sx = ((ev.clientX - r.left) / r.width) * B;
      if (sx < L || !pk.length) return weg();
      const t = anfang + ((sx - L) / (B - L - R)) * (ende - anfang);
      let p = null; for (const q of pk) { if (q[0] <= t) p = q; else break; }
      if (!p) return weg();
      zeiger.setAttribute("x1", sx); zeiger.setAttribute("x2", sx);
      const dt = new Date(t);
      info.innerHTML = `${TAGE[dt.getDay()]} ${dt.getDate()}.${dt.getMonth() + 1}. ${String(dt.getHours()).padStart(2, "0")}:${String(dt.getMinutes()).padStart(2, "0")} · <b>${zahl(p[1])}</b>`;
      info.style.display = "block";
      const px = (sx / B) * r.width; info.style.left = Math.min(r.width - info.offsetWidth, Math.max(0, px - info.offsetWidth / 2)) + "px"; info.style.top = "0px";
    };
    svg.addEventListener("pointermove", zeigen); svg.addEventListener("pointerdown", zeigen); svg.addEventListener("pointerleave", weg);
  }
}
customElements.define("essensplaner-zugriffe-card", EssensplanerZugriffeCard);

// ------------------------------------------------------------------ Zeitleiste der Änderungen, umschaltbar Web-App / HA-Integration
// type: custom:essensplaner-zeitleiste-card, anzahl: 30 – liest stats.json der App (wird bei jedem Deploy erzeugt)
const STATS_URL = "https://essensplaner-9d16e.web.app/stats.json";
class EssensplanerZeitleisteCard extends HTMLElement {
  setConfig(config) {
    this._config = { title: "Änderungen", anzahl: 30, ...config };
    this._art = config.art === "HA" ? "HA" : "App";
    this._offen = new Set();
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._zeichnen();
  }
  set hass(hass) { if (Date.now() - (this._geholt || 0) > 600000) { this._geholt = Date.now(); this._holen(); } }
  getCardSize() { return 8; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }
  async _holen() {
    try { const r = await fetch(STATS_URL, { cache: "no-store" }); this._daten = (await r.json()).zeitleiste || []; this._fehler = null; }
    catch (e) { this._fehler = "Zeitleiste nicht ladbar"; }
    this._zeichnen();
  }
  _zeichnen() {
    const esc = (t) => String(t || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    const alle = this._daten || [], liste = alle.filter((e) => e.art === this._art);
    const zahlApp = new Set(alle.filter((e) => e.art === "App").map((e) => e.v)).size, zahlHa = new Set(alle.filter((e) => e.art === "HA").map((e) => e.v)).size;
    // nach Version gruppieren
    const gruppen = []; for (const e of liste) { const g = gruppen[gruppen.length - 1]; if (g && g.v === e.v) g.punkte.push(e); else gruppen.push({ v: e.v, datum: e.datum, punkte: [e] }); }
    const zeigen = gruppen.slice(0, this._config.anzahl);
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 14px 16px 12px; }
        .kopf { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
        .titel { font-size: 16px; font-weight: 500; }
        .umschalter { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 18px; overflow: hidden; }
        .umschalter button { border: 0; background: none; color: var(--primary-text-color); padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
        .umschalter button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); }
        .liste { max-height: 520px; overflow-y: auto; }
        .version { display: grid; grid-template-columns: 62px 1fr; gap: 2px 10px; padding: 7px 0; border-top: 1px solid var(--divider-color); }
        .version:first-child { border-top: 0; }
        .v { font-weight: 600; font-size: 14px; } .datum { font-size: 11px; color: var(--secondary-text-color); }
        .punkt { font-size: 14px; cursor: pointer; } .punkt + .punkt { margin-top: 3px; }
        .text { font-size: 13px; color: var(--secondary-text-color); margin-top: 2px; }
        .hinweis { font-size: 13px; color: var(--secondary-text-color); font-style: italic; }
      </style>
      <ha-card>
        <div class="kopf"><span class="titel">${esc(this._config.title)}</span>
          <span class="umschalter"><button data-a="App" class="${this._art === "App" ? "an" : ""}">📱 Web-App (${zahlApp})</button><button data-a="HA" class="${this._art === "HA" ? "an" : ""}">🏠 HA-Integration (${zahlHa})</button></span></div>
        ${this._fehler ? `<div class="hinweis">${this._fehler}</div>` : !this._daten ? `<div class="hinweis">Lade …</div>` : !zeigen.length ? `<div class="hinweis">Noch keine Einträge.</div>` : ""}
        <div class="liste">${zeigen.map((g) => `<div class="version"><div><div class="v">${esc(g.v)}</div><div class="datum">${esc(String(g.datum).slice(0, 6))}</div></div>
          <div>${g.punkte.map((p, i) => { const k = g.v + "|" + i; return `<div class="punkt" data-k="${esc(k)}">${esc(p.titel)}${p.text && this._offen.has(k) ? `<div class="text">${esc(p.text)}</div>` : ""}</div>`; }).join("")}</div></div>`).join("")}</div>
        ${this._daten ? `<div class="hinweis" style="margin-top:6px;font-style:normal;font-size:12px">Antippen zeigt Details.</div>` : ""}
      </ha-card>`;
    this.shadowRoot.querySelectorAll(".umschalter button").forEach((b) => b.addEventListener("click", () => { this._art = b.dataset.a; this._zeichnen(); }));
    this.shadowRoot.querySelectorAll(".punkt").forEach((el) => el.addEventListener("click", () => { const k = el.dataset.k; this._offen.has(k) ? this._offen.delete(k) : this._offen.add(k); this._zeichnen(); }));
  }
}
customElements.define("essensplaner-zeitleiste-card", EssensplanerZeitleisteCard);
window.customCards.push({ type: "essensplaner-zugriffe-card", name: "Essensplaner Zugriffe", description: "Firestore-Lesezugriffe mit Kontingent-Linie" },
  { type: "essensplaner-zeitleiste-card", name: "Essensplaner Zeitleiste", description: "Änderungen von Web-App und HA-Integration" });

// ------------------------------------------------------------------ Dashboard-Steckbrief (KI-Vibe-Coding)
// type: custom:essensplaner-dashboard-card, pfad: dashboard-kueche, icon: mdi:chef-hat, farbe: "#ff9f43"
// Daten: sensor.ki_vibe_coding_dashboards → Attribut „liste“
const DB_SENSOR = "sensor.ki_vibe_coding_dashboards";
const tausend = (x) => Math.round(Number(x) || 0).toLocaleString("de-DE");
const vorZeit = (iso) => {
  if (!iso) return "–";
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (!Number.isFinite(s)) return "–";
  if (s < 3600) return `vor ${Math.max(1, Math.round(s / 60))} Min.`;
  if (s < 86400) return `vor ${Math.round(s / 3600)} Std.`;
  const t = Math.round(s / 86400);
  return t === 1 ? "gestern" : `vor ${t} Tagen`;
};
const esc2 = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
class EssensplanerDashboardCard extends HTMLElement {
  setConfig(c) {
    if (!c.pfad) throw new Error("pfad fehlt");
    this._c = { farbe: "#7aa2ff", icon: "mdi:view-dashboard", ...c };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }
  set hass(hass) {
    const st = hass.states[DB_SENSOR];
    const liste = st?.attributes?.liste || [];
    const sig = JSON.stringify(liste.find((d) => d.pfad === this._c.pfad) || null) + liste.length;
    if (sig === this._sig) return;
    this._sig = sig; this._liste = liste; this._zeichnen();
  }
  getCardSize() { return 5; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }
  _zeichnen() {
    const c = this._c, liste = this._liste || [], d = liste.find((x) => x.pfad === c.pfad);
    const gesamt = Math.max(1, liste.reduce((a, x) => a + (x.zeilen || 0), 0));
    const anteil = d ? (d.zeilen || 0) / gesamt * 100 : 0;
    const typen = d?.kartentypen ? Object.entries(d.kartentypen).slice(0, 5) : [];
    const kachel = (wert, name) => `<div class="kachel"><b>${wert}</b><span>${name}</span></div>`;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; cursor: pointer; transition: transform .15s ease; height: 100%; box-sizing: border-box; }
        ha-card:hover { transform: translateY(-2px); }
        .kopf { display: flex; align-items: center; gap: 12px; }
        .symbol { width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; background: color-mix(in srgb, ${c.farbe} 22%, transparent); color: ${c.farbe}; flex: none; }
        .symbol ha-icon { --mdc-icon-size: 22px; }
        .titel { flex: 1; min-width: 0; }
        .titel b { display: block; font-size: 17px; font-weight: 600; }
        .titel span { font-size: 12px; color: var(--secondary-text-color); }
        .pfeil { color: var(--secondary-text-color); font-size: 20px; }
        .gross { margin: 16px 0 6px; display: flex; align-items: baseline; gap: 8px; }
        .gross b { font-size: 34px; font-weight: 700; letter-spacing: -.5px; font-variant-numeric: tabular-nums; }
        .gross span { color: var(--secondary-text-color); font-size: 13px; }
        .balken { height: 6px; border-radius: 3px; background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); overflow: hidden; }
        .balken i { display: block; height: 100%; border-radius: 3px; background: ${c.farbe}; }
        .anteil { font-size: 11px; color: var(--secondary-text-color); margin-top: 4px; }
        .raster { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-top: 14px; }
        .kachel { background: color-mix(in srgb, var(--primary-text-color) 6%, transparent); border-radius: 12px; padding: 8px 6px; text-align: center; }
        .kachel b { display: block; font-size: 17px; font-variant-numeric: tabular-nums; }
        .kachel span { font-size: 10.5px; color: var(--secondary-text-color); }
        .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
        .chip { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: color-mix(in srgb, ${c.farbe} 14%, transparent); color: var(--primary-text-color); white-space: nowrap; }
        .chip em { font-style: normal; color: var(--secondary-text-color); margin-left: 3px; }
        .leer { color: var(--secondary-text-color); font-size: 13px; margin-top: 12px; }
      </style>
      <ha-card>
        <div class="kopf"><div class="symbol"><ha-icon icon="${esc2(c.icon)}"></ha-icon></div>
          <div class="titel"><b>${esc2(c.titel || d?.titel || c.pfad)}</b><span>${d ? `geändert ${vorZeit(d.geaendert)}${d.nur_admin ? " · 🔒 Admin" : ""}` : "nicht gefunden"}</span></div><span class="pfeil">›</span></div>
        ${d ? `
          <div class="gross"><b>${tausend(d.zeilen)}</b><span>Zeilen</span></div>
          <div class="balken"><i style="width:${Math.max(1.5, anteil).toFixed(1)}%"></i></div>
          <div class="anteil">${anteil.toFixed(1).replace(".", ",")} % aller Dashboard-Zeilen</div>
          <div class="raster">${kachel(d.ansichten ?? "–", "Ansichten")}${kachel(d.karten ?? "–", "Karten")}${kachel(d.entitaeten ?? "–", "Entitäten")}${kachel(d.eigene_karten ?? "–", "Eigene")}</div>
          ${typen.length ? `<div class="chips">${typen.map(([t, n]) => `<span class="chip">${esc2(String(t).replace("custom:", ""))}<em>${n}</em></span>`).join("")}</div>` : ""}`
          : `<div class="leer">Keine Daten für dieses Dashboard.</div>`}
      </ha-card>`;
    this.shadowRoot.querySelector("ha-card").onclick = () => {
      if (!c.link) return;
      history.pushState(null, "", c.link); window.dispatchEvent(new CustomEvent("location-changed"));
    };
  }
}
customElements.define("essensplaner-dashboard-card", EssensplanerDashboardCard);

// ------------------------------------------------------------------ Vergleich aller Dashboards als Balken
class EssensplanerDashboardVergleichCard extends HTMLElement {
  setConfig(c) { this._c = { title: "Vergleich", farben: {}, ...c }; if (!this.shadowRoot) this.attachShadow({ mode: "open" }); }
  set hass(hass) {
    const l = hass.states[DB_SENSOR]?.attributes?.liste || [];
    const y = hass.states["sensor.ki_vibe_coding_yaml_dateien"];
    const sig = JSON.stringify(l.map((d) => [d.titel, d.zeilen])) + (y?.state || "");
    if (sig === this._sig) return;
    this._sig = sig; this._l = l; this._y = y; this._zeichnen();
  }
  getCardSize() { return 5; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }
  _zeichnen() {
    const l = [...(this._l || [])].sort((a, b) => (b.zeilen || 0) - (a.zeilen || 0));
    const max = Math.max(1, ...l.map((d) => d.zeilen || 0)), summe = Math.max(1, l.reduce((a, d) => a + (d.zeilen || 0), 0));
    const y = this._y;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; height: 100%; box-sizing: border-box; }
        .t { font-size: 17px; font-weight: 600; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: baseline; }
        .t span { font-size: 12px; font-weight: 400; color: var(--secondary-text-color); }
        .zeile { display: grid; grid-template-columns: minmax(80px, 30%) 1fr auto; gap: 10px; align-items: center; margin: 7px 0; font-size: 13px; }
        .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .bahn { height: 10px; border-radius: 5px; background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); overflow: hidden; }
        .bahn i { display: block; height: 100%; border-radius: 5px; }
        .zahl { font-variant-numeric: tabular-nums; color: var(--secondary-text-color); min-width: 92px; text-align: right; }
        .fuss { margin-top: 12px; font-size: 12px; color: var(--secondary-text-color); }
      </style>
      <ha-card>
        <div class="t">${esc2(this._c.title)}<span>${tausend(summe)} Zeilen gesamt</span></div>
        ${l.map((d) => { const f = this._c.farben[d.pfad] || "var(--primary-color)"; const p = (d.zeilen || 0) / summe * 100;
          return `<div class="zeile"><span class="name">${esc2(d.titel)}</span><div class="bahn"><i style="width:${Math.max(1, (d.zeilen || 0) / max * 100).toFixed(1)}%;background:${f}"></i></div><span class="zahl">${tausend(d.zeilen)} · ${p < 0.1 ? "<0,1" : p.toFixed(1).replace(".", ",")} %</span></div>`; }).join("")}
        ${y ? `<div class="fuss">YAML: ${esc2(y.state)} Dateien · ${tausend(y.attributes?.zeilen)} Zeilen · ${tausend(y.attributes?.entitaeten)} Entitäten · ${tausend(y.attributes?.integrationen)} Integrationen</div>` : ""}
      </ha-card>`;
  }
}
customElements.define("essensplaner-dashboard-vergleich-card", EssensplanerDashboardVergleichCard);
window.customCards.push({ type: "essensplaner-dashboard-card", name: "Dashboard-Steckbrief", description: "Kennzahlen eines Dashboards" },
  { type: "essensplaner-dashboard-vergleich-card", name: "Dashboard-Vergleich", description: "Zeilen je Dashboard als Balken" });
