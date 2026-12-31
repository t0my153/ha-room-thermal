/*
 * room-thermal-card – custom thermostat widget for the room_thermal integration.
 * Shows current temperature (IST), target (SOLL), valve position (%) and ±1 °C
 * buttons. Uses shadow DOM; no external dependencies.
 */
const STEP_DEFAULT = 1;

const MODE_LABELS = {
  comfort: "Komfort",
  eco: "ECO",
  boost: "Boost",
};

const HEALTH_LABELS = {
  green: "Sensorik ok",
  yellow: "Sensorik prüfen",
  red: "Sensorik Problem",
};

const STATE_LABELS = {
  heating: "heizt",
  idle: "hält",
  off: "aus",
};

function asNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function fmtTemp(value) {
  const n = asNumber(value);
  return n === null ? "–" : n.toFixed(1).replace(".", ",") + " °C";
}

function asValvePct(value) {
  if (value === "on") return 100;
  if (value === "off") return 0;
  return asNumber(value);
}

function fmtPct(value) {
  const n = asNumber(value);
  return n === null ? "–" : Math.round(n) + " %";
}

function fmtRemaining(value) {
  const n = asNumber(value);
  if (n === null) return "";
  const mins = Math.max(0, Math.round(n));
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (h > 0) return h + " h " + (m < 10 ? "0" + m : m) + " min";
  return m + " min";
}

class RoomThermalCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._sig = "";
    this._clickBound = false;
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("room-thermal-card: entity fehlt");
    }
    this._config = { ...config };
    const raw = config.valve_entities ?? config.valves ?? config.valve;
    this._valves = Array.isArray(raw) ? raw : raw ? [raw] : [];
    this._sig = "";
    if (this._hass) this._render();
  }

  getCardSize() {
    return 3;
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._signature();
    if (sig === this._sig) return;
    this._sig = sig;
    this._render();
  }

  _state() {
    if (!this._hass || !this._config) return null;
    return this._hass.states[this._config.entity] || null;
  }

  _valvePct() {
    const st = this._state();
    const attrs = (st && st.attributes) || {};
    const values = this._valves
      .map((id) => asValvePct((this._hass.states[id] || {}).state))
      .filter((v) => v !== null);
    let pct = values.length ? Math.max(...values) : null;
    if (pct === null) pct = asNumber(attrs.valve_position);
    if (pct === null) return null;
    return Math.max(0, Math.min(100, pct));
  }

  _signature() {
    const st = this._state();
    const attrs = (st && st.attributes) || {};
    const valveStates = this._valves.map((id) => {
      const s = this._hass.states[id];
      return s ? s.state : null;
    });
    return JSON.stringify([
      st ? st.state : null,
      attrs.current_temperature,
      attrs.temperature,
      attrs.effective_mode,
      attrs.health,
      attrs.boost_active,
      attrs.boost_remaining_min,
      attrs.preheat_active,
      attrs.hvac_action,
      attrs.control_active,
      attrs.valve_position,
      this._config.name || "",
      valveStates,
    ]);
  }

  _render() {
    const st = this._state();
    if (!st) return;
    const attrs = st.attributes || {};
    const unavailable = ["unavailable", "unknown"].includes(st.state);
    const current = asNumber(attrs.current_temperature);
    const target = asNumber(attrs.temperature);
    const valve = this._valvePct();
    const mode = attrs.effective_mode || attrs.preset_mode || "";
    const modeLabel = MODE_LABELS[mode] || mode;
    const health = attrs.health || "";
    const healthLabel = HEALTH_LABELS[health] || "";
    const boostActive = attrs.boost_active === true;
    const boostRemaining = fmtRemaining(attrs.boost_remaining_min);
    const action = STATE_LABELS[attrs.hvac_action] || "";
    const preheat = attrs.preheat_active === true;
    const controlActive = attrs.control_active !== false;
    const minTemp = asNumber(attrs.min_temp) ?? 5;
    const maxTemp = asNumber(attrs.max_temp) ?? 30;
    const step = asNumber(this._config.step) || STEP_DEFAULT;
    const name = this._config.name || attrs.friendly_name || this._config.entity;
    const valveBar = valve === null ? 0 : valve;

    const badges = [];
    if (modeLabel) badges.push('<span class="rt-badge mode">' + this._esc(modeLabel) + "</span>");
    if (healthLabel) badges.push('<span class="rt-badge health ' + this._esc(health) + '">' + this._esc(healthLabel) + "</span>");
    if (!controlActive) badges.push('<span class="rt-badge passive">Passiv</span>');
    if (preheat) badges.push('<span class="rt-badge preheat">Vorheizen</span>');

    const boostRow = boostActive
      ? '<div class="rt-boost"><span class="rt-boost-ico">⏱</span><span>Boost läuft' +
        (boostRemaining ? " – noch " + this._esc(boostRemaining) : " aktiv") +
        "</span></div>"
      : "";

    const disabled = unavailable || target === null ? " disabled" : "";
    const footBits = [];
    if (action) footBits.push(action);
    footBits.push("±" + (Number.isInteger(step) ? step : String(step).replace(".", ",")) + " °C");
    if (controlActive) footBits.push("Steuerung aktiv");
    else footBits.push("Schattenmodus");

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card {
          padding: 14px 16px 12px;
          box-sizing: border-box;
          color: var(--primary-text-color);
        }
        .rt-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .rt-name { font-size: 1.05rem; font-weight: 600; line-height: 1.25; }
        .rt-badges { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; }
        .rt-badge {
          display: inline-flex; align-items: center; border-radius: 999px;
          padding: 2px 8px; font-size: 0.72rem; font-weight: 600;
          background: var(--secondary-background-color, rgba(127,127,127,.14));
          color: var(--secondary-text-color);
          white-space: nowrap;
        }
        .rt-badge.health.green { color: var(--success-color, #16804a); }
        .rt-badge.health.yellow { color: var(--warning-color, #b26a00); }
        .rt-badge.health.red { color: var(--error-color, #c62828); }
        .rt-badge.preheat { color: var(--accent-color, #3b82f6); }
        .rt-badge.passive { color: var(--warning-color, #b26a00); }
        .rt-grid { display: grid; grid-template-columns: 1fr 1fr 1.15fr; gap: 8px; margin-top: 12px; }
        .rt-cell { min-width: 0; }
        .rt-k { font-size: 0.7rem; letter-spacing: .04em; color: var(--secondary-text-color); text-transform: uppercase; }
        .rt-v { font-size: 1.35rem; font-weight: 600; line-height: 1.2; margin-top: 2px; white-space: nowrap; }
        .rt-bar { height: 5px; border-radius: 3px; background: var(--secondary-background-color, rgba(127,127,127,.2)); overflow: hidden; margin-top: 7px; }
        .rt-bar > i { display: block; height: 100%; border-radius: 3px; background: var(--accent-color, #3b82f6); transition: width .2s ease; }
        .rt-actions { display: flex; align-items: center; gap: 8px; margin-top: 12px; }
        .rt-btn {
          flex: 0 0 auto; min-width: 62px; border: 0; border-radius: 9px;
          padding: 8px 10px; font-size: 0.95rem; font-weight: 600;
          background: var(--secondary-background-color, rgba(127,127,127,.16));
          color: var(--primary-text-color); cursor: pointer;
        }
        .rt-btn:hover:not(:disabled) { background: var(--divider-color, rgba(127,127,127,.28)); }
        .rt-btn:disabled { opacity: .4; cursor: default; }
        .rt-action-note { flex: 1 1 auto; text-align: center; font-size: 0.75rem; color: var(--secondary-text-color); }
        .rt-boost {
          margin-top: 10px; padding: 6px 9px; border-radius: 8px;
          background: color-mix(in srgb, var(--accent-color, #3b82f6) 14%, transparent);
          color: var(--primary-text-color); font-size: 0.82rem; font-weight: 500;
          display: flex; align-items: center; gap: 6px;
        }
        .rt-boost-ico { font-size: 0.95rem; }
        .rt-foot { margin-top: 8px; font-size: 0.72rem; color: var(--secondary-text-color); display: flex; gap: 6px; flex-wrap: wrap; }
        .rt-foot span + span::before { content: "·"; margin-right: 6px; }
      </style>
      <ha-card>
        <div class="rt-top">
          <div class="rt-name">${this._esc(name)}</div>
          <div class="rt-badges">${badges.join("")}</div>
        </div>
        <div class="rt-grid">
          <div class="rt-cell">
            <div class="rt-k">IST</div>
            <div class="rt-v">${this._esc(fmtTemp(current))}</div>
          </div>
          <div class="rt-cell">
            <div class="rt-k">SOLL</div>
            <div class="rt-v">${this._esc(fmtTemp(target))}</div>
          </div>
          <div class="rt-cell">
            <div class="rt-k">Ventil</div>
            <div class="rt-v">${this._esc(fmtPct(valve))}</div>
            <div class="rt-bar" title="Ventilstellung"><i style="width:${valveBar}%"></i></div>
          </div>
        </div>
        <div class="rt-actions">
          <button class="rt-btn" data-delta="-1"${disabled} aria-label="Sollwert um ${step} Grad senken">− ${this._stepLabel(step)} °C</button>
          <div class="rt-action-note">Sollwert ändern</div>
          <button class="rt-btn" data-delta="1"${disabled} aria-label="Sollwert um ${step} Grad erhöhen">+ ${this._stepLabel(step)} °C</button>
        </div>
        ${boostRow}
        <div class="rt-foot">${footBits.map((b) => "<span>" + this._esc(b) + "</span>").join("")}</div>
      </ha-card>
    `;

    if (!this._clickBound) {
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      this._clickBound = true;
    }
    this._bounds = { min: minTemp, max: maxTemp, step };
  }

  _stepLabel(step) {
    return Number.isInteger(step) ? String(step) : String(step).replace(".", ",");
  }

  async _onClick(ev) {
    const btn = ev.target.closest("button[data-delta]");
    if (!btn || !this._hass || !this._config) return;
    const st = this._state();
    const attrs = (st && st.attributes) || {};
    const cur = asNumber(attrs.temperature);
    if (cur === null) return;
    const delta = Number(btn.dataset.delta) * ((this._bounds && this._bounds.step) || STEP_DEFAULT);
    const min = (this._bounds && this._bounds.min) ?? 5;
    const max = (this._bounds && this._bounds.max) ?? 30;
    const next = Math.round(Math.min(max, Math.max(min, cur + delta)) * 10) / 10;
    if (next === cur) return;
    try {
      await this._hass.callService("climate", "set_temperature", {
        entity_id: this._config.entity,
        temperature: next,
      });
    } catch (err) {
      console.error("room-thermal-card: set_temperature failed", err);
    }
  }

  _esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }
}

if (!customElements.get("room-thermal-card")) {
  customElements.define("room-thermal-card", RoomThermalCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "room-thermal-card")) {
  window.customCards.push({
    type: "room-thermal-card",
    name: "Raum-Thermik Thermostat",
    description: "Eigenes Thermostat-Widget mit IST, SOLL, Ventil % und ±1 °C",
  });
}

/*
 * room-thermal-house-card – house overview for the room_thermal integration
 * (v1.1.1). Shows current house mode, calendar-derived desired mode, source
 * and fallback, calendar health, block reason, paused automations, adult/child
 * absence and the next 7 days of calendar events. The calendar switch is
 * opt-in and asks for confirmation before enabling; it never writes heating
 * setpoints. Uses shadow DOM; no external dependencies.
 */
const HOUSE_DEFAULTS = {
  absence_entity: "binary_sensor.raum_thermik_abwesenheit",
  calendar_switch: "switch.raum_thermik_kalender_steuerung",
  house_mode_entity: "input_select.haus_modus",
};

const HOUSE_MODE_LABELS = {
  zuhause: "Zuhause",
  abwesend: "Abwesend",
  nacht: "Nacht",
  urlaub: "Urlaub",
};

const HOUSE_SOURCE_LABELS = {
  calendar_urlaub: "Kalender: Urlaub",
  night_window: "Nachtfenster",
  calendar_arbeit: "Kalender: Arbeit (alle abwesend)",
  calendar_arbeit_partial: "Kalender: Arbeit (teilweise)",
  fallback_abwesend: "Fallback: abwesend",
  fallback_zuhause: "Fallback: zuhause",
  calendar_unavailable: "Kalender nicht verfügbar",
};

const HOUSE_BLOCK_LABELS = {
  legacy_automation_active: "alte Zeitplan-Automation noch aktiv",
  calendar_unavailable: "Kalender nicht verfügbar",
  invalid_mode: "ungültiger Modus",
  write_error: "Schreibfehler haus_modus",
  manual_override: "manuelle Übersteuerung aktiv",
  control_error: "Steuerfehler",
};

function houseModeLabel(mode) {
  if (mode === null || mode === undefined || mode === "") return "–";
  const key = String(mode).trim().toLowerCase();
  return HOUSE_MODE_LABELS[key] || String(mode);
}

function houseParseDate(value) {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

function houseTimeLabel(date) {
  if (!date) return "";
  try {
    return new Intl.DateTimeFormat("de-DE", {
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  } catch (err) {
    const h = String(date.getHours()).padStart(2, "0");
    const m = String(date.getMinutes()).padStart(2, "0");
    return h + ":" + m;
  }
}

function houseDayLabel(date, now) {
  if (!date) return "–";
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = Math.round((day.getTime() - today.getTime()) / 86400000);
  if (diff === 0) return "Heute";
  if (diff === 1) return "Morgen";
  try {
    return new Intl.DateTimeFormat("de-DE", {
      weekday: "short",
      day: "2-digit",
      month: "2-digit",
    }).format(date);
  } catch (err) {
    return date.toLocaleDateString ? date.toLocaleDateString() : String(date);
  }
}

class RoomThermalHouseCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._sig = "";
    this._clickBound = false;
    this._toggleBusy = false;
  }

  setConfig(config) {
    const cfg = config || {};
    this._config = {
      ...cfg,
      absence_entity: cfg.absence_entity || HOUSE_DEFAULTS.absence_entity,
      calendar_switch: cfg.calendar_switch || HOUSE_DEFAULTS.calendar_switch,
      house_mode_entity: cfg.house_mode_entity || HOUSE_DEFAULTS.house_mode_entity,
    };
    this._sig = "";
    if (this._hass) this._render();
  }

  getCardSize() {
    return 5;
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._signature();
    if (sig === this._sig) return;
    this._sig = sig;
    this._render();
  }

  _state(entityId) {
    if (!this._hass || !this._hass.states || !entityId) return null;
    return this._hass.states[entityId] || null;
  }

  _signature() {
    const cfg = this._config || HOUSE_DEFAULTS;
    const absence = this._state(cfg.absence_entity);
    const sw = this._state(cfg.calendar_switch);
    const modeSt = this._state(cfg.house_mode_entity);
    return JSON.stringify([
      absence ? absence.state : null,
      absence ? absence.attributes : null,
      sw ? sw.state : null,
      sw ? sw.attributes : null,
      modeSt ? modeSt.state : null,
      cfg.absence_entity,
      cfg.calendar_switch,
      cfg.house_mode_entity,
      (this._config && this._config.name) || "",
      new Date().toDateString(),
    ]);
  }

  _viewModel() {
    const cfg = this._config || HOUSE_DEFAULTS;
    const absence = this._state(cfg.absence_entity);
    const sw = this._state(cfg.calendar_switch);
    const modeSt = this._state(cfg.house_mode_entity);
    const a = (absence && absence.attributes) || {};
    const ca = (sw && sw.attributes) || {};
    const absenceUsable = Boolean(absence) && !["unknown", "unavailable"].includes(absence.state);
    const modeUsable = Boolean(modeSt) && !["unknown", "unavailable"].includes(modeSt.state);
    const currentMode = modeUsable ? modeSt.state : (a.haus_modus ?? null);
    const desired = ca.calendar_desired_mode ?? a.desired_house_mode ?? null;
    const source = ca.calendar_mode_source ?? a.mode_source ?? null;
    const fallback = ca.calendar_fallback_mode ?? a.fallback_mode ?? null;
    let calendarOk = null;
    if (typeof ca.calendar_ok === "boolean") calendarOk = ca.calendar_ok;
    else if (typeof a.calendar_ok === "boolean") calendarOk = a.calendar_ok;
    const blocked = ca.calendar_control_blocked || null;
    const paused = Array.isArray(ca.calendar_paused_automations)
      ? ca.calendar_paused_automations.map((x) => String(x))
      : [];
    const switchUsable = Boolean(sw) && !["unknown", "unavailable"].includes(sw.state);
    const switchOn = switchUsable ? sw.state === "on" : null;
    const persons =
      a.persons && typeof a.persons === "object" && !Array.isArray(a.persons)
        ? a.persons
        : {};
    const adults = Array.isArray(a.adults) ? a.adults.map((p) => String(p)) : [];
    const events = Array.isArray(a.next_events) ? a.next_events : [];

    const adultKeys = new Set(
      (adults.length ? adults : Object.keys(persons)).map((p) =>
        String(p).trim().toLowerCase()
      )
    );
    const groups = { adults: [], children: [] };
    Object.keys(persons).forEach((name) => {
      const info = persons[name] || {};
      const entry = {
        name: String(name),
        absent: Boolean(info.absent),
        tags: Array.isArray(info.tags) ? info.tags : [],
      };
      const key = String(name).trim().toLowerCase();
      if (adultKeys.has(key)) groups.adults.push(entry);
      else groups.children.push(entry);
    });

    return {
      cfg,
      absence,
      sw,
      absenceUsable,
      switchUsable,
      switchOn,
      currentMode,
      desired,
      source,
      fallback,
      calendarOk,
      blocked,
      paused,
      events,
      groups,
    };
  }

  _summarizeGroup(list) {
    if (!list.length) return { text: "–", cls: "", detail: "" };
    const absent = list.filter((p) => p.absent);
    if (!absent.length) {
      return {
        text: "anwesend",
        cls: "ok",
        detail: list.length + "/" + list.length + " anwesend",
      };
    }
    if (absent.length === list.length) {
      return {
        text: "abwesend",
        cls: "away",
        detail: absent.map((p) => p.name).join(", "),
      };
    }
    return {
      text: "teilweise abwesend",
      cls: "partial",
      detail:
        absent.length + "/" + list.length + " abwesend: " +
        absent.map((p) => p.name).join(", "),
    };
  }

  _eventRow(ev, now) {
    const start = houseParseDate(ev && ev.start);
    const end = houseParseDate(ev && ev.end);
    const active =
      Boolean(ev && ev.active) ||
      Boolean(start && end && start <= now && now < end);
    const day = start ? houseDayLabel(start, now) : "–";
    const timeStart = start ? houseTimeLabel(start) : (ev && ev.start ? String(ev.start) : "");
    const timeEnd = end ? houseTimeLabel(end) : (ev && ev.end ? String(ev.end) : "");
    const time = timeStart && timeEnd ? timeStart + "–" + timeEnd : (timeStart || timeEnd);
    const tag = String((ev && (ev.tag || ev.title)) || "Termin");
    const whoParts = [];
    if (ev && ev.person) whoParts.push(String(ev.person));
    if (ev && ev.note) whoParts.push(String(ev.note));
    const who = whoParts.join(" · ");
    return (
      '<div class="hc-event' + (active ? " active" : "") + '">' +
        '<div class="hc-event-day">' + this._esc(day) +
          (active ? '<span class="hc-live">läuft</span>' : "") +
        "</div>" +
        '<div class="hc-event-main">' +
          '<div class="hc-event-tag">' + this._esc(tag) + "</div>" +
          (who ? '<div class="hc-event-who">' + this._esc(who) + "</div>" : "") +
        "</div>" +
        '<div class="hc-event-time">' + this._esc(time) + "</div>" +
      "</div>"
    );
  }

  _render() {
    if (!this._config) return;
    const vm = this._viewModel();
    const now = new Date();
    const a = (vm.absence && vm.absence.attributes) || {};
    const name =
      this._config.name ||
      a.friendly_name ||
      (vm.absence && vm.absence.entity_id) ||
      "Haus";

    const badges = [];
    if (!vm.absenceUsable) {
      badges.push('<span class="hc-badge warn">Abwesenheits-Sensor fehlt</span>');
    }
    if (vm.calendarOk === true) {
      badges.push('<span class="hc-badge ok">Kalender ok</span>');
    } else if (vm.calendarOk === false) {
      badges.push('<span class="hc-badge warn">Kalender nicht verfügbar</span>');
    } else {
      badges.push('<span class="hc-badge">Kalender-Status –</span>');
    }
    if (vm.switchOn === true) badges.push('<span class="hc-badge on">Kalender-Steuerung an</span>');
    else if (vm.switchOn === false) badges.push('<span class="hc-badge">Kalender-Steuerung aus</span>');
    if (vm.blocked) badges.push('<span class="hc-badge error">blockiert</span>');
    if (
      vm.desired !== null &&
      vm.desired !== undefined &&
      vm.currentMode !== null &&
      vm.currentMode !== undefined &&
      String(vm.desired).trim().toLowerCase() !== String(vm.currentMode).trim().toLowerCase()
    ) {
      badges.push('<span class="hc-badge warn">Abweichung</span>');
    }

    const sourceLabel = vm.source
      ? (HOUSE_SOURCE_LABELS[String(vm.source).trim().toLowerCase()] || String(vm.source))
      : "–";
    const blockedLabel = vm.blocked
      ? (HOUSE_BLOCK_LABELS[String(vm.blocked).trim().toLowerCase()] || String(vm.blocked))
      : "";
    const blockedHtml = vm.blocked
      ? '<div class="hc-alert">Blockiert: ' + this._esc(blockedLabel) +
        ' <span class="hc-code">' + this._esc(String(vm.blocked)) + "</span></div>"
      : "";
    const pausedText = vm.paused.length ? vm.paused.join(", ") : "keine";

    const adultStatus = this._summarizeGroup(vm.groups.adults);
    const childStatus = this._summarizeGroup(vm.groups.children);
    const presenceHtml =
      '<div class="hc-presence-row">' +
        '<span class="hc-pname">Erwachsene</span>' +
        '<span class="hc-badge ' + this._esc(adultStatus.cls) + '">' + this._esc(adultStatus.text) + "</span>" +
        (adultStatus.detail ? '<span class="hc-sub">' + this._esc(adultStatus.detail) + "</span>" : "") +
      "</div>" +
      '<div class="hc-presence-row">' +
        '<span class="hc-pname">Kinder</span>' +
        '<span class="hc-badge ' + this._esc(childStatus.cls) + '">' + this._esc(childStatus.text) + "</span>" +
        (childStatus.detail ? '<span class="hc-sub">' + this._esc(childStatus.detail) + "</span>" : "") +
      "</div>";

    const eventRows = vm.events.map((ev) => this._eventRow(ev, now));
    const eventsHtml = eventRows.length
      ? '<div class="hc-events">' + eventRows.join("") + "</div>"
      : '<div class="hc-empty">keine Einträge</div>';

    const switchLabel = vm.switchOn === null
      ? "Kalender-Steuerung nicht gefunden"
      : (vm.switchOn ? "Kalender-Steuerung: Ein" : "Kalender-Steuerung: Aus");
    const switchDisabled = !vm.switchUsable || this._toggleBusy ? " disabled" : "";
    const switchClass = "hc-toggle" + (vm.switchOn === true ? " on" : "");

    this.shadowRoot.innerHTML =
      "<style>" +
        ":host { display: block; }" +
        "ha-card { padding: 14px 16px 12px; box-sizing: border-box; color: var(--primary-text-color); }" +
        ".hc-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }" +
        ".hc-name { font-size: 1.05rem; font-weight: 600; line-height: 1.25; }" +
        ".hc-badges { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; }" +
        ".hc-badge { display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 8px; font-size: 0.72rem; font-weight: 600; background: var(--secondary-background-color, rgba(127,127,127,.14)); color: var(--secondary-text-color); white-space: nowrap; }" +
        ".hc-badge.ok { color: var(--success-color, #16804a); }" +
        ".hc-badge.on { color: var(--accent-color, #3b82f6); }" +
        ".hc-badge.warn { color: var(--warning-color, #b26a00); }" +
        ".hc-badge.error { color: var(--error-color, #c62828); }" +
        ".hc-badge.away, .hc-badge.partial { color: var(--warning-color, #b26a00); }" +
        ".hc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; margin-top: 12px; }" +
        ".hc-cell { min-width: 0; }" +
        ".hc-k { font-size: 0.7rem; letter-spacing: .04em; color: var(--secondary-text-color); text-transform: uppercase; }" +
        ".hc-v { font-size: 1.35rem; font-weight: 600; line-height: 1.2; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".hc-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px; font-size: 0.78rem; color: var(--secondary-text-color); }" +
        ".hc-alert { margin-top: 10px; padding: 6px 9px; border-radius: 8px; font-size: 0.8rem; background: color-mix(in srgb, var(--error-color, #c62828) 14%, transparent); color: var(--primary-text-color); }" +
        ".hc-code { font-family: monospace; opacity: .75; }" +
        ".hc-section { margin-top: 12px; }" +
        ".hc-section-title { font-size: 0.7rem; letter-spacing: .04em; color: var(--secondary-text-color); text-transform: uppercase; margin-bottom: 5px; }" +
        ".hc-presence-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 3px 0; font-size: 0.82rem; }" +
        ".hc-pname { font-weight: 600; min-width: 76px; }" +
        ".hc-sub { color: var(--secondary-text-color); font-size: 0.75rem; }" +
        ".hc-events { display: flex; flex-direction: column; gap: 4px; }" +
        ".hc-event { display: grid; grid-template-columns: 88px 1fr auto; align-items: center; gap: 8px; padding: 5px 7px; border-radius: 8px; background: var(--secondary-background-color, rgba(127,127,127,.10)); font-size: 0.82rem; }" +
        ".hc-event.active { background: color-mix(in srgb, var(--accent-color, #3b82f6) 16%, transparent); }" +
        ".hc-event-day { font-weight: 600; white-space: nowrap; }" +
        ".hc-live { display: inline-block; margin-left: 5px; font-size: 0.65rem; font-weight: 700; color: var(--accent-color, #3b82f6); text-transform: uppercase; }" +
        ".hc-event-main { min-width: 0; }" +
        ".hc-event-tag { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }" +
        ".hc-event-who { font-size: 0.75rem; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }" +
        ".hc-event-time { font-size: 0.78rem; color: var(--secondary-text-color); white-space: nowrap; }" +
        ".hc-empty { font-size: 0.82rem; color: var(--secondary-text-color); padding: 4px 0; }" +
        ".hc-control { margin-top: 12px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }" +
        ".hc-toggle { border: 0; border-radius: 9px; padding: 8px 12px; font-size: 0.9rem; font-weight: 600; background: var(--secondary-background-color, rgba(127,127,127,.16)); color: var(--primary-text-color); cursor: pointer; }" +
        ".hc-toggle:hover:not(:disabled) { background: var(--divider-color, rgba(127,127,127,.28)); }" +
        ".hc-toggle:disabled { opacity: .4; cursor: default; }" +
        ".hc-toggle.on { background: color-mix(in srgb, var(--accent-color, #3b82f6) 18%, transparent); color: var(--accent-color, #3b82f6); }" +
        ".hc-foot { font-size: 0.72rem; color: var(--secondary-text-color); }" +
        "@media (max-width: 380px) { .hc-event { grid-template-columns: 1fr auto; } .hc-event-day { grid-column: 1 / -1; } }" +
      "</style>" +
      "<ha-card>" +
        '<div class="hc-top">' +
          '<div class="hc-name">' + this._esc(name) + "</div>" +
          '<div class="hc-badges">' + badges.join("") + "</div>" +
        "</div>" +
        '<div class="hc-grid">' +
          '<div class="hc-cell">' +
            '<div class="hc-k">Haus-Modus</div>' +
            '<div class="hc-v">' + this._esc(houseModeLabel(vm.currentMode)) + "</div>" +
          "</div>" +
          '<div class="hc-cell">' +
            '<div class="hc-k">Gewünscht</div>' +
            '<div class="hc-v">' + this._esc(houseModeLabel(vm.desired)) + "</div>" +
          "</div>" +
        "</div>" +
        '<div class="hc-meta">' +
          "<span>Quelle: " + this._esc(sourceLabel) + "</span>" +
          "<span>Fallback: " + this._esc(houseModeLabel(vm.fallback)) + "</span>" +
        "</div>" +
        blockedHtml +
        '<div class="hc-section">' +
          '<div class="hc-section-title">Abwesenheit</div>' +
          presenceHtml +
        "</div>" +
        '<div class="hc-section">' +
          '<div class="hc-section-title">Nächste 7 Tage</div>' +
          eventsHtml +
        "</div>" +
        '<div class="hc-section">' +
          '<div class="hc-section-title">Automatik</div>' +
          '<div class="hc-presence-row">' +
            '<span class="hc-pname">Pausiert</span>' +
            '<span class="hc-sub">' + this._esc(pausedText) + "</span>" +
          "</div>" +
        "</div>" +
        '<div class="hc-control">' +
          '<button class="' + switchClass + '" data-action="toggle-calendar"' + switchDisabled +
            ' aria-pressed="' + (vm.switchOn === true ? "true" : "false") + '">' +
            this._esc(switchLabel) +
          "</button>" +
          '<span class="hc-foot">Schreibt nur input_select.haus_modus, keine Heizungs-Sollwerte.</span>' +
        "</div>" +
      "</ha-card>";

    if (!this._clickBound) {
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      this._clickBound = true;
    }
  }

  async _onClick(ev) {
    const target = ev && ev.target;
    const btn = target && target.closest ? target.closest("button[data-action]") : null;
    if (!btn || btn.dataset.action !== "toggle-calendar") return;
    await this._toggleCalendar();
  }

  async _toggleCalendar() {
    if (!this._hass || !this._config || this._toggleBusy) return;
    const entityId = this._config.calendar_switch;
    const st = this._state(entityId);
    if (!st || ["unknown", "unavailable"].includes(st.state)) return;
    const turningOn = st.state !== "on";
    if (turningOn) {
      const ok = window.confirm(
        "Kalender-Steuerung einschalten?\n\n" +
        "Raum-Thermik schreibt dann input_select.haus_modus anhand des Kalenders " +
        "und pausiert die alte Zeitplan-Automation. Heizungs-Sollwerte werden nicht verändert."
      );
      if (!ok) return;
    }
    this._toggleBusy = true;
    try {
      await this._hass.callService("switch", turningOn ? "turn_on" : "turn_off", {
        entity_id: entityId,
      });
    } catch (err) {
      console.error("room-thermal-house-card: switch service failed", err);
    } finally {
      this._toggleBusy = false;
      this._sig = "";
      if (this._hass) this._render();
    }
  }

  _esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }
}

if (!customElements.get("room-thermal-house-card")) {
  customElements.define("room-thermal-house-card", RoomThermalHouseCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "room-thermal-house-card")) {
  window.customCards.push({
    type: "room-thermal-house-card",
    name: "Raum-Thermik Hauskarte",
    description: "Hausmodus, Kalendersteuerung und Abwesenheit auf einen Blick",
  });
}

/*
 * room-thermal-savings-card – read-only overview for the gas tracker and the
 * what-if savings simulator (v1.3.1). Shows today/yesterday/7-day values,
 * 7-day mean, baseline and data basis, plus the simulator state, training
 * period, R², MAE, model slope and scenario bands. Never calls services and
 * never writes anything. Uses shadow DOM; no external dependencies.
 */
const SAVINGS_DEFAULTS = {
  gas_entity: "sensor.raum_thermik_gas_tracker",
  simulator_entity: "sensor.raum_thermik_spar_simulator",
};

const SAVINGS_SOURCE_LABELS = {
  model: "Modell",
  fallback_document: "Fallback: Dokumentwerte",
  unavailable: "nicht verfügbar",
};

const SAVINGS_DISCLAIMER_FALLBACK =
  "Read-only Was-waere-wenn-Rechnung; keine Automatik, keine Garantie.";

function savingsNum(value, digits) {
  const n = asNumber(value);
  if (n === null) return "–";
  return n.toFixed(digits === undefined ? 2 : digits).replace(".", ",");
}

function savingsM3(value, digits) {
  const s = savingsNum(value, digits);
  return s === "–" ? "–" : s + " m³";
}

function savingsDateLabel(value) {
  if (!value) return "";
  const s = String(value);
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (m) return m[3] + "." + m[2] + "." + m[1];
  return s;
}

function savingsPeriodLabel(period) {
  if (!period || typeof period !== "object") return "";
  const start = savingsDateLabel(period.start);
  const end = savingsDateLabel(period.end);
  if (start && end) return start + " – " + end;
  return start || end || "";
}

class RoomThermalSavingsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._sig = "";
  }

  setConfig(config) {
    const cfg = config || {};
    this._config = {
      ...cfg,
      gas_entity: cfg.gas_entity || SAVINGS_DEFAULTS.gas_entity,
      simulator_entity: cfg.simulator_entity || SAVINGS_DEFAULTS.simulator_entity,
    };
    this._sig = "";
    if (this._hass) this._render();
  }

  getCardSize() {
    return 8;
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._signature();
    if (sig === this._sig) return;
    this._sig = sig;
    this._render();
  }

  _state(entityId) {
    if (!this._hass || !this._hass.states || !entityId) return null;
    return this._hass.states[entityId] || null;
  }

  _signature() {
    const cfg = this._config || SAVINGS_DEFAULTS;
    const gas = this._state(cfg.gas_entity);
    const sim = this._state(cfg.simulator_entity);
    return JSON.stringify([
      gas ? gas.state : null,
      gas ? gas.attributes : null,
      sim ? sim.state : null,
      sim ? sim.attributes : null,
      cfg.gas_entity,
      cfg.simulator_entity,
      (this._config && this._config.name) || "",
    ]);
  }

  _viewModel() {
    const cfg = this._config || SAVINGS_DEFAULTS;
    const gas = this._state(cfg.gas_entity);
    const sim = this._state(cfg.simulator_entity);
    const ga = (gas && gas.attributes) || {};
    const sa = (sim && sim.attributes) || {};
    const gasUsable =
      Boolean(gas) && !["unknown", "unavailable"].includes(String(gas.state));
    const simUsable =
      Boolean(sim) && !["unknown", "unavailable"].includes(String(sim.state));
    const simSource = simUsable
      ? String(sim.state).trim().toLowerCase()
      : "unavailable";
    return { cfg, gas, sim, ga, sa, gasUsable, simUsable, simSource };
  }

  _cell(label, value, sub) {
    return (
      '<div class="sv-cell">' +
        '<div class="sv-k">' + this._esc(label) + "</div>" +
        '<div class="sv-v">' + this._esc(value) + "</div>" +
        (sub ? '<div class="sv-sub">' + this._esc(sub) + "</div>" : "") +
      "</div>"
    );
  }

  _scenarioRow(scenario, index, maxPct) {
    const sc = scenario && typeof scenario === "object" ? scenario : {};
    const label = String(sc.label || sc.key || "Szenario " + (index + 1));
    const point = asNumber(sc.delta_m3_per_day);
    const low = asNumber(sc.delta_m3_per_day_low);
    const high = asNumber(sc.delta_m3_per_day_high);
    const m3 = point === null ? "–" : savingsNum(point, 3) + " m³/Tag";
    const band =
      low !== null && high !== null
        ? "Band " + savingsNum(low, 3) + "–" + savingsNum(high, 3) + " m³/Tag"
        : "";
    const kwh = asNumber(sc.delta_kwh_per_day);
    const eur = asNumber(sc.delta_eur_per_day);
    const pct = asNumber(sc.percent_of_baseline);
    let barHtml = "";
    if (pct !== null) {
      const share = maxPct > 0 ? Math.max(0, Math.min(100, (pct / maxPct) * 100)) : 0;
      barHtml =
        '<div class="sv-scen-bar" title="' +
          this._esc(savingsNum(pct, 1) + " % vom Mittel") +
        '">' +
          '<div class="sv-scen-fill" style="width:' + share.toFixed(1) + '%"></div>' +
        "</div>";
    }

    const extra = [];
    if (kwh !== null) extra.push(savingsNum(kwh, 2) + " kWh/Tag");
    if (eur !== null) extra.push(savingsNum(eur, 2) + " €/Tag");
    if (pct !== null) extra.push(savingsNum(pct, 1) + " % vom Mittel");

    return (
      '<div class="sv-scenario">' +
        '<div class="sv-scen-label">' + this._esc(label) + "</div>" +
        '<div class="sv-scen-values">' +
          '<div class="sv-scen-main">' + this._esc(m3) +
            (band ? '<span class="sv-band">' + this._esc(band) + "</span>" : "") +
          "</div>" +
          barHtml +
          (extra.length
            ? '<div class="sv-scen-extra">' + this._esc(extra.join(" · ")) + "</div>"
            : "") +
        "</div>" +
      "</div>"
    );
  }

  _render() {
    if (!this._config) return;
    const vm = this._viewModel();
    const ga = vm.ga;
    const sa = vm.sa;
    const name = this._config.name || "Spar-Karte";

    const today = asNumber(vm.gas && vm.gas.state);
    const dataBasisOk = ga.data_basis_ok === true;
    const dataDays = asNumber(ga.data_days_post_v1);
    const dataRequired = asNumber(ga.data_days_required);
    const requiredLabel =
      dataRequired === null ? "28" : String(Math.round(dataRequired));
    const daysLabel =
      (dataDays === null ? "–" : String(Math.round(dataDays))) +
      "/" + requiredLabel + " Tage";
    const requiredNum = dataRequired === null ? 28 : Math.max(1, dataRequired);
    const daysNum = dataDays === null ? 0 : Math.max(0, dataDays);
    const basisPct = Math.max(0, Math.min(100, (daysNum / requiredNum) * 100));
    const basisBarHtml =
      '<div class="sv-progress-wrap">' +
        '<div class="sv-progress-label">' +
          "<span>Datenbasis</span>" +
          "<span>" + this._esc(daysLabel + (dataBasisOk ? " · bereit" : " · keine Sparaussage")) + "</span>" +
        "</div>" +
        '<div class="sv-progress" role="progressbar" aria-valuemin="0" aria-valuemax="' +
          this._esc(requiredLabel) + '" aria-valuenow="' +
          this._esc(dataDays === null ? "0" : String(Math.round(daysNum))) + '">' +
          '<div class="sv-progress-fill' + (dataBasisOk ? " ok" : "") +
            '" style="width:' + basisPct.toFixed(1) + '%"></div>' +
        "</div>" +
      "</div>";
    const baselineDays = asNumber(ga.baseline_days);
    const baselineSubParts = [];
    if (ga.baseline_fallback === true) baselineSubParts.push("Dokument-Fallback");
    else if (ga.baseline_source) baselineSubParts.push(String(ga.baseline_source));
    if (baselineDays !== null) {
      baselineSubParts.push(String(Math.round(baselineDays)) + " Tage");
    }

    const gasCells = [
      this._cell("Heute", savingsM3(today, 2)),
      this._cell("Gestern", savingsM3(ga.yesterday_m3, 2)),
      this._cell("7 Tage", savingsM3(ga.last_7_days_m3, 2)),
      this._cell("Tagesmittel", savingsM3(ga.avg_7d_m3, 2), "Ø 7 Tage"),
      this._cell("Baseline", savingsM3(ga.baseline_avg_m3, 2), baselineSubParts.join(" · ")),
      this._cell("Datenbasis", daysLabel),
    ].join("");

    const gasAlerts = [];
    if (!vm.gasUsable) {
      gasAlerts.push(
        '<div class="sv-alert">' +
          this._esc("Gas-Tracker nicht verfügbar: " + vm.cfg.gas_entity) +
        "</div>"
      );
    }
    if (!dataBasisOk) {
      gasAlerts.push(
        '<div class="sv-alert warn">' +
          this._esc("Keine Sparaussage: Datenbasis " + daysLabel + " noch nicht vollständig.") +
        "</div>"
      );
    }
    const gasMessage = ga.message
      ? '<div class="sv-foot">' + this._esc(ga.message) + "</div>"
      : "";

    const model = sa.model && typeof sa.model === "object" ? sa.model : {};
    const backtest =
      sa.backtest && typeof sa.backtest === "object" ? sa.backtest : {};
    const scenarios = Array.isArray(sa.scenarios) ? sa.scenarios : [];
    const disclaimers = Array.isArray(sa.disclaimers)
      ? sa.disclaimers.map((d) => String(d))
      : [];
    const nonQuantifiable = Array.isArray(sa.non_quantifiable)
      ? sa.non_quantifiable.map((d) => String(d))
      : [];
    const sourceKey = String(vm.simSource || "unavailable").trim().toLowerCase();
    const sourceLabel = SAVINGS_SOURCE_LABELS[sourceKey] || sourceKey;
    const isFallback = sourceKey === "fallback_document";
    const isUnavailable = !vm.simUsable || sourceKey === "unavailable";

    const badges = [];
    if (!vm.gasUsable) {
      badges.push('<span class="sv-badge warn">Gas-Tracker fehlt</span>');
    }
    if (dataBasisOk) {
      badges.push('<span class="sv-badge ok">Datenbasis ok</span>');
    } else {
      badges.push('<span class="sv-badge warn">keine Sparaussage</span>');
    }
    const simBadgeCls = isUnavailable ? "error" : (isFallback ? "warn" : "ok");
    badges.push(
      '<span class="sv-badge ' + simBadgeCls + '">Simulator: ' +
        this._esc(sourceLabel) +
      "</span>"
    );

    let simBody = "";
    if (isUnavailable) {
      simBody =
        (vm.sim
          ? ""
          : '<div class="sv-alert">' +
              this._esc("Spar-Simulator nicht gefunden: " + vm.cfg.simulator_entity) +
            "</div>") +
        '<div class="sv-empty">keine Schätzung</div>' +
        (sa.message
          ? '<div class="sv-foot">' + this._esc(sa.message) + "</div>"
          : "");
    } else {
      const btR2 = asNumber(backtest.r2);
      const modelR2 = asNumber(model.r2);
      const docR2 = asNumber(model.documented_r2);
      const btDocR2 = asNumber(backtest.documented_r2);
      let r2 = btR2;
      if (r2 === null) r2 = modelR2;
      if (r2 === null) r2 = docR2;
      if (r2 === null) r2 = btDocR2;
      const mae = asNumber(backtest.mae_m3_per_day);
      let slope = asNumber(model.slope_per_k_reduction_m3);
      if (slope === null) {
        const rawSlope = asNumber(model.slope);
        slope = rawSlope === null ? null : Math.abs(rawSlope);
      }
      const slopeSe = asNumber(model.slope_se);
      const slopeBand = Array.isArray(model.slope_band_per_k_m3)
        ? model.slope_band_per_k_m3
            .map((v) => asNumber(v))
            .filter((v) => v !== null)
        : [];
      const periodLabel = savingsPeriodLabel(model.training_period);
      const modelDays = asNumber(model.training_days);
      const trainingDays = modelDays !== null ? modelDays : asNumber(sa.data_days);
      const baselineMean = asNumber(sa.baseline_m3_per_day);

      let slopeSub = "";
      if (slopeSe !== null) slopeSub = "σ ± " + savingsNum(slopeSe, 3);
      else if (slopeBand.length >= 2) {
        slopeSub =
          "Band " + savingsNum(slopeBand[0], 3) + "–" + savingsNum(slopeBand[1], 3);
      }

      const maeSub = mae === null
        ? (isFallback ? "kein MAE im Fallback" : "")
        : (backtest.scope === "in_sample_training_history" ? "In-Sample" : "");

      const simCells = [
        this._cell(isFallback ? "R² (dok.)" : "R²", r2 === null ? "–" : savingsNum(r2, 2)),
        this._cell("MAE", mae === null ? "–" : savingsNum(mae, 2) + " m³/Tag", maeSub),
        this._cell(
          "Modell-Slope",
          slope === null ? "–" : savingsNum(slope, 3) + " m³/K",
          slopeSub
        ),
      ].join("");

      const metaParts = [];
      metaParts.push("<span>Quelle: " + this._esc(sourceLabel) + "</span>");
      if (periodLabel || trainingDays !== null) {
        metaParts.push(
          "<span>Trainingszeitraum: " + this._esc(periodLabel || "–") +
            (trainingDays !== null
              ? " (" + this._esc(String(Math.round(trainingDays))) + " Tage)"
              : "") +
          "</span>"
        );
      }
      if (baselineMean !== null) {
        metaParts.push(
          "<span>Mittel: " + this._esc(savingsM3(baselineMean, 2)) + "/Tag</span>"
        );
      }

      const fallbackNote = isFallback
        ? '<div class="sv-alert warn">' +
            this._esc("Keine Modellschätzung – Fallback auf Dokumentwerte (sichtbar markiert).") +
          "</div>"
        : "";

      const maxPct = scenarios.reduce((acc, sc) => {
        const p = asNumber(sc && sc.percent_of_baseline);
        return p !== null && p > acc ? p : acc;
      }, 0);
      const scenarioRows = scenarios
        .map((sc, i) => this._scenarioRow(sc, i, maxPct))
        .join("");
      const scenariosHtml = scenarioRows
        ? '<div class="sv-scenarios">' + scenarioRows + "</div>"
        : '<div class="sv-empty">keine Schätzung</div>';

      simBody =
        '<div class="sv-grid">' + simCells + "</div>" +
        '<div class="sv-meta">' + metaParts.join("") + "</div>" +
        fallbackNote +
        scenariosHtml +
        (sa.message
          ? '<div class="sv-foot">' + this._esc(sa.message) + "</div>"
          : "");
    }

    const disclaimerItems = disclaimers.length
      ? disclaimers
      : [SAVINGS_DISCLAIMER_FALLBACK];
    const disclaimerHtml =
      '<div class="sv-disclaimer">' +
        '<div class="sv-disclaimer-title">Hinweis</div>' +
        "<ul>" +
          disclaimerItems.map((t) => "<li>" + this._esc(t) + "</li>").join("") +
        "</ul>" +
        (nonQuantifiable.length
          ? '<div class="sv-sub">Nicht quantifizierbar: ' +
              this._esc(nonQuantifiable.join(", ")) +
            "</div>"
          : "") +
      "</div>";

    this.shadowRoot.innerHTML =
      "<style>" +
        ":host { display: block; }" +
        "ha-card { padding: 14px 16px 12px; box-sizing: border-box; color: var(--primary-text-color); }" +
        ".sv-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }" +
        ".sv-name { font-size: 1.05rem; font-weight: 600; line-height: 1.25; }" +
        ".sv-badges { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; }" +
        ".sv-badge { display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 8px; font-size: 0.72rem; font-weight: 600; background: var(--secondary-background-color, rgba(127,127,127,.14)); color: var(--secondary-text-color); white-space: nowrap; }" +
        ".sv-badge.ok { color: var(--success-color, #16804a); }" +
        ".sv-badge.warn { color: var(--warning-color, #b26a00); }" +
        ".sv-badge.error { color: var(--error-color, #c62828); }" +
        ".sv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; margin-top: 10px; }" +
        ".sv-cell { min-width: 0; }" +
        ".sv-k { font-size: 0.7rem; letter-spacing: .04em; color: var(--secondary-text-color); text-transform: uppercase; }" +
        ".sv-v { font-size: 1.15rem; font-weight: 600; line-height: 1.2; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".sv-sub { font-size: 0.72rem; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }" +
        ".sv-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 8px; font-size: 0.78rem; color: var(--secondary-text-color); }" +
        ".sv-alert { margin-top: 8px; padding: 6px 9px; border-radius: 8px; font-size: 0.8rem; background: color-mix(in srgb, var(--error-color, #c62828) 14%, transparent); color: var(--primary-text-color); }" +
        ".sv-alert.warn { background: color-mix(in srgb, var(--warning-color, #b26a00) 18%, transparent); }" +
        ".sv-section { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--divider-color, rgba(127,127,127,.2)); }" +
        ".sv-section-title { font-size: 0.7rem; letter-spacing: .04em; color: var(--secondary-text-color); text-transform: uppercase; margin-bottom: 4px; }" +
        ".sv-scenarios { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }" +
        ".sv-scenario { display: grid; grid-template-columns: minmax(110px, 1fr) minmax(0, 1.4fr); align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; background: var(--secondary-background-color, rgba(127,127,127,.10)); font-size: 0.82rem; }" +
        ".sv-scen-label { font-weight: 600; }" +
        ".sv-scen-values { min-width: 0; }" +
        ".sv-scen-main { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".sv-band { margin-left: 6px; font-weight: 400; font-size: 0.75rem; color: var(--secondary-text-color); }" +
        ".sv-scen-extra { font-size: 0.75rem; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".sv-scen-bar { margin-top: 4px; height: 7px; border-radius: 999px; background: color-mix(in srgb, var(--primary-text-color, #333) 10%, transparent); overflow: hidden; }" +
        ".sv-scen-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, color-mix(in srgb, var(--success-color, #16804a) 65%, #7bd88f), var(--success-color, #16804a)); transition: width .25s ease; }" +
        ".sv-progress-wrap { margin-top: 10px; }" +
        ".sv-progress-label { display: flex; justify-content: space-between; gap: 8px; font-size: 0.72rem; color: var(--secondary-text-color); margin-bottom: 4px; }" +
        ".sv-progress { height: 9px; border-radius: 999px; background: color-mix(in srgb, var(--warning-color, #b26a00) 18%, transparent); overflow: hidden; }" +
        ".sv-progress-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--warning-color, #b26a00), #f2b84b); transition: width .25s ease; }" +
        ".sv-progress-fill.ok { background: linear-gradient(90deg, var(--success-color, #16804a), #7bd88f); }" +
        ".sv-empty { font-size: 0.85rem; color: var(--secondary-text-color); padding: 4px 0; }" +
        ".sv-foot { margin-top: 6px; font-size: 0.72rem; color: var(--secondary-text-color); }" +
        ".sv-disclaimer { margin-top: 12px; padding: 8px 10px; border-radius: 8px; font-size: 0.75rem; background: color-mix(in srgb, var(--warning-color, #b26a00) 12%, transparent); color: var(--primary-text-color); }" +
        ".sv-disclaimer-title { font-weight: 700; font-size: 0.72rem; letter-spacing: .04em; text-transform: uppercase; color: var(--warning-color, #b26a00); }" +
        ".sv-disclaimer ul { margin: 4px 0 0; padding-left: 16px; }" +
        ".sv-disclaimer li { margin: 2px 0; }" +
        ".sv-disclaimer .sv-sub { white-space: normal; overflow: visible; margin-top: 6px; }" +
        "@media (max-width: 380px) { .sv-scenario { grid-template-columns: 1fr; } }" +
      "</style>" +
      "<ha-card>" +
        '<div class="sv-top">' +
          '<div class="sv-name">' + this._esc(name) + "</div>" +
          '<div class="sv-badges">' + badges.join("") + "</div>" +
        "</div>" +
        '<div class="sv-section">' +
          '<div class="sv-section-title">Gas-Tracker</div>' +
          '<div class="sv-grid">' + gasCells + "</div>" +
          basisBarHtml +
          gasAlerts.join("") +
          gasMessage +
        "</div>" +
        '<div class="sv-section">' +
          '<div class="sv-section-title">Spar-Simulator</div>' +
          simBody +
        "</div>" +
        disclaimerHtml +
      "</ha-card>";
  }

  _esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }
}

if (!customElements.get("room-thermal-savings-card")) {
  customElements.define("room-thermal-savings-card", RoomThermalSavingsCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "room-thermal-savings-card")) {
  window.customCards.push({
    type: "room-thermal-savings-card",
    name: "Raum-Thermik Spar-Karte",
    description: "Gas-Tracker und Spar-Simulator (read-only) auf einen Blick",
  });
}

/*
 * room-thermal-ideas-card – playful, honest "savings missions" overview
 * (v1.3.2). Pure ideas/planning: shows which saving ideas exist, what they
 * still need, and the real data basis from the gas tracker (x/28 days).
 * Never calls services, never writes, no buttons. Shadow DOM, signature
 * comparison, escaping, responsive grid.
 */
const IDEAS_DEFAULTS = {
  gas_entity: "sensor.raum_thermik_gas_tracker",
};

const IDEAS_MISSIONS = [
  {
    emoji: "⏰",
    title: "Raum-Zeitfenster",
    desc: "Früher/später aufheizen oder absenken",
    status: "nächster Schritt / geplant",
    tone: "plan",
    hint: "Zeitfenster je Raum statt starrer Zeiten.",
  },
  {
    emoji: "📉",
    title: "Auslauf-Absenkung",
    desc: "Heizung früher aus, Raum läuft nach",
    status: "braucht Abkühlraten",
    tone: "learn",
    hint: "Erst sinnvoll mit gelernten Abkühlraten.",
  },
  {
    emoji: "⏱️",
    title: "Just-in-time-Aufheizen",
    desc: "Start so spät wie möglich",
    status: "braucht Aufwärmraten",
    tone: "learn",
    hint: "Braucht belastbare Aufwärmraten je Raum.",
  },
  {
    emoji: "🏠",
    title: "Raumpräsenz / Homeoffice",
    desc: "Nur heizen, wenn jemand da ist",
    status: "Kalender vorhanden",
    tone: "ready",
    hint: "Kalender/Präsenz sind bereits angebunden.",
  },
  {
    emoji: "🚀",
    title: "Boost-Check",
    desc: "Boost nur, wenn wirklich nötig",
    status: "manuell",
    tone: "manual",
    hint: "Boost bleibt bewusst eine Handentscheidung.",
  },
  {
    emoji: "🪟",
    title: "Fenster-offen-Pause",
    desc: "Kurz pausieren bei offenem Fenster",
    status: "Sensor nötig",
    tone: "need",
    hint: "Braucht einen Fensterkontakt-Sensor.",
  },
];

class RoomThermalIdeasCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._sig = "";
  }

  setConfig(config) {
    const cfg = config || {};
    this._config = {
      ...cfg,
      gas_entity: cfg.gas_entity || IDEAS_DEFAULTS.gas_entity,
      title: cfg.title || cfg.name || "",
    };
    this._sig = "";
    if (this._hass) this._render();
  }

  getCardSize() {
    return 7;
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._signature();
    if (sig === this._sig) return;
    this._sig = sig;
    this._render();
  }

  _state(entityId) {
    if (!this._hass || !this._hass.states || !entityId) return null;
    return this._hass.states[entityId] || null;
  }

  _signature() {
    const cfg = this._config || IDEAS_DEFAULTS;
    const gas = this._state(cfg.gas_entity);
    return JSON.stringify([
      gas ? gas.state : null,
      gas ? gas.attributes : null,
      cfg.gas_entity,
      cfg.title || "",
    ]);
  }

  _tile(mission) {
    const m = mission && typeof mission === "object" ? mission : {};
    const tone = String(m.tone || "plan");
    const emoji = String(m.emoji || "✨");
    return (
      '<div class="id-tile tone-' + this._esc(tone) + '">' +
        '<div class="id-tile-head">' +
          '<span class="id-emoji" aria-hidden="true">' + this._esc(emoji) + "</span>" +
          '<span class="id-tile-title">' + this._esc(m.title || "") + "</span>" +
        "</div>" +
        '<div class="id-tile-desc">' + this._esc(m.desc || "") + "</div>" +
        '<div class="id-status">' + this._esc(m.status || "") + "</div>" +
        (m.hint ? '<div class="id-hint">' + this._esc(m.hint) + "</div>" : "") +
      "</div>"
    );
  }

  _render() {
    if (!this._config) return;
    const cfg = this._config;
    const gas = this._state(cfg.gas_entity);
    const ga = (gas && gas.attributes) || {};
    const gasUsable =
      Boolean(gas) && !["unknown", "unavailable"].includes(String(gas.state));
    const days = asNumber(ga.data_days_post_v1);
    const requiredRaw = asNumber(ga.data_days_required);
    const required = requiredRaw === null ? 28 : Math.max(1, requiredRaw);
    const requiredLabel = String(Math.round(required));
    const daysLabel =
      (days === null ? "–" : String(Math.round(days))) +
      "/" + requiredLabel + " Tage";
    const basisOk = gasUsable && ga.data_basis_ok === true;
    const pct = days === null ? 0 : Math.max(0, Math.min(100, (days / required) * 100));
    const basisState = basisOk ? "Datenbasis vollständig" : "Keine Sparaussage";
    const title = cfg.title || "Spar-Missionen";

    const alerts = [];
    if (!gasUsable) {
      alerts.push(
        '<div class="id-alert">' +
          this._esc("Gas-Tracker nicht verfügbar: " + cfg.gas_entity) +
        "</div>"
      );
    }

    const tiles = IDEAS_MISSIONS.map((m) => this._tile(m)).join("");

    this.shadowRoot.innerHTML =
      "<style>" +
        ":host { display: block; }" +
        "ha-card { padding: 14px 16px 12px; box-sizing: border-box; color: var(--primary-text-color); }" +
        ".id-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }" +
        ".id-name { font-size: 1.05rem; font-weight: 700; line-height: 1.25; }" +
        ".id-badges { display: flex; flex-wrap: wrap; gap: 5px; justify-content: flex-end; }" +
        ".id-badge { display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 9px; font-size: 0.72rem; font-weight: 600; background: var(--secondary-background-color, rgba(127,127,127,.14)); color: var(--secondary-text-color); white-space: nowrap; }" +
        ".id-badge.info { color: var(--primary-color, #3b6fd8); background: color-mix(in srgb, var(--primary-color, #3b6fd8) 14%, transparent); }" +
        ".id-badge.guard { color: var(--warning-color, #b26a00); background: color-mix(in srgb, var(--warning-color, #b26a00) 14%, transparent); }" +
        ".id-mission { margin-top: 12px; padding: 10px 12px; border-radius: 12px; background: linear-gradient(135deg, color-mix(in srgb, var(--primary-color, #3b6fd8) 10%, transparent), color-mix(in srgb, var(--success-color, #16804a) 8%, transparent)); border: 1px solid var(--divider-color, rgba(127,127,127,.2)); }" +
        ".id-mission-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }" +
        ".id-mission-title { font-size: 0.78rem; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; color: var(--secondary-text-color); }" +
        ".id-mission-state { font-size: 0.75rem; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: color-mix(in srgb, var(--warning-color, #b26a00) 16%, transparent); color: var(--warning-color, #b26a00); }" +
        ".id-mission-state.ok { background: color-mix(in srgb, var(--success-color, #16804a) 16%, transparent); color: var(--success-color, #16804a); }" +
        ".id-progress { margin-top: 8px; height: 11px; border-radius: 999px; background: color-mix(in srgb, var(--warning-color, #b26a00) 18%, transparent); overflow: hidden; }" +
        ".id-progress-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--warning-color, #b26a00), #f2b84b); transition: width .25s ease; }" +
        ".id-progress-fill.ok { background: linear-gradient(90deg, var(--success-color, #16804a), #7bd88f); }" +
        ".id-progress-meta { display: flex; justify-content: space-between; gap: 8px; margin-top: 4px; font-size: 0.72rem; color: var(--secondary-text-color); }" +
        ".id-alert { margin-top: 8px; padding: 6px 9px; border-radius: 8px; font-size: 0.8rem; background: color-mix(in srgb, var(--error-color, #c62828) 14%, transparent); color: var(--primary-text-color); }" +
        ".id-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; margin-top: 12px; }" +
        ".id-tile { display: flex; flex-direction: column; gap: 5px; padding: 10px 11px; border-radius: 12px; background: var(--secondary-background-color, rgba(127,127,127,.10)); border: 1px solid transparent; transition: transform .15s ease, box-shadow .15s ease, border-color .15s ease; }" +
        ".id-tile:hover { transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,.12); border-color: var(--divider-color, rgba(127,127,127,.35)); }" +
        ".id-tile.tone-plan { border-left: 3px solid var(--primary-color, #3b6fd8); }" +
        ".id-tile.tone-learn { border-left: 3px solid var(--warning-color, #b26a00); }" +
        ".id-tile.tone-ready { border-left: 3px solid var(--success-color, #16804a); }" +
        ".id-tile.tone-manual { border-left: 3px solid #8e5bd8; }" +
        ".id-tile.tone-need { border-left: 3px solid var(--secondary-text-color); }" +
        ".id-tile-head { display: flex; align-items: center; gap: 6px; min-width: 0; }" +
        ".id-emoji { font-size: 1.05rem; line-height: 1; }" +
        ".id-tile-title { font-size: 0.9rem; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }" +
        ".id-tile-desc { font-size: 0.78rem; color: var(--secondary-text-color); }" +
        ".id-status { align-self: flex-start; margin-top: 2px; padding: 2px 8px; border-radius: 999px; font-size: 0.72rem; font-weight: 600; background: color-mix(in srgb, var(--primary-color, #3b6fd8) 12%, transparent); color: var(--primary-text-color); }" +
        ".tone-learn .id-status { background: color-mix(in srgb, var(--warning-color, #b26a00) 16%, transparent); color: var(--warning-color, #b26a00); }" +
        ".tone-ready .id-status { background: color-mix(in srgb, var(--success-color, #16804a) 16%, transparent); color: var(--success-color, #16804a); }" +
        ".tone-manual .id-status { background: color-mix(in srgb, #8e5bd8 16%, transparent); color: #8e5bd8; }" +
        ".tone-need .id-status { background: var(--secondary-background-color, rgba(127,127,127,.16)); color: var(--secondary-text-color); }" +
        ".id-hint { font-size: 0.71rem; color: var(--secondary-text-color); }" +
        ".id-foot { margin-top: 12px; padding: 8px 10px; border-radius: 8px; font-size: 0.75rem; background: color-mix(in srgb, var(--primary-color, #3b6fd8) 10%, transparent); color: var(--primary-text-color); }" +
        "@media (max-width: 380px) { .id-grid { grid-template-columns: 1fr; } }" +
      "</style>" +
      "<ha-card>" +
        '<div class="id-top">' +
          '<div class="id-name">' + this._esc(title) + "</div>" +
          '<div class="id-badges">' +
            '<span class="id-badge info">🧭 Ideen/Planung</span>' +
            '<span class="id-badge guard">keine aktive Automatik</span>' +
          "</div>" +
        "</div>" +
        '<div class="id-mission">' +
          '<div class="id-mission-head">' +
            '<span class="id-mission-title">🗺️ Datenbasis-Mission · ' + this._esc(daysLabel) + "</span>" +
            '<span class="id-mission-state' + (basisOk ? " ok" : "") + '">' +
              this._esc(basisState) +
            "</span>" +
          "</div>" +
          '<div class="id-progress" role="progressbar" aria-valuemin="0" aria-valuemax="' +
            this._esc(requiredLabel) + '" aria-valuenow="' +
            this._esc(days === null ? "0" : String(Math.round(days))) + '">' +
            '<div class="id-progress-fill' + (basisOk ? " ok" : "") +
              '" style="width:' + pct.toFixed(1) + '%"></div>' +
          "</div>" +
          '<div class="id-progress-meta">' +
            "<span>" + this._esc(daysLabel) + "</span>" +
            "<span>" + this._esc(basisOk ? "Sparaussage möglich" : "Keine Sparaussage") + "</span>" +
          "</div>" +
          alerts.join("") +
        "</div>" +
        '<div class="id-grid">' + tiles + "</div>" +
        '<div class="id-foot">' +
          this._esc(
            "Ideen/Planung, keine aktive Automatik. Rein lesend, keine Service-Aufrufe, " +
            "keine Heizungsschreibpfade. Status zeigt, was die jeweilige Idee noch braucht."
          ) +
        "</div>" +
      "</ha-card>";
  }

  _esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }
}

if (!customElements.get("room-thermal-ideas-card")) {
  customElements.define("room-thermal-ideas-card", RoomThermalIdeasCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "room-thermal-ideas-card")) {
  window.customCards.push({
    type: "room-thermal-ideas-card",
    name: "Raum-Thermik Spar-Missionen",
    description: "Verspielte, ehrliche Spar-Ideen mit echter Datenbasis (read-only)",
  });
}
