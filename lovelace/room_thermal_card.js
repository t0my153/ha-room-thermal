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
      .map((id) => asNumber((this._hass.states[id] || {}).state))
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
