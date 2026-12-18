// Sidebar panel: every appliance as a remote, plus learn, paste, rename, delete, export.
const TEXT = {
  en: {
    add: "Add device", all: "All", noroom: "No area", sources: "Sources", bundled: "Bundled library", sets: "code sets",
    files: "remotes", unread: "cannot be read", addsource: "Add", loading: "Loading…",
    hint: "GitHub repository with Flipper .ir files: owner/repo or a link", none: "No device yet. Add one to see its remote here.", learn: "Learn",
    paste: "Paste", export: "Export", edit: "Edit keys", settings: "Settings", rename: "Rename",
    del: "Delete", sure: "Click again", name: "Key name", save: "Save",
    code: "Pronto, Broadlink base64, raw timings, or a Flipper file",
    listening: "Press the key on the remote now…", silent: "Nothing heard.", offline: "Not loaded",
    copy: "Copy this text to keep or share it. Import it with “Paste or import codes”.",
  },
  vi: {
    add: "Thêm thiết bị", all: "Tất cả", noroom: "Chưa gán phòng", sources: "Nguồn mã", bundled: "Kho đi kèm", sets: "bộ mã",
    files: "remote", unread: "không đọc được", addsource: "Thêm", loading: "Đang tải…",
    hint: "Kho GitHub chứa tệp Flipper .ir: owner/repo hoặc đường dẫn", none: "Chưa có thiết bị. Thêm một thiết bị để thấy remote ở đây.", learn: "Học lệnh",
    paste: "Dán mã", export: "Xuất", edit: "Sửa nút", settings: "Cài đặt", rename: "Đổi tên",
    del: "Xoá", sure: "Bấm lần nữa", name: "Tên nút", save: "Lưu",
    code: "Pronto, Broadlink base64, raw, hoặc tệp Flipper",
    listening: "Bấm nút trên remote ngay…", silent: "Không nghe thấy gì.", offline: "Chưa tải được",
    copy: "Chép đoạn này để lưu hoặc chia sẻ. Nhập lại bằng “Dán / nhập mã”.",
  },
};

const STYLE = `
  :host { display: block; min-height: 100vh; background: var(--primary-background-color);
    color: var(--primary-text-color); }
  .bar { display: flex; align-items: center; gap: 12px; height: var(--header-height, 56px); padding: 0 12px;
    background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, var(--text-primary-color)); position: sticky; top: 0; z-index: 2; }
  .bar h1 { flex: 1; margin: 0; font-size: 20px; font-weight: 400; }
  .page { padding: 16px; display: grid; gap: 16px; align-items: start; max-width: 1400px; margin: 0 auto;
    grid-template-columns: repeat(auto-fill, minmax(min(340px, 100%), 1fr)); }
  .sources { grid-column: 1 / -1; padding: 8px 16px; }
  .sources a { color: var(--primary-color); text-decoration: none; }
  .sources .row > :first-child { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .muted { color: var(--secondary-text-color); font-size: 0.9em; }
  .rooms { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 8px; }
  .rooms button { border-radius: 18px; border: 1px solid var(--divider-color); }
  .empty { grid-column: 1 / -1; text-align: center; color: var(--secondary-text-color); margin-top: 48px; }
  .box { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--divider-color); overflow: hidden; }
  .box smart-ir-hub-remote { --ha-card-border-width: 0; --ha-card-box-shadow: none; }
  .tools { display: flex; flex-wrap: wrap; gap: 0; padding: 6px; border-top: 1px solid var(--divider-color); }
  button { border: 0; cursor: pointer; font: inherit; border-radius: 8px; min-height: 36px; padding: 6px 8px;
    display: inline-flex; align-items: center; gap: 6px; background: transparent; color: var(--primary-color); }
  button:hover { background: var(--secondary-background-color); }
  button.filled { background: var(--primary-color); color: var(--text-primary-color); }
  .bar button { color: inherit; background: rgba(127, 127, 127, 0.25); }
  button.danger { color: var(--error-color); }
  ha-icon { --mdc-icon-size: 18px; }
  .form { padding: 0 16px; }
  .row { display: flex; gap: 8px; margin: 8px 0; align-items: center; }
  input, textarea { font: inherit; padding: 8px 10px; border-radius: 8px; min-width: 0; flex: 1;
    border: 1px solid var(--divider-color); background: var(--primary-background-color);
    color: var(--primary-text-color); box-sizing: border-box; }
  textarea { width: 100%; min-height: 90px; }
  .status { padding: 0 16px; color: var(--secondary-text-color); font-size: 0.9em; }
  .status:not(:empty) { padding-bottom: 10px; }
`;

const INTEGRATIONS = "ha-config-integrations-dashboard";

// Home Assistant has no public way to start a config flow from a custom panel.
// Load its own "add integration" dialog, take the request that would open it,
// and send that request from here with our domain, so it goes straight to the
// first step of the flow without leaving this page.
async function openAddDialog(panel) {
  if (!customElements.get(INTEGRATIONS)) {
    await customElements.whenDefined("partial-panel-resolver");
    const resolver = document.createElement("partial-panel-resolver");
    const { routes } = resolver._getRoutes([{ component_name: "config", url_path: "a" }]);
    await routes.a.load();
    await customElements.whenDefined("ha-panel-config");
    await document.createElement("ha-panel-config").routerOptions.routes.integrations.load();
  }
  const page = document.createElement(INTEGRATIONS);
  let request;
  page.addEventListener("show-dialog", (ev) => { request = ev.detail; });
  page._createFlow();
  if (!request) throw new Error("no dialog");
  panel.dispatchEvent(new CustomEvent("show-dialog", {
    bubbles: true,
    composed: true,
    detail: { ...request, dialogParams: { domain: "smart_ir_hub" } },
  }));
}

class SmartIrHubPanel extends HTMLElement {
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.t = TEXT[hass.language?.startsWith("vi") ? "vi" : "en"];
    if (first) this.load();
    for (const card of this.cards || []) card.hass = hass;
    if (this.menu) this.menu.hass = hass;
  }

  // The area of a device, or "" when it has none.
  area(device) {
    return this._hass.devices?.[device.device_id]?.area_id || "";
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this.menu) this.menu.narrow = narrow;
  }

  call(type, data = {}) {
    return this._hass.callWS({ type: `smart_ir_hub/${type}`, ...data });
  }

  async load() {
    this.devices = await this.call("list");
    this.seen = undefined;
    this.draw();
  }

  // Run an action, show how it went, and reload the list when keys changed.
  async act(status, work, reload = false) {
    try {
      const message = await work();
      status.textContent = message || "";
      // The entry reloads after a change; give it a moment.
      if (reload) setTimeout(() => this.load(), 1500);
    } catch (err) {
      status.textContent = err.message || String(err);
    }
  }

  el(parent, tag, cls = "", text = "") {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    parent.appendChild(el);
    return el;
  }

  button(parent, { icon, label, cls, press }) {
    const el = this.el(parent, "button", cls || "");
    if (icon) this.el(el, "ha-icon").setAttribute("icon", icon);
    const text = this.el(el, "span", "", label);
    el.addEventListener("click", () => press(text));
    return el;
  }

  go(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }

  async addDevice() {
    try {
      await openAddDialog(this);
    } catch (err) {
      // The internals changed: fall back to the page of the integration.
      console.warn("Smart IR Hub: cannot open the add dialog", err);
      this.go("/config/integrations/integration/smart_ir_hub");
    }
  }

  // Show a device added through the dialog without reloading the page.
  watch() {
    this.timer = setInterval(async () => {
      const devices = await this.call("list");
      const ids = (list) => list.map((d) => `${d.entry_id}${d.entity_id}${this.area(d)}`).join();
      const seen = ids(devices);
      if (seen !== this.seen) {
        this.seen = seen;
        this.devices = devices;
        this.draw();
      }
    }, 3000);
  }

  connectedCallback() {
    if (!this.timer) this.watch();
  }

  disconnectedCallback() {
    clearInterval(this.timer);
    this.timer = undefined;
  }

  draw() {
    const t = this.t;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}</style>`;
    const bar = this.el(root, "div", "bar");
    // Opens the sidebar on phones.
    this.menu = this.el(bar, "ha-menu-button");
    this.menu.hass = this._hass;
    this.menu.narrow = this._narrow;
    this.el(bar, "h1", "", "Smart IR Hub");
    this.button(bar, {
      icon: "mdi:database-search", label: t.sources,
      press: () => {
        this.showSources = !this.showSources;
        this.draw();
      },
    });
    this.button(bar, {
      icon: "mdi:plus", label: t.add,
      press: () => this.addDevice(),
    });
    const page = this.el(root, "div", "page");
    this.cards = [];
    if (this.showSources) this.sources(this.el(page, "div", "box sources"));
    if (!this.devices.length) this.el(page, "div", "empty", t.none);
    const areas = [...new Set(this.devices.map((d) => this.area(d)))];
    if (!areas.includes(this.room)) this.room = undefined;
    // Chips only help when the devices are in different places.
    if (areas.length > 1) {
      const chips = this.el(page, "div", "rooms");
      const name = (id) => this._hass.areas?.[id]?.name || t.noroom;
      areas.sort((a, b) => !a - !b || name(a).localeCompare(name(b)));
      for (const room of [undefined, ...areas]) {
        this.button(chips, {
          label: room === undefined ? t.all : name(room),
          cls: room === this.room ? "filled" : "",
          press: () => {
            this.room = room;
            this.draw();
          },
        });
      }
    }
    for (const device of this.devices) {
      if (this.room === undefined || this.area(device) === this.room) this.device(page, device);
    }
  }

  async sources(box) {
    const t = this.t;
    const list = this.el(box, "div", "", t.loading);
    const form = this.el(box, "div", "row");
    const input = this.el(form, "input");
    input.placeholder = t.hint;
    const status = this.el(box, "div", "muted");
    const fill = async () => {
      const found = await this.call("sources");
      list.textContent = "";
      for (const { name, removable, count } of found) {
        const row = this.el(list, "div", "row");
        const label = this.el(row, "div");
        if (name) {
          const link = this.el(label, "a", "", name);
          link.href = `https://github.com/${name}`;
          link.target = "_blank";
          link.rel = "noopener";
        } else {
          this.el(label, "span", "", t.bundled);
        }
        this.el(row, "span", "muted", count === null ? t.unread : `${count} ${name ? t.files : t.sets}`);
        if (removable) {
          this.button(row, {
            icon: "mdi:delete", label: t.del, cls: "danger",
            press: () => this.act(status, async () => {
              await this.call("remove_source", { source: name });
              await fill();
            }),
          });
        }
      }
    };
    this.button(form, {
      label: t.addsource, cls: "filled",
      press: () => this.act(status, async () => {
        status.textContent = t.loading;
        await this.call("add_source", { source: input.value });
        input.value = "";
        await fill();
      }),
    });
    await this.act(status, fill);
  }

  device(page, device) {
    const t = this.t;
    const box = this.el(page, "div", "box");
    if (device.entity_id) {
      const card = this.el(box, "smart-ir-hub-remote");
      card.setConfig({ entity: device.entity_id });
      card.hass = this._hass;
      this.cards.push(card);
    } else {
      this.el(box, "div", "status", `${device.title} — ${t.offline}`);
    }
    const tools = this.el(box, "div", "tools");
    const form = this.el(box, "div", "form");
    const status = this.el(box, "div", "status");
    const id = { entry_id: device.entry_id };
    const open = (build) => () => {
      form.textContent = "";
      status.textContent = "";
      build(form);
    };

    if (device.can_learn) {
      this.button(tools, {
        icon: "mdi:record-rec", label: t.learn, press: open(() => {
          const row = this.el(form, "div", "row");
          const input = this.el(row, "input");
          input.placeholder = t.name;
          this.button(row, {
            label: t.learn, cls: "filled", press: () => {
              if (!input.value.trim()) return input.focus();
              status.textContent = t.listening;
              this.act(status, async () => {
                const { heard } = await this.call("learn", { ...id, name: input.value });
                if (!heard) return t.silent;
                setTimeout(() => this.load(), 1500);
                return "";
              });
            },
          });
        }),
      });
    }
    this.button(tools, {
      icon: "mdi:content-paste", label: t.paste, press: open(() => {
        const name = this.el(this.el(form, "div", "row"), "input");
        name.placeholder = t.name;
        const area = this.el(this.el(form, "div", "row"), "textarea");
        area.placeholder = t.code;
        this.button(this.el(form, "div", "row"), {
          label: t.save, cls: "filled", press: () => this.act(status, async () => {
            await this.call("add", { ...id, name: name.value, text: area.value });
          }, true),
        });
      }),
    });
    const learned = device.keys;
    if (learned.length) {
      this.button(tools, {
        icon: "mdi:pencil", label: t.edit, press: open(() => {
          for (const key of learned) {
            const row = this.el(form, "div", "row");
            const input = this.el(row, "input");
            input.value = key;
            this.button(row, {
              label: t.rename, press: () => this.act(status, async () => {
                await this.call("rename", { ...id, key, name: input.value });
              }, true),
            });
            this.button(row, {
              label: t.del, cls: "danger", press: (text) => {
                if (text.textContent !== t.sure) {
                  text.textContent = t.sure;
                  return;
                }
                this.act(status, async () => { await this.call("delete", { ...id, key }); }, true);
              },
            });
          }
        }),
      });
    }
    this.button(tools, {
      icon: "mdi:export-variant", label: t.export, press: () => this.act(status, async () => {
        const data = await this.call("export", id);
        form.textContent = "";
        this.el(form, "p", "status", t.copy);
        const area = this.el(this.el(form, "div", "row"), "textarea");
        area.value = JSON.stringify(data);
        area.readOnly = true;
        area.addEventListener("focus", () => area.select());
      }),
    });
    if (device.device_id) {
      this.button(tools, {
        icon: "mdi:cog", label: t.settings, press: () => this.go(`/config/devices/device/${device.device_id}`),
      });
    }
  }
}

if (!customElements.get("smart-ir-hub-panel")) {
  customElements.define("smart-ir-hub-panel", SmartIrHubPanel);
}
