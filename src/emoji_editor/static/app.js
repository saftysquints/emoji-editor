"use strict";

const $ = (sel) => document.querySelector(sel);
const state = {
  config: null,
  source: null, // upload response
  img: null, // HTMLImageElement of the first frame
  crop: null, // {x, y, w, h} in source pixels
  stack: [], // [{uid, name, params, enabled, collapsed}]
  gifUrl: null,
};
let uidCounter = 0;

// ---------------------------------------------------------------- setup

async function init() {
  state.config = await (await fetch("/api/config")).json();
  const { effects, presets, cutout, face } = state.config;
  state.effects = Object.fromEntries(effects.map((e) => [e.name, e]));

  for (const [key, p] of Object.entries(presets)) $("#preset").add(new Option(p.label, key));
  if (state.effects.overlay) $("#add-effect").add(new Option("🖼 Overlay image or GIF…", "overlay"));
  for (const e of effects) if (e.name !== "overlay") $("#add-effect").add(new Option(e.label, e.name));
  if (!cutout) {
    $("#cutout").disabled = true;
    $("#cutout-note").textContent = "Install with: uv sync --extra cutout";
  }
  if (!face) $("#btn-face").hidden = true;

  bindSliders(document);
  wireSource();
  wireEffects();
  wireExport();
  wirePlayer();
  $("#btn-reset").addEventListener("click", resetEditor);
  applyPreset("party-parrot");
}

function bindSliders(root) {
  root.querySelectorAll(".field.slider").forEach((field) => {
    const input = field.querySelector("input[type=range]");
    const out = field.querySelector("output");
    const show = () => (out.textContent = formatValue(input));
    input.addEventListener("input", show);
    show();
  });
}

function formatValue(input) {
  const v = Number(input.value);
  if (input.id === "delay") return `${v}ms`;
  if (input.id === "scale" || input.id === "feather") return `${Math.round(v * 100)}%`;
  return Number.isInteger(Number(input.step)) ? String(v) : v.toFixed(input.step.split(".")[1]?.length ?? 2);
}

// ---------------------------------------------------------------- source

function wireSource() {
  const drop = $("#drop");
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());
  $("#file").addEventListener("change", (e) => {
    if (e.target.files[0]) upload(e.target.files[0]);
    e.target.value = "";
  });
  drop.addEventListener("click", (e) => {
    if (state.source) e.preventDefault(); // clicks on the crop canvas shouldn't reopen the picker
  });
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    drop.classList.add("dragging");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("dragging");
    const file = e.dataTransfer.files[0];
    if (file) upload(file);
  });
  window.addEventListener("paste", (e) => {
    const file = [...(e.clipboardData?.files || [])].find((f) => f.type.startsWith("image/"));
    if (file) upload(file);
  });

  $("#btn-face").addEventListener("click", () => {
    if (!state.source?.head) return showError("No face found in this image — drag a box around it instead.");
    setCrop(boxToCrop(state.source.head));
  });
  $("#btn-full").addEventListener("click", () => setCrop(null));
  $("#btn-new").addEventListener("click", () => $("#file").click());
  $("#lock-square").addEventListener("change", () => {
    if ($("#lock-square").checked && state.crop) {
      const side = Math.min(state.crop.w, state.crop.h);
      setCrop({ ...state.crop, w: side, h: side });
    }
  });
  for (const id of ["#cutout", "#mask", "#feather", "#trim"]) {
    $(id).addEventListener("input", () => {
      drawCrop();
      scheduleRender();
    });
  }
  setupCropper();
}

let uploadToken = 0;

async function upload(file) {
  hideError();
  const token = ++uploadToken;
  const body = new FormData();
  body.append("file", file);
  setBusy(true);
  let data;
  try {
    const res = await fetch("/api/upload", { method: "POST", body });
    data = await res.json();
    if (!res.ok) throw new Error(data.error || "Upload failed");
  } catch (err) {
    if (token === uploadToken) {
      setBusy(false);
      showError(err.message);
    }
    return;
  }
  const img = await loadImage(`/api/source/${data.id}.png`);
  if (token !== uploadToken) {
    // Cleared or replaced while uploading; free the orphaned copy.
    fetch(`/api/source/${data.id}`, { method: "DELETE" }).catch(() => {});
    return;
  }
  setBusy(false);

  forgetSource();
  state.source = data;
  state.img = img;
  player.index = 0;
  player.playing = true;
  $("#btn-reset").hidden = false;
  $("#drop").classList.add("loaded");
  $("#drop-empty").hidden = true;
  $("#crop-canvas").hidden = false;
  $("#source-controls").hidden = false;
  $("#emoji-name").value = slug(data.name);

  const kind = data.animated ? `animated · ${data.frames} frames · ${(data.duration / 1000).toFixed(2)}s` : "still image";
  $("#source-info").textContent = `${data.width}×${data.height} · ${kind} · drag to crop`;

  $("#follow-field").hidden = !data.animated;
  $("#follow-source").checked = data.animated;
  syncFollow();

  state.crop = null;
  setCrop(data.head ? boxToCrop(data.head) : null);
}

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

function slug(name) {
  return (name || "emoji").toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "emoji";
}

function boxToCrop([x, y, w, h]) {
  return clampCrop({ x, y, w, h });
}

// ---------------------------------------------------------------- cropper

const crop = { k: 1, drag: null };

function clampCrop(c) {
  const W = state.img.naturalWidth;
  const H = state.img.naturalHeight;
  let { x, y, w, h } = c;
  w = Math.max(8, Math.min(w, W));
  h = Math.max(8, Math.min(h, H));
  if ($("#lock-square").checked) w = h = Math.min(w, h);
  x = Math.max(0, Math.min(x, W - w));
  y = Math.max(0, Math.min(y, H - h));
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
}

function setCrop(c) {
  state.crop = c;
  drawCrop();
  scheduleRender();
}

function setupCropper() {
  const canvas = $("#crop-canvas");
  const toImg = (e) => {
    const r = canvas.getBoundingClientRect();
    return { x: ((e.clientX - r.left) * canvas.width) / r.width / crop.k, y: ((e.clientY - r.top) * canvas.height) / r.height / crop.k };
  };

  canvas.addEventListener("pointerdown", (e) => {
    if (!state.img) return;
    canvas.setPointerCapture(e.pointerId);
    const p = toImg(e);
    const c = state.crop || { x: 0, y: 0, w: state.img.naturalWidth, h: state.img.naturalHeight };
    const tol = 14 / crop.k;
    const corners = [
      [c.x, c.y, c.x + c.w, c.y + c.h],
      [c.x + c.w, c.y, c.x, c.y + c.h],
      [c.x, c.y + c.h, c.x + c.w, c.y],
      [c.x + c.w, c.y + c.h, c.x, c.y],
    ];
    const hit = corners.find(([cx, cy]) => Math.abs(p.x - cx) < tol && Math.abs(p.y - cy) < tol);
    if (hit) crop.drag = { mode: "resize", ax: hit[2], ay: hit[3] };
    else if (state.crop && p.x > c.x && p.x < c.x + c.w && p.y > c.y && p.y < c.y + c.h)
      crop.drag = { mode: "move", ox: p.x - c.x, oy: p.y - c.y };
    else crop.drag = { mode: "new", ax: p.x, ay: p.y, sx: e.clientX, sy: e.clientY };
  });

  canvas.addEventListener("pointermove", (e) => {
    const p = toImg(e);
    if (!crop.drag) {
      canvas.style.cursor = cursorFor(p);
      return;
    }
    const d = crop.drag;
    if (d.mode === "new") {
      // Ignore small wobbles so a stray click doesn't replace the crop with a tiny box.
      if (Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 6) return;
      d.mode = "resize";
    }
    if (d.mode === "move") {
      state.crop = clampCrop({ ...state.crop, x: p.x - d.ox, y: p.y - d.oy });
    } else {
      const W = state.img.naturalWidth;
      const H = state.img.naturalHeight;
      let dx = p.x - d.ax;
      let dy = p.y - d.ay;
      if ($("#lock-square").checked) {
        // Largest square toward the pointer that still fits inside the image.
        const room = Math.min(dx < 0 ? d.ax : W - d.ax, dy < 0 ? d.ay : H - d.ay);
        const side = Math.min(Math.max(Math.abs(dx), Math.abs(dy)), room);
        dx = Math.sign(dx || 1) * side;
        dy = Math.sign(dy || 1) * side;
      }
      const x = Math.min(d.ax, d.ax + dx);
      const y = Math.min(d.ay, d.ay + dy);
      state.crop = clampCrop({ x, y, w: Math.abs(dx), h: Math.abs(dy) });
    }
    drawCrop();
  });

  const end = () => {
    if (!crop.drag) return;
    const changed = crop.drag.mode !== "new";
    crop.drag = null;
    if (changed) scheduleRender();
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  window.addEventListener("resize", drawCrop);
}

function cursorFor(p) {
  const c = state.crop;
  if (!c) return "crosshair";
  const tol = 14 / crop.k;
  const nearX = Math.abs(p.x - c.x) < tol || Math.abs(p.x - c.x - c.w) < tol;
  const nearY = Math.abs(p.y - c.y) < tol || Math.abs(p.y - c.y - c.h) < tol;
  if (nearX && nearY) return "nwse-resize";
  if (p.x > c.x && p.x < c.x + c.w && p.y > c.y && p.y < c.y + c.h) return "move";
  return "crosshair";
}

function drawCrop() {
  if (!state.img) return;
  const canvas = $("#crop-canvas");
  const W = state.img.naturalWidth;
  const H = state.img.naturalHeight;
  const maxW = $("#drop").clientWidth - 4;
  crop.k = Math.min(maxW / W, 420 / H);
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = `${Math.round(W * crop.k)}px`;
  canvas.style.height = `${Math.round(H * crop.k)}px`;
  canvas.width = Math.round(W * crop.k * dpr);
  canvas.height = Math.round(H * crop.k * dpr);
  crop.k *= dpr;

  const ctx = canvas.getContext("2d");
  ctx.drawImage(state.img, 0, 0, canvas.width, canvas.height);
  const c = state.crop;
  if (!c) return;
  const [x, y, w, h] = [c.x, c.y, c.w, c.h].map((v) => v * crop.k);

  // Dim everything outside the kept region (including outside the mask shape).
  ctx.save();
  ctx.fillStyle = "rgba(10, 10, 16, 0.6)";
  ctx.beginPath();
  ctx.rect(0, 0, canvas.width, canvas.height);
  const mask = $("#mask").value;
  if (mask === "circle") ctx.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, Math.PI * 2, true);
  else if (mask === "rounded") roundRectPath(ctx, x, y, w, h, Math.min(w, h) / 4);
  else {
    ctx.moveTo(x, y);
    ctx.lineTo(x, y + h);
    ctx.lineTo(x + w, y + h);
    ctx.lineTo(x + w, y);
    ctx.closePath();
  }
  ctx.fill("evenodd");
  ctx.restore();

  ctx.strokeStyle = "#fff";
  ctx.lineWidth = 1.5 * dpr;
  ctx.setLineDash([6 * dpr, 4 * dpr]);
  ctx.strokeRect(x, y, w, h);
  ctx.setLineDash([]);
  ctx.fillStyle = "#ff4fa3";
  const hs = 8 * dpr;
  for (const [hx, hy] of [[x, y], [x + w, y], [x, y + h], [x + w, y + h]]) ctx.fillRect(hx - hs / 2, hy - hs / 2, hs, hs);
}

function roundRectPath(ctx, x, y, w, h, r) {
  // Counter-clockwise so "evenodd" punches it out of the dim layer.
  ctx.moveTo(x + r, y);
  ctx.arcTo(x, y, x, y + r, r);
  ctx.arcTo(x, y + h, x + r, y + h, r);
  ctx.arcTo(x + w, y + h, x + w, y + h - r, r);
  ctx.arcTo(x + w, y, x + w - r, y, r);
  ctx.closePath();
}

// ---------------------------------------------------------------- effects

function wireEffects() {
  $("#btn-preset").addEventListener("click", () => applyPreset($("#preset").value));
  $("#add-effect").addEventListener("change", (e) => {
    const name = e.target.value;
    if (!name) return;
    const item = addEffect(name, {});
    e.target.value = "";
    if (name === "overlay") state.activeOverlay = item.uid;
    renderStack();
    if (name === "overlay") {
      // Jump straight to picking the image (allowed: we're still inside the user's gesture).
      cardFor(item)?.querySelector("input[type=file]")?.click();
    } else {
      scheduleRender();
    }
  });
  for (const id of ["#frames", "#delay", "#scale"]) $(id).addEventListener("input", scheduleRender);
  $("#follow-source").addEventListener("change", () => {
    syncFollow();
    scheduleRender();
  });
}

function syncFollow() {
  const follow = state.source?.animated && $("#follow-source").checked;
  $("#frames").disabled = $("#delay").disabled = follow;
}

const MOTION_EFFECTS = new Set(["orbit", "spin", "shake", "bounce", "pulse", "wobble", "flip", "slide", "wave"]);

function applyPreset(key) {
  const p = state.config.presets[key];
  $("#preset").value = key;
  if (p.frames) {
    $("#frames").value = p.frames;
    $("#follow-source").checked = false;
  } else if (state.source?.animated) {
    $("#follow-source").checked = true;
  }
  $("#delay").value = p.delay;
  $("#scale").value = p.scale;
  document.querySelectorAll("#effects-panel .field.slider input").forEach((i) => i.dispatchEvent(new Event("input")));
  syncFollow();
  // Presets replace the effects but keep any overlays you've added. An overlay that was above a
  // motion effect (so it moved with the subject) goes above the new preset's first motion effect.
  const old = state.stack;
  const overlays = old.filter((it) => it.name === "overlay" && it.params.image);
  // With no motion in the current stack there's nothing to go by, so keep what we knew before.
  if (old.some((e) => MOTION_EFFECTS.has(e.name))) {
    for (const it of overlays) it.attached = old.slice(old.indexOf(it) + 1).some((e) => MOTION_EFFECTS.has(e.name));
  }
  const attached = overlays.filter((it) => it.attached);
  state.stack = [];
  for (const e of p.effects) addEffect(e.name, e.params);
  const firstMotion = state.stack.findIndex((e) => MOTION_EFFECTS.has(e.name));
  state.stack.splice(firstMotion < 0 ? state.stack.length : firstMotion, 0, ...attached);
  state.stack.push(...overlays.filter((it) => !attached.includes(it)));
  renderStack();
  scheduleRender();
}

function addEffect(name, params) {
  const schema = state.effects[name];
  const full = {};
  for (const p of schema.params) full[p.name] = params[p.name] ?? p.default;
  const item = { uid: ++uidCounter, name, params: full, enabled: true, collapsed: false, controls: {} };
  state.stack.push(item);
  return item;
}

function cardFor(item) {
  return $("#stack").children[state.stack.indexOf(item)];
}

function renderStack() {
  const list = $("#stack");
  list.replaceChildren();
  state.stack.forEach((item, i) => {
    const schema = state.effects[item.name];
    const li = document.createElement("li");
    li.className = `effect${item.enabled ? "" : " off"}${item.collapsed ? " collapsed" : ""}`;
    if (item.name === "overlay") wireOverlayCard(li, item);

    const header = document.createElement("header");
    const toggle = checkbox(item.enabled, (v) => {
      item.enabled = v;
      li.classList.toggle("off", !v);
      scheduleRender();
    });
    toggle.title = "Enable / disable";
    const title = document.createElement("strong");
    title.textContent = schema.label;
    title.addEventListener("click", () => {
      item.collapsed = !item.collapsed;
      li.classList.toggle("collapsed", item.collapsed);
    });
    if (item.name === "overlay" && item.meta) title.textContent += ` · ${item.meta.name}`;
    header.append(toggle, title, iconButton("↑", "Move up", i === 0, () => move(i, -1)), iconButton("↓", "Move down", i === state.stack.length - 1, () => move(i, 1)), iconButton("✕", "Remove", false, () => {
      state.stack.splice(i, 1);
      if (item.name === "overlay") releaseAsset(item.params.image);
      renderStack();
      scheduleRender();
    }));

    const body = document.createElement("div");
    body.className = "body";
    const desc = document.createElement("p");
    desc.className = "desc";
    desc.textContent = schema.description;
    body.append(desc);
    for (const p of schema.params) body.append(paramControl(item, p));

    li.append(header, body);
    list.append(li);
  });
  syncOverlayUi();
}

function move(i, delta) {
  const [item] = state.stack.splice(i, 1);
  state.stack.splice(i + delta, 0, item);
  renderStack();
  scheduleRender();
}

function iconButton(text, title, disabled, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "icon";
  b.textContent = text;
  b.title = title;
  b.disabled = disabled;
  b.addEventListener("click", onClick);
  return b;
}

function checkbox(checked, onChange) {
  const c = document.createElement("input");
  c.type = "checkbox";
  c.checked = checked;
  c.addEventListener("change", () => onChange(c.checked));
  return c;
}

function paramControl(item, p) {
  if (p.kind === "image") return imageControl(item, p);
  const label = document.createElement("label");
  label.className = "field";
  const name = document.createElement("span");
  name.textContent = p.label;
  label.append(name);
  const set = (v) => {
    item.params[p.name] = v;
    scheduleRender();
  };
  const value = item.params[p.name];

  if (p.kind === "float" || p.kind === "int") {
    label.classList.add("slider");
    const input = document.createElement("input");
    Object.assign(input, { type: "range", min: p.min, max: p.max, step: p.step ?? (p.kind === "int" ? 1 : 0.01), value });
    const out = document.createElement("output");
    const show = () => (out.textContent = formatValue(input));
    input.addEventListener("input", () => {
      show();
      set(Number(input.value));
    });
    show();
    item.controls[p.name] = { input, show };
    label.append(input, out);
  } else if (p.kind === "choice") {
    const sel = document.createElement("select");
    for (const c of p.choices) sel.add(new Option(c, c));
    sel.value = value;
    sel.addEventListener("change", () => set(sel.value));
    label.append(sel);
  } else if (p.kind === "color") {
    const input = document.createElement("input");
    Object.assign(input, { type: "color", value });
    input.addEventListener("input", () => set(input.value));
    label.append(input);
  } else if (p.kind === "bool") {
    label.append(checkbox(Boolean(value), set));
  } else {
    const input = document.createElement("input");
    Object.assign(input, { type: "text", value });
    input.addEventListener("input", () => set(input.value));
    label.append(input);
  }
  return label;
}

// ---------------------------------------------------------------- overlays

function imageControl(item, p) {
  const row = document.createElement("div");
  row.className = "field image-field";
  const name = document.createElement("span");
  name.textContent = p.label;
  const wrap = document.createElement("div");
  wrap.className = "image-pick";
  const thumb = document.createElement("img");
  thumb.className = "thumb checker";
  thumb.alt = "";
  const btn = document.createElement("button");
  btn.type = "button";
  const info = document.createElement("small");
  info.className = "muted";
  const input = document.createElement("input");
  Object.assign(input, { type: "file", accept: "image/*,.heic,.heif", hidden: true });

  const id = item.params[p.name];
  thumb.hidden = !id;
  if (id) thumb.src = `/api/source/${id}.png`;
  btn.textContent = id ? "Replace…" : "Choose image…";
  const m = item.meta;
  info.textContent = m ? (m.animated ? `${m.frames}-frame GIF` : `${m.width}×${m.height}`) : "or drop a file on this card";

  btn.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const file = input.files[0];
    input.value = "";
    if (file) setOverlayImage(item, file);
  });
  wrap.append(thumb, btn, info, input);
  row.append(name, wrap);
  return row;
}

function wireOverlayCard(li, item) {
  li.addEventListener("pointerdown", () => setActiveOverlay(item.uid));
  li.addEventListener("dragover", (e) => {
    e.preventDefault();
    e.stopPropagation();
    li.classList.add("dragging");
  });
  li.addEventListener("dragleave", () => li.classList.remove("dragging"));
  li.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    li.classList.remove("dragging");
    const file = e.dataTransfer.files[0];
    if (file) setOverlayImage(item, file);
  });
}

async function setOverlayImage(item, file) {
  hideError();
  setBusy(true);
  const body = new FormData();
  body.append("file", file);
  let data;
  try {
    const res = await fetch("/api/upload?kind=overlay", { method: "POST", body });
    data = await res.json();
    if (!res.ok) throw new Error(data.error || "Upload failed");
  } catch (err) {
    setBusy(false);
    showError(err.message);
    return;
  }
  setBusy(false);
  if (!state.stack.includes(item)) return releaseAsset(data.id); // removed while uploading
  releaseAsset(item.params.image);
  item.params.image = data.id;
  item.meta = data;
  state.activeOverlay = item.uid;
  renderStack();
  scheduleRender();
}

function releaseAsset(id) {
  if (id) fetch(`/api/source/${id}`, { method: "DELETE" }).catch(() => {});
}

// The overlay that dragging/scrolling on the preview adjusts: the one last touched, else the last one.
function activeOverlayItem() {
  const usable = state.stack.filter((it) => it.name === "overlay" && it.params.image && it.enabled);
  return usable.find((it) => it.uid === state.activeOverlay) || usable[usable.length - 1] || null;
}

function setActiveOverlay(uid) {
  if (state.activeOverlay === uid) return;
  state.activeOverlay = uid;
  syncOverlayUi();
}

function syncOverlayUi() {
  const active = activeOverlayItem();
  [...$("#stack").children].forEach((li, i) => li.classList.toggle("active", state.stack[i] === active));
  $("#overlay-hint").hidden = !active || !player.frames.length;
  if (active) $("#overlay-hint").textContent = `Drag the preview to move ${active.meta?.name ?? "the overlay"} · scroll to resize`;
  $("#preview-canvas").style.cursor = active ? "move" : "pointer";
}

function setParam(item, name, value) {
  const p = state.effects[item.name].params.find((q) => q.name === name);
  value = Math.min(p.max, Math.max(p.min, value));
  value = Math.round(value / p.step) * p.step;
  item.params[name] = Number(value.toFixed(4));
  const control = item.controls[name];
  if (control) {
    control.input.value = item.params[name];
    control.show();
  }
  scheduleRender();
}

// A dashed box showing where the overlay will land, drawn over the preview while you drag.
const marker = { item: null, timer: null };

function showMarker(item) {
  marker.item = item;
  clearTimeout(marker.timer);
  marker.timer = setTimeout(() => {
    marker.item = null;
    player.draw();
  }, 900);
  player.draw();
}

function drawMarker(ctx, W, H) {
  const item = marker.item;
  if (!item?.meta) return;
  const { x, y, scale, rotation } = item.params;
  const { width, height } = item.meta;
  const side = scale * W;
  const w = width >= height ? side : (side * width) / height;
  const h = height >= width ? side : (side * height) / width;
  ctx.save();
  ctx.translate(x * W, y * H);
  ctx.rotate((-rotation * Math.PI) / 180);
  ctx.setLineDash([3, 2]);
  ctx.lineWidth = 1;
  ctx.strokeStyle = "#fff";
  ctx.strokeRect(-w / 2, -h / 2, w, h);
  ctx.strokeStyle = "#ff4fa3";
  ctx.lineDashOffset = 2.5;
  ctx.strokeRect(-w / 2, -h / 2, w, h);
  ctx.restore();
}

// ---------------------------------------------------------------- render

let renderTimer = null;
let inflight = null;

function scheduleRender() {
  if (!state.source) return;
  clearTimeout(renderTimer);
  renderTimer = setTimeout(doRender, 220);
}

async function doRender() {
  inflight?.abort();
  const controller = (inflight = new AbortController());
  const follow = state.source.animated && $("#follow-source").checked;
  const c = state.crop;
  const body = {
    id: state.source.id,
    prep: {
      crop: c ? [c.x, c.y, c.w, c.h] : null,
      cutout: $("#cutout").checked,
      mask: $("#mask").value,
      feather: Number($("#feather").value),
      trim: $("#trim").checked,
    },
    render: {
      size: 128,
      frames: follow ? "auto" : Number($("#frames").value),
      delay: Number($("#delay").value),
      scale: Number($("#scale").value),
      effects: state.stack.map(({ name, params, enabled }) => ({ name, params, enabled })),
    },
    output: {
      background: $("#bg-mode").value === "color" ? $("#bg-color").value : null,
    },
  };

  setBusy(true);
  hideError();
  try {
    const res = await fetch("/api/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!res.ok) throw new Error((await res.json()).error || res.statusText);
    const blob = await res.blob();
    if (inflight !== controller) return; // superseded, or the editor was reset
    if (state.gifUrl) URL.revokeObjectURL(state.gifUrl);
    state.gifUrl = URL.createObjectURL(blob);
    showResult(res.headers);
    player.load(blob);
  } catch (err) {
    if (err.name !== "AbortError") showError(err.message);
  } finally {
    if (inflight === controller) setBusy(false);
  }
}

function showResult(headers) {
  if (!player.supported) {
    const img = $("#preview-img");
    img.src = state.gifUrl;
    img.classList.add("show");
  }
  $("#preview-empty").hidden = true;
  document.querySelectorAll(".slack img").forEach((el) => (el.src = state.gifUrl));

  const bytes = Number(headers.get("X-Emoji-Bytes"));
  const max = state.config.max_bytes;
  const stats = [
    [`${(bytes / 1024).toFixed(1)} KB / ${max / 1024} KB`, bytes <= max ? "ok" : "bad"],
    [`${headers.get("X-Emoji-Size")}px`],
    [`${headers.get("X-Emoji-Frames")} frames`],
    [`${(Number(headers.get("X-Emoji-Duration")) / 1000).toFixed(2)}s loop`],
    [`${headers.get("X-Emoji-Colors")} colors`],
  ];
  $("#stats").replaceChildren(
    ...stats.map(([text, cls]) => {
      const s = document.createElement("span");
      s.className = `stat ${cls || ""}`;
      s.textContent = text;
      return s;
    }),
  );
  const notes = headers.get("X-Emoji-Notes");
  $("#notes").textContent = notes ? `Auto-fit for Slack: ${notes}` : "";
  $("#btn-download").disabled = false;
}

function setBusy(on) {
  $("#spinner").hidden = !on;
}

function showError(msg) {
  const el = $("#error");
  el.textContent = msg;
  el.hidden = false;
}

function hideError() {
  $("#error").hidden = true;
}

// ---------------------------------------------------------------- preview player

// An <img> GIF can't be paused, so decode the frames and play them on a canvas.
// Browsers without ImageDecoder fall back to a plain <img> with no controls.
const player = {
  supported: "ImageDecoder" in window,
  frames: [], // ImageBitmaps
  durations: [], // ms
  index: 0,
  playing: true,
  timer: null,
  token: 0,

  async load(blob) {
    if (!this.supported) return;
    const token = ++this.token;
    const frames = [];
    const durations = [];
    try {
      const decoder = new ImageDecoder({ data: await blob.arrayBuffer(), type: "image/gif" });
      await decoder.tracks.ready;
      await decoder.completed;
      const count = decoder.tracks.selectedTrack.frameCount;
      for (let i = 0; i < count; i++) {
        const { image } = await decoder.decode({ frameIndex: i });
        frames.push(await createImageBitmap(image));
        durations.push(Math.max(20, (image.duration ?? 100000) / 1000));
        image.close();
      }
      decoder.close();
    } catch (err) {
      console.error("[emoji] preview decode failed", err);
      frames.forEach((f) => f.close());
      if (token === this.token) this.fallback();
      return;
    }
    if (token !== this.token) {
      frames.forEach((f) => f.close());
      return;
    }
    this.frames.forEach((f) => f.close());
    this.frames = frames;
    this.durations = durations;
    // Keep the current position so tweaking a setting while paused stays on the same frame.
    this.index = Math.min(this.index, frames.length - 1);
    const canvas = $("#preview-canvas");
    canvas.width = frames[0].width;
    canvas.height = frames[0].height;
    canvas.classList.add("show");
    $("#player").hidden = false;
    syncOverlayUi();
    this.draw();
    this.schedule();
  },

  fallback() {
    this.supported = false;
    this.clear();
    const img = $("#preview-img");
    img.src = state.gifUrl;
    img.classList.add("show");
  },

  draw() {
    const canvas = $("#preview-canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const frame = this.frames[this.index];
    if (frame) ctx.drawImage(frame, 0, 0);
    drawMarker(ctx, canvas.width, canvas.height);
    $("#frame-label").textContent = this.frames.length ? `${this.index + 1} / ${this.frames.length}` : "";
    const btn = $("#btn-play");
    btn.textContent = this.playing ? "⏸" : "▶";
    btn.title = this.playing ? "Pause (Space)" : "Play (Space)";
  },

  schedule() {
    clearTimeout(this.timer);
    if (!this.playing || this.frames.length < 2) return;
    this.timer = setTimeout(() => {
      this.index = (this.index + 1) % this.frames.length;
      this.draw();
      this.schedule();
    }, this.durations[this.index]);
  },

  toggle() {
    if (!this.frames.length) return;
    this.playing = !this.playing;
    this.draw();
    this.schedule();
  },

  step(delta) {
    if (!this.frames.length) return;
    this.playing = false;
    this.index = (this.index + delta + this.frames.length) % this.frames.length;
    this.draw();
    this.schedule();
  },

  clear() {
    this.token++;
    clearTimeout(this.timer);
    this.frames.forEach((f) => f.close());
    this.frames = [];
    this.durations = [];
    this.index = 0;
    this.playing = true;
    $("#preview-canvas").classList.remove("show");
    $("#player").hidden = true;
  },
};

function wirePreviewDrag() {
  const canvas = $("#preview-canvas");
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    const item = activeOverlayItem();
    drag = { sx: e.clientX, sy: e.clientY, item, x0: item?.params.x, y0: item?.params.y, moved: false };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag?.item) return;
    const dx = e.clientX - drag.sx;
    const dy = e.clientY - drag.sy;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    const r = canvas.getBoundingClientRect();
    setParam(drag.item, "x", drag.x0 + dx / r.width);
    setParam(drag.item, "y", drag.y0 + dy / r.height);
    showMarker(drag.item);
  });
  canvas.addEventListener("pointerup", () => {
    if (drag && !drag.moved) player.toggle(); // a plain click still pauses/plays
    drag = null;
  });
  canvas.addEventListener("pointercancel", () => (drag = null));
  canvas.addEventListener(
    "wheel",
    (e) => {
      const item = activeOverlayItem();
      if (!item) return;
      e.preventDefault();
      setParam(item, "scale", item.params.scale * (e.deltaY < 0 ? 1.08 : 1 / 1.08));
      showMarker(item);
    },
    { passive: false },
  );

  // Dropping a file on the preview adds it as an overlay.
  const preview = $("#preview");
  preview.addEventListener("dragover", (e) => {
    e.preventDefault();
    preview.classList.add("dragging");
  });
  preview.addEventListener("dragleave", () => preview.classList.remove("dragging"));
  preview.addEventListener("drop", (e) => {
    e.preventDefault();
    preview.classList.remove("dragging");
    const file = e.dataTransfer.files[0];
    if (!file) return;
    if (!state.source) return upload(file);
    const item = addEffect("overlay", {});
    state.activeOverlay = item.uid;
    renderStack();
    setOverlayImage(item, file);
  });
}

function wirePlayer() {
  $("#btn-play").addEventListener("click", () => player.toggle());
  $("#btn-prev").addEventListener("click", () => player.step(-1));
  $("#btn-next").addEventListener("click", () => player.step(1));
  wirePreviewDrag();
  document.addEventListener("keydown", (e) => {
    // Leave keys alone while typing, using a slider/select, or with a button focused (Space clicks it).
    if (e.target.closest("input, select, textarea, button") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!player.frames.length) return;
    const actions = { " ": () => player.toggle(), ArrowLeft: () => player.step(-1), ArrowRight: () => player.step(1) };
    if (actions[e.key]) {
      e.preventDefault();
      actions[e.key]();
    }
  });
}

// ---------------------------------------------------------------- reset

function forgetSource() {
  // Free the server-side copy of the previous source; fire-and-forget.
  if (state.source) fetch(`/api/source/${state.source.id}`, { method: "DELETE" }).catch(() => {});
}

function resetEditor() {
  uploadToken++;
  clearTimeout(renderTimer);
  inflight?.abort();
  inflight = null;
  setBusy(false);
  hideError();
  forgetSource();

  state.source = null;
  state.img = null;
  state.crop = null;
  if (state.gifUrl) URL.revokeObjectURL(state.gifUrl);
  state.gifUrl = null;

  // Source panel
  $("#drop").classList.remove("loaded");
  $("#drop-empty").hidden = false;
  $("#crop-canvas").hidden = true;
  $("#source-controls").hidden = true;
  $("#source-info").textContent = "";
  $("#cutout").checked = false;
  $("#mask").value = "none";
  $("#feather").value = 0;
  $("#feather").dispatchEvent(new Event("input"));
  $("#trim").checked = true;
  $("#lock-square").checked = true;
  $("#follow-field").hidden = true;
  $("#follow-source").checked = false;

  // Preview & export
  player.clear();
  const img = $("#preview-img");
  img.removeAttribute("src");
  img.classList.remove("show");
  $("#preview-empty").hidden = false;
  $("#stats").replaceChildren();
  $("#notes").textContent = "";
  document.querySelectorAll(".slack img").forEach((el) => el.removeAttribute("src"));
  $("#btn-download").disabled = true;
  $("#emoji-name").value = "party-me";
  $("#bg-mode").value = "transparent";
  $("#bg-color").hidden = true;
  $("#btn-reset").hidden = true;

  // Effects back to the default recipe, dropping overlays too
  for (const it of state.stack) if (it.name === "overlay") releaseAsset(it.params.image);
  state.stack = [];
  state.activeOverlay = null;
  applyPreset("party-parrot");
  syncOverlayUi();
}

// ---------------------------------------------------------------- export

function wireExport() {
  $("#bg-mode").addEventListener("change", () => {
    $("#bg-color").hidden = $("#bg-mode").value !== "color";
    scheduleRender();
  });
  $("#bg-color").addEventListener("input", scheduleRender);
  $("#emoji-name").addEventListener("change", (e) => (e.target.value = slug(e.target.value)));
  $("#btn-download").addEventListener("click", () => {
    if (!state.gifUrl) return;
    const a = document.createElement("a");
    a.href = state.gifUrl;
    a.download = `${slug($("#emoji-name").value)}.gif`;
    a.click();
  });
}

init();
