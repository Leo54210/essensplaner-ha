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
  // Prognose: Start + Gesamtzeit laut Rezept; ein laufender Timer, der später endet, schiebt das Ende nach hinten.
  _prognose() {
    const z = this._zeit; if (!z) return null;
    // Läuft im letzten Schritt ein Timer (meist Backen/Garen), bestimmt er das Ende – egal was das Rezept sagt
    const letzte = (this._timer || []).filter((t) => t.ende && !t.pausiert && t.name === `Schritt ${z.n}`);
    if (letzte.length) return Math.max(...letzte.map((t) => Date.parse(t.ende)));
    if (!z.start) return null;
    let ende = z.min ? z.start + z.min * 60000 : null;
    for (const t of this._timer || []) if (t.ende && !t.pausiert) ende = Math.max(ende || 0, Date.parse(t.ende));
    return ende;
  }
  _uhrzeit(ms) { return new Date(ms).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }); }
  _uhren() {
    const w = this.shadowRoot?.getElementById("w"); if (!w || !this._timer) return;
    const st = w.querySelector("#z-start"), en = w.querySelector("#z-ende"), re = w.querySelector("#z-rest");
    if (st && this._zeit) {
      st.textContent = this._zeit.start ? this._uhrzeit(this._zeit.start) : "–";
      const ende = this._prognose();
      if (ende) {
        en.textContent = this._uhrzeit(ende);
        const r = Math.max(0, Math.round((ende - Date.now()) / 1000));
        re.textContent = r > 0 ? this._fmt(r) : "gleich fertig";
        // Balken: startet leer (weiß) und füllt sich von links nach rechts grün = verstrichene / gesamte Laufzeit
        const start = this._zeit.start, gesamt = start ? ende - start : 0;
        const anteil = gesamt > 0 ? Math.min(1, Math.max(0, 1 - (ende - Date.now()) / gesamt)) : 0;
        re.parentElement.style.setProperty("--fill", `${(anteil * 100).toFixed(2)}%`);
      } else { en.textContent = "–"; re.textContent = "–"; }
    }
    w.querySelectorAll("[data-timer]").forEach((el) => {
      const t = this._timer[+el.dataset.timer]; if (!t) return;
      const r = this._rest(t);
      el.querySelector(".zeit").textContent = r > 0 ? this._fmt(r) : "Fertig!";
      el.classList.toggle("fertig", r <= 0 && !t.pausiert);
      const ring = el.querySelector(".ring-fg");
      if (ring && t.gesamt) { const u = +(ring.dataset.u || 113); ring.style.strokeDashoffset = String(u * (1 - Math.min(1, r / t.gesamt))); }
      const ende = el.querySelector(".t-ende"); if (ende && t.ende) ende.textContent = `fertig um ${this._uhrzeit(Date.parse(t.ende))}`;
    });
  }
  // Fortschritt-Varianten: standard | ring | leiste | blase  (Kartenoption fortschritt:)
  _fortHtml(v, pct, punkte, nr, n) {
    if (v === "ring" || v === "leiste") return "";
    if (v === "blase") return `<div class="blase-wrap"><div class="blase" style="left:${Math.min(94, Math.max(6, pct))}%">${nr} / ${n}</div><div class="blase-bar"><b style="width:${pct}%"></b></div></div>`;
    return `<div class="fort"><div class="balken"><b style="width:${pct}%"></b></div><div class="punkte">${punkte}</div></div>`;
  }
  _nrHtml(v, nr, n) {
    if (v === "ring") {
      const u = 2 * Math.PI * 34, off = u * (1 - (n ? nr / n : 0));
      return `<div class="ringnr"><svg viewBox="0 0 80 80"><circle cx="40" cy="40" r="34" class="rn-bg"/><circle cx="40" cy="40" r="34" class="rn-fg" style="stroke-dasharray:${u};stroke-dashoffset:${off}"/></svg><div class="rn-txt"><span>${nr}</span><small>von ${n}</small></div></div>`;
    }
    if (v === "leiste") {
      const max = Math.min(n, 14);
      return `<div class="vleiste">${Array.from({ length: max }, (_, i) => `${i ? `<span class="vl-strich ${i < nr ? "ok" : ""}"></span>` : ""}<span class="vl-punkt ${i + 1 < nr ? "ok" : i + 1 === nr ? "jetzt" : ""}"></span>`).join("")}</div>`;
    }
    return `<div class="nr"><span>${nr}</span><small>von ${n}</small></div>`;
  }
  _render() {
    const w = this.shadowRoot.getElementById("w");
    const v = this._c.fortschritt || "ring";
    const s = this._h.states[this._c.entity];
    if (!s) { w.innerHTML = `<div class="leer">Sensor <b>${this._e(this._c.entity)}</b> nicht gefunden.</div>`; return; }
    const a = s.attributes, nr = Number(s.state) || 0;
    if (!nr || a.status !== "kocht") return this._ruhe(w, a);
    const n = a.anzahl_schritte || 0, pct = a.fortschritt || 0;
    this._timer = (a.timer || []).map((t) => ({ ...t, gesamt: t.dauerSek || Math.max(this._rest(t), 1) }));
    const bild = a.bild ? `style="background-image:url('${this._e(a.bild)}')"` : "";
    const punkte = Array.from({ length: Math.min(n, 24) }, (_, i) => `<i class="${i + 1 < nr ? "ok" : i + 1 === nr ? "jetzt" : ""}"></i>`).join("");
    this._zeit = { start: a.gestartet ? Date.parse(a.gestartet) : null, min: a.rezept_zeit_min || null, nr, n };
    // der Timer, der als Nächstes abläuft, wird groß hervorgehoben
    let held = -1;
    this._timer.forEach((t, i) => { if (held < 0 || (this._rest(t) < this._rest(this._timer[held]) && !t.pausiert) || this._timer[held].pausiert) held = i; });
    w.innerHTML = `
      <div class="kopf">
        <div class="foto" ${bild}>${a.bild ? "" : `<ha-icon icon="mdi:silverware-fork-knife"></ha-icon>`}</div>
        <div class="kopf-inhalt">
          <div class="titel">${this._e(a.rezept)}</div>
          <div class="marke"><ha-icon icon="mdi:chef-hat"></ha-icon> Es wird gekocht${a.wer ? ` · ${this._e(a.wer)}` : ""}</div>
          <div class="meta">${a.portionen ? `<span><ha-icon icon="mdi:account-group"></ha-icon>${a.portionen} Portionen</span>` : ""}<span><ha-icon icon="mdi:format-list-numbered"></ha-icon>${n} Schritte</span></div>
          <div class="zeiten">
            <div><small>Start</small><b id="z-start">–</b></div>
            <div><small>Fertig ca.</small><b id="z-ende">–</b></div>
            <div class="rest"><small>Restzeit</small><b id="z-rest">–</b></div>
          </div>
        </div>
      </div>
      ${this._fortHtml(v, pct, punkte, nr, n)}
      ${held >= 0 ? (() => { const t = this._timer[held]; return `
      <div class="held ${t.pausiert ? "pause" : ""}" data-timer="${held}">
        <svg viewBox="0 0 120 120"><circle class="hring-bg" cx="60" cy="60" r="54"/><circle class="ring-fg hring-fg" data-u="339.3" cx="60" cy="60" r="54"/></svg>
        <div class="held-text">
          <div class="held-marke"><ha-icon icon="mdi:timer-sand"></ha-icon>${t.pausiert ? "Timer pausiert" : "Timer läuft"}</div>
          <div class="zeit">${this._fmt(this._rest(t))}</div>
          <div class="held-name">${this._e(t.name)}</div>
          <div class="t-ende"></div>
        </div>
      </div>`; })() : ""}
      <div class="schritt">
        ${this._nrHtml(v, nr, n)}
        <div class="text">${v === "leiste" ? `<div class="vl-lab">Schritt ${nr} von ${n}</div>` : ""}
          ${a.abschnitt ? `<div class="abschnitt">${this._e(a.abschnitt)}</div>` : ""}
          <div class="haupt">${this._e(a.text)}</div>
          <div class="chips">
            ${a.thermomix ? a.thermomix.split(" · ").map((x) => `<span class="tm"><ha-icon icon="mdi:pot-steam"></ha-icon>${this._e(x)}</span>`).join("") : ""}
            ${a.timer_vorschlag_min ? `<span class="vorschlag"><ha-icon icon="mdi:timer-outline"></ha-icon>${a.timer_vorschlag_min} Min.</span>` : ""}
          </div>
        </div>
      </div>
      ${this._timer.length > 1 || (this._timer.length && held < 0) ? `<div class="timer">${this._timer.map((t, i) => i === held ? "" : `
        <div class="t ${t.pausiert ? "pause" : ""}" data-timer="${i}">
          <svg viewBox="0 0 40 40"><circle class="ring-bg" cx="20" cy="20" r="18"/><circle class="ring-fg" cx="20" cy="20" r="18"/></svg>
          <div><div class="zeit">${this._fmt(this._rest(t))}</div><div class="tname">${this._e(t.name)}${t.pausiert ? " · pausiert" : ""}</div></div>
        </div>`).join("")}</div>` : ""}
      ${a.naechster_schritt ? `<div class="danach"><ha-icon icon="mdi:arrow-right-circle-outline"></ha-icon><div><small>Als Nächstes · Schritt ${nr + 1}</small>${this._e(a.naechster_schritt)}</div></div>${(() => { const weitere = a.weitere_schritte || a.app_weitere || []; return weitere.length ? `<details class="weitere" ${this._offen ? "open" : ""}><summary><ha-icon icon="mdi:chevron-down"></ha-icon>Alle weiteren Schritte (${weitere.length})</summary><ol start="${nr + 2}">${weitere.map((x) => `<li>${this._e(x)}</li>`).join("")}</ol></details>` : ""; })()}`
        : `<div class="danach letzte"><ha-icon icon="mdi:party-popper"></ha-icon><div><small>Letzter Schritt</small>Gleich ist es geschafft – guten Appetit!</div></div>`}
      ${a.rezept_link ? `<a class="link" href="${this._e(a.rezept_link)}" target="_blank" rel="noopener">Rezept in der App öffnen <ha-icon icon="mdi:open-in-new"></ha-icon></a>` : ""}`;
    const d = w.querySelector("details.weitere");
    if (d) d.addEventListener("toggle", () => { this._offen = d.open; });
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
.kopf { display: flex; gap: 16px; padding: 16px 18px 4px; align-items: stretch; }
.foto { flex: none; width: 280px; height: 280px; border-radius: 22px; background: var(--gr-h) center/cover; display: grid; place-items: center; color: var(--gr); box-shadow: 0 6px 18px rgba(0,0,0,.18); }
.foto ha-icon { --mdc-icon-size: 48px; }
.kopf-inhalt { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.marke { align-self: flex-start; display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; letter-spacing: .3px; background: var(--gr-h); color: var(--gr-d); padding: 3px 10px 3px 6px; border-radius: 999px; }
.marke ha-icon { --mdc-icon-size: 16px; }
.titel { font-size: 22px; font-weight: 800; line-height: 1.2; color: var(--primary-text-color); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.meta { display: flex; gap: 14px; font-size: 13px; color: var(--secondary-text-color); }
.zeiten { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: auto; padding-top: 6px; }
.zeiten > div { background: var(--secondary-background-color, #f6f4ef); border-radius: 12px; padding: 6px 10px; display: flex; flex-direction: column; }
.zeiten small { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .4px; color: var(--secondary-text-color); }
.zeiten b { font-size: 18px; font-weight: 800; font-variant-numeric: tabular-nums; color: var(--primary-text-color); }
.zeiten .rest { background: var(--gr); } .zeiten .rest small { color: var(--gr-m); } .zeiten .rest b { color: #fff; }
.kopf-inhalt { justify-content: center; }
.zeiten { margin-top: 10px; }
.kopf { padding: 18px 18px 6px; gap: 20px; }
.titel { font-size: 26px; -webkit-line-clamp: 3; }
.zeiten b { font-size: 22px; }
.zeiten > div { padding: 8px 12px; }
@media (max-width: 1100px) { .foto { width: 220px; height: 220px; } .titel { font-size: 23px; } .zeiten b { font-size: 19px; } }
@media (max-width: 700px) { .foto { width: 160px; height: 160px; } .titel { font-size: 20px; } .zeiten b { font-size: 16px; } }
@media (max-width: 480px) { .foto { width: 110px; height: 110px; border-radius: 14px; } .titel { font-size: 19px; } .zeiten b { font-size: 15px; } }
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
.zeiten { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.zeiten .rest { grid-column: 1 / -1; flex-direction: row; align-items: center; justify-content: space-between; padding: 10px 14px; }
.zeiten .rest b { font-size: 30px; }
.zeiten .rest { background: linear-gradient(90deg, #97c459 var(--fill, 0%), #fff var(--fill, 0%)); border: 2px solid var(--gr); box-sizing: border-box; }
.zeiten .rest small, .zeiten .rest b { color: #173404; text-shadow: 0 0 6px #fff, 0 0 3px #fff; }
.kopf-inhalt { gap: 8px; }
@media (max-width: 700px) { .zeiten .rest b { font-size: 22px; } }
.weitere { margin: 8px 18px 0; border-radius: 14px; background: var(--secondary-background-color, #f6f4ef); overflow: hidden; }
.weitere summary { list-style: none; cursor: pointer; display: flex; align-items: center; gap: 8px; padding: 11px 14px; font-size: 14px; font-weight: 700; color: var(--gr-d); }
.weitere summary::-webkit-details-marker { display: none; }
.weitere summary ha-icon { --mdc-icon-size: 20px; transition: transform .2s; }
.weitere[open] summary ha-icon { transform: rotate(180deg); }
.weitere ol { margin: 0; padding: 0 16px 12px 40px; color: var(--secondary-text-color); font-size: 14px; line-height: 1.5; }
.weitere li { padding: 6px 0; border-top: 1px solid var(--divider-color, #e4e0d8); }
.weitere li::marker { color: var(--gr); font-weight: 800; }
.ringnr { position: relative; flex: none; width: 84px; height: 84px; }
.ringnr svg { width: 84px; height: 84px; transform: rotate(-90deg); }
.rn-bg { fill: none; stroke: var(--gr-h); stroke-width: 8; }
.rn-fg { fill: none; stroke: var(--gr); stroke-width: 8; stroke-linecap: round; transition: stroke-dashoffset .5s; }
.rn-txt { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; color: var(--gr); }
.rn-txt span { font-size: 30px; font-weight: 800; line-height: 1; }
.rn-txt small { font-size: 11px; color: var(--secondary-text-color); margin-top: 2px; }
.vleiste { flex: none; display: flex; flex-direction: column; align-items: center; gap: 3px; padding: 4px 6px 0; }
.vl-punkt { width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--divider-color, #cfcac0); box-sizing: border-box; }
.vl-punkt.ok { background: var(--gr-m); border-color: var(--gr-m); }
.vl-punkt.jetzt { width: 20px; height: 20px; background: var(--gr); border-color: var(--gr); box-shadow: 0 0 0 5px var(--gr-h); }
.vl-strich { width: 2px; height: 12px; background: var(--divider-color, #cfcac0); }
.vl-strich.ok { background: var(--gr-m); }
.vl-lab { font-size: 12px; font-weight: 800; color: var(--gr-d); text-transform: uppercase; letter-spacing: .5px; margin-bottom: 4px; }
.blase-wrap { position: relative; margin: 14px 18px 0; padding-top: 30px; }
.blase { position: absolute; top: 0; transform: translateX(-50%); background: var(--gr); color: #fff; font-size: 13px; font-weight: 800; padding: 3px 10px; border-radius: 9px; white-space: nowrap; transition: left .5s; }
.blase::after { content: ""; position: absolute; left: 50%; bottom: -6px; transform: translateX(-50%); border: 6px solid transparent; border-bottom: 0; border-top-color: var(--gr); }
.blase-bar { height: 12px; border-radius: 6px; background: var(--gr-h); overflow: hidden; }
.blase-bar b { display: block; height: 100%; background: var(--gr); border-radius: 6px; transition: width .5s; }
.held { display: flex; align-items: center; gap: 20px; margin: 14px 18px 2px; padding: 16px 20px; border-radius: 22px; background: linear-gradient(135deg, #e07b00 0%, #c45f00 100%); color: #fff; box-shadow: 0 10px 28px rgba(196,95,0,.35); }
.held svg { flex: none; width: 112px; height: 112px; transform: rotate(-90deg); }
.hring-bg { fill: none; stroke: rgba(255,255,255,.22); stroke-width: 10; }
.hring-fg { fill: none; stroke: #fff; stroke-width: 10; stroke-linecap: round; stroke-dasharray: 339.3; transition: stroke-dashoffset 1s linear; }
.held-text { min-width: 0; }
.held-marke { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 800; text-transform: uppercase; letter-spacing: .6px; opacity: .95; }
.held-marke ha-icon { --mdc-icon-size: 18px; animation: sand 2s ease-in-out infinite; }
@keyframes sand { 50% { transform: rotate(180deg); } }
.held .zeit { font-size: 56px; font-weight: 900; color: #fff; line-height: 1; margin: 4px 0; letter-spacing: -1px; }
.held-name { font-size: 16px; font-weight: 700; }
.t-ende { font-size: 13px; opacity: .9; margin-top: 2px; }
.held.fertig { background: linear-gradient(135deg, #d93025 0%, #a50e0e 100%); animation: puls 1s infinite; box-shadow: 0 10px 28px rgba(217,48,37,.45); }
.held.fertig .zeit { color: #fff; }
@keyframes puls { 50% { transform: scale(1.02); filter: brightness(1.15); } }
.held.pause { background: #8a8a8a; box-shadow: none; }
@media (max-width: 480px) { .held { gap: 14px; padding: 12px 14px; } .held svg { width: 84px; height: 84px; } .held .zeit { font-size: 42px; } }
`;
customElements.define("essensplaner-koch-card", EssensplanerKochCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "essensplaner-koch-card", name: "Essensplaner Kochkarte", description: "Zeigt den aktuellen Kochschritt, Timer und den nächsten Schritt." });
