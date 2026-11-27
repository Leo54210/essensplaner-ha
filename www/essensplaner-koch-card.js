// Essensplaner – Kochkarte für Home Assistant
// type: custom:essensplaner-koch-card
// entity: sensor.kuche_essensplaner_kochschritt   (optional: kalender: calendar.kuche_essensplaner_essensplan)
class EssensplanerKochCard extends HTMLElement {
  setConfig(c) {
    this._c = { entity: "sensor.kuche_essensplaner_kochschritt", kalender: "calendar.kuche_essensplaner_essensplan", ...c };
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `<style>${EssensplanerKochCard.css}</style><ha-card><div id="w"></div></ha-card>`;
    }
  }
  set hass(h) {
    this._h = h;
    const s = h.states[this._c.entity];
    const sig = s ? s.last_updated + JSON.stringify(s.attributes) : "x";
    if (sig !== this._sig) { this._sig = sig; this._render(); }
  }
  connectedCallback() { this._t = setInterval(() => this._uhren(), 1000); }
  disconnectedCallback() { clearInterval(this._t); }
  getCardSize() { return 6; }
  static getStubConfig() { return { entity: "sensor.kuche_essensplaner_kochschritt" }; }

  _e(t) { return String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
  _rest(t) {
    if (t.pausiert) return Math.max(0, t.restSek || 0);
    return t.ende ? Math.max(0, Math.round((Date.parse(t.ende) - Date.now()) / 1000)) : 0;
  }
  _fmt(sek) { const m = Math.floor(sek / 60), s = sek % 60; return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`; }
  _uhren() {
    const w = this.shadowRoot?.getElementById("w"); if (!w || !this._timer) return;
    w.querySelectorAll("[data-timer]").forEach((el) => {
      const t = this._timer[+el.dataset.timer]; if (!t) return;
      const r = this._rest(t);
      el.querySelector(".zeit").textContent = r > 0 ? this._fmt(r) : "Fertig!";
      el.classList.toggle("fertig", r <= 0 && !t.pausiert);
      const ring = el.querySelector(".ring-fg");
      if (ring && t.gesamt) ring.style.strokeDashoffset = String(113 * (1 - Math.min(1, r / t.gesamt)));
    });
  }
  _render() {
    const w = this.shadowRoot.getElementById("w");
    const s = this._h.states[this._c.entity];
    if (!s) { w.innerHTML = `<div class="leer">Sensor <b>${this._e(this._c.entity)}</b> nicht gefunden.</div>`; return; }
    const a = s.attributes, nr = Number(s.state) || 0;
    if (!nr || a.status !== "kocht") return this._ruhe(w, a);
    const n = a.anzahl_schritte || 0, pct = a.fortschritt || 0;
    this._timer = (a.timer || []).map((t) => ({ ...t, gesamt: t.dauerSek || Math.max(this._rest(t), 1) }));
    const bild = a.bild ? `style="background-image:url('${this._e(a.bild)}')"` : "";
    const punkte = Array.from({ length: Math.min(n, 24) }, (_, i) => `<i class="${i + 1 < nr ? "ok" : i + 1 === nr ? "jetzt" : ""}"></i>`).join("");
    w.innerHTML = `
      <div class="kopf ${a.bild ? "mitbild" : ""}" ${bild}>
        <div class="schleier"></div>
        <div class="kopf-inhalt">
          <div class="marke"><ha-icon icon="mdi:chef-hat"></ha-icon> Es wird gekocht${a.wer ? ` · ${this._e(a.wer)}` : ""}</div>
          <div class="titel">${this._e(a.rezept)}</div>
          <div class="meta">${a.portionen ? `<span><ha-icon icon="mdi:account-group"></ha-icon>${a.portionen} Portionen</span>` : ""}<span><ha-icon icon="mdi:format-list-numbered"></ha-icon>${n} Schritte</span></div>
        </div>
      </div>
      <div class="fort"><div class="balken"><b style="width:${pct}%"></b></div><div class="punkte">${punkte}</div></div>
      <div class="schritt">
        <div class="nr"><span>${nr}</span><small>von ${n}</small></div>
        <div class="text">
          ${a.abschnitt ? `<div class="abschnitt">${this._e(a.abschnitt)}</div>` : ""}
          <div class="haupt">${this._e(a.text)}</div>
          <div class="chips">
            ${a.thermomix ? a.thermomix.split(" · ").map((x) => `<span class="tm"><ha-icon icon="mdi:pot-steam"></ha-icon>${this._e(x)}</span>`).join("") : ""}
            ${a.timer_vorschlag_min ? `<span class="vorschlag"><ha-icon icon="mdi:timer-outline"></ha-icon>${a.timer_vorschlag_min} Min.</span>` : ""}
          </div>
        </div>
      </div>
      ${this._timer.length ? `<div class="timer">${this._timer.map((t, i) => `
        <div class="t ${t.pausiert ? "pause" : ""}" data-timer="${i}">
          <svg viewBox="0 0 40 40"><circle class="ring-bg" cx="20" cy="20" r="18"/><circle class="ring-fg" cx="20" cy="20" r="18"/></svg>
          <div><div class="zeit">${this._fmt(this._rest(t))}</div><div class="tname">${this._e(t.name)}${t.pausiert ? " · pausiert" : ""}</div></div>
        </div>`).join("")}</div>` : ""}
      ${a.naechster_schritt ? `<div class="danach"><ha-icon icon="mdi:arrow-right-circle-outline"></ha-icon><div><small>Als Nächstes</small>${this._e(a.naechster_schritt)}</div></div>`
        : `<div class="danach letzte"><ha-icon icon="mdi:party-popper"></ha-icon><div><small>Letzter Schritt</small>Gleich ist es geschafft – guten Appetit!</div></div>`}
      ${a.rezept_link ? `<a class="link" href="${this._e(a.rezept_link)}" target="_blank" rel="noopener">Rezept in der App öffnen <ha-icon icon="mdi:open-in-new"></ha-icon></a>` : ""}`;
    this._uhren();
  }
  _ruhe(w, a) {
    this._timer = null;
    const k = this._h.states[this._c.kalender];
    const heute = k && k.attributes.message && String(k.attributes.start_time || "").slice(0, 10) === new Date().toLocaleDateString("sv-SE") ? k.attributes.message : null;
    w.innerHTML = `
      <div class="ruhe">
        <div class="ruhe-ic"><ha-icon icon="mdi:silverware-fork-knife"></ha-icon></div>
        <div>
          <div class="ruhe-titel">${heute ? "Heute geplant" : "Gerade wird nicht gekocht"}</div>
          <div class="ruhe-text">${heute ? `<b>${this._e(heute)}</b>` : a.zuletzt_rezept ? `Zuletzt: ${this._e(a.zuletzt_rezept)}` : "Starte den Kochmodus in der App – hier erscheint dann jeder Schritt."}</div>
        </div>
      </div>`;
  }
}
EssensplanerKochCard.css = `
:host { --gr: #3b6d11; --gr-d: #27500a; --gr-h: #eaf3de; --gr-m: #c0dd97; }
ha-card { overflow: hidden; }
.kopf { position: relative; min-height: 120px; background: var(--gr) center/cover; color: #fff; display: flex; align-items: flex-end; }
.kopf.mitbild { min-height: 170px; }
.schleier { position: absolute; inset: 0; background: linear-gradient(180deg, rgba(20,40,5,.15) 0%, rgba(20,40,5,.82) 100%); }
.kopf-inhalt { position: relative; padding: 16px 18px 14px; width: 100%; }
.marke { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; letter-spacing: .3px; background: rgba(255,255,255,.18); padding: 3px 10px 3px 6px; border-radius: 999px; backdrop-filter: blur(4px); }
.marke ha-icon { --mdc-icon-size: 16px; }
.titel { font-size: 24px; font-weight: 700; line-height: 1.15; margin-top: 8px; text-shadow: 0 1px 8px rgba(0,0,0,.3); }
.meta { display: flex; gap: 14px; margin-top: 6px; font-size: 13px; opacity: .95; }
.meta span { display: inline-flex; align-items: center; gap: 4px; }
.meta ha-icon { --mdc-icon-size: 16px; }
.fort { padding: 12px 18px 0; }
.balken { height: 6px; border-radius: 999px; background: var(--gr-h); overflow: hidden; }
.balken b { display: block; height: 100%; background: var(--gr); border-radius: 999px; transition: width .4s; }
.punkte { display: flex; gap: 4px; margin-top: 8px; }
.punkte i { flex: 1; height: 4px; border-radius: 2px; background: var(--divider-color, #e4e0d8); }
.punkte i.ok { background: var(--gr-m); } .punkte i.jetzt { background: var(--gr); }
.schritt { display: flex; gap: 16px; padding: 16px 18px 6px; align-items: flex-start; }
.nr { flex: none; width: 64px; height: 64px; border-radius: 18px; background: var(--gr); color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; box-shadow: 0 6px 16px rgba(59,109,17,.35); }
.nr span { font-size: 30px; font-weight: 800; line-height: 1; }
.nr small { font-size: 11px; opacity: .85; margin-top: 2px; }
.text { flex: 1; min-width: 0; }
.abschnitt { font-size: 12px; font-weight: 800; color: var(--gr-d); text-transform: uppercase; letter-spacing: .5px; margin-bottom: 4px; }
.haupt { font-size: 20px; line-height: 1.45; color: var(--primary-text-color); }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.chips span { display: inline-flex; align-items: center; gap: 5px; font-size: 14px; font-weight: 700; padding: 4px 10px; border-radius: 10px; }
.chips ha-icon { --mdc-icon-size: 16px; }
.tm { background: var(--gr-h); color: var(--gr-d); border: 1px solid var(--gr-m); }
.vorschlag { background: #fff3e0; color: #9a4f00; }
.timer { display: flex; flex-wrap: wrap; gap: 10px; padding: 10px 18px 4px; }
.t { display: flex; align-items: center; gap: 10px; background: #fff3e0; border-radius: 16px; padding: 8px 14px 8px 8px; flex: 1; min-width: 140px; }
.t svg { width: 40px; height: 40px; transform: rotate(-90deg); }
.ring-bg { fill: none; stroke: rgba(178,93,0,.15); stroke-width: 4; }
.ring-fg { fill: none; stroke: #e07b00; stroke-width: 4; stroke-linecap: round; stroke-dasharray: 113; stroke-dashoffset: 0; transition: stroke-dashoffset 1s linear; }
.zeit { font-size: 22px; font-weight: 800; color: #9a4f00; font-variant-numeric: tabular-nums; line-height: 1.1; }
.tname { font-size: 12px; color: #9a4f00; opacity: .85; }
.t.fertig { background: #ffd8cc; animation: blink 1s infinite; } .t.fertig .zeit { color: #b3261e; }
.t.pause { opacity: .7; }
@keyframes blink { 50% { background: #ffb39c; } }
.danach { display: flex; gap: 10px; align-items: flex-start; margin: 12px 18px 0; padding: 12px 14px; border-radius: 14px; background: var(--secondary-background-color, #f6f4ef); color: var(--secondary-text-color); font-size: 14px; line-height: 1.45; }
.danach small { display: block; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .4px; color: var(--gr-d); margin-bottom: 2px; }
.danach ha-icon { color: var(--gr); flex: none; }
.danach.letzte { background: var(--gr-h); color: var(--gr-d); }
.link { display: flex; align-items: center; justify-content: center; gap: 6px; margin: 12px 18px 16px; padding: 10px; border-radius: 12px; color: var(--gr-d); font-weight: 700; text-decoration: none; border: 1px solid var(--gr-m); font-size: 14px; }
.link ha-icon { --mdc-icon-size: 16px; }
.ruhe { display: flex; gap: 16px; align-items: center; padding: 18px; }
.ruhe-ic { flex: none; width: 56px; height: 56px; border-radius: 16px; background: var(--gr-h); color: var(--gr); display: grid; place-items: center; }
.ruhe-ic ha-icon { --mdc-icon-size: 30px; }
.ruhe-titel { font-size: 13px; font-weight: 700; color: var(--gr-d); text-transform: uppercase; letter-spacing: .4px; }
.ruhe-text { font-size: 18px; margin-top: 2px; color: var(--primary-text-color); }
.leer { padding: 16px; }
`;
customElements.define("essensplaner-koch-card", EssensplanerKochCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "essensplaner-koch-card", name: "Essensplaner Kochkarte", description: "Zeigt den aktuellen Kochschritt, Timer und den nächsten Schritt." });
