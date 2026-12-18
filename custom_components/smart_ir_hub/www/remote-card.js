// A dashboard card that shows one Smart IR Hub appliance like its remote.
// The sidebar panel reuses it for every appliance.
const TAG = "smart-ir-hub-remote";
const MAIN = /^(climate|fan|media_player|light|switch|cover)\./;

const PLATFORM_ICONS = {
  climate: "mdi:air-conditioner", fan: "mdi:fan", media_player: "mdi:television",
  light: "mdi:lightbulb", switch: "mdi:toggle-switch", cover: "mdi:projector-screen",
  button: "mdi:remote",
};
const MODE_ICONS = {
  off: "mdi:power", cool: "mdi:snowflake", heat: "mdi:fire", dry: "mdi:water-percent",
  auto: "mdi:autorenew", fan_only: "mdi:fan", heat_cool: "mdi:sun-snowflake-variant",
};
// First match wins: [pattern of the key name, icon].
const KEY_ICONS = [
  [/power|^on$|^off$/, "mdi:power"], [/vol.*(up|\+)/, "mdi:volume-plus"],
  [/vol.*(do?wn|-)/, "mdi:volume-minus"], [/mute/, "mdi:volume-mute"],
  [/speed/, "mdi:speedometer"], [/swing|oscillat|rotat/, "mdi:arrow-oscillating"],
  [/timer|sleep/, "mdi:timer-outline"], [/rhythm|natur/, "mdi:weather-windy"],
  [/bright/, "mdi:brightness-7"], [/dim/, "mdi:brightness-5"], [/night/, "mdi:weather-night"],
  [/^up$/, "mdi:chevron-up"], [/^down$/, "mdi:chevron-down"], [/^left$/, "mdi:chevron-left"],
  [/^right$/, "mdi:chevron-right"], [/^(ok|enter|select)$/, "mdi:checkbox-blank-circle"],
  [/menu/, "mdi:menu"], [/back|return|exit/, "mdi:arrow-left"], [/home/, "mdi:home"],
  [/input|source|hdmi/, "mdi:import"], [/info/, "mdi:information-outline"],
  [/play/, "mdi:play"], [/pause/, "mdi:pause"], [/stop/, "mdi:stop"],
];

const STYLE = `
  ha-card { display: block; padding: 16px; }
  .head { display: flex; align-items: center; gap: 12px; }
  .badge { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center;
    background: var(--secondary-background-color); color: var(--secondary-text-color); flex: none; }
  .badge.on { background: color-mix(in srgb, var(--primary-color) 20%, transparent); color: var(--primary-color); }
  .title { flex: 1; min-width: 0; }
  .name { font-size: 1.05em; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .state { color: var(--secondary-text-color); font-size: 0.9em; }
  button { border: 0; cursor: pointer; font: inherit; color: var(--primary-text-color);
    background: var(--secondary-background-color); }
  button:hover { filter: brightness(0.94); }
  button:active { transform: scale(0.96); }
  .round { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; flex: none; }
  .round.on { background: var(--primary-color); color: var(--text-primary-color); }
  .temp { display: flex; align-items: center; justify-content: center; gap: 24px; margin: 16px 0 4px; }
  .value { font-size: 2.6em; font-weight: 300; min-width: 3ch; text-align: center; }
  .group { display: flex; gap: 4px; margin-top: 12px; padding: 4px; border-radius: 14px;
    background: var(--secondary-background-color); }
  .group button { flex: 1; min-width: 0; min-height: 40px; border-radius: 10px; background: transparent;
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
    font-size: 0.8em; padding: 4px 2px; }
  .group button.on { background: var(--primary-color); color: var(--text-primary-color); }
  .keys { display: grid; grid-template-columns: repeat(auto-fill, minmax(76px, 1fr)); gap: 8px; margin-top: 12px; }
  .keys button { min-height: 60px; border-radius: 14px; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 4px; padding: 6px 4px; font-size: 0.8em;
    overflow-wrap: anywhere; line-height: 1.2; }
  .cross { display: grid; grid-template-columns: repeat(3, 64px); gap: 8px; justify-content: center;
    margin-top: 12px; }
  .cross button { height: 56px; border-radius: 14px; display: grid; place-items: center; }
  .cross button.arrow { border-radius: 50%; }
  .cross button.ok { border-radius: 50%; background: var(--primary-color); color: var(--text-primary-color); }
  .fix { background: none; color: var(--secondary-text-color); font-size: 0.8em; margin-top: 10px;
    padding: 4px 0; text-decoration: underline; }
`;

class SmartIrHubRemote extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        { name: "entity", required: true, selector: { entity: { integration: "smart_ir_hub" } } },
      ],
    };
  }

  static getStubConfig(hass) {
    const found = Object.values(hass.entities).find(
      (e) => e.platform === "smart_ir_hub" && MAIN.test(e.entity_id));
    return { entity: found ? found.entity_id : "" };
  }

  setConfig(config) {
    if (!config.entity) throw new Error("entity is required");
    this.config = config;
    this.drawn = undefined;
  }

  getCardSize() {
    return 4;
  }

  set hass(hass) {
    this._hass = hass;
    const entry = hass.entities[this.config.entity];
    const ids = entry
      ? Object.values(hass.entities)
          .filter((e) => e.device_id === entry.device_id && !e.hidden)
          .map((e) => e.entity_id)
      : [];
    // Redraw only when something of this appliance changed.
    const key = JSON.stringify(ids.map((id) => [id, hass.states[id]?.last_updated]));
    if (key !== this.drawn) {
      this.drawn = key;
      this.draw(entry, ids);
    }
  }

  call(domain, service, data) {
    this._hass.callService(domain, service, data);
  }

  el(parent, tag, cls = "", text = "") {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    parent.appendChild(el);
    return el;
  }

  icon(parent, name) {
    this.el(parent, "ha-icon").setAttribute("icon", name);
  }

  button(parent, { icon, label, title, cls, press }) {
    const el = this.el(parent, "button", cls || "");
    if (icon) this.icon(el, icon);
    if (label) this.el(el, "span", "", label);
    el.title = title || label || "";
    el.addEventListener("click", press);
    return el;
  }

  draw(entry, ids) {
    const hass = this._hass;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}</style>`;
    const card = this.el(root, "ha-card");
    const device = entry && hass.devices[entry.device_id];
    const name = device?.name_by_user || device?.name || this.config.entity;
    const main = ids.find((id) => MAIN.test(id));
    const state = main && hass.states[main];
    const domain = main ? main.split(".")[0] : "button";
    const data = { entity_id: main };
    const running = state && !["off", "unavailable", "unknown", "closed"].includes(state.state);

    const head = this.el(card, "div", "head");
    this.icon(this.el(head, "div", running ? "badge on" : "badge"), PLATFORM_ICONS[domain]);
    const title = this.el(head, "div", "title");
    this.el(title, "div", "name", name);
    if (state) this.el(title, "div", "state", hass.formatEntityState(state));
    if (state && domain !== "cover") {
      this.button(head, {
        icon: "mdi:power", title: "Power", cls: running ? "round on" : "round",
        press: () => this.call(domain, state.state === "off" ? "turn_on" : "turn_off", data),
      });
    }
    if (state) this.controls(card, state, domain, data);
    this.keys(card, ids, name);
  }

  // A segmented row where at most one choice is highlighted.
  group(card, choices) {
    const row = this.el(card, "div", "group");
    for (const { icon, label, on, press, title } of choices) {
      this.button(row, { icon, label, title, cls: on ? "on" : "", press });
    }
  }

  controls(card, state, domain, data) {
    const hass = this._hass;
    const a = state.attributes;
    if (domain === "climate") {
      const step = a.target_temp_step || 1;
      const set = (temperature) => this.call("climate", "set_temperature", { ...data, temperature });
      const temp = this.el(card, "div", "temp");
      this.button(temp, { icon: "mdi:minus", cls: "round", press: () => set(a.temperature - step) });
      this.el(temp, "div", "value", `${a.temperature}°`);
      this.button(temp, { icon: "mdi:plus", cls: "round", press: () => set(a.temperature + step) });
      this.group(card, a.hvac_modes.map((mode) => ({
        icon: MODE_ICONS[mode], on: state.state === mode, title: hass.formatEntityState(state, mode),
        press: () => this.call("climate", "set_hvac_mode", { ...data, hvac_mode: mode }),
      })));
      for (const [list, attribute, icon] of [
        ["fan_modes", "fan_mode", "mdi:fan"], ["swing_modes", "swing_mode", "mdi:arrow-oscillating"],
      ]) {
        if (!a[list]) continue;
        this.group(card, a[list].map((value) => ({
          icon, on: a[attribute] === value,
          label: hass.formatEntityAttributeValue(state, attribute, value),
          press: () => this.call("climate", `set_${attribute}`, { ...data, [attribute]: value }),
        })));
      }
    }
    if (domain === "fan" && a.percentage_step) {
      const speeds = Math.round(100 / a.percentage_step);
      this.group(card, Array.from({ length: speeds }, (_, i) => {
        const percentage = Math.round((i + 1) * a.percentage_step);
        return {
          icon: "mdi:fan", label: String(i + 1), on: a.percentage === percentage,
          press: () => this.call("fan", "set_percentage", { ...data, percentage }),
        };
      }));
    }
    if (domain === "media_player") {
      // Bits of MediaPlayerEntityFeature: only show what the codes can do.
      const choices = [
        ["mdi:volume-minus", 1024, "volume_down"], ["mdi:volume-mute", 8, "volume_mute", { is_volume_muted: true }],
        ["mdi:volume-plus", 1024, "volume_up"], ["mdi:skip-previous", 16, "media_previous_track"],
        ["mdi:skip-next", 32, "media_next_track"],
      ].filter(([, bit]) => a.supported_features & bit).map(([icon, , service, extra]) => ({
        icon, press: () => this.call("media_player", service, { ...data, ...extra }),
      }));
      if (choices.length) this.group(card, choices);
    }
    if (domain === "cover") {
      const choices = [["mdi:arrow-up", "open_cover"], ["mdi:stop", "stop_cover"], ["mdi:arrow-down", "close_cover"]];
      this.group(card, choices
        .filter(([, service]) => service !== "stop_cover" || a.supported_features & 8)
        .map(([icon, service]) => ({ icon, press: () => this.call("cover", service, data) })));
    }
  }

  // Arrows and OK laid out like on a remote; returns the keys left over.
  cross(card, keys, label, press) {
    const byName = {};
    for (const id of keys) {
      const name = this._hass.entities[id]?.translation_key || label(id);
      byName[name.toLowerCase().replace(/[^a-z]/g, "")] ??= id;
    }
    const find = (...names) => names.map((n) => byName[n]).find(Boolean);
    if (!["up", "down", "left", "right"].every((n) => find(n))) return keys;
    // Row by row; the corners hold the keys usually found around the arrows.
    const places = [
      [find("menu"), "mdi:menu"], [find("up"), "mdi:chevron-up", "arrow"], [find("home"), "mdi:home"],
      [find("left"), "mdi:chevron-left", "arrow"], [find("ok", "enter", "select"), "", "ok"],
      [find("right"), "mdi:chevron-right", "arrow"], [find("back", "return", "exit"), "mdi:arrow-left"],
      [find("down"), "mdi:chevron-down", "arrow"], [find("info"), "mdi:information-outline"],
    ];
    const grid = this.el(card, "div", "cross");
    for (const [id, icon, cls] of places) {
      if (!id) {
        this.el(grid, "span");
        continue;
      }
      this.button(grid, { icon, label: cls === "ok" ? "OK" : "", title: label(id), cls, press: press(id) });
    }
    const used = new Set(places.map(([id]) => id));
    return keys.filter((id) => !used.has(id));
  }

  keys(card, ids, deviceName) {
    const hass = this._hass;
    const buttons = ids.filter((id) => id.startsWith("button."));
    const label = (id) => {
      const full = hass.states[id]?.attributes.friendly_name || id;
      return full.startsWith(`${deviceName} `) ? full.slice(deviceName.length + 1) : full;
    };
    const press = (id) => () => this.call("button", "press", { entity_id: id });
    // The state correction is not a key of the remote; keep it out of the way.
    const fix = buttons.find((id) => hass.entities[id]?.translation_key === "flip_state");
    let keys = buttons.filter((id) => id !== fix);
    keys = this.cross(card, keys, label, press);
    if (keys.length) {
      const grid = this.el(card, "div", "keys");
      for (const id of keys) {
        const known = hass.entities[id]?.translation_key || label(id).toLowerCase();
        const icon = KEY_ICONS.find(([pattern]) => pattern.test(known))?.[1] || "mdi:radiobox-blank";
        this.button(grid, { icon, label: label(id), press: press(id) });
      }
    }
    if (fix) this.button(card, { label: label(fix), cls: "fix", press: press(fix) });
  }
}

if (!customElements.get(TAG)) {
  customElements.define(TAG, SmartIrHubRemote);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: TAG,
    name: "Smart IR Hub remote",
    description: "All keys of an infrared appliance on one card",
  });
}
