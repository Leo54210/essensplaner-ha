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
  getGridOptions() { return { columns: 12, min_columns: 6, rows: 5 }; }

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
    const B = 600, H = 200, OBEN = 16, UNTEN = 22;
    const breite = B / Math.max(1, daten.length);
    const balken = daten.map((d, i) => {
      const x = i * breite + breite * 0.15, w = breite * 0.7;
      const hG = (d.gesamt / max) * (H - OBEN - UNTEN), hGem = (d.gemini / max) * (H - OBEN - UNTEN);
      const yG = H - UNTEN - hG;
      const zeigeLabel = this._modus === "monat" || d.montag || i === daten.length - 1;
      return `<g><title>${d.lang}: ${euro(d.gesamt)}${d.gemini ? ` (Gemini ${euro(d.gemini)})` : ""}</title>
        <rect x="${x}" y="${yG}" width="${w}" height="${Math.max(0, hG - hGem)}" rx="2" class="rest"/>
        <rect x="${x}" y="${H - UNTEN - hGem}" width="${w}" height="${hGem}" rx="2" class="gemini"/>
        ${this._modus === "monat" && d.gesamt ? `<text x="${x + w / 2}" y="${yG - 4}" class="wert">${d.gesamt.toFixed(2).replace(".", ",")}</text>` : ""}
        ${zeigeLabel ? `<text x="${x + w / 2}" y="${H - 6}" class="achse">${d.label}</text>` : ""}</g>`;
    }).join("");
    const hinweis = a.fehler ? `<div class="hinweis">${a.fehler}</div>` : "";
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 14px 16px 10px; }
        .kopf { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
        .titel { font-size: 16px; font-weight: 500; }
        .umschalter { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 18px; overflow: hidden; }
        .umschalter button { border: 0; background: none; color: var(--primary-text-color); padding: 5px 12px; font: inherit; font-size: 13px; cursor: pointer; }
        .umschalter button.an { background: var(--primary-color); color: var(--text-primary-color, #fff); }
        .summe { font-size: 13px; color: var(--secondary-text-color); margin-bottom: 4px; }
        .summe b { color: var(--primary-text-color); font-size: 15px; }
        svg { width: 100%; height: auto; display: block; }
        .rest { fill: var(--primary-color); opacity: .85; }
        .gemini { fill: #9c6ade; }
        .achse { font-size: 11px; fill: var(--secondary-text-color); text-anchor: middle; }
        .wert { font-size: 11px; fill: var(--primary-text-color); text-anchor: middle; }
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
