/* Panel for building automations. Plain web component, no build step. */

/* The integration loads this file as panel.js?v=<version>. */
const VERSION = new URL(import.meta.url).searchParams.get("v") ?? "";
const DAY = 1440;
const PRESSES = [
  ["single", "Krátký stisk", /(^|_| )(single|short|press|click|on)(_|$| )/i],
  ["double", "Dvojitý stisk", /double/i],
  ["long", "Dlouhý stisk", /long|hold/i],
];
const ACTIONS = [
  ["toggle", "Zapnout / vypnout"],
  ["on", "Zapnout"],
  ["off", "Vypnout"],
  ["next", "Další scéna"],
  ["none", "Nic"],
];
const STEPS = ["Zařízení", "Spouštěč", "Scény", "Vypnutí"];
/* The switch kind also covers sockets that do not say they are sockets. */
const KINDS = { light: "Světlo", outlet: "Zásuvka", switch: "Zásuvka / vypínač" };
const isLight = (id) => id.startsWith("light.");
/* Nothing but sockets and switches: there is no brightness or colour to set. */
const plainOnly = ({ devices }) => devices.length > 0 && !devices.some(isLight);
const COLORS = [
  ["Studená bílá", "k:6000", "#dfeaff"],
  ["Neutrální bílá", "k:4000", "#fff0dc"],
  ["Teplá bílá", "k:2700", "#ffd9a0"],
  ["Svíčka", "k:2200", "#ffb066"],
  ["Oranžová", "#ff7a1a", "#ff7a1a"],
  ["Červená", "#e8321f", "#e8321f"],
];
const SERVER_ERRORS = {
  overlap: "Některé časy se překrývají.",
  not_loaded: "Integrace neběží. Zkontroluj ji v Nastavení, Zařízení a služby.",
  unauthorized: "Nastavení může měnit jen správce.",
};

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);
const copy = (value) => JSON.parse(JSON.stringify(value));
/* Lower case without accents, so "predsin" finds "Předsíň". */
const plain = (text) =>
  String(text ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const LIMIT = 50;
const css = (color) =>
  COLORS.find((item) => item[1] === color)?.[2] ??
  (/^#[0-9a-f]{6}$/i.test(color) ? color : "#ffd9a0");
const clock = (minute) =>
  `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
const pointText = (point) => {
  if (point.type === "time") return point.at;
  const offset = Number(point.offset);
  return offset ? `západ slunce ${offset > 0 ? "+" : "−"} ${Math.abs(offset)} min` : "západ slunce";
};
const rangeText = ({ start, end }) =>
  start.type === "time" && start.at === end.at
    ? "celý den"
    : `${pointText(start)} až ${pointText(end)}`;
const at = (time) => ({ type: "time", at: time });
const sunset = (offset) => ({ type: "sunset", offset });

const newAutomation = () => ({
  name: "",
  enabled: true,
  devices: [],
  motion: {
    sensors: [],
    on_mode: "any",
    off_mode: "all",
    lux: { enabled: false, sensor: null, min: 0, max: 50 },
  },
  buttons: [],
  button_look: { brightness: 70, color: "k:2700" },
  scenes: [firstScene()],
  fade: 30,
  delay: 2,
  off_manual: true,
});
const MAX_SCENES = 24;
const wholeDay = () => newScene("Celý den", at("00:00"), at("00:00"), 100, "k:4000");
const firstScene = () => newScene("Den", at("07:00"), sunset(0), 100, "k:4000");
/* The scene a new automation begins with, not changed yet. */
const untouched = ({ id, scenes }) =>
  !id && [firstScene(), wholeDay()].some((scene) => JSON.stringify(scenes) === JSON.stringify([scene]));
const newButton = (source, second) => ({
  source,
  press: {
    single: { signal: null, action: "toggle" },
    double: { signal: null, action: second },
    long: { signal: null, action: "off" },
  },
});
const newScene = (name, start, end, brightness, color) => ({
  name,
  start,
  end,
  scene: null,
  brightness,
  color,
});

/* Same rules as schedule.py. */
const minutes = (point, sun) => {
  if (point.type === "sunset") return sun + Number(point.offset);
  const [hours, mins] = point.at.split(":").map(Number);
  return hours * 60 + mins;
};
const interval = ({ start, end }, sun) => {
  if (sun.today === null && [start.type, end.type].includes("sunset")) return null;
  const withinDay = [sun.earliest, sun.latest].some(
    (value) => minutes(start, value) < minutes(end, value),
  );
  const first = minutes(start, sun.today ?? 0);
  const last = minutes(end, sun.today ?? 0) + (withinDay ? 0 : DAY);
  return first < last ? [first, last] : null;
};
const pieces = (scene, sun) => {
  const period = interval(scene, sun);
  if (!period) return [];
  return [-DAY, 0, DAY]
    .map((shift) => [
      Math.max(0, period[0] + shift),
      Math.min(DAY, period[1] + shift),
    ])
    .filter(([first, last]) => first < last);
};
const coverage = (scenes, sun) => {
  const count = new Array(DAY).fill(0);
  for (const scene of scenes)
    for (const [first, last] of pieces(scene, sun))
      for (let minute = first; minute < last; minute++) count[minute]++;
  return { overlap: count.some((n) => n > 1), gap: count.some((n) => !n) };
};

const STYLE = `
:host{display:block;height:100dvh;overflow:auto;container-type:inline-size;
--bg:var(--primary-background-color,#fafafa);--card:var(--card-background-color,#fff);--ink:var(--primary-text-color,#1c1c1c);
--mute:var(--secondary-text-color,#5d5d5d);--line:var(--divider-color,#dcdad6);--acc:var(--primary-color,#0277bd);
--on:var(--text-primary-color,#fff);--soft:color-mix(in srgb,var(--acc) 14%,var(--card));--bad:var(--error-color,#b3261e);
background:var(--bg);color:var(--ink);font:14px/1.5 var(--ha-font-family-body,Roboto,system-ui,sans-serif)}
*{box-sizing:border-box;min-width:0}
button,input,select{font:inherit;color:inherit}
button{cursor:pointer;min-height:44px;border:1px solid var(--line);background:var(--card);border-radius:10px;padding:8px 16px}
button:hover{border-color:var(--acc)}
button:disabled{opacity:.6;cursor:default}
:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.primary{background:var(--acc);color:var(--on);border-color:var(--acc);font-weight:500}
.app{display:grid;grid-template-columns:256px minmax(0,1fr);min-height:100%}
nav{background:var(--card);border-right:1px solid var(--line);padding:18px 12px;display:flex;flex-direction:column;gap:6px}
nav b{font-size:16px;padding:0 10px 10px}
nav button{text-align:left;border-color:transparent;background:none;width:100%}
nav small,label small{display:block;color:var(--mute);font-size:12px}
nav .current{background:var(--soft);border-color:var(--acc)}
nav .add{border-color:var(--line);text-align:center;margin-top:8px}
.bar,.expand{display:none}
.items{display:flex;flex-direction:column;gap:6px}
.item{display:flex;align-items:center;border-radius:10px}
.item>button:first-child{flex:1;overflow-wrap:anywhere}
svg{width:24px;height:24px;fill:currentColor;display:block}
main{padding:28px clamp(16px,3.5cqw,48px) 0;max-width:1060px;width:100%;display:flex;flex-direction:column}
h1{font-size:24px;line-height:1.1;margin:0 0 6px}
h2{font-size:16px;line-height:1.25;margin:28px 0 10px}
p{margin:0 0 14px;max-width:66ch}
.mute{color:var(--mute)}
.warn{color:var(--bad);font-weight:500}
.top{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:start}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:16px}
.card.off{opacity:.65}
.card h2{margin:22px 0 10px}.card .top h2{margin:0}
.day{position:relative;height:108px;background:#171a2b;border-radius:10px;margin:14px 0 4px;overflow:hidden}
.day i{position:absolute;bottom:0;border-radius:5px 5px 0 0}
.day u{position:absolute;top:0;bottom:0;border-left:2px dashed #ffb27a;color:#ffd3b0;font-size:12px;text-decoration:none;padding:4px 6px;white-space:nowrap}
.day u.late{transform:translateX(-100%);border-left:0;border-right:2px dashed #ffb27a}
.hours{display:flex;justify-content:space-between;font-size:12px;color:var(--mute)}
.list{margin-top:18px;font-size:12px}
.list .card{padding:12px 14px;margin-bottom:12px}
.list h2{font-size:14px}.list p{margin:6px 0 0}.list ul{margin:6px 0 0}.list li{margin-bottom:2px}
.list .top{flex-wrap:nowrap;align-items:center}.list .top>.row,.actions{display:flex;justify-content:flex-end;gap:6px}
.list .name{display:flex;gap:4px;align-items:center;flex:1;overflow-wrap:anywhere}
.list button{min-height:36px;padding:4px 12px}
.list .day{height:64px;margin:10px 0 4px}.list .day u,.list .hours{font-size:11px}
.grip{flex:none;width:36px;padding:0;border-color:transparent;background:none;color:var(--mute);cursor:grab;touch-action:none;display:grid;place-items:center}
.grip svg{width:20px;height:20px}
.list .grip{margin-left:-8px}nav .grip{width:36px}
.sorting{user-select:none;-webkit-user-select:none}
.sorting .more,.sorting .state{display:none}
nav .dragged{background:var(--card)}
.sorting .dragged{position:relative;z-index:3;opacity:1;border-color:var(--acc);box-shadow:0 8px 24px #0003}
.sorting .dragged .grip{cursor:grabbing}
.steps{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:18px 0 6px}
.steps button{text-align:left;background:none;border-width:0 0 4px;border-radius:0;padding:6px 2px;color:var(--mute)}
.steps .current{border-color:var(--acc);color:var(--ink);font-weight:500}.steps .done{border-color:var(--acc)}
.picker{position:relative}
.picker input[type=search]{width:100%;padding-left:44px;background:var(--card) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23808080' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='10.5' cy='10.5' r='6.5'/%3E%3Cpath d='M15.5 15.5L21 21'/%3E%3C/svg%3E") 12px 50%/20px no-repeat}
.options{position:absolute;z-index:5;left:0;right:0;top:calc(100% + 4px);max-height:min(340px,50dvh);overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px #0003;padding:4px}
.options:empty{display:none}
.options div{display:flex;gap:4px 12px;justify-content:space-between;align-items:center;min-height:44px;padding:6px 12px;border-radius:8px;cursor:pointer;overflow-wrap:anywhere}
.options div small{color:var(--mute);font-size:12px;text-align:right;flex:none;max-width:50%}
.options div:hover,.options .active{background:var(--soft)}
.options p{margin:0;padding:10px 12px;color:var(--mute)}
.chosen{list-style:none;padding:0;margin:10px 0 0;display:grid;gap:8px}
.chosen li{margin:0;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:4px 4px 4px 14px;display:flex;gap:10px;align-items:center;justify-content:space-between;min-height:52px}
.chosen li>span{overflow-wrap:anywhere}
.chosen small{display:block;color:var(--mute);font-size:12px}
.chosen li button,.icon{border-color:transparent;background:none;width:44px;padding:0;font-size:22px;line-height:1;flex:none}
.empty{border:1px dashed var(--line);border-radius:10px;padding:14px;margin:10px 0 0;color:var(--mute);max-width:none}
.scene{display:flex;gap:14px;align-items:center;width:100%;text-align:left}
.scene i{width:32px;height:32px;border-radius:50%;border:1px solid #8a8a8a;flex:none}
.scene span{flex:1}.scene small{display:block;color:var(--mute);font-size:12px}
summary{cursor:pointer;min-height:44px;display:flex;align-items:center;color:var(--acc)}
.choice{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:10px}
.choice label{display:flex;gap:12px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-height:56px;cursor:pointer}
.choice label:has(input:checked){border-color:var(--acc);background:var(--soft)}
input[type=checkbox],input[type=radio]{width:20px;height:20px;accent-color:var(--acc);flex:none;margin:0}
.field{display:block;font-size:12px;color:var(--mute)}
.field input,.field select{display:block;margin-top:4px;width:100%;color:var(--ink)}
input[type=text],input[type=number],input[type=time],input[type=search],select{min-height:44px;border:1px solid var(--line);border-radius:10px;background:var(--card);padding:8px 12px;font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;align-items:end}
.look{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:12px;align-items:end;margin-top:14px}
.times{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:12px 24px;margin:12px 0}
.switch{display:flex;gap:12px;align-items:center;min-height:44px;cursor:pointer;font-weight:500}
.switch input{appearance:none;width:46px;height:26px;border-radius:13px;background:#7d7d7d;position:relative}
.switch input::after{content:"";position:absolute;width:20px;height:20px;border-radius:50%;background:#fff;top:3px;left:3px;transition:left .15s}
.switch input:checked{background:var(--acc)}.switch input:checked::after{left:23px}
.colors{display:flex;flex-wrap:wrap;gap:4px 5px;padding:4px 0}
.colors button{width:44px;padding:0;border-radius:50%;border-color:#8a8a8a}
.colors .current{outline:3px solid var(--acc);outline-offset:2px}
.colors input{width:44px;height:44px;padding:2px;border:1px solid var(--line);border-radius:10px;background:none}
input[type=range]{accent-color:var(--acc);height:44px;padding:0}
.footer{position:sticky;bottom:0;margin-top:auto;background:var(--bg);border-top:1px solid var(--line);padding:12px 0;display:flex;gap:10px;justify-content:space-between}
ul{padding-left:20px;margin:8px 0}li{margin-bottom:6px}
#toast{position:fixed;bottom:84px;left:50%;transform:translateX(-50%);background:var(--ink);color:var(--bg);border-radius:10px;padding:6px 8px 6px 18px;display:flex;gap:12px;align-items:center;min-height:44px;z-index:9}
#toast:empty{display:none}
#toast button{background:none;color:inherit;border:0;text-decoration:underline}
@container (max-width:800px){
.app{grid-template-columns:minmax(0,1fr);grid-template-rows:auto 1fr}
nav,.wide{display:none}
.bar{display:flex;align-items:center;gap:4px;position:sticky;top:0;z-index:4;min-height:56px;padding:6px 8px;background:var(--card);border-bottom:1px solid var(--line)}
.bar b{flex:1;font-size:18px;padding:0 8px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar .icon{display:grid;place-items:center}
main{padding-top:12px}[data-id]{scroll-margin-top:68px}
.steps{margin-top:14px}.steps button{font-size:12px}
.footer button{flex:1;min-height:48px}.footer{padding-bottom:calc(12px + env(safe-area-inset-bottom,0px))}
/* A card is one row that opens on a tap. */
.list{margin-top:0}.list .card{padding:8px 10px;margin-bottom:8px}
.list .top{flex-wrap:wrap;gap:4px 8px}.list .top>.row{display:contents}
.list .name{min-height:44px;cursor:pointer}
.list .expand{display:grid;place-items:center;width:44px;min-height:44px;margin-right:-6px;color:var(--mute);transition:transform .15s}
.open .expand{transform:rotate(180deg)}
.list .state p{margin:2px 0 4px}
.actions{order:1;width:100%}.actions button{flex:1}
.card:not(.open) .more,.card:not(.open) .actions,.sorting .actions,.sorting .expand,.sorting .switch{display:none}}
@media(pointer:coarse){.list button{min-height:44px}.grip,nav .grip{width:44px}}
/* Below 16 px an iPhone zooms the page when a field gets focus. */
@supports(-webkit-touch-callout:none){input[type=text],input[type=number],input[type=time],input[type=search],select{font-size:16px!important}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}`;

const timeText = (iso) =>
  new Date(iso).toLocaleString("cs", {
    ...(new Date(iso).toDateString() === new Date().toDateString() ? {} : { day: "numeric", month: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
  });
/* A motion sensor that is on for this long has probably stopped reporting. */
const STUCK = 30 * 60 * 1000;

class AutomationPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.data = null;
    this.draft = null;
    this.saved = "";
    this.step = 0;
    this.active = 0;
    this.openScene = 0;
    this.copying = false;
    // Cards that are open on a narrow screen.
    this.expanded = new Set();
    this.failure = "";
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div class="app"><header class="bar"></header><nav aria-label="Automatizace"></nav><main></main></div><div id="toast" role="status"></div>`;
    this.shadowRoot.addEventListener("click", (event) => this.onClick(event));
    this.shadowRoot.addEventListener("input", (event) => this.onInput(event));
    this.shadowRoot.addEventListener("change", (event) => this.onChange(event));
    this.shadowRoot.addEventListener("keydown", (event) => this.onKey(event));
    this.shadowRoot.addEventListener("focusin", ({ target }) => {
      if (target.dataset.picker && !this.quiet) this.showOptions(target.dataset.picker);
    });
    this.shadowRoot.addEventListener("focusout", ({ target }) => {
      if (target.dataset.picker) this.hideOptions(target.dataset.picker);
    });
    this.shadowRoot.addEventListener("pointerdown", (event) => this.grab(event));
    // Keep the search field focused while an option is clicked.
    this.shadowRoot.addEventListener("mousedown", (event) => {
      if (event.target.closest(".options")) event.preventDefault();
    });
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this.load();
    else this.showLux();
  }

  connectedCallback() {
    this.poll = setInterval(() => this.refreshStatus(), 5000);
  }

  disconnectedCallback() {
    clearInterval(this.poll);
  }

  async refreshStatus() {
    if (!this.data || this.draft || document.hidden) return;
    try {
      const status = await this.call("status");
      if (!this.data) return;
      this.data.status = status;
    } catch {
      return; // Home Assistant is restarting; the next round tries again.
    }
    this.data.automations.forEach((automation, index) => {
      const target = this.byId(`status-${index}`);
      const html = this.statusLines(automation);
      if (target && target.innerHTML !== html) target.innerHTML = html;
    });
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this.$(".menu")?.classList.toggle("wide", !narrow);
  }

  $(selector) {
    return this.shadowRoot.querySelector(selector);
  }

  byId(id) {
    return this.shadowRoot.getElementById(id);
  }

  call(command, data) {
    return this._hass.callWS({ type: `lighting_automation/${command}`, ...data });
  }

  async load() {
    try {
      this.data = await this.call("get");
      this.failure = "";
    } catch (error) {
      this.failure = this.explain(error);
    }
    this.render();
  }

  explain(error) {
    return SERVER_ERRORS[error?.code] ?? `Nepovedlo se to: ${error?.message ?? error}`;
  }

  /* Rendering */

  render() {
    const focused = this.shadowRoot.activeElement?.id;
    const main = this.$("main");
    this.renderBar();
    if (!this.data) {
      main.innerHTML = this.failure
        ? `<h1>Automatizace</h1><p class="warn">${esc(this.failure)}</p><div><button data-do="reload">Zkusit znovu</button></div>`
        : "<p>Načítám…</p>";
      return;
    }
    this.renderNav();
    main.innerHTML = this.draft ? this.editor() : this.overview();
    this.showLux();
    if (focused) this.byId(focused)?.focus({ preventScroll: true });
  }

  /* Takes the place of the side list on a narrow screen. */
  renderBar() {
    const icon = (action, label, path, extra = "") =>
      `<button class="icon ${extra}" data-do="${action}" aria-label="${label}"><svg viewBox="0 0 24 24"><path d="${path}"/></svg></button>`;
    this.$(".bar").innerHTML = this.draft
      ? `${icon("overview", "Zpět na přehled", "M20 11H7.8l5.6-5.6L12 4l-8 8 8 8 1.4-1.4L7.8 13H20z")}<b>${this.draft.id ? "Upravit" : "Nová automatizace"}</b>${this.draft.id ? '<button class="primary" data-do="save">Uložit</button>' : ""}`
      : `${icon("menu", "Hlavní menu", "M3 6h18v2H3zm0 5h18v2H3zm0 5h18v2H3z", `menu ${this._narrow ? "" : "wide"}`)}<b>Automatizace</b>${this.data ? '<button class="primary" data-do="add">Přidat</button>' : ""}`;
  }

  renderNav() {
    const item = (action, index, name, note, current) =>
      `<button data-do="${action}" data-index="${index}" class="${current ? "current" : ""}">${esc(name)}<small>${note}</small></button>`;
    this.$("nav").innerHTML =
      "<b>Automatizace</b>" +
      item("overview", 0, "Přehled", "Všechny automatizace", !this.draft) +
      `<div class="items">${this.data.automations
        .map(
          ({ id, name, enabled }, index) =>
            `<div class="item" data-id="${esc(id)}">${item("edit", index, name, enabled ? "Zapnuto" : "Vypnuto", this.draft?.id === id)}${this.grip("nav", index)}</div>`,
        )
        .join("")}</div>` +
      '<button class="add" data-do="add">Přidat automatizaci</button>';
  }

  overview() {
    const cards = this.data.automations.map(
      (automation, index) => `<section class="card ${automation.enabled ? "" : "off"} ${this.expanded.has(automation.id) ? "open" : ""}" data-id="${esc(automation.id)}">
<div class="top"><div class="name">${this.grip("card", index)}<div><h2>${esc(automation.name)}</h2><span class="mute">${esc(automation.devices.map((id) => this.nameOf("devices", id)).join(", "))}</span></div></div>
<div class="row"><label class="switch"><input type="checkbox" id="enabled-${index}" data-enable="${index}" ${automation.enabled ? "checked" : ""} aria-label="${esc(automation.name)} zapnuto"></label>
<button class="icon expand" data-do="expand" aria-expanded="${this.expanded.has(automation.id)}" aria-label="Podrobnosti: ${esc(automation.name)}"><svg viewBox="0 0 24 24"><path d="M7.4 8.6L12 13.2l4.6-4.6L18 10l-6 6-6-6z"/></svg></button>
<div class="actions"><button data-do="edit" data-index="${index}">Upravit</button><button data-do="duplicate" data-index="${index}">Duplikovat</button><button data-do="delete" data-index="${index}">Smazat</button></div></div></div>
<div class="state">${this.data.errors[automation.id] ? '<p class="warn">Tlačítko se nepodařilo připojit. Odeber ho v kroku Spouštěč a přidej znovu.</p>' : ""}
<div id="status-${index}">${this.statusLines(automation)}</div></div><div class="more">${this.dayChart(automation)}${this.summary(automation)}</div></section>`,
    );
    return `<div class="top wide"><h1>Automatizace</h1><button class="primary" data-do="add">Přidat automatizaci</button></div>
<div class="list">${cards.join("") || "<p>Zatím tu nic není. Začni tlačítkem Přidat automatizaci.</p>"}</div>`;
  }

  /* Open or close a card on a narrow screen. */
  expand(card) {
    const button = card.querySelector(".expand");
    if (!button.offsetParent) return;
    const open = card.classList.toggle("open");
    button.setAttribute("aria-expanded", open);
    if (open) this.expanded.add(card.dataset.id);
    else this.expanded.delete(card.dataset.id);
  }

  /* Order of the automations */

  /* The handle of an automation in one of the two lists, "card" or "nav". */
  grip(list, index) {
    const { automations } = this.data;
    if (automations.length < 2) return "";
    return `<button class="grip" id="${list}-grip-${index}" data-grip="${index}" title="Přetáhni na nové místo" aria-label="Přesunout ${esc(automations[index].name)}, šipkou nahoru nebo dolů"><svg viewBox="0 0 24 24"><path d="M8 5h3v3H8zm5 0h3v3h-3zM8 10.5h3v3H8zm5 0h3v3h-3zM8 16h3v3H8zm5 0h3v3h-3z"/></svg></button>`;
  }

  /* Drag an automation by its grip. Cards shrink to their headers meanwhile. */
  grab(event) {
    const grip = event.target.closest?.("[data-grip]");
    if (!grip || event.button || this.dragging) return;
    const card = grip.closest("[data-id]");
    const list = card.parentElement;
    const offset = event.clientY - card.getBoundingClientRect().top;
    const startY = event.clientY;
    let pointer = startY;
    let moving = false;
    let frame = 0;
    this.dragging = true;
    grip.setPointerCapture(event.pointerId);

    const place = () => {
      const middle = (element) => {
        const { top, height } = element.getBoundingClientRect();
        return top + height / 2;
      };
      // The neighbours move, because moving the card would end the capture.
      let other;
      while ((other = card.nextElementSibling) && pointer > middle(other)) list.insertBefore(other, card);
      while ((other = card.previousElementSibling) && pointer < middle(other)) card.after(other);
      card.style.transform = "";
      card.style.transform = `translateY(${pointer - offset - card.getBoundingClientRect().top}px)`;
    };
    const follow = () => {
      const { top, bottom } = this.getBoundingClientRect();
      const speed = pointer < top + 90 ? -10 : pointer > bottom - 60 ? 10 : 0;
      if (speed) this.scrollBy(0, speed);
      place();
      frame = requestAnimationFrame(follow);
    };
    const move = ({ clientY }) => {
      pointer = clientY;
      if (moving || Math.abs(pointer - startY) < 5) return;
      moving = true;
      list.classList.add("sorting");
      card.classList.add("dragged");
      // Keep the card under the pointer although those above it shrank.
      this.scrollBy(0, card.getBoundingClientRect().top + offset - pointer);
      follow();
    };
    const finish = (keep) => {
      cancelAnimationFrame(frame);
      for (const [name, listener] of listeners) grip.removeEventListener(name, listener);
      window.removeEventListener("keydown", escape, true);
      this.dragging = false;
      if (!moving) return;
      const order = [...list.children].map(({ dataset }) => dataset.id);
      if (keep) this.reorder(order, card.dataset.id, grip.id);
      else this.render();
    };
    const escape = (key) => {
      if (key.key !== "Escape") return;
      key.preventDefault();
      finish(false);
    };
    const listeners = [
      ["pointermove", move],
      ["pointerup", () => finish(true)],
      ["pointercancel", () => finish(false)],
      ["lostpointercapture", () => finish(false)],
    ];
    for (const [name, listener] of listeners) grip.addEventListener(name, listener);
    window.addEventListener("keydown", escape, true);
  }

  /* Show and store a new order. The grip that moved an automation keeps focus. */
  async reorder(order, moved, grip) {
    const before = this.data.automations.map(({ id }) => id);
    const changed = order.some((id, index) => id !== before[index]);
    if (changed) this.data.automations.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    this.render();
    const index = order.indexOf(moved);
    const target = this.byId(grip.replace(/\d+$/, index));
    target?.focus({ preventScroll: true });
    target?.closest("[data-id]").scrollIntoView({ block: "nearest" });
    if (!changed) return;
    try {
      await this.call("reorder", { order });
      this.toast(`${this.data.automations[index].name}: ${index + 1}. z ${order.length}`, () => this.reorder(before, moved, grip));
    } catch (error) {
      await this.load();
      this.toast(this.explain(error));
    }
  }

  /* What the automation did last, or why it did nothing. */
  statusLines(automation) {
    const { devices, enabled, id, motion } = automation;
    const status = this.data.status[id];
    if (!enabled || !status) return "";
    const lines = motion.sensors.flatMap((sensor) => {
      const state = this._hass.states[sensor];
      const name = this.nameOf("motion", sensor);
      if (!state || state.state === "unavailable") return [["warn", `${name} není dostupný.`]];
      if (state.state !== "on" || Date.now() - new Date(state.last_changed) < STUCK) return [];
      return [
        [
          "warn",
          `${name} hlásí pohyb bez přestávky od ${timeText(state.last_changed)}. Dokud neohlásí klid, další pohyb nic nezapne. Zkontroluj baterii a spojení senzoru.`,
        ],
      ];
    });
    for (const device of devices) {
      const state = this._hass.states[device];
      if (!state || state.state === "unavailable") lines.push(["warn", `Zařízení ${this.nameOf("devices", device)} není dostupné.`]);
    }
    const { last, since } = status;
    if (!last) lines.push(["mute", `Spuštěno ${timeText(since)}, od té doby ${motion.sensors.length ? "žádný nový pohyb" : "žádný stisk"}.`]);
    else {
      const { lux } = motion;
      const text = {
        on: "pohyb, zapnuto.",
        already_on: "pohyb, už bylo zapnuto.",
        lux: `pohyb, nezapnuto. Osvětlení ${Number(last.value)} lx je mimo ${lux.min} až ${lux.max} lx.`,
        no_scene: `pohyb, nezapnuto. Na tuto dobu není nastavený ${plainOnly({ devices }) ? "žádný čas" : "čas žádné scény"}.`,
        waiting: "pohyb, nezapnuto. Čeká se na pohyb u všech senzorů.",
        unavailable: "pohyb, nezapnuto. Zařízení není dostupné.",
        failed: `příkaz se nepovedl: ${last.value}`,
        button: "stisk tlačítka.",
      }[last.result];
      lines.push([["on", "already_on", "button"].includes(last.result) ? "mute" : "warn", `Naposledy ${timeText(last.at)}: ${text}`]);
    }
    return lines.map(([kind, text]) => `<p class="${kind}">${esc(text)}</p>`).join("");
  }

  editor() {
    const last = this.step === STEPS.length - 1;
    const body = [this.stepDevices, this.stepTrigger, this.stepScenes, this.stepOff];
    return `<label class="field">Název automatizace<input type="text" id="name" data-path="name" maxlength="100" placeholder="Například Předsíň" value="${esc(this.draft.name)}" style="font-size:17px;font-weight:700;max-width:480px"></label>
<div class="steps">${STEPS.map((name, index) => `<button data-do="step" data-index="${index}" class="${index === this.step ? "current" : index < this.step ? "done" : ""}" ${index === this.step ? 'aria-current="step"' : ""}>${index + 1}. ${index === 2 && plainOnly(this.draft) ? "Časy" : name}</button>`).join("")}</div>
<div>${body[this.step].call(this)}</div><p class="warn" id="error" role="alert"></p>
<div class="footer">${this.step ? `<button data-do="step" data-index="${this.step - 1}">Zpět</button>` : '<button data-do="overview">Zrušit</button>'}
<button class="primary" data-do="${last ? "save" : "next"}">${last ? "Uložit" : "Pokračovat"}</button></div>`;
  }

  stepDevices() {
    return `<h2>Co se má ovládat?</h2><p class="mute">Přidej světla, zásuvky a vypínače. Všechno se zapne a vypne společně.</p>
${this.picker("devices", "Hledat zařízení nebo místnost")}
${this.chosen("devices", this.draft.devices, "Zatím žádné zařízení. Najdi ho podle názvu nebo místnosti.", (device) => [KINDS[device.kind], device.prepares && "barvu umí přijmout zhasnuté"].filter(Boolean).join(" · "))}`;
  }

  stepTrigger() {
    const { motion, buttons } = this.draft;
    const none = !motion.sensors.length && !buttons.length;
    return `<h2>Co automatizaci spustí?</h2><p class="mute">Přidej senzory pohybu, tlačítka, nebo obojí.</p>
${this.picker("triggers", "Hledat senzor, tlačítko nebo místnost")}
${none ? '<p class="empty">Zatím žádný spouštěč. Najdi ho podle názvu nebo místnosti.</p>' : ""}
${motion.sensors.length ? this.motionFields(motion) : ""}${buttons.length ? this.buttonFields(buttons) : ""}
<details><summary>Nenašel jsi tlačítko?</summary><p class="mute">Zigbee2MQTT ho ohlásí až po prvním použití. Zmáčkni ho jednou krátce, dvojitě i dlouze a potom načti seznam znovu.</p><button data-do="refresh">Načíst seznam znovu</button></details>`;
  }

  motionFields(motion) {
    const many = `<h2>Zapnout, když pohyb zaznamená</h2>${this.choice("motion.on_mode", motion.on_mode, [
      ["any", "Kterýkoliv senzor", "Stačí jeden"],
      ["all", "Všechny senzory", "Musí hlásit pohyb současně"],
    ])}<h2>Vypnout, když je bez pohybu</h2>${this.choice("motion.off_mode", motion.off_mode, [
      ["all", "Všechny senzory", "Nikde už není pohyb"],
      ["any", "Kterýkoliv senzor", "Stačí jeden bez pohybu"],
    ])}`;
    return `<div class="card" style="margin-top:16px"><div class="top"><h2>Senzory pohybu</h2></div>${this.chosen("motion", motion.sensors)}
${motion.sensors.length > 1 ? many : ""}${this.luxFields(motion.lux)}</div>`;
  }

  luxFields(lux) {
    if (!this.data.lux.length && !lux.enabled) return "";
    return `<div style="margin-top:14px">${this.toggle("motion.lux.enabled", lux.enabled, "Jen při určitém osvětlení")}</div>
${
  lux.enabled
    ? `${lux.sensor ? this.chosen("lux", [lux.sensor]) : this.picker("lux", "Hledat senzor osvětlení")}
<div class="grid" style="margin-top:12px">${this.number("motion.lux.min", lux.min, "Od (lx)", 'min="0"')}${this.number("motion.lux.max", lux.max, "Do (lx)", 'min="0"')}</div><p id="lux" style="margin:10px 0 0"></p>`
    : ""
}`;
  }

  buttonFields(buttons) {
    const actions = ACTIONS.filter(([action]) => action !== "next" || !plainOnly(this.draft));
    const cards = buttons.map((button, index) => {
      const known = this.data.buttons.find((item) => item.id === button.source);
      const signals = [["", "Nepoužívat"], ...(known?.signals ?? []).map(({ key, name }) => [key, name])];
      const path = `buttons.${index}.press`;
      const matched = PRESSES.some(([key]) => button.press[key].signal);
      const signal = ([key, label]) => {
        const value = button.press[key].signal;
        const options =
          value && !signals.some(([id]) => id === value) ? [...signals, [value, "Nenalezený stisk"]] : signals;
        return this.select(`${path}.${key}.signal`, value ?? "", options, label);
      };
      return `<div class="card" style="margin-top:16px"><div class="top"><div><h2>${esc(known?.name ?? "Nenalezené tlačítko")}</h2><span class="mute">${esc(["Tlačítko", known?.area].filter(Boolean).join(" · "))}</span></div>
<button class="icon" data-do="remove-button" data-index="${index}" aria-label="Odebrat ${esc(known?.name ?? "tlačítko")}">×</button></div>
<div class="grid" style="margin-top:12px">${PRESSES.filter(([key]) => button.press[key].signal)
        .map(([key, label]) => this.select(`${path}.${key}.action`, button.press[key].action, actions, label))
        .join("")}</div>
${known?.signals.length ? "" : '<p class="warn">Tlačítko zatím nehlásí žádný stisk. Zmáčkni ho, načti seznam znovu a přiřaď stisky.</p>'}
<details ${matched ? "" : "open"}><summary>Přiřazení stisků</summary><p class="mute">Který signál tlačítka znamená který stisk.</p><div class="grid">${PRESSES.map(signal).join("")}</div></details></div>`;
    });
    if (plainOnly(this.draft))
      return `${cards.join("")}<p class="mute">Tlačítko funguje kdykoliv, i mimo časy v dalším kroku.</p>`;
    return `${cards.join("")}<div class="card"><div class="top"><h2>Světlo mimo nastavené scény</h2></div><p class="mute">Použije se, když stiskneš tlačítko v době bez scény.</p>${this.colors("button_look", this.draft.button_look)}</div>`;
  }

  stepScenes() {
    const scenes = this.draft.scenes.map((scene, index) =>
      index === this.openScene ? this.sceneFields(scene, index) : this.sceneRow(scene, index),
    );
    if (plainOnly(this.draft) && !this.draft.motion.sensors.length)
      return '<h2>Kdy má tlačítko fungovat?</h2><p>Funguje kdykoliv, tady není co nastavovat. Časy se nastavují jen pro senzory pohybu.</p>';
    if (plainOnly(this.draft))
      return `<h2>Kdy má pohyb zapínat?</h2><div id="day">${this.dayWithNotes()}</div><div style="margin-top:16px">${scenes.join("")}</div>
${this.sceneActions("Přidat čas", "Zkopírovat časy z jiné automatizace")}`;
    const mixed = !this.draft.devices.every(isLight);
    return `<h2>Jak má světlo svítit během dne?</h2>${mixed ? '<p class="mute">Jas a barva platí jen pro světla. Zásuvky a vypínače se ve stejnou dobu jen zapnou.</p>' : ""}<div id="day">${this.dayWithNotes()}</div><div style="margin-top:16px">${scenes.join("")}</div>
${this.sceneActions("Přidat scénu", "Zkopírovat scény z jiné automatizace")}<div style="max-width:300px;margin:20px 0">${this.number("fade", this.draft.fade, "Plynulý přechod mezi scénami (s)", 'min="0" max="600"')}</div>`;
  }

  sceneActions(add, copyLabel) {
    const others = this.data.automations.some(({ id }) => id !== this.draft.id);
    return `<div class="row"><button data-do="add-scene">${add}</button>${others ? `<button data-do="copy-scenes" aria-expanded="${this.copying}">${copyLabel}</button>` : ""}</div>
${others && this.copying ? `<div style="margin-top:12px">${this.picker("copy", "Hledat automatizaci")}</div>` : ""}`;
  }

  /* Add independent copies; only the untouched first scene is replaced. */
  copyScenes({ name, scenes }) {
    const { draft } = this;
    const before = draft.scenes;
    draft.scenes = [...(untouched(draft) ? [] : before), ...copy(scenes)];
    this.settle(draft);
    this.copying = false;
    this.openScene = -1;
    const clash = coverage(draft.scenes, this.data.sunset).overlap;
    this.toast(`Zkopírováno z automatizace ${name}.${clash ? " Odeber scény, které se překrývají." : ""}`, () => {
      if (this.draft !== draft) return;
      draft.scenes = before;
      this.openScene = 0;
      this.render();
    });
  }

  sceneRow(scene, index) {
    const simple = plainOnly(this.draft);
    const ready = scene.scene !== null;
    const look = ready ? this.nameOf("scenes", scene.scene) || "scéna není vybraná" : `jas ${scene.brightness} %`;
    return `<button class="card scene" data-do="open-scene" data-index="${index}" aria-expanded="false">${simple ? "" : `<i style="background:${ready ? "linear-gradient(135deg,#ffd9a0 50%,#ffb066 50%)" : css(scene.color)}"></i>`}<span>${esc(scene.name)}<small>${esc(simple ? rangeText(scene) : `${rangeText(scene)}, ${look}`)}</small></span>Upravit</button>`;
  }

  sceneFields(scene, index) {
    const path = `scenes.${index}`;
    const simple = plainOnly(this.draft);
    const ready = scene.scene !== null;
    const look = !ready
      ? this.colors(path, scene)
      : `<div style="margin-top:12px">${scene.scene ? this.chosen(path, [scene.scene]) : this.picker(path, "Hledat scénu")}</div><p class="mute" style="margin:10px 0 0">U hotové scény může po rozsvícení krátce probliknout předchozí barva.</p>`;
    return `<div class="card"><div class="top"><label class="field" style="flex:1 1 200px">${simple ? "Název" : "Název scény"}<input type="text" id="${path}.name" data-path="${path}.name" maxlength="100" value="${esc(scene.name)}"></label><button data-do="remove-scene" data-index="${index}">Odebrat</button></div>
<div class="times">${this.point(`${path}.start`, scene.start, "Od")}${this.point(`${path}.end`, scene.end, "Do")}</div>
${
  simple
    ? ""
    : this.choice(`${path}.ready`, ready ? "yes" : "no", [
        ["no", "Vlastní barva a jas", "Naklikáš tady"],
        ["yes", "Hotová scéna", "Z Home Assistantu"],
      ]) + look
}</div>`;
  }

  stepOff() {
    const motion = this.draft.motion.sensors.length > 0;
    return `<h2>Kdy se má vypnout?</h2><div class="card"><div style="max-width:300px">${this.number("delay", this.draft.delay, motion ? "Prodleva bez pohybu (min)" : "Doba zapnutí (min)", 'min="0" max="1440" step="0.5"')}</div>
<div style="margin-top:12px">${this.toggle("off_manual", this.draft.off_manual, motion ? "Vypínat i to, co zapneš ručně nebo tlačítkem" : "Vypínat samo po této době")}</div></div>
<h2>Shrnutí</h2><div id="summary">${this.summary(this.draft)}</div>${this.dayChart(this.draft)}`;
  }

  /* Building blocks */

  nameOf(kind, id) {
    return this.data[kind].find((item) => item.id === id)?.name ?? id;
  }

  /* What a search field offers and what choosing an item does. */
  source(name) {
    const { devices, motion } = this.draft;
    if (name === "devices")
      return {
        items: this.data.devices
          .filter((item) => !devices.includes(item.id))
          .map((item) => ({ ...item, kind: KINDS[item.kind] })),
        add: (item) => devices.push(item.id),
      };
    if (name === "triggers") {
      const kind = (items, label) => items.map((item) => ({ ...item, kind: label }));
      return {
        items: [
          ...kind(
            this.data.motion.filter((item) => !motion.sensors.includes(item.id)),
            "Pohyb",
          ),
          ...kind(this.data.buttons, "Tlačítko"),
        ],
        add: (item) => {
          if (item.kind === "Pohyb") motion.sensors.push(item.id);
          else this.addButton(item);
        },
      };
    }
    if (name === "copy")
      return {
        items: this.data.automations
          .filter(({ id }) => id !== this.draft.id)
          .map((item) => ({ ...item, area: item.scenes.map((scene) => scene.name).join(", ") })),
        add: (item) => this.copyScenes(item),
      };
    if (name === "lux") {
      const owners = this.data.motion
        .filter((item) => motion.sensors.includes(item.id))
        .map((item) => item.device);
      const near = (item) => (item.device && owners.includes(item.device) ? 0 : 1);
      return {
        items: [...this.data.lux].sort((a, b) => near(a) - near(b)),
        add: (item) => (motion.lux.sensor = item.id),
      };
    }
    return {
      items: this.data.scenes,
      add: (item) => this.assign(`${name}.scene`, item.id),
    };
  }

  search(name) {
    const words = plain(this.byId(`find-${name}`).value).split(/\s+/).filter(Boolean);
    return this.source(name).items.filter((item) => {
      const text = plain(`${item.name} ${item.area ?? ""} ${item.kind ?? ""} ${item.id}`);
      return words.every((word) => text.includes(word));
    });
  }

  picker(name, label) {
    return `<div class="picker"><input type="search" id="find-${name}" data-picker="${name}" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-controls="options-${name}" aria-label="${label}" placeholder="${label}" autocomplete="off"><div class="options" id="options-${name}" role="listbox" aria-label="${label}"></div></div>`;
  }

  showOptions(name, active = 0) {
    const found = this.search(name);
    const shown = found.slice(0, LIMIT);
    this.active = Math.max(0, Math.min(active, shown.length - 1));
    const input = this.byId(`find-${name}`);
    const list = this.byId(`options-${name}`);
    const rest =
      found.length > LIMIT ? `<p>Zobrazeno prvních ${LIMIT} z ${found.length}. Upřesni hledání.</p>` : "";
    const nothing = input.value ? "Nic neodpovídá. Zkus jiný název nebo místnost." : "Není z čeho vybírat.";
    list.innerHTML = shown.length
      ? shown
          .map(
            (item, index) =>
              `<div role="option" id="option-${name}-${index}" data-do="pick" data-name="${name}" data-id="${esc(item.id)}" aria-selected="${index === this.active}" class="${index === this.active ? "active" : ""}"><span>${esc(item.name)}</span><small>${esc([item.kind, item.area].filter(Boolean).join(" · "))}</small></div>`,
          )
          .join("") + rest
      : `<p>${nothing}</p>`;
    input.setAttribute("aria-expanded", "true");
    if (shown.length) input.setAttribute("aria-activedescendant", `option-${name}-${this.active}`);
    else input.removeAttribute("aria-activedescendant");
    list.querySelector(".active")?.scrollIntoView({ block: "nearest" });
  }

  hideOptions(name) {
    const list = this.byId(`options-${name}`);
    if (!list) return;
    list.innerHTML = "";
    this.byId(`find-${name}`).setAttribute("aria-expanded", "false");
  }

  choose(name, id) {
    const { items, add } = this.source(name);
    add(items.find((item) => item.id === id));
    // The field stays focused and empty, but closed so the added item shows.
    this.quiet = true;
    this.render();
    this.quiet = false;
  }

  chosen(name, ids, empty = "", note = () => "") {
    if (!ids.length) return empty ? `<p class="empty">${empty}</p>` : "";
    const kind = name.startsWith("scenes.") ? "scenes" : name;
    return `<ul class="chosen">${ids
      .map((id) => {
        const item = this.data[kind].find((known) => known.id === id) ?? { name: id, area: "Nenalezeno" };
        const small = [item.area, note(item)].filter(Boolean).join(" · ");
        return `<li><span>${esc(item.name)}<small>${esc(small)}</small></span><button data-do="unpick" data-name="${name}" data-id="${esc(id)}" aria-label="Odebrat ${esc(item.name)}">×</button></li>`;
      })
      .join("")}</ul>`;
  }

  unpick(name, id) {
    const { devices, motion } = this.draft;
    if (name === "devices") devices.splice(devices.indexOf(id), 1);
    else if (name === "motion") {
      motion.sensors.splice(motion.sensors.indexOf(id), 1);
      if (!motion.sensors.length) motion.lux.enabled = false;
    } else if (name === "lux") motion.lux.sensor = null;
    else this.assign(`${name}.scene`, "");
    this.render();
  }

  /* A remote with more keys can be added repeatedly; each time it takes the
     signals that are still free. */
  addButton(item) {
    const button = newButton(item.id, plainOnly(this.draft) ? "none" : "next");
    const taken = this.draft.buttons
      .filter(({ source }) => source === item.id)
      .flatMap(({ press }) => Object.values(press).map(({ signal }) => signal));
    const free = item.signals.filter(({ key, name }) => !taken.includes(key) && !/release/i.test(name));
    for (const [key, , pattern] of PRESSES)
      button.press[key].signal = free.find(({ name }) => pattern.test(name))?.key ?? null;
    this.draft.buttons.push(button);
  }

  toggle(path, value, label) {
    return `<label class="switch"><input type="checkbox" id="${path}" data-path="${path}" ${value ? "checked" : ""}>${label}</label>`;
  }

  choice(path, value, options) {
    return `<div class="choice">${options.map(([key, label, note]) => `<label><input type="radio" name="${path}" id="${path}-${key}" data-path="${path}" value="${key}" ${value === key ? "checked" : ""}><span>${label}<small>${note}</small></span></label>`).join("")}</div>`;
  }

  select(path, value, options, label) {
    return `<label class="field">${label}<select id="${path}" data-path="${path}">${options.map(([key, name]) => `<option value="${esc(key)}" ${key === value ? "selected" : ""}>${esc(name)}</option>`).join("")}</select></label>`;
  }

  number(path, value, label, attributes = "") {
    return `<label class="field">${label}<input type="number" id="${path}" data-path="${path}" value="${esc(value)}" ${attributes}></label>`;
  }

  point(path, point, label) {
    return `<div class="grid">${this.select(
      `${path}.type`,
      point.type,
      [
        ["time", "Pevný čas"],
        ["sunset", "Západ slunce"],
      ],
      label,
    )}${
      point.type === "time"
        ? `<label class="field">Čas<input type="time" id="${path}.at" data-path="${path}.at" value="${esc(point.at)}"></label>`
        : this.number(`${path}.offset`, point.offset, "Posun (min, − dříve)", 'min="-300" max="300" step="5"')
    }</div>`;
  }

  colors(path, { color, brightness }) {
    return `<div class="look"><div><span class="field">Barva</span><div class="colors">${COLORS.map(([name, value, shown]) => `<button data-do="color" data-path="${path}.color" data-color="${value}" style="background:${shown}" class="${color === value ? "current" : ""}" aria-label="${name}" title="${name}" aria-pressed="${color === value}"></button>`).join("")}<input type="color" id="${path}.color" data-path="${path}.color" value="${css(color)}" aria-label="Vlastní barva" title="Vlastní barva"></div></div>
<label class="field">Jas <span id="${path}.brightness-value">${brightness}</span> %<input type="range" min="1" max="100" id="${path}.brightness" data-path="${path}.brightness" value="${brightness}"></label></div>`;
  }

  dayChart(automation) {
    const { scenes } = automation;
    const simple = plainOnly(automation);
    const sun = this.data.sunset;
    const label = scenes
      .map((scene) => `${scene.name}: ${rangeText(scene)}`)
      .join("; ");
    const bars = scenes.flatMap((scene) =>
      pieces(scene, sun).map(
        ([first, last]) =>
          `<i title="${esc(scene.name)}" style="left:${first / 14.4}%;width:calc(${(last - first) / 14.4}% - 2px);height:${simple || scene.scene !== null ? 50 : 12 + scene.brightness * 0.62}%;background:${simple ? "var(--acc)" : scene.scene !== null ? "repeating-linear-gradient(45deg,#ffd9a0 0 8px,#ffb066 8px 16px)" : css(scene.color)}"></i>`,
      ),
    );
    const line =
      sun.today === null
        ? ""
        : `<u class="${sun.today > 1200 ? "late" : ""}" style="left:${(sun.today % DAY) / 14.4}%">západ ${clock(sun.today)}</u>`;
    return `<div class="day" role="img" aria-label="${esc(label)}">${bars.join("")}${line}</div><div class="hours"><span>0:00</span><span>6:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>`;
  }

  dayWithNotes() {
    const { overlap, gap } = coverage(this.draft.scenes, this.data.sunset);
    return (
      this.dayChart(this.draft) +
      (overlap
        ? `<p class="warn">${SERVER_ERRORS.overlap}</p>`
        : gap
          ? '<p class="mute">Ve zbylém čase pohyb nic nezapne.</p>'
          : "")
    );
  }

  summary({ motion, buttons, delay, off_manual: offManual }) {
    const lines = [];
    const many = motion.sensors.length > 1;
    const time = Number(delay) ? `${String(delay).replace(".", ",")} min` : "hned";
    if (motion.sensors.length) {
      const names = motion.sensors.map((id) => this.nameOf("motion", id)).join(", ");
      const who = !many ? "senzor" : motion.on_mode === "any" ? "kterýkoliv ze senzorů" : "všechny senzory";
      const verb = many && motion.on_mode === "all" ? "zaznamenají" : "zaznamená";
      const lux = motion.lux.enabled
        ? ` a ${this.nameOf("lux", motion.lux.sensor)} ukazuje ${motion.lux.min} až ${motion.lux.max} lx`
        : "";
      lines.push(`Zapne se, když ${who} (${names}) ${verb} pohyb${lux}.`);
    }
    for (const button of buttons) {
      const used = PRESSES.filter(([key]) => button.press[key].signal && button.press[key].action !== "none").map(
        ([key, label]) =>
          `${label.toLowerCase()} ${ACTIONS.find(([action]) => action === button.press[key].action)[1].toLowerCase()}`,
      );
      lines.push(`${this.data.buttons.find((item) => item.id === button.source)?.name ?? "Nenalezené tlačítko"}: ${used.join(", ") || "žádný stisk není nastavený"}.`);
    }
    if (motion.sensors.length) {
      const clear = !many ? "je senzor" : motion.off_mode === "all" ? "jsou všechny senzory" : "je kterýkoliv senzor";
      lines.push(Number(delay) ? `Vypne se ${time} poté, co ${clear} bez pohybu.` : `Vypne se hned, jak ${clear} bez pohybu.`);
      lines.push(
        offManual
          ? "Stejně se vypne i to, co zapneš ručně."
          : "Co zapneš ručně, zůstane zapnuté, dokud to nevypneš.",
      );
    } else lines.push(offManual ? `Vypne se ${time} po zapnutí.` : "Vypne se jen ručně.");
    return `<ul>${lines.map((line) => `<li>${esc(line)}</li>`).join("")}</ul>`;
  }

  showLux() {
    const target = this.byId("lux");
    if (!target || !this.draft) return;
    const { sensor, min, max } = this.draft.motion.lux;
    const value = parseFloat(this._hass.states[sensor]?.state);
    target.textContent = Number.isNaN(value)
      ? "Senzor teď nehlásí hodnotu. Bez ní pohyb zapne vždy."
      : `Teď ${value} lx: pohyb by ${value >= min && value <= max ? "zapnul" : "nezapnul"}.`;
  }

  /* Checks */

  problems() {
    const { name, devices, motion, buttons, scenes, fade, delay } = this.draft;
    const number = (value, min, max) => value !== "" && value >= min && value <= max;
    const { lux } = motion;
    return [
      !devices.length && [0, "Přidej alespoň jedno zařízení."],
      !motion.sensors.length && !buttons.length && [1, "Přidej alespoň jeden senzor nebo tlačítko."],
      lux.enabled && !lux.sensor && [1, "Vyber senzor osvětlení."],
      lux.enabled &&
        !(number(lux.min, 0, Infinity) && number(lux.max, lux.min, Infinity)) && [
          1,
          "U osvětlení musí být hodnota od menší než do.",
        ],
      buttons.some(({ press }) => !PRESSES.some(([key]) => press[key].signal)) && [
        1,
        "Přiřaď každému tlačítku alespoň jeden stisk.",
      ],
      scenes.some(({ scene }) => scene === "") && [2, "Vyber hotovou scénu."],
      !scenes.length && [2, plainOnly(this.draft) ? "Přidej alespoň jeden čas." : "Přidej alespoň jednu scénu."],
      scenes.length > MAX_SCENES && [2, `Automatizace může mít nejvýš ${MAX_SCENES} scén.`],
      scenes.some((scene) =>
        [scene.start, scene.end].some(
          (point) => point.type === "sunset" && !number(point.offset, -300, 300),
        ),
      ) && [2, "Posun od západu slunce může být nejvýš 300 minut."],
      coverage(scenes, this.data.sunset).overlap && [2, SERVER_ERRORS.overlap],
      !number(fade, 0, 600) && [2, "Přechod může trvat 0 až 600 sekund."],
      !number(delay, 0, 1440) && [3, "Prodleva může být 0 až 1440 minut."],
      !name.trim() && [3, "Doplň název automatizace nahoře."],
    ].filter(Boolean);
  }

  showError(text) {
    this.byId("error").textContent = text;
  }

  /* Events */

  open(draft, step = 0) {
    this.draft = draft;
    this.saved = JSON.stringify(draft);
    this.openScene = 0;
    this.go(step);
  }

  go(step) {
    if (this.draft) this.settle(this.draft);
    this.step = step;
    this.copying = false;
    this.render();
    this.scrollTo(0, 0);
  }

  /* Fill in and drop what follows from the chosen devices. */
  settle(draft) {
    if (!draft.name.trim() && draft.devices.length) {
      const device = this.data.devices.find((item) => item.id === draft.devices[0]);
      draft.name = device?.area ?? device?.name ?? "";
    }
    if (!plainOnly(draft)) return;
    if (untouched(draft)) draft.scenes = [wholeDay()];
    // Without lights these are not shown, so they must not act either.
    for (const scene of draft.scenes) scene.scene = null;
    for (const { press } of draft.buttons)
      for (const key in press) if (press[key].action === "next") press[key].action = "none";
  }

  leave() {
    const { draft, saved, step } = this;
    if (draft && JSON.stringify(draft) !== saved)
      this.toast("Neuložené změny jsou pryč.", () => {
        this.draft = draft;
        this.saved = saved;
        this.go(step);
      });
    this.draft = null;
  }

  toast(text, undo) {
    clearTimeout(this.toastTimer);
    this.undo = undo;
    this.byId("toast").innerHTML = `<span>${esc(text)}</span>${undo ? '<button data-do="undo">Vrátit</button>' : ""}`;
    this.toastTimer = setTimeout(() => (this.byId("toast").innerHTML = ""), 8000);
  }

  assign(path, value) {
    const keys = path.split(".");
    const last = keys.pop();
    keys.reduce((target, key) => target[key], this.draft)[last] = value;
  }

  async onClick(event) {
    const { picker } = event.target.dataset;
    if (picker && !this.byId(`options-${picker}`).innerHTML) this.showOptions(picker);
    const target = event.target.closest("[data-do]");
    if (!target) {
      // The whole name opens the card where there is a button for it.
      const name = event.target.closest(".name");
      if (name && !event.target.closest(".grip")) this.expand(name.closest("section"));
      return;
    }
    const index = Number(target.dataset.index);
    const { automations } = this.data ?? {};
    switch (target.dataset.do) {
      case "menu":
        this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }));
        break;
      case "expand":
        this.expand(target.closest("section"));
        break;
      case "reload":
        await this.load();
        break;
      case "overview":
        this.leave();
        this.go(0);
        break;
      case "add":
        this.leave();
        this.open(newAutomation());
        break;
      case "edit":
        this.leave();
        this.open(copy(automations[index]));
        break;
      case "step":
        this.go(index);
        break;
      case "next": {
        const problem = this.problems().find(([step]) => step === this.step);
        if (problem) this.showError(problem[1]);
        else this.go(this.step + 1);
        break;
      }
      case "pick":
        this.choose(target.dataset.name, target.dataset.id);
        break;
      case "unpick":
        this.unpick(target.dataset.name, target.dataset.id);
        break;
      case "remove-button":
        this.draft.buttons.splice(index, 1);
        this.render();
        break;
      case "refresh":
        await this.load();
        this.toast("Seznam je načtený znovu.");
        break;
      case "open-scene":
        this.openScene = index;
        this.render();
        break;
      case "save":
        await this.save(target);
        break;
      case "duplicate":
        target.disabled = true;
        await this.duplicate(index);
        break;
      case "delete":
        await this.deleteAutomation(index);
        break;
      case "undo": {
        const undo = this.undo;
        this.byId("toast").innerHTML = "";
        await undo?.();
        break;
      }
      case "color":
        this.assign(target.dataset.path, target.dataset.color);
        this.render();
        break;
      case "add-scene": {
        const { scenes } = this.draft;
        scenes.push(
          newScene(
            plainOnly(this.draft) ? "Nový čas" : "Nová scéna",
            copy(scenes.at(-1)?.end ?? at("07:00")),
            copy(scenes[0]?.start ?? at("22:00")),
            50,
            "k:2700",
          ),
        );
        this.openScene = scenes.length - 1;
        this.render();
        break;
      }
      case "copy-scenes":
        this.copying = !this.copying;
        this.render();
        if (this.copying) this.byId("find-copy").focus();
        break;
      case "remove-scene":
        this.draft.scenes.splice(index, 1);
        this.openScene = 0;
        this.render();
        break;
    }
  }

  async save(button) {
    const [problem] = this.problems();
    if (problem) {
      this.go(problem[0]);
      this.showError(problem[1]);
      return;
    }
    button.disabled = true;
    try {
      // A page left open during an update must not save in the old format.
      const { version } = await this.call("get");
      if (version !== VERSION) {
        button.disabled = false;
        this.showError("Rozšíření se mezitím aktualizovalo. Obnov stránku a nastav automatizaci znovu.");
        return;
      }
      const { name } = await this.call("save", { automation: this.draft });
      this.draft = null;
      await this.load();
      this.scrollTo(0, 0);
      this.toast(`Uloženo: ${name}`);
    } catch (error) {
      button.disabled = false;
      this.showError(this.explain(error));
    }
  }

  /* The copy starts switched off, or both would drive the same devices. */
  async duplicate(index) {
    const { id, ...automation } = copy(this.data.automations[index]);
    automation.name = `COPY ${automation.name}`.slice(0, 100);
    automation.enabled = false;
    try {
      const created = await this.call("save", { automation, index: index + 1 });
      this.toast(`Vytvořeno: ${created.name}. Kopie je vypnutá.`, async () => {
        try {
          await this.call("delete", { automation_id: created.id });
        } catch (error) {
          this.toast(this.explain(error));
        }
        await this.load();
      });
    } catch (error) {
      this.toast(this.explain(error));
    }
    await this.load();
  }

  async deleteAutomation(index) {
    const automation = this.data.automations[index];
    try {
      await this.call("delete", { automation_id: automation.id });
      this.toast(`Smazáno: ${automation.name}`, async () => {
        try {
          await this.call("save", { automation, index });
        } catch (error) {
          this.toast(this.explain(error));
        }
        await this.load();
      });
    } catch (error) {
      this.toast(this.explain(error));
    }
    await this.load();
  }

  onKey(event) {
    const { grip } = event.target.dataset ?? {};
    if (grip !== undefined && ["ArrowUp", "ArrowDown"].includes(event.key)) {
      event.preventDefault();
      const order = this.data.automations.map(({ id }) => id);
      const from = Number(grip);
      const to = from + (event.key === "ArrowUp" ? -1 : 1);
      if (this.dragging || to < 0 || to >= order.length) return;
      const [moved] = order.splice(from, 1);
      order.splice(to, 0, moved);
      this.reorder(order, moved, event.target.id);
      return;
    }
    const name = event.target.dataset?.picker;
    if (!name) return;
    const open = this.byId(`options-${name}`).innerHTML !== "";
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) this.showOptions(name, open ? this.active + step : 0);
    else if (event.key === "Enter" && open) {
      const item = this.search(name)[this.active];
      if (item) this.choose(name, item.id);
    } else if (event.key === "Escape" && open) this.hideOptions(name);
    else return;
    event.preventDefault();
  }

  onInput({ target }) {
    if (target.dataset.picker) {
      this.showOptions(target.dataset.picker);
      return;
    }
    const { path } = target.dataset;
    if (!path || ["checkbox", "radio", "select-one"].includes(target.type)) return;
    if (target.type === "time" && !target.value) return;
    const numeric = ["number", "range"].includes(target.type) && target.value !== "";
    this.assign(path, numeric ? Number(target.value) : target.value);
    const shown = this.byId(`${path}-value`);
    if (shown) shown.textContent = target.value;
    if (this.byId("day")) this.byId("day").innerHTML = this.dayWithNotes();
    if (this.byId("summary")) this.byId("summary").innerHTML = this.summary(this.draft);
    this.showLux();
  }

  async onChange({ target }) {
    const { path, enable } = target.dataset;
    if (enable !== undefined) {
      const automation = this.data.automations[enable];
      try {
        await this.call("save", { automation: { ...automation, enabled: target.checked } });
      } catch (error) {
        this.toast(this.explain(error));
      }
      await this.load();
    } else if (path && target.type === "checkbox") {
      this.assign(path, target.checked);
      this.fillDefaults(path);
      this.render();
    } else if (path && (target.type === "radio" || target.type === "select-one")) {
      if (path.endsWith(".ready"))
        this.assign(path.replace(/ready$/, "scene"), target.value === "yes" ? "" : null);
      else this.assign(path, target.value === "" ? null : target.value);
      this.fillDefaults(path);
      this.render();
    } else if (target.type === "color") this.render();
  }

  /* Fill in what follows from the option just changed. */
  fillDefaults(path) {
    const { lux } = this.draft.motion;
    if (path === "motion.lux.enabled" && lux.enabled && !lux.sensor) {
      // The sensor built into a chosen motion sensor is the likely one.
      const [first] = this.source("lux").items;
      const devices = this.data.motion
        .filter((item) => this.draft.motion.sensors.includes(item.id))
        .map((item) => item.device);
      if (first?.device && devices.includes(first.device)) lux.sensor = first.id;
    }
    const match = path.match(/^(scenes\.\d+\.(?:start|end))\.type$/);
    if (match) {
      const point = match[1].split(".").reduce((value, key) => value[key], this.draft);
      this.assign(match[1], point.type === "time" ? at("18:00") : sunset(0));
    }
  }
}

const ELEMENT = `automatizace-panel-${VERSION.replaceAll(".", "-")}`;
if (!customElements.get(ELEMENT)) customElements.define(ELEMENT, AutomationPanel);
