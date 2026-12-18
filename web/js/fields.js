/* Module settings: schema → form controls, with local mutation and autosave hooks. */

import { icon } from "./icons.js";
import { esc } from "./ui.js";

const STACK_TYPES = new Set(["textarea", "list", "words", "multi"]);
const HEX_RE = /^#[0-9a-fA-F]{6}$/;

/* ----------------------------------------------------------- source data */

export function channelOptions(data, kind = "text") {
  const type = kind === "voice" ? "voice" : kind === "category" ? "category" : "text";
  return (data.channels || []).filter((channel) => channel.type === type);
}

export function roleOptions(data) {
  return data.roles || [];
}

function groupsForSource(data, source) {
  if (!source || source === "roles") {
    return [
      {
        label: null,
        options: roleOptions(data).map((role) => ({
          value: role.id,
          label: role.name,
          color: role.color,
          kind: "role",
        })),
      },
    ];
  }

  if (source === "categories") {
    return [
      {
        label: null,
        options: channelOptions(data, "category").map((channel) => ({
          value: channel.id,
          label: channel.name,
          kind: "category",
        })),
      },
    ];
  }

  const voice = source === "voice-channels";
  const channels = channelOptions(data, voice ? "voice" : "text");
  const groups = new Map();
  for (const channel of channels) {
    const key = channel.category || (voice ? "Voice" : "Text channels");
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({
      value: channel.id,
      label: channel.name,
      kind: voice ? "voice" : "text",
    });
  }
  return [...groups.entries()].map(([label, options]) => ({ label, options }));
}

function optionLabel(option, source) {
  if (source === "roles" || option.kind === "role") return option.label;
  if (option.kind === "voice") return option.label;
  if (option.kind === "category") return option.label;
  return option.label;
}

function flatOptions(data, source) {
  return groupsForSource(data, source).flatMap((group) => group.options);
}

/* -------------------------------------------------------------- controls */

function attrsFor(field, scope) {
  const base = `data-type="${field.type}" data-key="${esc(scope?.listKey ?? field.key)}"`;
  if (!scope) return base;
  return `${base} data-scope="list" data-index="${scope.index}" data-sub="${esc(field.key)}"`;
}

function labelForOption(option, source) {
  if (source === "roles" || option.kind === "role") {
    return `<span class="swatch" style="background:${esc(option.color || "#94a3b8")}"></span>${esc(option.label)}`;
  }
  if (source === "text-channels" || option.kind === "text") {
    return `<span class="mono" style="color:var(--faint)">#</span>${esc(option.label)}`;
  }
  if (option.kind === "voice") {
    return `${icon("volume", 12)}${esc(option.label)}`;
  }
  return esc(option.label);
}

function renderSelect(field, value, data, scope) {
  const source = field.source;
  const groups = field.options
    ? [{ label: null, options: field.options }]
    : groupsForSource(data, source);
  const numeric = !!(field.options && field.options.some((option) => typeof option.value === "number"));
  const current = value == null ? "" : String(value);
  const emptyLabel = field.include_none || source ? "Not set" : "Select…";

  let body = `<option value="">${esc(emptyLabel)}</option>`;
  for (const group of groups) {
    if (!group.options.length) continue;
    if (group.label) body += `<optgroup label="${esc(group.label)}">`;
    for (const option of group.options) {
      const selected = String(option.value) === current ? " selected" : "";
      const label = option.kind || source ? option.label : option.label;
      body += `<option value="${esc(option.value)}"${selected}>${esc(label)}</option>`;
    }
    if (group.label) body += "</optgroup>";
  }

  if (!groups.some((group) => group.options.length) && !field.options) {
    body += `<option value="" disabled>No options available yet</option>`;
  }

  return `<select class="select" ${attrsFor(field, scope)} ${numeric ? 'data-numeric="true"' : ""} aria-label="${esc(field.label)}">${body}</select>`;
}

function renderColor(field, value, scope) {
  const color = HEX_RE.test(String(value || "")) ? String(value) : "#c8f56a";
  return `
    <div class="color-field">
      <label class="color-swatch" title="Pick a colour">
        <input type="color" value="${esc(color)}" data-type="color-picker" data-key="${esc(scope?.listKey ?? field.key)}"
          ${scope ? `data-scope="list" data-index="${scope.index}" data-sub="${esc(field.key)}"` : ""}
          aria-label="${esc(field.label)} picker" />
      </label>
      <input class="input mono-input color-hex" type="text" value="${esc(color)}" maxlength="7" spellcheck="false"
        ${attrsFor({ ...field, type: "color-text" }, scope)} aria-label="${esc(field.label)} hex value" />
    </div>`;
}

function renderSlider(field, value, scope) {
  const min = field.min ?? 0;
  const max = field.max ?? 100;
  const step = field.step ?? 1;
  const numeric = Number.isFinite(Number(value)) ? Number(value) : min;
  const fill = ((numeric - min) / Math.max(1, max - min)) * 100;
  const suffix = field.suffix ? ` ${field.suffix}` : "";
  return `
    <div class="slider-field">
      <input class="range" type="range" min="${min}" max="${max}" step="${step}" value="${numeric}"
        style="--fill:${fill}%" ${attrsFor(field, scope)} aria-label="${esc(field.label)}" />
      <output class="slider-value" data-slider-output>${esc(numeric)}${esc(suffix)}</output>
    </div>`;
}

function renderWords(field, value, scope) {
  const words = Array.isArray(value) ? value : [];
  return `
    <div class="words-field" data-words data-key="${esc(field.key)}">
      ${words
        .map(
          (word) => `<span class="word-chip">${esc(word)}
            <button type="button" data-type="word-remove" data-word="${esc(word)}" aria-label="Remove ${esc(word)}">${icon("x", 10)}</button>
          </span>`
        )
        .join("")}
      <input class="words-input" type="text" data-type="words-input" data-key="${esc(field.key)}"
        placeholder="${esc(field.placeholder || "Type a phrase and press Enter")}" aria-label="${esc(field.label)}" />
    </div>`;
}

function renderMulti(field, value, data, scope) {
  const selected = new Set((Array.isArray(value) ? value : []).map(String));
  const options = flatOptions(data, field.source);
  const selectedOptions = options.filter((option) => selected.has(String(option.value)));
  const summary =
    selectedOptions.length === 0
      ? "None selected"
      : selectedOptions.length === 1
        ? selectedOptions[0].label
        : `${selectedOptions.length} selected`;
  const triggerIcon = field.source === "roles" ? "badge" : field.source === "categories" ? "layout" : "hash";

  return `
    <div class="multi" data-multi data-key="${esc(field.key)}" ${scope ? `data-scope="list" data-index="${scope.index}"` : ""}>
      <button class="multi-trigger" type="button" data-type="multi-toggle" aria-haspopup="listbox">
        <span class="multi-trigger-copy">${icon(triggerIcon, 13)}<strong>${esc(summary)}</strong></span>
        ${icon("chevron-down", 14)}
      </button>
      <div class="multi-panel" role="listbox" aria-multiselectable="true">
        ${
          options.length
            ? options
                .map(
                  (option) => `
              <label class="multi-option">
                <input type="checkbox" data-type="multi-option" data-key="${esc(field.key)}"
                  data-value="${esc(option.value)}" ${selected.has(String(option.value)) ? "checked" : ""} />
                <span class="multi-check">${icon("check", 10)}</span>
                ${labelForOption(option, field.source)}
              </label>`
                )
                .join("")
            : `<div class="multi-empty">Nothing to choose from yet.</div>`
        }
      </div>
    </div>`;
}

function listTitle(field, item) {
  try {
    return field.item_title ? field.item_title(item) : field.label;
  } catch (error) {
    return field.label;
  }
}

function nestedFieldsHtml(field, item, index, data) {
  let html = "";
  let cursor = 0;
  while (cursor < field.fields.length) {
    const current = field.fields[cursor];
    const next = field.fields[cursor + 1];
    if (current.half && next?.half) {
      html += `<div class="field-row">
        ${renderField(current, item?.[current.key], data, { listKey: field.key, index })}
        ${renderField(next, item?.[next.key], data, { listKey: field.key, index })}
      </div>`;
      cursor += 2;
      continue;
    }
    html += renderField(current, item?.[current.key], data, { listKey: field.key, index });
    cursor += 1;
  }
  return html;
}

function listItemsHtml(field, items, data, openIndex = -1) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) {
    return `<div class="list-empty">Nothing here yet. Add the first entry with the button below.</div>`;
  }

  return list
    .map((item, index) => {
      const title = listTitle(field, item);
      return `
        <div class="list-item${index === openIndex ? " open" : ""}" data-list-item data-key="${esc(field.key)}" data-index="${index}">
          <div class="list-item-head" data-type="list-toggle">
            <span class="list-item-grip">${String(index + 1).padStart(2, "0")}</span>
            <span class="list-item-title">${esc(title)}</span>
            <span class="list-item-meta">${index === openIndex ? "editing" : "edit"}</span>
            <button class="list-item-remove" type="button" data-type="list-remove" data-key="${esc(field.key)}" data-index="${index}" aria-label="Remove entry">${icon("trash", 13)}</button>
            ${icon("chevron-down", 14)}
          </div>
          <div class="list-item-body">
            ${nestedFieldsHtml(field, item, index, data)}
          </div>
        </div>`;
    })
    .join("");
}

function renderList(field, value, data) {
  const items = Array.isArray(value) ? value : [];
  return `
    <div class="list-editor" data-list-editor data-key="${esc(field.key)}">
      ${listItemsHtml(field, items, data)}
    </div>
    <button class="btn dashed" type="button" data-type="list-add" data-key="${esc(field.key)}">
      ${icon("plus", 14)} ${esc(field.add_label || "Add entry")}
    </button>`;
}

function controlFor(field, value, data, scope) {
  switch (field.type) {
    case "toggle":
      return `<button type="button" class="switch ${value ? "is-on" : ""}" role="switch" aria-checked="${value ? "true" : "false"}"
        aria-label="${esc(field.label)}" ${attrsFor({ ...field, type: "toggle" }, scope)}><span></span></button>`;
    case "number": {
      const input = `<input class="input" type="number" inputmode="numeric" value="${value ?? field.min ?? 0}"
        min="${field.min ?? ""}" max="${field.max ?? ""}" ${attrsFor(field, scope)} aria-label="${esc(field.label)}" />`;
      return field.suffix
        ? `<span class="number-field">${input}<span class="number-unit">${esc(field.suffix)}</span></span>`
        : input;
    }
    case "textarea":
      return `<textarea class="textarea" rows="${field.rows || 4}" maxlength="${field.maxlength || 2000}"
        placeholder="${esc(field.placeholder || "")}" ${attrsFor(field, scope)} aria-label="${esc(field.label)}">${esc(value ?? "")}</textarea>`;
    case "select":
      return renderSelect(field, value, data, scope);
    case "color":
      return renderColor(field, value, scope);
    case "slider":
      return renderSlider(field, value, scope);
    case "words":
      return renderWords(field, value, scope);
    case "multi":
      return renderMulti(field, value, data, scope);
    case "list":
      return renderList(field, value, data);
    default:
      return `<input class="input" type="text" value="${esc(value ?? "")}" maxlength="${field.maxlength || 2000}"
        placeholder="${esc(field.placeholder || "")}" ${attrsFor(field, scope)} aria-label="${esc(field.label)}" />`;
  }
}

export function renderField(field, value, data, scope = null) {
  const stacked = STACK_TYPES.has(field.type);
  const controlClass = stacked ? "field-control grow" : field.type === "toggle" ? "field-control toggle" : "field-control";
  return `
    <div class="field type-${field.type}${stacked ? " stack" : ""}" data-field-wrap="${esc(field.key)}">
      <div class="field-main">
        <div class="field-copy">
          <div class="field-label">${esc(field.label)}</div>
          ${field.desc ? `<p class="field-desc">${esc(field.desc)}</p>` : ""}
        </div>
        <div class="${controlClass}">
          ${controlFor(field, value, data, scope)}
        </div>
      </div>
      <div class="field-error">${icon("alert", 12)}<span>Check this value.</span></div>
    </div>`;
}

export function renderModuleForm(module, config, data) {
  return module.sections
    .map(
      (section, index) => `
      <section class="settings-card" data-section="${esc(section.id)}">
        <div class="settings-head">
          <div class="settings-head-copy">
            <h2>${esc(section.title)}</h2>
            ${section.desc ? `<p>${esc(section.desc)}</p>` : ""}
          </div>
          <span class="settings-index">${String(index + 1).padStart(2, "0")}</span>
        </div>
        <div class="settings-body">
          ${section.fields.map((field) => renderField(field, config[field.key], data)).join("")}
        </div>
      </section>`
    )
    .join("");
}

/* -------------------------------------------------------------- binding */

function findField(module, key) {
  for (const section of module.sections) {
    for (const field of section.fields) {
      if (field.key === key) return field;
      if (field.type === "list") {
        const nested = field.fields?.find((child) => child.key === key);
        if (nested) return nested;
      }
    }
  }
  return null;
}

function setScopedValue(config, dataset, value) {
  if (dataset.scope === "list") {
    const list = config[dataset.key];
    const item = Array.isArray(list) ? list[Number(dataset.index)] : null;
    if (item) item[dataset.sub] = value;
    return;
  }
  config[dataset.key] = value;
}

function markError(wrapper, message) {
  if (!wrapper) return;
  if (message) {
    wrapper.classList.add("has-error");
    const span = wrapper.querySelector(".field-error span");
    if (span) span.textContent = message;
  } else {
    wrapper.classList.remove("has-error");
  }
}

function refreshWords(container, values) {
  container.querySelectorAll(".word-chip").forEach((chip) => chip.remove());
  const input = container.querySelector(".words-input");
  for (const word of values) {
    const chip = document.createElement("span");
    chip.className = "word-chip";
    chip.innerHTML = `${esc(word)}<button type="button" data-type="word-remove" data-word="${esc(word)}" aria-label="Remove ${esc(word)}">${icon("x", 10)}</button>`;
    input.before(chip);
  }
}

function updateMultiTrigger(multi, values, data, field) {
  const options = flatOptions(data, field?.source);
  const selected = options.filter((option) => values.map(String).includes(String(option.value)));
  const summary =
    selected.length === 0 ? "None selected" : selected.length === 1 ? selected[0].label : `${selected.length} selected`;
  const strong = multi.querySelector(".multi-trigger-copy strong");
  if (strong) strong.textContent = summary;
}

export function bindModuleForm(root, { module, config, data, onChange }) {
  const emit = (key) => onChange?.(key);

  const rerenderList = (listKey, openIndex = -1) => {
    const field = findField(module, listKey);
    const container = root.querySelector(`[data-list-editor][data-key="${CSS.escape(listKey)}"]`);
    if (!field || !container) return;
    container.innerHTML = listItemsHtml(field, config[listKey], data, openIndex);
  };

  const closeMultis = (except) => {
    root.querySelectorAll(".multi.open").forEach((multi) => {
      if (multi !== except) multi.classList.remove("open");
    });
  };

  root.addEventListener("input", (event) => {
    const control = event.target.closest("[data-type]");
    if (!control || !root.contains(control)) return;
    const type = control.dataset.type;
    const wrapper = control.closest(".field");

    if (type === "text" || type === "textarea") {
      setScopedValue(config, control.dataset, control.value);
      if (type === "text" && control.dataset.sub === "color") {
        /* handled below */
      }
      refreshListTitle(control, config, module);
      emit(control.dataset.key);
      return;
    }

    if (type === "number") {
      const raw = control.value.trim();
      if (raw === "" || raw === "-") return;
      const value = Number.parseInt(raw, 10);
      if (!Number.isFinite(value)) return;
      setScopedValue(config, control.dataset, value);
      refreshListTitle(control, config, module);
      emit(control.dataset.key);
      return;
    }

    if (type === "slider") {
      const value = Number(control.value);
      setScopedValue(config, control.dataset, value);
      const output = control.closest(".slider-field")?.querySelector("[data-slider-output]");
      if (output) output.textContent = `${value}${fieldSuffix(module, control.dataset) ? ` ${fieldSuffix(module, control.dataset)}` : ""}`;
      control.style.setProperty("--fill", `${((value - Number(control.min)) / Math.max(1, Number(control.max) - Number(control.min))) * 100}%`);
      markError(wrapper, "");
      emit(control.dataset.key);
      return;
    }

    if (type === "color-picker" || type === "color-text") {
      const value = control.value.trim();
      const colorField = control.closest(".color-field");
      if (type === "color-picker" && colorField) {
        const text = colorField.querySelector('[data-type="color-text"]');
        if (text) text.value = value;
      }
      if (type === "color-text" && colorField) {
        const picker = colorField.querySelector('[data-type="color-picker"]');
        if (picker && HEX_RE.test(value)) picker.value = value;
      }
      if (HEX_RE.test(value)) {
        setScopedValue(config, control.dataset, value.toLowerCase());
        markError(wrapper, "");
        emit(control.dataset.key);
      } else if (type === "color-text") {
        markError(wrapper, "Use a 6-digit hex colour like #c8f56a.");
      }
      return;
    }
  });

  root.addEventListener("change", (event) => {
    const control = event.target.closest("[data-type]");
    if (!control || !root.contains(control)) return;
    const type = control.dataset.type;

    if (type === "select") {
      const value = control.dataset.numeric === "true" ? Number(control.value) : control.value;
      setScopedValue(config, control.dataset, value);
      refreshListTitle(control, config, module);
      emit(control.dataset.key);
      return;
    }

    if (type === "multi-option") {
      const multi = control.closest(".multi");
      const key = control.dataset.key;
      const values = [...multi.querySelectorAll('[data-type="multi-option"]:checked')].map((node) => node.dataset.value);
      setScopedValue(config, control.dataset, values);
      const field = findField(module, key);
      updateMultiTrigger(multi, values, data, field);
      emit(key);
      return;
    }

    if (type === "color-text") {
      const wrapper = control.closest(".field");
      if (!HEX_RE.test(control.value.trim())) {
        markError(wrapper, "Use a 6-digit hex colour like #c8f56a.");
      } else {
        markError(wrapper, "");
      }
      return;
    }

    if (type === "number") {
      const value = Number(control.value);
      if (Number.isFinite(value)) {
        setScopedValue(config, control.dataset, value);
        refreshListTitle(control, config, module);
        emit(control.dataset.key);
      }
    }
  });

  root.addEventListener("keydown", (event) => {
    const control = event.target.closest('[data-type="words-input"]');
    if (!control) return;
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      const value = control.value.replace(/,/g, "").trim();
      control.value = "";
      if (!value) return;
      const key = control.dataset.key;
      const values = Array.isArray(config[key]) ? config[key] : [];
      if (values.some((word) => word.toLowerCase() === value.toLowerCase())) return;
      if (values.length >= 100) return;
      values.push(value);
      config[key] = values;
      refreshWords(control.closest("[data-words]"), values);
      emit(key);
      return;
    }
    if (event.key === "Backspace" && control.value === "") {
      const key = control.dataset.key;
      const values = Array.isArray(config[key]) ? config[key] : [];
      if (!values.length) return;
      event.preventDefault();
      values.pop();
      config[key] = values;
      refreshWords(control.closest("[data-words]"), values);
      emit(key);
    }
  });

  root.addEventListener("click", (event) => {
    const control = event.target.closest("[data-type]");
    if (!control || !root.contains(control)) {
      closeMultis(null);
      return;
    }
    const type = control.dataset.type;

    if (type === "toggle") {
      const key = control.dataset.key;
      if (control.dataset.scope === "list") {
        const list = config[key];
        const item = Array.isArray(list) ? list[Number(control.dataset.index)] : null;
        if (!item) return;
        item[control.dataset.sub] = !item[control.dataset.sub];
      } else {
        config[key] = !config[key];
      }
      control.classList.toggle("is-on", Boolean(readScoped(config, control.dataset)));
      control.setAttribute("aria-checked", String(Boolean(readScoped(config, control.dataset))));
      emit(key);
      return;
    }

    if (type === "multi-toggle") {
      const multi = control.closest(".multi");
      const isOpen = multi.classList.contains("open");
      closeMultis(multi);
      multi.classList.toggle("open", !isOpen);
      return;
    }

    if (type === "word-remove") {
      const words = control.closest("[data-words]");
      const key = words?.dataset.key;
      if (!key) return;
      const word = control.dataset.word;
      config[key] = (config[key] || []).filter((entry) => entry !== word);
      refreshWords(words, config[key]);
      emit(key);
      return;
    }

    if (type === "list-toggle") {
      const item = control.closest("[data-list-item]");
      const remove = event.target.closest('[data-type="list-remove"]');
      if (!item || remove) return;
      item.classList.toggle("open");
      const meta = item.querySelector(".list-item-meta");
      if (meta) meta.textContent = item.classList.contains("open") ? "editing" : "edit";
      return;
    }

    if (type === "list-remove") {
      event.stopPropagation();
      const key = control.dataset.key;
      const index = Number(control.dataset.index);
      const list = config[key];
      if (!Array.isArray(list)) return;
      list.splice(index, 1);
      rerenderList(key);
      emit(key);
      return;
    }

    if (type === "list-add") {
      const key = control.dataset.key;
      const field = findField(module, key);
      if (!field) return;
      const list = Array.isArray(config[key]) ? config[key] : [];
      if (list.length >= (field.max || 50)) return;
      const draft = field.new_item
        ? field.new_item({
            defaultTextChannel: (data.channels || []).find((channel) => channel.type === "text")?.id || "",
            defaultRole: (data.roles || []).find((role) => role.id !== "bots")?.id || "",
          })
        : {};
      list.push(draft);
      config[key] = list;
      rerenderList(key, list.length - 1);
      emit(key);
      return;
    }
  });

  root.addEventListener(
    "focusout",
    (event) => {
      const control = event.target.closest('input[data-type="number"]');
      if (!control) return;
      const wrapper = control.closest(".field");
      if (!HEX_RE.test("") && control.value.trim() === "") {
        control.value = String(readScoped(config, control.dataset) ?? 0);
      }
      markError(wrapper, "");
    },
    true
  );
}

function refreshListTitle(control, config, module) {
  if (control.dataset.scope !== "list") return;
  const itemEl = control.closest("[data-list-item]");
  const field = findField(module, control.dataset.key);
  if (!itemEl || !field) return;
  const item = config[control.dataset.key]?.[Number(control.dataset.index)];
  const titleEl = itemEl.querySelector(".list-item-title");
  if (item && titleEl) titleEl.textContent = listTitle(field, item);
}

function readScoped(config, dataset) {
  if (dataset.scope === "list") {
    const list = config[dataset.key];
    const item = Array.isArray(list) ? list[Number(dataset.index)] : null;
    return item ? item[dataset.sub] : undefined;
  }
  return config[dataset.key];
}

function fieldSuffix(module, dataset) {
  const field = findField(module, dataset.sub || dataset.key);
  return field?.suffix || "";
}
