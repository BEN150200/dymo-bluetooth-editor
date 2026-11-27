"use strict";

const STORAGE_KEY = "dymo-label-design-v1";
const $ = (selector) => document.querySelector(selector);

let fonts = [];
let design = null;

// ---------------------------------------------------------------- schema

const OPTIONS = {
  align: [["left", "Left"], ["center", "Center"], ["right", "Right"]],
  valign: [["top", "Top"], ["center", "Middle"], ["bottom", "Bottom"]],
  border: [["none", "None"], ["box", "Box"], ["rounded", "Rounded"], ["double", "Double"]],
  resample: [["smooth", "Smooth"], ["nearest", "Pixel (nearest)"]],
};

const hasBorder = (d) => d.border.style !== "none";

const GLOBAL_FIELDS = [
  { key: "border.style", label: "Border", type: "select", options: OPTIONS.border },
  { key: "border.thickness", label: "Border thickness", type: "number", min: 1, max: 6, when: hasBorder },
  { key: "border.padding", label: "Border padding", type: "number", min: 0, max: 10, when: hasBorder },
  { key: "border.radius", label: "Corner radius", type: "number", min: 0, max: 15, when: (d) => d.border.style === "rounded" },
  { key: "margin", label: "End margin (px)", type: "number", min: 0, max: 300 },
  { key: "gap", label: "Gap between blocks", type: "number", min: 0, max: 200 },
  { key: "min_width", label: "Min length (px)", type: "number", min: 0, max: 4000, hint: "0 = fit content" },
  { key: "align", label: "Content align", type: "select", options: OPTIONS.align },
  { key: "stretch", label: "Horizontal stretch", type: "number", min: 1, max: 4, hint: "×2 keeps the print from looking squashed" },
  { key: "timeout", label: "Printer search (s)", type: "number", min: 2, max: 60 },
  { key: "invert", label: "Invert whole label", type: "check", wide: true },
];

const PLACEMENT_FIELDS = [
  { key: "valign", label: "Vertical align", type: "select", options: OPTIONS.valign },
  { key: "offset_y", label: "Y offset", type: "number", min: -30, max: 30 },
  { key: "pad", label: "Side padding", type: "number", min: 0, max: 100 },
  { key: "invert", label: "Inverted", type: "check" },
];

const BLOCK_TYPES = {
  text: {
    title: "Text",
    summary: (b) => (b.text || "").replace(/\n/g, " ⏎ ") + "  ·  " + fontName(b.font),
    defaults: () => ({
      type: "text", text: "Hello", font: defaultFont(), size: 16, scale: 1,
      letter_spacing: 0, line_spacing: 1, emoji_size: 0, align: "left",
      bold: false, underline: false, strike: false,
      valign: "center", offset_y: 0, pad: 0, invert: false,
    }),
    fields: [
      { key: "text", label: "Text", type: "textarea", wide: true },
      { key: "font", label: "Font", type: "font", wide: true },
      { key: "size", label: "Size (px)", type: "number", min: 1, max: 300, when: (b) => fontKind(b.font) !== "bitmap", hint: "pixel fonts: use their native size" },
      { key: "scale", label: "Scale ×", type: "number", min: 1, max: 6 },
      { key: "letter_spacing", label: "Letter spacing", type: "number", min: -10, max: 50 },
      { key: "line_spacing", label: "Line spacing", type: "number", min: -10, max: 50 },
      { key: "emoji_size", label: "Emoji size (px)", type: "number", min: 0, max: 30, hint: "0 = match the text" },
      { key: "align", label: "Line align", type: "select", options: OPTIONS.align },
      { key: "bold", label: "Bold", type: "check" },
      { key: "underline", label: "Underline", type: "check" },
      { key: "strike", label: "Strikethrough", type: "check" },
      ...PLACEMENT_FIELDS,
    ],
  },
  image: {
    title: "Image",
    summary: (b) => b.name || "no file",
    defaults: () => ({
      type: "image", image: null, name: "", height: 0, resample: "smooth",
      dither: true, threshold: 128, valign: "center", offset_y: 0, pad: 0, invert: false,
    }),
    fields: [
      { key: "image", label: "File", type: "image", wide: true },
      { key: "height", label: "Height (0 = max)", type: "number", min: 0, max: 30 },
      { key: "resample", label: "Scaling", type: "select", options: OPTIONS.resample },
      { key: "dither", label: "Dithering", type: "check" },
      { key: "threshold", label: "Threshold", type: "number", min: 0, max: 255, when: (b) => !b.dither },
      ...PLACEMENT_FIELDS,
    ],
  },
  space: {
    title: "Space",
    summary: (b) => `${b.width} px`,
    defaults: () => ({ type: "space", width: 10 }),
    fields: [{ key: "width", label: "Width (px)", type: "number", min: 0, max: 2000 }],
  },
  separator: {
    title: "Separator",
    summary: (b) => `${b.thickness} px line`,
    defaults: () => ({ type: "separator", thickness: 1, pad: 2 }),
    fields: [
      { key: "thickness", label: "Thickness", type: "number", min: 1, max: 20 },
      { key: "pad", label: "Side padding", type: "number", min: 0, max: 100 },
    ],
  },
};

function defaultDesign() {
  return {
    stretch: 2, margin: 4, gap: 4, min_width: 0, align: "center", invert: false, timeout: 10,
    border: { style: "none", thickness: 1, padding: 1, radius: 4 },
    blocks: [BLOCK_TYPES.text.defaults()],
  };
}

function normalize(raw) {
  const base = defaultDesign();
  const d = { ...base, ...raw, border: { ...base.border, ...(raw.border || {}) } };
  d.blocks = (Array.isArray(raw.blocks) ? raw.blocks : base.blocks)
    .filter((b) => b && BLOCK_TYPES[b.type])
    .map((b) => ({ ...BLOCK_TYPES[b.type].defaults(), ...b }));
  return d;
}

// ---------------------------------------------------------------- helpers

const getPath = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
function setPath(obj, path, value) {
  const keys = path.split(".");
  const last = keys.pop();
  keys.reduce((o, k) => (o[k] ??= {}), obj)[last] = value;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

const fontById = (id) => fonts.find((f) => f.id === id);
const fontKind = (id) => fontById(id)?.kind;
const fontName = (id) => fontById(id)?.name || "(missing font)";

function defaultFont() {
  const own = fonts.find((f) => f.group === "app" || f.group === "user");
  const mono = fonts.find((f) => /mono/i.test(f.name) && !/bold|italic|oblique/i.test(f.name));
  return (own || mono || fonts[0])?.id ?? null;
}

async function api(url, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({ error: res.statusText }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function readAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function setStatus(message, kind = "") {
  const box = $("#status");
  box.hidden = !message;
  box.textContent = message || "";
  box.className = `status ${kind}`;
}

// ---------------------------------------------------------------- forms

function fontSelect(current, onChange) {
  const select = el("select", { onchange: () => onChange(select.value) });
  const groups = [
    ["app", "Your fonts (uploaded)"],
    ["user", "Your fonts (~/.local/share/fonts)"],
    ["bitmap", "System bitmap fonts"],
    ["system", "System fonts"],
  ];
  if (current && !fontById(current)) {
    select.append(el("option", { value: current }, `(missing) ${current.split("/").pop()}`));
  }
  for (const [group, label] of groups) {
    const list = fonts.filter((f) => f.group === group);
    if (!list.length) continue;
    const optgroup = el("optgroup", { label });
    for (const f of list) optgroup.append(el("option", { value: f.id }, f.name));
    select.append(optgroup);
  }
  select.value = current ?? "";
  return select;
}

function imagePicker(block, onChange) {
  const input = el("input", { type: "file", accept: "image/*", hidden: "" });
  const name = el("span", {}, block.name || "No file selected");
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    try {
      const { id } = await api("/api/images", { filename: file.name, data: await readAsBase64(file) });
      block.name = file.name;
      onChange(id);
    } catch (err) {
      setStatus(err.message, "error");
    }
  });
  return el("div", { class: "file-row" },
    el("button", { type: "button", onclick: () => input.click() }, "Choose…"), name, input);
}

function field(target, def, onChange) {
  const value = getPath(target, def.key);
  const update = (v, structural = false) => { setPath(target, def.key, v); onChange(structural); };
  let input;
  switch (def.type) {
    case "textarea":
      input = el("textarea", { rows: 2, oninput: () => update(input.value) });
      input.value = value ?? "";
      break;
    case "number":
      input = el("input", {
        type: "number", min: def.min, max: def.max, step: 1,
        oninput: () => {
          const n = parseInt(input.value, 10);
          if (!Number.isNaN(n)) update(n);
        },
      });
      input.value = value ?? 0;
      break;
    case "select":
      input = el("select", { onchange: () => update(input.value, true) },
        ...def.options.map(([v, label]) => el("option", { value: v }, label)));
      input.value = value;
      break;
    case "check":
      input = el("input", { type: "checkbox", onchange: () => update(input.checked, true) });
      input.checked = Boolean(value);
      return el("label", { class: `field check${def.wide ? " wide" : ""}` }, input, def.label);
    case "font":
      input = fontSelect(value, (v) => update(v, true));
      break;
    case "image":
      input = imagePicker(target, (v) => update(v, true));
      return el("div", { class: "field wide" }, def.label, input);
  }
  return el("label", { class: `field${def.wide ? " wide" : ""}` },
    def.label, input, def.hint ? el("span", { class: "hint" }, def.hint) : null);
}

function renderFields(container, target, defs, onChange) {
  container.replaceChildren(
    ...defs.filter((def) => !def.when || def.when(target)).map((def) => field(target, def, onChange)));
}

function renderGlobal() {
  renderFields($("#global-fields"), design, GLOBAL_FIELDS, changed);
}

function moveBlock(index, delta) {
  const target = index + delta;
  if (target < 0 || target >= design.blocks.length) return;
  const [block] = design.blocks.splice(index, 1);
  design.blocks.splice(target, 0, block);
  changed(true);
}

function renderBlocks() {
  const container = $("#blocks");
  if (!design.blocks.length) {
    container.replaceChildren(el("div", { class: "empty" }, "No blocks yet. Add text, an image, a space or a separator."));
    return;
  }
  container.replaceChildren(...design.blocks.map((block, index) => {
    const type = BLOCK_TYPES[block.type];
    const summary = el("span", { class: "summary" }, type.summary(block));
    const fieldsBox = el("div", { class: "fields" });
    const onChange = (structural) => {
      summary.textContent = type.summary(block);
      if (structural) renderFields(fieldsBox, block, type.fields, onChange);
      changed(false);
    };
    renderFields(fieldsBox, block, type.fields, onChange);
    const tools = el("div", { class: "tools" },
      el("button", { class: "icon", title: "Move up", onclick: () => moveBlock(index, -1) }, "↑"),
      el("button", { class: "icon", title: "Move down", onclick: () => moveBlock(index, 1) }, "↓"),
      el("button", {
        class: "icon", title: block.hidden ? "Show" : "Hide",
        onclick: () => { block.hidden = !block.hidden; changed(true); },
      }, block.hidden ? "◌" : "●"),
      el("button", {
        class: "icon", title: "Duplicate",
        onclick: () => { design.blocks.splice(index + 1, 0, structuredClone(block)); changed(true); },
      }, "⧉"),
      el("button", {
        class: "icon danger", title: "Delete",
        onclick: () => { design.blocks.splice(index, 1); changed(true); },
      }, "✕"));
    return el("div", { class: `block${block.hidden ? " hidden-block" : ""}` },
      el("div", { class: "block-head" }, el("span", { class: "title" }, type.title), summary, tools),
      fieldsBox);
  }));
}

function renderAll() {
  renderGlobal();
  renderBlocks();
}

// ---------------------------------------------------------------- preview

let previewTimer = null;
let previewSeq = 0;
let lastSize = [0, 0];

function changed(structural = false) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(design));
  if (structural === true) renderAll();
  clearTimeout(previewTimer);
  previewTimer = setTimeout(updatePreview, 120);
}

function applyZoom() {
  const zoom = Number($("#zoom").value);
  const img = $("#preview");
  img.style.width = `${lastSize[0] * zoom}px`;
  img.style.height = `${lastSize[1] * zoom}px`;
  $(".tape").style.padding = `${zoom * 1.5}px 0`;
}

async function updatePreview() {
  const seq = ++previewSeq;
  try {
    const result = await api("/api/render", { design });
    if (seq !== previewSeq) return;
    $("#preview").src = `data:image/png;base64,${result.png}`;
    lastSize = [result.width, result.height];
    applyZoom();
    $("#info").textContent =
      `${result.width} × ${result.height} px  ·  printed length ${result.printed_width} px (stretch ×${design.stretch})`;
    $("#warnings").replaceChildren(...result.warnings.map((w) => el("li", {}, w)));
  } catch (err) {
    if (seq === previewSeq) $("#warnings").replaceChildren(el("li", {}, err.message));
  }
}

// ---------------------------------------------------------------- actions

async function printLabel() {
  const button = $("#btn-print");
  if (button.disabled) return;
  button.disabled = true;
  setStatus("Looking for the printer…", "busy");
  try {
    const { result } = await api("/api/print", { design });
    if (result === "SUCCESS") setStatus("Printed ✓", "ok");
    else setStatus(`The printer replied: ${result}`, "error");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function uploadFont(file) {
  setStatus(`Adding ${file.name}…`, "busy");
  try {
    const result = await api("/api/fonts", { filename: file.name, data: await readAsBase64(file) });
    fonts = result.fonts;
    setStatus(`Font added: ${result.font.name}`, "ok");
    renderAll();
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function exportDesign() {
  const blob = new Blob([JSON.stringify(design, null, 2)], { type: "application/json" });
  const link = el("a", { href: URL.createObjectURL(blob), download: "label.json" });
  link.click();
  URL.revokeObjectURL(link.href);
}

async function importDesign(file) {
  try {
    design = normalize(JSON.parse(await file.text()));
    changed(true);
    setStatus(`Loaded ${file.name}`, "ok");
  } catch (err) {
    setStatus(`Could not load ${file.name}: ${err.message}`, "error");
  }
}

function bindToolbar() {
  $("#btn-print").addEventListener("click", printLabel);
  $("#btn-export").addEventListener("click", exportDesign);
  $("#btn-new").addEventListener("click", () => {
    if (!confirm("Discard the current label and start a new one?")) return;
    design = defaultDesign();
    changed(true);
  });
  $("#btn-font").addEventListener("click", () => $("#file-font").click());
  $("#btn-import").addEventListener("click", () => $("#file-design").click());
  $("#file-font").addEventListener("change", (e) => {
    if (e.target.files[0]) uploadFont(e.target.files[0]);
    e.target.value = "";
  });
  $("#file-design").addEventListener("change", (e) => {
    if (e.target.files[0]) importDesign(e.target.files[0]);
    e.target.value = "";
  });
  for (const button of document.querySelectorAll("[data-add]")) {
    button.addEventListener("click", () => {
      design.blocks.push(BLOCK_TYPES[button.dataset.add].defaults());
      changed(true);
    });
  }
  $("#zoom").addEventListener("input", applyZoom);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      printLabel();
    }
  });
}

async function init() {
  bindToolbar();
  try {
    fonts = (await api("/api/fonts")).fonts;
  } catch (err) {
    setStatus(`Could not load fonts: ${err.message}`, "error");
  }
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    design = saved ? normalize(JSON.parse(saved)) : defaultDesign();
  } catch {
    design = defaultDesign();
  }
  renderAll();
  updatePreview();
}

init();
