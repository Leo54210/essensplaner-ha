// Essensplaner – Kochkarte für Home Assistant
// type: custom:essensplaner-koch-card
// entity: sensor.kuche_essensplaner_kochschritt   (optional: kalender: calendar.kuche_essensplaner_essensplan)
// optional: besuch: input_boolean.besuchsmodus – ist er an, bleibt ein fertig gekochtes Gericht mit QR-Code zum Rezept stehen
// optional: leer_ausblenden: true – ohne Kochvorgang (und ohne Besuchs-Anzeige) gar nichts zeigen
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
    const b = this._c.besuch ? h.states[this._c.besuch] : null;
    const sig = (s ? s.last_updated + JSON.stringify(s.attributes) : "x") + (b ? b.state + b.last_changed : "");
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
            ${a.timer_vorschlag_min ? `<span class="vorschlag"><ha-icon icon="mdi:timer-outline"></ha-icon>${(() => { const sek = Math.round(a.timer_vorschlag_min * 60), m = Math.floor(sek / 60), r = sek % 60; return r ? (m ? `${m} Min. ${r} Sek.` : `${r} Sek.`) : `${m} Min.`; })()}</span>` : ""}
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
    const b = this._c.besuch ? this._h.states[this._c.besuch] : null;
    const besuch = b && b.state === "on" && a.fertig_link && a.fertig_um && Date.parse(a.fertig_um) >= Date.parse(b.last_changed);
    this.style.display = "";
    if (besuch) return this._besuch(w, a);
    if (this._c.leer_ausblenden) { w.innerHTML = ""; this.style.display = "none"; return; }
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
EssensplanerKochCard.prototype._besuch = function (w, a) {
  const qr = qrcode(0, "M");
  qr.addData(a.fertig_link, "Byte");
  qr.make();
  const svg = qr.createSvgTag({ cellSize: 6, margin: 2, scalable: true });
  const bild = a.fertig_bild ? `style="background-image:url('${this._e(a.fertig_bild)}')"` : "";
  w.innerHTML = `
    <div class="besuch">
      <div class="besuch-foto" ${bild}>${a.fertig_bild ? "" : '<ha-icon icon="mdi:silverware-fork-knife"></ha-icon>'}</div>
      <div class="besuch-text">
        <span class="marke"><ha-icon icon="mdi:heart-outline"></ha-icon>Frisch gekocht</span>
        <div class="besuch-frage">Hat dir das Rezept <b>„${this._e(a.fertig_titel)}“</b> geschmeckt${a.fertig_wer ? `, welches <b>${this._e(a.fertig_wer)}</b> gekocht hat` : ""}?</div>
        <div class="besuch-hinweis">Dann kannst du dir das Rezept über den QR-Code ${a.fertig_cookidoo ? "in Cookidoo ansehen" : "ansehen und als PDF herunterladen"} – einfach mit der Handykamera scannen.</div>
      </div>
      <div class="besuch-qr">${svg}<small>Rezept öffnen</small></div>
    </div>`;
};
EssensplanerKochCard.css = `
:host { --gr: #3b6d11; --gr-d: #27500a; --gr-h: #eaf3de; --gr-m: #c0dd97; }
ha-card { overflow: hidden; }
.besuch { display: grid; grid-template-columns: 200px 1fr 220px; gap: 22px; padding: 20px; align-items: center; }
.besuch-foto { width: 200px; height: 200px; border-radius: 22px; background: var(--gr-h) center/cover; display: grid; place-items: center; color: var(--gr); box-shadow: 0 6px 18px rgba(0,0,0,.18); }
.besuch-foto ha-icon { --mdc-icon-size: 48px; --ha-icon-size: 48px; }
.besuch-text { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.besuch-frage { font-size: 24px; line-height: 1.3; font-weight: 600; color: var(--primary-text-color); }
.besuch-frage b { font-weight: 800; color: var(--gr-d); }
.besuch-hinweis { font-size: 16px; color: var(--secondary-text-color); line-height: 1.45; }
.besuch-qr { background: #fff; border-radius: 18px; padding: 12px; box-shadow: 0 4px 14px rgba(0,0,0,.12); text-align: center; }
.besuch-qr svg { width: 100%; height: auto; display: block; }
.besuch-qr small { display: block; margin-top: 4px; font-size: 12px; font-weight: 700; color: #27500a; letter-spacing: .3px; }
@media (max-width: 700px) { .besuch { grid-template-columns: 1fr; justify-items: center; text-align: center; } .besuch-text { align-items: center; } .besuch-qr { width: 220px; } }
.kopf { display: flex; gap: 16px; padding: 16px 18px 4px; align-items: stretch; }
.foto { flex: none; width: 280px; height: 280px; border-radius: 22px; background: var(--gr-h) center/cover; display: grid; place-items: center; color: var(--gr); box-shadow: 0 6px 18px rgba(0,0,0,.18); }
.foto ha-icon { --mdc-icon-size: 48px; --ha-icon-size: 48px; }
.kopf-inhalt { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.marke { align-self: flex-start; display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; letter-spacing: .3px; background: var(--gr-h); color: var(--gr-d); padding: 3px 10px 3px 6px; border-radius: 999px; }
.marke ha-icon { --mdc-icon-size: 16px; --ha-icon-size: 16px; }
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
.meta ha-icon { --mdc-icon-size: 16px; --ha-icon-size: 16px; }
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
.chips ha-icon { --mdc-icon-size: 16px; --ha-icon-size: 16px; }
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
.link ha-icon { --mdc-icon-size: 16px; --ha-icon-size: 16px; }
.ruhe { display: flex; gap: 16px; align-items: center; padding: 18px; }
.ruhe-ic { flex: none; width: 56px; height: 56px; border-radius: 16px; background: var(--gr-h); color: var(--gr); display: grid; place-items: center; }
.ruhe-ic ha-icon { --mdc-icon-size: 30px; --ha-icon-size: 30px; }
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
.weitere summary ha-icon { --mdc-icon-size: 20px; --ha-icon-size: 20px; transition: transform .2s; }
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
.held-marke ha-icon { --mdc-icon-size: 18px; --ha-icon-size: 18px; animation: sand 2s ease-in-out infinite; }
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

// ---- QR-Code-Erzeugung: qrcode-generator von Kazuhiko Arase (MIT-Lizenz), unverändert eingebunden
const qrcode = (function () {
//---------------------------------------------------------------------
//
// QR Code Generator for JavaScript
//
// Copyright (c) 2009 Kazuhiko Arase
//
// URL: http://www.d-project.com/
//
// Licensed under the MIT license:
//  http://www.opensource.org/licenses/mit-license.php
//
// The word 'QR Code' is registered trademark of
// DENSO WAVE INCORPORATED
//  http://www.denso-wave.com/qrcode/faqpatent-e.html
//
//---------------------------------------------------------------------

var qrcode = function() {

  //---------------------------------------------------------------------
  // qrcode
  //---------------------------------------------------------------------

  /**
   * qrcode
   * @param typeNumber 1 to 40
   * @param errorCorrectionLevel 'L','M','Q','H'
   */
  var qrcode = function(typeNumber, errorCorrectionLevel) {

    var PAD0 = 0xEC;
    var PAD1 = 0x11;

    var _typeNumber = typeNumber;
    var _errorCorrectionLevel = QRErrorCorrectionLevel[errorCorrectionLevel];
    var _modules = null;
    var _moduleCount = 0;
    var _dataCache = null;
    var _dataList = [];

    var _this = {};

    var makeImpl = function(test, maskPattern) {

      _moduleCount = _typeNumber * 4 + 17;
      _modules = function(moduleCount) {
        var modules = new Array(moduleCount);
        for (var row = 0; row < moduleCount; row += 1) {
          modules[row] = new Array(moduleCount);
          for (var col = 0; col < moduleCount; col += 1) {
            modules[row][col] = null;
          }
        }
        return modules;
      }(_moduleCount);

      setupPositionProbePattern(0, 0);
      setupPositionProbePattern(_moduleCount - 7, 0);
      setupPositionProbePattern(0, _moduleCount - 7);
      setupPositionAdjustPattern();
      setupTimingPattern();
      setupTypeInfo(test, maskPattern);

      if (_typeNumber >= 7) {
        setupTypeNumber(test);
      }

      if (_dataCache == null) {
        _dataCache = createData(_typeNumber, _errorCorrectionLevel, _dataList);
      }

      mapData(_dataCache, maskPattern);
    };

    var setupPositionProbePattern = function(row, col) {

      for (var r = -1; r <= 7; r += 1) {

        if (row + r <= -1 || _moduleCount <= row + r) continue;

        for (var c = -1; c <= 7; c += 1) {

          if (col + c <= -1 || _moduleCount <= col + c) continue;

          if ( (0 <= r && r <= 6 && (c == 0 || c == 6) )
              || (0 <= c && c <= 6 && (r == 0 || r == 6) )
              || (2 <= r && r <= 4 && 2 <= c && c <= 4) ) {
            _modules[row + r][col + c] = true;
          } else {
            _modules[row + r][col + c] = false;
          }
        }
      }
    };

    var getBestMaskPattern = function() {

      var minLostPoint = 0;
      var pattern = 0;

      for (var i = 0; i < 8; i += 1) {

        makeImpl(true, i);

        var lostPoint = QRUtil.getLostPoint(_this);

        if (i == 0 || minLostPoint > lostPoint) {
          minLostPoint = lostPoint;
          pattern = i;
        }
      }

      return pattern;
    };

    var setupTimingPattern = function() {

      for (var r = 8; r < _moduleCount - 8; r += 1) {
        if (_modules[r][6] != null) {
          continue;
        }
        _modules[r][6] = (r % 2 == 0);
      }

      for (var c = 8; c < _moduleCount - 8; c += 1) {
        if (_modules[6][c] != null) {
          continue;
        }
        _modules[6][c] = (c % 2 == 0);
      }
    };

    var setupPositionAdjustPattern = function() {

      var pos = QRUtil.getPatternPosition(_typeNumber);

      for (var i = 0; i < pos.length; i += 1) {

        for (var j = 0; j < pos.length; j += 1) {

          var row = pos[i];
          var col = pos[j];

          if (_modules[row][col] != null) {
            continue;
          }

          for (var r = -2; r <= 2; r += 1) {

            for (var c = -2; c <= 2; c += 1) {

              if (r == -2 || r == 2 || c == -2 || c == 2
                  || (r == 0 && c == 0) ) {
                _modules[row + r][col + c] = true;
              } else {
                _modules[row + r][col + c] = false;
              }
            }
          }
        }
      }
    };

    var setupTypeNumber = function(test) {

      var bits = QRUtil.getBCHTypeNumber(_typeNumber);

      for (var i = 0; i < 18; i += 1) {
        var mod = (!test && ( (bits >> i) & 1) == 1);
        _modules[Math.floor(i / 3)][i % 3 + _moduleCount - 8 - 3] = mod;
      }

      for (var i = 0; i < 18; i += 1) {
        var mod = (!test && ( (bits >> i) & 1) == 1);
        _modules[i % 3 + _moduleCount - 8 - 3][Math.floor(i / 3)] = mod;
      }
    };

    var setupTypeInfo = function(test, maskPattern) {

      var data = (_errorCorrectionLevel << 3) | maskPattern;
      var bits = QRUtil.getBCHTypeInfo(data);

      // vertical
      for (var i = 0; i < 15; i += 1) {

        var mod = (!test && ( (bits >> i) & 1) == 1);

        if (i < 6) {
          _modules[i][8] = mod;
        } else if (i < 8) {
          _modules[i + 1][8] = mod;
        } else {
          _modules[_moduleCount - 15 + i][8] = mod;
        }
      }

      // horizontal
      for (var i = 0; i < 15; i += 1) {

        var mod = (!test && ( (bits >> i) & 1) == 1);

        if (i < 8) {
          _modules[8][_moduleCount - i - 1] = mod;
        } else if (i < 9) {
          _modules[8][15 - i - 1 + 1] = mod;
        } else {
          _modules[8][15 - i - 1] = mod;
        }
      }

      // fixed module
      _modules[_moduleCount - 8][8] = (!test);
    };

    var mapData = function(data, maskPattern) {

      var inc = -1;
      var row = _moduleCount - 1;
      var bitIndex = 7;
      var byteIndex = 0;
      var maskFunc = QRUtil.getMaskFunction(maskPattern);

      for (var col = _moduleCount - 1; col > 0; col -= 2) {

        if (col == 6) col -= 1;

        while (true) {

          for (var c = 0; c < 2; c += 1) {

            if (_modules[row][col - c] == null) {

              var dark = false;

              if (byteIndex < data.length) {
                dark = ( ( (data[byteIndex] >>> bitIndex) & 1) == 1);
              }

              var mask = maskFunc(row, col - c);

              if (mask) {
                dark = !dark;
              }

              _modules[row][col - c] = dark;
              bitIndex -= 1;

              if (bitIndex == -1) {
                byteIndex += 1;
                bitIndex = 7;
              }
            }
          }

          row += inc;

          if (row < 0 || _moduleCount <= row) {
            row -= inc;
            inc = -inc;
            break;
          }
        }
      }
    };

    var createBytes = function(buffer, rsBlocks) {

      var offset = 0;

      var maxDcCount = 0;
      var maxEcCount = 0;

      var dcdata = new Array(rsBlocks.length);
      var ecdata = new Array(rsBlocks.length);

      for (var r = 0; r < rsBlocks.length; r += 1) {

        var dcCount = rsBlocks[r].dataCount;
        var ecCount = rsBlocks[r].totalCount - dcCount;

        maxDcCount = Math.max(maxDcCount, dcCount);
        maxEcCount = Math.max(maxEcCount, ecCount);

        dcdata[r] = new Array(dcCount);

        for (var i = 0; i < dcdata[r].length; i += 1) {
          dcdata[r][i] = 0xff & buffer.getBuffer()[i + offset];
        }
        offset += dcCount;

        var rsPoly = QRUtil.getErrorCorrectPolynomial(ecCount);
        var rawPoly = qrPolynomial(dcdata[r], rsPoly.getLength() - 1);

        var modPoly = rawPoly.mod(rsPoly);
        ecdata[r] = new Array(rsPoly.getLength() - 1);
        for (var i = 0; i < ecdata[r].length; i += 1) {
          var modIndex = i + modPoly.getLength() - ecdata[r].length;
          ecdata[r][i] = (modIndex >= 0)? modPoly.getAt(modIndex) : 0;
        }
      }

      var totalCodeCount = 0;
      for (var i = 0; i < rsBlocks.length; i += 1) {
        totalCodeCount += rsBlocks[i].totalCount;
      }

      var data = new Array(totalCodeCount);
      var index = 0;

      for (var i = 0; i < maxDcCount; i += 1) {
        for (var r = 0; r < rsBlocks.length; r += 1) {
          if (i < dcdata[r].length) {
            data[index] = dcdata[r][i];
            index += 1;
          }
        }
      }

      for (var i = 0; i < maxEcCount; i += 1) {
        for (var r = 0; r < rsBlocks.length; r += 1) {
          if (i < ecdata[r].length) {
            data[index] = ecdata[r][i];
            index += 1;
          }
        }
      }

      return data;
    };

    var createData = function(typeNumber, errorCorrectionLevel, dataList) {

      var rsBlocks = QRRSBlock.getRSBlocks(typeNumber, errorCorrectionLevel);

      var buffer = qrBitBuffer();

      for (var i = 0; i < dataList.length; i += 1) {
        var data = dataList[i];
        buffer.put(data.getMode(), 4);
        buffer.put(data.getLength(), QRUtil.getLengthInBits(data.getMode(), typeNumber) );
        data.write(buffer);
      }

      // calc num max data.
      var totalDataCount = 0;
      for (var i = 0; i < rsBlocks.length; i += 1) {
        totalDataCount += rsBlocks[i].dataCount;
      }

      if (buffer.getLengthInBits() > totalDataCount * 8) {
        throw 'code length overflow. ('
          + buffer.getLengthInBits()
          + '>'
          + totalDataCount * 8
          + ')';
      }

      // end code
      if (buffer.getLengthInBits() + 4 <= totalDataCount * 8) {
        buffer.put(0, 4);
      }

      // padding
      while (buffer.getLengthInBits() % 8 != 0) {
        buffer.putBit(false);
      }

      // padding
      while (true) {

        if (buffer.getLengthInBits() >= totalDataCount * 8) {
          break;
        }
        buffer.put(PAD0, 8);

        if (buffer.getLengthInBits() >= totalDataCount * 8) {
          break;
        }
        buffer.put(PAD1, 8);
      }

      return createBytes(buffer, rsBlocks);
    };

    _this.addData = function(data, mode) {

      mode = mode || 'Byte';

      var newData = null;

      switch(mode) {
      case 'Numeric' :
        newData = qrNumber(data);
        break;
      case 'Alphanumeric' :
        newData = qrAlphaNum(data);
        break;
      case 'Byte' :
        newData = qr8BitByte(data);
        break;
      case 'Kanji' :
        newData = qrKanji(data);
        break;
      default :
        throw 'mode:' + mode;
      }

      _dataList.push(newData);
      _dataCache = null;
    };

    _this.isDark = function(row, col) {
      if (row < 0 || _moduleCount <= row || col < 0 || _moduleCount <= col) {
        throw row + ',' + col;
      }
      return _modules[row][col];
    };

    _this.getModuleCount = function() {
      return _moduleCount;
    };

    _this.make = function() {
      if (_typeNumber < 1) {
        var typeNumber = 1;

        for (; typeNumber < 40; typeNumber++) {
          var rsBlocks = QRRSBlock.getRSBlocks(typeNumber, _errorCorrectionLevel);
          var buffer = qrBitBuffer();

          for (var i = 0; i < _dataList.length; i++) {
            var data = _dataList[i];
            buffer.put(data.getMode(), 4);
            buffer.put(data.getLength(), QRUtil.getLengthInBits(data.getMode(), typeNumber) );
            data.write(buffer);
          }

          var totalDataCount = 0;
          for (var i = 0; i < rsBlocks.length; i++) {
            totalDataCount += rsBlocks[i].dataCount;
          }

          if (buffer.getLengthInBits() <= totalDataCount * 8) {
            break;
          }
        }

        _typeNumber = typeNumber;
      }

      makeImpl(false, getBestMaskPattern() );
    };

    _this.createTableTag = function(cellSize, margin) {

      cellSize = cellSize || 2;
      margin = (typeof margin == 'undefined')? cellSize * 4 : margin;

      var qrHtml = '';

      qrHtml += '<table style="';
      qrHtml += ' border-width: 0px; border-style: none;';
      qrHtml += ' border-collapse: collapse;';
      qrHtml += ' padding: 0px; margin: ' + margin + 'px;';
      qrHtml += '">';
      qrHtml += '<tbody>';

      for (var r = 0; r < _this.getModuleCount(); r += 1) {

        qrHtml += '<tr>';

        for (var c = 0; c < _this.getModuleCount(); c += 1) {
          qrHtml += '<td style="';
          qrHtml += ' border-width: 0px; border-style: none;';
          qrHtml += ' border-collapse: collapse;';
          qrHtml += ' padding: 0px; margin: 0px;';
          qrHtml += ' width: ' + cellSize + 'px;';
          qrHtml += ' height: ' + cellSize + 'px;';
          qrHtml += ' background-color: ';
          qrHtml += _this.isDark(r, c)? '#000000' : '#ffffff';
          qrHtml += ';';
          qrHtml += '"/>';
        }

        qrHtml += '</tr>';
      }

      qrHtml += '</tbody>';
      qrHtml += '</table>';

      return qrHtml;
    };

    _this.createSvgTag = function(cellSize, margin, alt, title) {

      var opts = {};
      if (typeof arguments[0] == 'object') {
        // Called by options.
        opts = arguments[0];
        // overwrite cellSize and margin.
        cellSize = opts.cellSize;
        margin = opts.margin;
        alt = opts.alt;
        title = opts.title;
      }

      cellSize = cellSize || 2;
      margin = (typeof margin == 'undefined')? cellSize * 4 : margin;

      // Compose alt property surrogate
      alt = (typeof alt === 'string') ? {text: alt} : alt || {};
      alt.text = alt.text || null;
      alt.id = (alt.text) ? alt.id || 'qrcode-description' : null;

      // Compose title property surrogate
      title = (typeof title === 'string') ? {text: title} : title || {};
      title.text = title.text || null;
      title.id = (title.text) ? title.id || 'qrcode-title' : null;

      var size = _this.getModuleCount() * cellSize + margin * 2;
      var c, mc, r, mr, qrSvg='', rect;

      rect = 'l' + cellSize + ',0 0,' + cellSize +
        ' -' + cellSize + ',0 0,-' + cellSize + 'z ';

      qrSvg += '<svg version="1.1" xmlns="http://www.w3.org/2000/svg"';
      qrSvg += !opts.scalable ? ' width="' + size + 'px" height="' + size + 'px"' : '';
      qrSvg += ' viewBox="0 0 ' + size + ' ' + size + '" ';
      qrSvg += ' preserveAspectRatio="xMinYMin meet"';
      qrSvg += (title.text || alt.text) ? ' role="img" aria-labelledby="' +
          escapeXml([title.id, alt.id].join(' ').trim() ) + '"' : '';
      qrSvg += '>';
      qrSvg += (title.text) ? '<title id="' + escapeXml(title.id) + '">' +
          escapeXml(title.text) + '</title>' : '';
      qrSvg += (alt.text) ? '<description id="' + escapeXml(alt.id) + '">' +
          escapeXml(alt.text) + '</description>' : '';
      qrSvg += '<rect width="100%" height="100%" fill="white" cx="0" cy="0"/>';
      qrSvg += '<path d="';

      for (r = 0; r < _this.getModuleCount(); r += 1) {
        mr = r * cellSize + margin;
        for (c = 0; c < _this.getModuleCount(); c += 1) {
          if (_this.isDark(r, c) ) {
            mc = c*cellSize+margin;
            qrSvg += 'M' + mc + ',' + mr + rect;
          }
        }
      }

      qrSvg += '" stroke="transparent" fill="black"/>';
      qrSvg += '</svg>';

      return qrSvg;
    };

    _this.createDataURL = function(cellSize, margin) {

      cellSize = cellSize || 2;
      margin = (typeof margin == 'undefined')? cellSize * 4 : margin;

      var size = _this.getModuleCount() * cellSize + margin * 2;
      var min = margin;
      var max = size - margin;

      return createDataURL(size, size, function(x, y) {
        if (min <= x && x < max && min <= y && y < max) {
          var c = Math.floor( (x - min) / cellSize);
          var r = Math.floor( (y - min) / cellSize);
          return _this.isDark(r, c)? 0 : 1;
        } else {
          return 1;
        }
      } );
    };

    _this.createImgTag = function(cellSize, margin, alt) {

      cellSize = cellSize || 2;
      margin = (typeof margin == 'undefined')? cellSize * 4 : margin;

      var size = _this.getModuleCount() * cellSize + margin * 2;

      var img = '';
      img += '<img';
      img += '\u0020src="';
      img += _this.createDataURL(cellSize, margin);
      img += '"';
      img += '\u0020width="';
      img += size;
      img += '"';
      img += '\u0020height="';
      img += size;
      img += '"';
      if (alt) {
        img += '\u0020alt="';
        img += escapeXml(alt);
        img += '"';
      }
      img += '/>';

      return img;
    };

    var escapeXml = function(s) {
      var escaped = '';
      for (var i = 0; i < s.length; i += 1) {
        var c = s.charAt(i);
        switch(c) {
        case '<': escaped += '&lt;'; break;
        case '>': escaped += '&gt;'; break;
        case '&': escaped += '&amp;'; break;
        case '"': escaped += '&quot;'; break;
        default : escaped += c; break;
        }
      }
      return escaped;
    };

    var _createHalfASCII = function(margin) {
      var cellSize = 1;
      margin = (typeof margin == 'undefined')? cellSize * 2 : margin;

      var size = _this.getModuleCount() * cellSize + margin * 2;
      var min = margin;
      var max = size - margin;

      var y, x, r1, r2, p;

      var blocks = {
        '██': '█',
        '█ ': '▀',
        ' █': '▄',
        '  ': ' '
      };

      var blocksLastLineNoMargin = {
        '██': '▀',
        '█ ': '▀',
        ' █': ' ',
        '  ': ' '
      };

      var ascii = '';
      for (y = 0; y < size; y += 2) {
        r1 = Math.floor((y - min) / cellSize);
        r2 = Math.floor((y + 1 - min) / cellSize);
        for (x = 0; x < size; x += 1) {
          p = '█';

          if (min <= x && x < max && min <= y && y < max && _this.isDark(r1, Math.floor((x - min) / cellSize))) {
            p = ' ';
          }

          if (min <= x && x < max && min <= y+1 && y+1 < max && _this.isDark(r2, Math.floor((x - min) / cellSize))) {
            p += ' ';
          }
          else {
            p += '█';
          }

          // Output 2 characters per pixel, to create full square. 1 character per pixels gives only half width of square.
          ascii += (margin < 1 && y+1 >= max) ? blocksLastLineNoMargin[p] : blocks[p];
        }

        ascii += '\n';
      }

      if (size % 2 && margin > 0) {
        return ascii.substring(0, ascii.length - size - 1) + Array(size+1).join('▀');
      }

      return ascii.substring(0, ascii.length-1);
    };

    _this.createASCII = function(cellSize, margin) {
      cellSize = cellSize || 1;

      if (cellSize < 2) {
        return _createHalfASCII(margin);
      }

      cellSize -= 1;
      margin = (typeof margin == 'undefined')? cellSize * 2 : margin;

      var size = _this.getModuleCount() * cellSize + margin * 2;
      var min = margin;
      var max = size - margin;

      var y, x, r, p;

      var white = Array(cellSize+1).join('██');
      var black = Array(cellSize+1).join('  ');

      var ascii = '';
      var line = '';
      for (y = 0; y < size; y += 1) {
        r = Math.floor( (y - min) / cellSize);
        line = '';
        for (x = 0; x < size; x += 1) {
          p = 1;

          if (min <= x && x < max && min <= y && y < max && _this.isDark(r, Math.floor((x - min) / cellSize))) {
            p = 0;
          }

          // Output 2 characters per pixel, to create full square. 1 character per pixels gives only half width of square.
          line += p ? white : black;
        }

        for (r = 0; r < cellSize; r += 1) {
          ascii += line + '\n';
        }
      }

      return ascii.substring(0, ascii.length-1);
    };

    _this.renderTo2dContext = function(context, cellSize) {
      cellSize = cellSize || 2;
      var length = _this.getModuleCount();
      for (var row = 0; row < length; row++) {
        for (var col = 0; col < length; col++) {
          context.fillStyle = _this.isDark(row, col) ? 'black' : 'white';
          context.fillRect(col * cellSize, row * cellSize, cellSize, cellSize);
        }
      }
    }

    return _this;
  };

  //---------------------------------------------------------------------
  // qrcode.stringToBytes
  //---------------------------------------------------------------------

  qrcode.stringToBytesFuncs = {
    'default' : function(s) {
      var bytes = [];
      for (var i = 0; i < s.length; i += 1) {
        var c = s.charCodeAt(i);
        bytes.push(c & 0xff);
      }
      return bytes;
    }
  };

  qrcode.stringToBytes = qrcode.stringToBytesFuncs['default'];

  //---------------------------------------------------------------------
  // qrcode.createStringToBytes
  //---------------------------------------------------------------------

  /**
   * @param unicodeData base64 string of byte array.
   * [16bit Unicode],[16bit Bytes], ...
   * @param numChars
   */
  qrcode.createStringToBytes = function(unicodeData, numChars) {

    // create conversion map.

    var unicodeMap = function() {

      var bin = base64DecodeInputStream(unicodeData);
      var read = function() {
        var b = bin.read();
        if (b == -1) throw 'eof';
        return b;
      };

      var count = 0;
      var unicodeMap = {};
      while (true) {
        var b0 = bin.read();
        if (b0 == -1) break;
        var b1 = read();
        var b2 = read();
        var b3 = read();
        var k = String.fromCharCode( (b0 << 8) | b1);
        var v = (b2 << 8) | b3;
        unicodeMap[k] = v;
        count += 1;
      }
      if (count != numChars) {
        throw count + ' != ' + numChars;
      }

      return unicodeMap;
    }();

    var unknownChar = '?'.charCodeAt(0);

    return function(s) {
      var bytes = [];
      for (var i = 0; i < s.length; i += 1) {
        var c = s.charCodeAt(i);
        if (c < 128) {
          bytes.push(c);
        } else {
          var b = unicodeMap[s.charAt(i)];
          if (typeof b == 'number') {
            if ( (b & 0xff) == b) {
              // 1byte
              bytes.push(b);
            } else {
              // 2bytes
              bytes.push(b >>> 8);
              bytes.push(b & 0xff);
            }
          } else {
            bytes.push(unknownChar);
          }
        }
      }
      return bytes;
    };
  };

  //---------------------------------------------------------------------
  // QRMode
  //---------------------------------------------------------------------

  var QRMode = {
    MODE_NUMBER :    1 << 0,
    MODE_ALPHA_NUM : 1 << 1,
    MODE_8BIT_BYTE : 1 << 2,
    MODE_KANJI :     1 << 3
  };

  //---------------------------------------------------------------------
  // QRErrorCorrectionLevel
  //---------------------------------------------------------------------

  var QRErrorCorrectionLevel = {
    L : 1,
    M : 0,
    Q : 3,
    H : 2
  };

  //---------------------------------------------------------------------
  // QRMaskPattern
  //---------------------------------------------------------------------

  var QRMaskPattern = {
    PATTERN000 : 0,
    PATTERN001 : 1,
    PATTERN010 : 2,
    PATTERN011 : 3,
    PATTERN100 : 4,
    PATTERN101 : 5,
    PATTERN110 : 6,
    PATTERN111 : 7
  };

  //---------------------------------------------------------------------
  // QRUtil
  //---------------------------------------------------------------------

  var QRUtil = function() {

    var PATTERN_POSITION_TABLE = [
      [],
      [6, 18],
      [6, 22],
      [6, 26],
      [6, 30],
      [6, 34],
      [6, 22, 38],
      [6, 24, 42],
      [6, 26, 46],
      [6, 28, 50],
      [6, 30, 54],
      [6, 32, 58],
      [6, 34, 62],
      [6, 26, 46, 66],
      [6, 26, 48, 70],
      [6, 26, 50, 74],
      [6, 30, 54, 78],
      [6, 30, 56, 82],
      [6, 30, 58, 86],
      [6, 34, 62, 90],
      [6, 28, 50, 72, 94],
      [6, 26, 50, 74, 98],
      [6, 30, 54, 78, 102],
      [6, 28, 54, 80, 106],
      [6, 32, 58, 84, 110],
      [6, 30, 58, 86, 114],
      [6, 34, 62, 90, 118],
      [6, 26, 50, 74, 98, 122],
      [6, 30, 54, 78, 102, 126],
      [6, 26, 52, 78, 104, 130],
      [6, 30, 56, 82, 108, 134],
      [6, 34, 60, 86, 112, 138],
      [6, 30, 58, 86, 114, 142],
      [6, 34, 62, 90, 118, 146],
      [6, 30, 54, 78, 102, 126, 150],
      [6, 24, 50, 76, 102, 128, 154],
      [6, 28, 54, 80, 106, 132, 158],
      [6, 32, 58, 84, 110, 136, 162],
      [6, 26, 54, 82, 110, 138, 166],
      [6, 30, 58, 86, 114, 142, 170]
    ];
    var G15 = (1 << 10) | (1 << 8) | (1 << 5) | (1 << 4) | (1 << 2) | (1 << 1) | (1 << 0);
    var G18 = (1 << 12) | (1 << 11) | (1 << 10) | (1 << 9) | (1 << 8) | (1 << 5) | (1 << 2) | (1 << 0);
    var G15_MASK = (1 << 14) | (1 << 12) | (1 << 10) | (1 << 4) | (1 << 1);

    var _this = {};

    var getBCHDigit = function(data) {
      var digit = 0;
      while (data != 0) {
        digit += 1;
        data >>>= 1;
      }
      return digit;
    };

    _this.getBCHTypeInfo = function(data) {
      var d = data << 10;
      while (getBCHDigit(d) - getBCHDigit(G15) >= 0) {
        d ^= (G15 << (getBCHDigit(d) - getBCHDigit(G15) ) );
      }
      return ( (data << 10) | d) ^ G15_MASK;
    };

    _this.getBCHTypeNumber = function(data) {
      var d = data << 12;
      while (getBCHDigit(d) - getBCHDigit(G18) >= 0) {
        d ^= (G18 << (getBCHDigit(d) - getBCHDigit(G18) ) );
      }
      return (data << 12) | d;
    };

    _this.getPatternPosition = function(typeNumber) {
      return PATTERN_POSITION_TABLE[typeNumber - 1];
    };

    _this.getMaskFunction = function(maskPattern) {

      switch (maskPattern) {

      case QRMaskPattern.PATTERN000 :
        return function(i, j) { return (i + j) % 2 == 0; };
      case QRMaskPattern.PATTERN001 :
        return function(i, j) { return i % 2 == 0; };
      case QRMaskPattern.PATTERN010 :
        return function(i, j) { return j % 3 == 0; };
      case QRMaskPattern.PATTERN011 :
        return function(i, j) { return (i + j) % 3 == 0; };
      case QRMaskPattern.PATTERN100 :
        return function(i, j) { return (Math.floor(i / 2) + Math.floor(j / 3) ) % 2 == 0; };
      case QRMaskPattern.PATTERN101 :
        return function(i, j) { return (i * j) % 2 + (i * j) % 3 == 0; };
      case QRMaskPattern.PATTERN110 :
        return function(i, j) { return ( (i * j) % 2 + (i * j) % 3) % 2 == 0; };
      case QRMaskPattern.PATTERN111 :
        return function(i, j) { return ( (i * j) % 3 + (i + j) % 2) % 2 == 0; };

      default :
        throw 'bad maskPattern:' + maskPattern;
      }
    };

    _this.getErrorCorrectPolynomial = function(errorCorrectLength) {
      var a = qrPolynomial([1], 0);
      for (var i = 0; i < errorCorrectLength; i += 1) {
        a = a.multiply(qrPolynomial([1, QRMath.gexp(i)], 0) );
      }
      return a;
    };

    _this.getLengthInBits = function(mode, type) {

      if (1 <= type && type < 10) {

        // 1 - 9

        switch(mode) {
        case QRMode.MODE_NUMBER    : return 10;
        case QRMode.MODE_ALPHA_NUM : return 9;
        case QRMode.MODE_8BIT_BYTE : return 8;
        case QRMode.MODE_KANJI     : return 8;
        default :
          throw 'mode:' + mode;
        }

      } else if (type < 27) {

        // 10 - 26

        switch(mode) {
        case QRMode.MODE_NUMBER    : return 12;
        case QRMode.MODE_ALPHA_NUM : return 11;
        case QRMode.MODE_8BIT_BYTE : return 16;
        case QRMode.MODE_KANJI     : return 10;
        default :
          throw 'mode:' + mode;
        }

      } else if (type < 41) {

        // 27 - 40

        switch(mode) {
        case QRMode.MODE_NUMBER    : return 14;
        case QRMode.MODE_ALPHA_NUM : return 13;
        case QRMode.MODE_8BIT_BYTE : return 16;
        case QRMode.MODE_KANJI     : return 12;
        default :
          throw 'mode:' + mode;
        }

      } else {
        throw 'type:' + type;
      }
    };

    _this.getLostPoint = function(qrcode) {

      var moduleCount = qrcode.getModuleCount();

      var lostPoint = 0;

      // LEVEL1

      for (var row = 0; row < moduleCount; row += 1) {
        for (var col = 0; col < moduleCount; col += 1) {

          var sameCount = 0;
          var dark = qrcode.isDark(row, col);

          for (var r = -1; r <= 1; r += 1) {

            if (row + r < 0 || moduleCount <= row + r) {
              continue;
            }

            for (var c = -1; c <= 1; c += 1) {

              if (col + c < 0 || moduleCount <= col + c) {
                continue;
              }

              if (r == 0 && c == 0) {
                continue;
              }

              if (dark == qrcode.isDark(row + r, col + c) ) {
                sameCount += 1;
              }
            }
          }

          if (sameCount > 5) {
            lostPoint += (3 + sameCount - 5);
          }
        }
      };

      // LEVEL2

      for (var row = 0; row < moduleCount - 1; row += 1) {
        for (var col = 0; col < moduleCount - 1; col += 1) {
          var count = 0;
          if (qrcode.isDark(row, col) ) count += 1;
          if (qrcode.isDark(row + 1, col) ) count += 1;
          if (qrcode.isDark(row, col + 1) ) count += 1;
          if (qrcode.isDark(row + 1, col + 1) ) count += 1;
          if (count == 0 || count == 4) {
            lostPoint += 3;
          }
        }
      }

      // LEVEL3

      for (var row = 0; row < moduleCount; row += 1) {
        for (var col = 0; col < moduleCount - 6; col += 1) {
          if (qrcode.isDark(row, col)
              && !qrcode.isDark(row, col + 1)
              &&  qrcode.isDark(row, col + 2)
              &&  qrcode.isDark(row, col + 3)
              &&  qrcode.isDark(row, col + 4)
              && !qrcode.isDark(row, col + 5)
              &&  qrcode.isDark(row, col + 6) ) {
            lostPoint += 40;
          }
        }
      }

      for (var col = 0; col < moduleCount; col += 1) {
        for (var row = 0; row < moduleCount - 6; row += 1) {
          if (qrcode.isDark(row, col)
              && !qrcode.isDark(row + 1, col)
              &&  qrcode.isDark(row + 2, col)
              &&  qrcode.isDark(row + 3, col)
              &&  qrcode.isDark(row + 4, col)
              && !qrcode.isDark(row + 5, col)
              &&  qrcode.isDark(row + 6, col) ) {
            lostPoint += 40;
          }
        }
      }

      // LEVEL4

      var darkCount = 0;

      for (var col = 0; col < moduleCount; col += 1) {
        for (var row = 0; row < moduleCount; row += 1) {
          if (qrcode.isDark(row, col) ) {
            darkCount += 1;
          }
        }
      }

      var ratio = Math.abs(100 * darkCount / moduleCount / moduleCount - 50) / 5;
      lostPoint += ratio * 10;

      return lostPoint;
    };

    return _this;
  }();

  //---------------------------------------------------------------------
  // QRMath
  //---------------------------------------------------------------------

  var QRMath = function() {

    var EXP_TABLE = new Array(256);
    var LOG_TABLE = new Array(256);

    // initialize tables
    for (var i = 0; i < 8; i += 1) {
      EXP_TABLE[i] = 1 << i;
    }
    for (var i = 8; i < 256; i += 1) {
      EXP_TABLE[i] = EXP_TABLE[i - 4]
        ^ EXP_TABLE[i - 5]
        ^ EXP_TABLE[i - 6]
        ^ EXP_TABLE[i - 8];
    }
    for (var i = 0; i < 255; i += 1) {
      LOG_TABLE[EXP_TABLE[i] ] = i;
    }

    var _this = {};

    _this.glog = function(n) {

      if (n < 1) {
        throw 'glog(' + n + ')';
      }

      return LOG_TABLE[n];
    };

    _this.gexp = function(n) {

      while (n < 0) {
        n += 255;
      }

      while (n >= 256) {
        n -= 255;
      }

      return EXP_TABLE[n];
    };

    return _this;
  }();

  //---------------------------------------------------------------------
  // qrPolynomial
  //---------------------------------------------------------------------

  function qrPolynomial(num, shift) {

    if (typeof num.length == 'undefined') {
      throw num.length + '/' + shift;
    }

    var _num = function() {
      var offset = 0;
      while (offset < num.length && num[offset] == 0) {
        offset += 1;
      }
      var _num = new Array(num.length - offset + shift);
      for (var i = 0; i < num.length - offset; i += 1) {
        _num[i] = num[i + offset];
      }
      return _num;
    }();

    var _this = {};

    _this.getAt = function(index) {
      return _num[index];
    };

    _this.getLength = function() {
      return _num.length;
    };

    _this.multiply = function(e) {

      var num = new Array(_this.getLength() + e.getLength() - 1);

      for (var i = 0; i < _this.getLength(); i += 1) {
        for (var j = 0; j < e.getLength(); j += 1) {
          num[i + j] ^= QRMath.gexp(QRMath.glog(_this.getAt(i) ) + QRMath.glog(e.getAt(j) ) );
        }
      }

      return qrPolynomial(num, 0);
    };

    _this.mod = function(e) {

      if (_this.getLength() - e.getLength() < 0) {
        return _this;
      }

      var ratio = QRMath.glog(_this.getAt(0) ) - QRMath.glog(e.getAt(0) );

      var num = new Array(_this.getLength() );
      for (var i = 0; i < _this.getLength(); i += 1) {
        num[i] = _this.getAt(i);
      }

      for (var i = 0; i < e.getLength(); i += 1) {
        num[i] ^= QRMath.gexp(QRMath.glog(e.getAt(i) ) + ratio);
      }

      // recursive call
      return qrPolynomial(num, 0).mod(e);
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // QRRSBlock
  //---------------------------------------------------------------------

  var QRRSBlock = function() {

    var RS_BLOCK_TABLE = [

      // L
      // M
      // Q
      // H

      // 1
      [1, 26, 19],
      [1, 26, 16],
      [1, 26, 13],
      [1, 26, 9],

      // 2
      [1, 44, 34],
      [1, 44, 28],
      [1, 44, 22],
      [1, 44, 16],

      // 3
      [1, 70, 55],
      [1, 70, 44],
      [2, 35, 17],
      [2, 35, 13],

      // 4
      [1, 100, 80],
      [2, 50, 32],
      [2, 50, 24],
      [4, 25, 9],

      // 5
      [1, 134, 108],
      [2, 67, 43],
      [2, 33, 15, 2, 34, 16],
      [2, 33, 11, 2, 34, 12],

      // 6
      [2, 86, 68],
      [4, 43, 27],
      [4, 43, 19],
      [4, 43, 15],

      // 7
      [2, 98, 78],
      [4, 49, 31],
      [2, 32, 14, 4, 33, 15],
      [4, 39, 13, 1, 40, 14],

      // 8
      [2, 121, 97],
      [2, 60, 38, 2, 61, 39],
      [4, 40, 18, 2, 41, 19],
      [4, 40, 14, 2, 41, 15],

      // 9
      [2, 146, 116],
      [3, 58, 36, 2, 59, 37],
      [4, 36, 16, 4, 37, 17],
      [4, 36, 12, 4, 37, 13],

      // 10
      [2, 86, 68, 2, 87, 69],
      [4, 69, 43, 1, 70, 44],
      [6, 43, 19, 2, 44, 20],
      [6, 43, 15, 2, 44, 16],

      // 11
      [4, 101, 81],
      [1, 80, 50, 4, 81, 51],
      [4, 50, 22, 4, 51, 23],
      [3, 36, 12, 8, 37, 13],

      // 12
      [2, 116, 92, 2, 117, 93],
      [6, 58, 36, 2, 59, 37],
      [4, 46, 20, 6, 47, 21],
      [7, 42, 14, 4, 43, 15],

      // 13
      [4, 133, 107],
      [8, 59, 37, 1, 60, 38],
      [8, 44, 20, 4, 45, 21],
      [12, 33, 11, 4, 34, 12],

      // 14
      [3, 145, 115, 1, 146, 116],
      [4, 64, 40, 5, 65, 41],
      [11, 36, 16, 5, 37, 17],
      [11, 36, 12, 5, 37, 13],

      // 15
      [5, 109, 87, 1, 110, 88],
      [5, 65, 41, 5, 66, 42],
      [5, 54, 24, 7, 55, 25],
      [11, 36, 12, 7, 37, 13],

      // 16
      [5, 122, 98, 1, 123, 99],
      [7, 73, 45, 3, 74, 46],
      [15, 43, 19, 2, 44, 20],
      [3, 45, 15, 13, 46, 16],

      // 17
      [1, 135, 107, 5, 136, 108],
      [10, 74, 46, 1, 75, 47],
      [1, 50, 22, 15, 51, 23],
      [2, 42, 14, 17, 43, 15],

      // 18
      [5, 150, 120, 1, 151, 121],
      [9, 69, 43, 4, 70, 44],
      [17, 50, 22, 1, 51, 23],
      [2, 42, 14, 19, 43, 15],

      // 19
      [3, 141, 113, 4, 142, 114],
      [3, 70, 44, 11, 71, 45],
      [17, 47, 21, 4, 48, 22],
      [9, 39, 13, 16, 40, 14],

      // 20
      [3, 135, 107, 5, 136, 108],
      [3, 67, 41, 13, 68, 42],
      [15, 54, 24, 5, 55, 25],
      [15, 43, 15, 10, 44, 16],

      // 21
      [4, 144, 116, 4, 145, 117],
      [17, 68, 42],
      [17, 50, 22, 6, 51, 23],
      [19, 46, 16, 6, 47, 17],

      // 22
      [2, 139, 111, 7, 140, 112],
      [17, 74, 46],
      [7, 54, 24, 16, 55, 25],
      [34, 37, 13],

      // 23
      [4, 151, 121, 5, 152, 122],
      [4, 75, 47, 14, 76, 48],
      [11, 54, 24, 14, 55, 25],
      [16, 45, 15, 14, 46, 16],

      // 24
      [6, 147, 117, 4, 148, 118],
      [6, 73, 45, 14, 74, 46],
      [11, 54, 24, 16, 55, 25],
      [30, 46, 16, 2, 47, 17],

      // 25
      [8, 132, 106, 4, 133, 107],
      [8, 75, 47, 13, 76, 48],
      [7, 54, 24, 22, 55, 25],
      [22, 45, 15, 13, 46, 16],

      // 26
      [10, 142, 114, 2, 143, 115],
      [19, 74, 46, 4, 75, 47],
      [28, 50, 22, 6, 51, 23],
      [33, 46, 16, 4, 47, 17],

      // 27
      [8, 152, 122, 4, 153, 123],
      [22, 73, 45, 3, 74, 46],
      [8, 53, 23, 26, 54, 24],
      [12, 45, 15, 28, 46, 16],

      // 28
      [3, 147, 117, 10, 148, 118],
      [3, 73, 45, 23, 74, 46],
      [4, 54, 24, 31, 55, 25],
      [11, 45, 15, 31, 46, 16],

      // 29
      [7, 146, 116, 7, 147, 117],
      [21, 73, 45, 7, 74, 46],
      [1, 53, 23, 37, 54, 24],
      [19, 45, 15, 26, 46, 16],

      // 30
      [5, 145, 115, 10, 146, 116],
      [19, 75, 47, 10, 76, 48],
      [15, 54, 24, 25, 55, 25],
      [23, 45, 15, 25, 46, 16],

      // 31
      [13, 145, 115, 3, 146, 116],
      [2, 74, 46, 29, 75, 47],
      [42, 54, 24, 1, 55, 25],
      [23, 45, 15, 28, 46, 16],

      // 32
      [17, 145, 115],
      [10, 74, 46, 23, 75, 47],
      [10, 54, 24, 35, 55, 25],
      [19, 45, 15, 35, 46, 16],

      // 33
      [17, 145, 115, 1, 146, 116],
      [14, 74, 46, 21, 75, 47],
      [29, 54, 24, 19, 55, 25],
      [11, 45, 15, 46, 46, 16],

      // 34
      [13, 145, 115, 6, 146, 116],
      [14, 74, 46, 23, 75, 47],
      [44, 54, 24, 7, 55, 25],
      [59, 46, 16, 1, 47, 17],

      // 35
      [12, 151, 121, 7, 152, 122],
      [12, 75, 47, 26, 76, 48],
      [39, 54, 24, 14, 55, 25],
      [22, 45, 15, 41, 46, 16],

      // 36
      [6, 151, 121, 14, 152, 122],
      [6, 75, 47, 34, 76, 48],
      [46, 54, 24, 10, 55, 25],
      [2, 45, 15, 64, 46, 16],

      // 37
      [17, 152, 122, 4, 153, 123],
      [29, 74, 46, 14, 75, 47],
      [49, 54, 24, 10, 55, 25],
      [24, 45, 15, 46, 46, 16],

      // 38
      [4, 152, 122, 18, 153, 123],
      [13, 74, 46, 32, 75, 47],
      [48, 54, 24, 14, 55, 25],
      [42, 45, 15, 32, 46, 16],

      // 39
      [20, 147, 117, 4, 148, 118],
      [40, 75, 47, 7, 76, 48],
      [43, 54, 24, 22, 55, 25],
      [10, 45, 15, 67, 46, 16],

      // 40
      [19, 148, 118, 6, 149, 119],
      [18, 75, 47, 31, 76, 48],
      [34, 54, 24, 34, 55, 25],
      [20, 45, 15, 61, 46, 16]
    ];

    var qrRSBlock = function(totalCount, dataCount) {
      var _this = {};
      _this.totalCount = totalCount;
      _this.dataCount = dataCount;
      return _this;
    };

    var _this = {};

    var getRsBlockTable = function(typeNumber, errorCorrectionLevel) {

      switch(errorCorrectionLevel) {
      case QRErrorCorrectionLevel.L :
        return RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 0];
      case QRErrorCorrectionLevel.M :
        return RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 1];
      case QRErrorCorrectionLevel.Q :
        return RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 2];
      case QRErrorCorrectionLevel.H :
        return RS_BLOCK_TABLE[(typeNumber - 1) * 4 + 3];
      default :
        return undefined;
      }
    };

    _this.getRSBlocks = function(typeNumber, errorCorrectionLevel) {

      var rsBlock = getRsBlockTable(typeNumber, errorCorrectionLevel);

      if (typeof rsBlock == 'undefined') {
        throw 'bad rs block @ typeNumber:' + typeNumber +
            '/errorCorrectionLevel:' + errorCorrectionLevel;
      }

      var length = rsBlock.length / 3;

      var list = [];

      for (var i = 0; i < length; i += 1) {

        var count = rsBlock[i * 3 + 0];
        var totalCount = rsBlock[i * 3 + 1];
        var dataCount = rsBlock[i * 3 + 2];

        for (var j = 0; j < count; j += 1) {
          list.push(qrRSBlock(totalCount, dataCount) );
        }
      }

      return list;
    };

    return _this;
  }();

  //---------------------------------------------------------------------
  // qrBitBuffer
  //---------------------------------------------------------------------

  var qrBitBuffer = function() {

    var _buffer = [];
    var _length = 0;

    var _this = {};

    _this.getBuffer = function() {
      return _buffer;
    };

    _this.getAt = function(index) {
      var bufIndex = Math.floor(index / 8);
      return ( (_buffer[bufIndex] >>> (7 - index % 8) ) & 1) == 1;
    };

    _this.put = function(num, length) {
      for (var i = 0; i < length; i += 1) {
        _this.putBit( ( (num >>> (length - i - 1) ) & 1) == 1);
      }
    };

    _this.getLengthInBits = function() {
      return _length;
    };

    _this.putBit = function(bit) {

      var bufIndex = Math.floor(_length / 8);
      if (_buffer.length <= bufIndex) {
        _buffer.push(0);
      }

      if (bit) {
        _buffer[bufIndex] |= (0x80 >>> (_length % 8) );
      }

      _length += 1;
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // qrNumber
  //---------------------------------------------------------------------

  var qrNumber = function(data) {

    var _mode = QRMode.MODE_NUMBER;
    var _data = data;

    var _this = {};

    _this.getMode = function() {
      return _mode;
    };

    _this.getLength = function(buffer) {
      return _data.length;
    };

    _this.write = function(buffer) {

      var data = _data;

      var i = 0;

      while (i + 2 < data.length) {
        buffer.put(strToNum(data.substring(i, i + 3) ), 10);
        i += 3;
      }

      if (i < data.length) {
        if (data.length - i == 1) {
          buffer.put(strToNum(data.substring(i, i + 1) ), 4);
        } else if (data.length - i == 2) {
          buffer.put(strToNum(data.substring(i, i + 2) ), 7);
        }
      }
    };

    var strToNum = function(s) {
      var num = 0;
      for (var i = 0; i < s.length; i += 1) {
        num = num * 10 + chatToNum(s.charAt(i) );
      }
      return num;
    };

    var chatToNum = function(c) {
      if ('0' <= c && c <= '9') {
        return c.charCodeAt(0) - '0'.charCodeAt(0);
      }
      throw 'illegal char :' + c;
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // qrAlphaNum
  //---------------------------------------------------------------------

  var qrAlphaNum = function(data) {

    var _mode = QRMode.MODE_ALPHA_NUM;
    var _data = data;

    var _this = {};

    _this.getMode = function() {
      return _mode;
    };

    _this.getLength = function(buffer) {
      return _data.length;
    };

    _this.write = function(buffer) {

      var s = _data;

      var i = 0;

      while (i + 1 < s.length) {
        buffer.put(
          getCode(s.charAt(i) ) * 45 +
          getCode(s.charAt(i + 1) ), 11);
        i += 2;
      }

      if (i < s.length) {
        buffer.put(getCode(s.charAt(i) ), 6);
      }
    };

    var getCode = function(c) {

      if ('0' <= c && c <= '9') {
        return c.charCodeAt(0) - '0'.charCodeAt(0);
      } else if ('A' <= c && c <= 'Z') {
        return c.charCodeAt(0) - 'A'.charCodeAt(0) + 10;
      } else {
        switch (c) {
        case ' ' : return 36;
        case '$' : return 37;
        case '%' : return 38;
        case '*' : return 39;
        case '+' : return 40;
        case '-' : return 41;
        case '.' : return 42;
        case '/' : return 43;
        case ':' : return 44;
        default :
          throw 'illegal char :' + c;
        }
      }
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // qr8BitByte
  //---------------------------------------------------------------------

  var qr8BitByte = function(data) {

    var _mode = QRMode.MODE_8BIT_BYTE;
    var _data = data;
    var _bytes = qrcode.stringToBytes(data);

    var _this = {};

    _this.getMode = function() {
      return _mode;
    };

    _this.getLength = function(buffer) {
      return _bytes.length;
    };

    _this.write = function(buffer) {
      for (var i = 0; i < _bytes.length; i += 1) {
        buffer.put(_bytes[i], 8);
      }
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // qrKanji
  //---------------------------------------------------------------------

  var qrKanji = function(data) {

    var _mode = QRMode.MODE_KANJI;
    var _data = data;

    var stringToBytes = qrcode.stringToBytesFuncs['SJIS'];
    if (!stringToBytes) {
      throw 'sjis not supported.';
    }
    !function(c, code) {
      // self test for sjis support.
      var test = stringToBytes(c);
      if (test.length != 2 || ( (test[0] << 8) | test[1]) != code) {
        throw 'sjis not supported.';
      }
    }('\u53cb', 0x9746);

    var _bytes = stringToBytes(data);

    var _this = {};

    _this.getMode = function() {
      return _mode;
    };

    _this.getLength = function(buffer) {
      return ~~(_bytes.length / 2);
    };

    _this.write = function(buffer) {

      var data = _bytes;

      var i = 0;

      while (i + 1 < data.length) {

        var c = ( (0xff & data[i]) << 8) | (0xff & data[i + 1]);

        if (0x8140 <= c && c <= 0x9FFC) {
          c -= 0x8140;
        } else if (0xE040 <= c && c <= 0xEBBF) {
          c -= 0xC140;
        } else {
          throw 'illegal char at ' + (i + 1) + '/' + c;
        }

        c = ( (c >>> 8) & 0xff) * 0xC0 + (c & 0xff);

        buffer.put(c, 13);

        i += 2;
      }

      if (i < data.length) {
        throw 'illegal char at ' + (i + 1);
      }
    };

    return _this;
  };

  //=====================================================================
  // GIF Support etc.
  //

  //---------------------------------------------------------------------
  // byteArrayOutputStream
  //---------------------------------------------------------------------

  var byteArrayOutputStream = function() {

    var _bytes = [];

    var _this = {};

    _this.writeByte = function(b) {
      _bytes.push(b & 0xff);
    };

    _this.writeShort = function(i) {
      _this.writeByte(i);
      _this.writeByte(i >>> 8);
    };

    _this.writeBytes = function(b, off, len) {
      off = off || 0;
      len = len || b.length;
      for (var i = 0; i < len; i += 1) {
        _this.writeByte(b[i + off]);
      }
    };

    _this.writeString = function(s) {
      for (var i = 0; i < s.length; i += 1) {
        _this.writeByte(s.charCodeAt(i) );
      }
    };

    _this.toByteArray = function() {
      return _bytes;
    };

    _this.toString = function() {
      var s = '';
      s += '[';
      for (var i = 0; i < _bytes.length; i += 1) {
        if (i > 0) {
          s += ',';
        }
        s += _bytes[i];
      }
      s += ']';
      return s;
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // base64EncodeOutputStream
  //---------------------------------------------------------------------

  var base64EncodeOutputStream = function() {

    var _buffer = 0;
    var _buflen = 0;
    var _length = 0;
    var _base64 = '';

    var _this = {};

    var writeEncoded = function(b) {
      _base64 += String.fromCharCode(encode(b & 0x3f) );
    };

    var encode = function(n) {
      if (n < 0) {
        // error.
      } else if (n < 26) {
        return 0x41 + n;
      } else if (n < 52) {
        return 0x61 + (n - 26);
      } else if (n < 62) {
        return 0x30 + (n - 52);
      } else if (n == 62) {
        return 0x2b;
      } else if (n == 63) {
        return 0x2f;
      }
      throw 'n:' + n;
    };

    _this.writeByte = function(n) {

      _buffer = (_buffer << 8) | (n & 0xff);
      _buflen += 8;
      _length += 1;

      while (_buflen >= 6) {
        writeEncoded(_buffer >>> (_buflen - 6) );
        _buflen -= 6;
      }
    };

    _this.flush = function() {

      if (_buflen > 0) {
        writeEncoded(_buffer << (6 - _buflen) );
        _buffer = 0;
        _buflen = 0;
      }

      if (_length % 3 != 0) {
        // padding
        var padlen = 3 - _length % 3;
        for (var i = 0; i < padlen; i += 1) {
          _base64 += '=';
        }
      }
    };

    _this.toString = function() {
      return _base64;
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // base64DecodeInputStream
  //---------------------------------------------------------------------

  var base64DecodeInputStream = function(str) {

    var _str = str;
    var _pos = 0;
    var _buffer = 0;
    var _buflen = 0;

    var _this = {};

    _this.read = function() {

      while (_buflen < 8) {

        if (_pos >= _str.length) {
          if (_buflen == 0) {
            return -1;
          }
          throw 'unexpected end of file./' + _buflen;
        }

        var c = _str.charAt(_pos);
        _pos += 1;

        if (c == '=') {
          _buflen = 0;
          return -1;
        } else if (c.match(/^\s$/) ) {
          // ignore if whitespace.
          continue;
        }

        _buffer = (_buffer << 6) | decode(c.charCodeAt(0) );
        _buflen += 6;
      }

      var n = (_buffer >>> (_buflen - 8) ) & 0xff;
      _buflen -= 8;
      return n;
    };

    var decode = function(c) {
      if (0x41 <= c && c <= 0x5a) {
        return c - 0x41;
      } else if (0x61 <= c && c <= 0x7a) {
        return c - 0x61 + 26;
      } else if (0x30 <= c && c <= 0x39) {
        return c - 0x30 + 52;
      } else if (c == 0x2b) {
        return 62;
      } else if (c == 0x2f) {
        return 63;
      } else {
        throw 'c:' + c;
      }
    };

    return _this;
  };

  //---------------------------------------------------------------------
  // gifImage (B/W)
  //---------------------------------------------------------------------

  var gifImage = function(width, height) {

    var _width = width;
    var _height = height;
    var _data = new Array(width * height);

    var _this = {};

    _this.setPixel = function(x, y, pixel) {
      _data[y * _width + x] = pixel;
    };

    _this.write = function(out) {

      //---------------------------------
      // GIF Signature

      out.writeString('GIF87a');

      //---------------------------------
      // Screen Descriptor

      out.writeShort(_width);
      out.writeShort(_height);

      out.writeByte(0x80); // 2bit
      out.writeByte(0);
      out.writeByte(0);

      //---------------------------------
      // Global Color Map

      // black
      out.writeByte(0x00);
      out.writeByte(0x00);
      out.writeByte(0x00);

      // white
      out.writeByte(0xff);
      out.writeByte(0xff);
      out.writeByte(0xff);

      //---------------------------------
      // Image Descriptor

      out.writeString(',');
      out.writeShort(0);
      out.writeShort(0);
      out.writeShort(_width);
      out.writeShort(_height);
      out.writeByte(0);

      //---------------------------------
      // Local Color Map

      //---------------------------------
      // Raster Data

      var lzwMinCodeSize = 2;
      var raster = getLZWRaster(lzwMinCodeSize);

      out.writeByte(lzwMinCodeSize);

      var offset = 0;

      while (raster.length - offset > 255) {
        out.writeByte(255);
        out.writeBytes(raster, offset, 255);
        offset += 255;
      }

      out.writeByte(raster.length - offset);
      out.writeBytes(raster, offset, raster.length - offset);
      out.writeByte(0x00);

      //---------------------------------
      // GIF Terminator
      out.writeString(';');
    };

    var bitOutputStream = function(out) {

      var _out = out;
      var _bitLength = 0;
      var _bitBuffer = 0;

      var _this = {};

      _this.write = function(data, length) {

        if ( (data >>> length) != 0) {
          throw 'length over';
        }

        while (_bitLength + length >= 8) {
          _out.writeByte(0xff & ( (data << _bitLength) | _bitBuffer) );
          length -= (8 - _bitLength);
          data >>>= (8 - _bitLength);
          _bitBuffer = 0;
          _bitLength = 0;
        }

        _bitBuffer = (data << _bitLength) | _bitBuffer;
        _bitLength = _bitLength + length;
      };

      _this.flush = function() {
        if (_bitLength > 0) {
          _out.writeByte(_bitBuffer);
        }
      };

      return _this;
    };

    var getLZWRaster = function(lzwMinCodeSize) {

      var clearCode = 1 << lzwMinCodeSize;
      var endCode = (1 << lzwMinCodeSize) + 1;
      var bitLength = lzwMinCodeSize + 1;

      // Setup LZWTable
      var table = lzwTable();

      for (var i = 0; i < clearCode; i += 1) {
        table.add(String.fromCharCode(i) );
      }
      table.add(String.fromCharCode(clearCode) );
      table.add(String.fromCharCode(endCode) );

      var byteOut = byteArrayOutputStream();
      var bitOut = bitOutputStream(byteOut);

      // clear code
      bitOut.write(clearCode, bitLength);

      var dataIndex = 0;

      var s = String.fromCharCode(_data[dataIndex]);
      dataIndex += 1;

      while (dataIndex < _data.length) {

        var c = String.fromCharCode(_data[dataIndex]);
        dataIndex += 1;

        if (table.contains(s + c) ) {

          s = s + c;

        } else {

          bitOut.write(table.indexOf(s), bitLength);

          if (table.size() < 0xfff) {

            if (table.size() == (1 << bitLength) ) {
              bitLength += 1;
            }

            table.add(s + c);
          }

          s = c;
        }
      }

      bitOut.write(table.indexOf(s), bitLength);

      // end code
      bitOut.write(endCode, bitLength);

      bitOut.flush();

      return byteOut.toByteArray();
    };

    var lzwTable = function() {

      var _map = {};
      var _size = 0;

      var _this = {};

      _this.add = function(key) {
        if (_this.contains(key) ) {
          throw 'dup key:' + key;
        }
        _map[key] = _size;
        _size += 1;
      };

      _this.size = function() {
        return _size;
      };

      _this.indexOf = function(key) {
        return _map[key];
      };

      _this.contains = function(key) {
        return typeof _map[key] != 'undefined';
      };

      return _this;
    };

    return _this;
  };

  var createDataURL = function(width, height, getPixel) {
    var gif = gifImage(width, height);
    for (var y = 0; y < height; y += 1) {
      for (var x = 0; x < width; x += 1) {
        gif.setPixel(x, y, getPixel(x, y) );
      }
    }

    var b = byteArrayOutputStream();
    gif.write(b);

    var base64 = base64EncodeOutputStream();
    var bytes = b.toByteArray();
    for (var i = 0; i < bytes.length; i += 1) {
      base64.writeByte(bytes[i]);
    }
    base64.flush();

    return 'data:image/gif;base64,' + base64;
  };

  //---------------------------------------------------------------------
  // returns qrcode function.

  return qrcode;
}();

// multibyte support
!function() {

  qrcode.stringToBytesFuncs['UTF-8'] = function(s) {
    // http://stackoverflow.com/questions/18729405/how-to-convert-utf8-string-to-byte-array
    function toUTF8Array(str) {
      var utf8 = [];
      for (var i=0; i < str.length; i++) {
        var charcode = str.charCodeAt(i);
        if (charcode < 0x80) utf8.push(charcode);
        else if (charcode < 0x800) {
          utf8.push(0xc0 | (charcode >> 6),
              0x80 | (charcode & 0x3f));
        }
        else if (charcode < 0xd800 || charcode >= 0xe000) {
          utf8.push(0xe0 | (charcode >> 12),
              0x80 | ((charcode>>6) & 0x3f),
              0x80 | (charcode & 0x3f));
        }
        // surrogate pair
        else {
          i++;
          // UTF-16 encodes 0x10000-0x10FFFF by
          // subtracting 0x10000 and splitting the
          // 20 bits of 0x0-0xFFFFF into two halves
          charcode = 0x10000 + (((charcode & 0x3ff)<<10)
            | (str.charCodeAt(i) & 0x3ff));
          utf8.push(0xf0 | (charcode >>18),
              0x80 | ((charcode>>12) & 0x3f),
              0x80 | ((charcode>>6) & 0x3f),
              0x80 | (charcode & 0x3f));
        }
      }
      return utf8;
    }
    return toUTF8Array(s);
  };

}();

(function (factory) {
  if (typeof define === 'function' && define.amd) {
      define([], factory);
  } else if (typeof exports === 'object') {
      module.exports = factory();
  }
}(function () {
    return qrcode;
}));

return qrcode;
})();
