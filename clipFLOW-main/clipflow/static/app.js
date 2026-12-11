const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const MAKE_LABEL = "⚡ Hacer clips";
const VIEW_NAMES = {
  inicio: "Inicio", video: "Clip video", vivo: "En vivo",
  clips: "Mis clips", ajustes: "Ajustes",
};

let uploadedPath = "";
let activeJob = null;
let liveSession = null;
let livePoll = null;
let liveSeconds = 90;
let lastJobClips = 0;
let hls = null;
let previewKind = "";
let previewTimer = null;
let activeClip = null;
let lastLiveClip = null;
let editorState = null;
let editorPhrases = [];
let editorJobPoll = null;
let editorJobId = null;
let phase4Templates = [];
let phase4Brand = {};

let clipQuery = "";
let clipFilter = "todos";

async function api(path, opts = {}) {
  const controller = new AbortController();
  const timeoutMs = opts.timeoutMs || 20000;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const { timeoutMs: _t, ...fetchOpts } = opts;
    const r = await fetch(path, { ...fetchOpts, signal: controller.signal });
    let data;
    try { data = await r.json(); } catch { data = {}; }
    if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
    return data;
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('La petición tardó demasiado. Revisa que ClipFlow esté respondiendo.');
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, 4600);
}

async function copyText(text) {
  try {
    await Promise.race([
      navigator.clipboard.writeText(text),
      new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), 1500)),
    ]);
    return true;
  } catch (e) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch (err) { return false; }
  }
}

/* ---------------------- Pantalla de Conclusión ---------------------- */
function showConclusion(clip) {
  const c = clip || activeClip;
  if (!c) return;

  $("#conclusionTitle").textContent = c.title || "Clip";
  const durationSec = c.duration || Math.round((c.end - c.start) || 60);
  const mins = Math.floor(durationSec / 60);
  const secs = durationSec % 60;
  $("#conclusionDuration").textContent = `${mins}:${secs.toString().padStart(2, '0')}`;
  $("#conclusionScore").textContent = c.score || "—";
  $("#conclusionSource").textContent = c.live ? "En vivo" : "Video";
  $("#conclusionFormat").textContent = "9:16 · MP4";
  $("#conclusionClipTitle").textContent = c.title || "Clip";
  $("#conclusionCaption").value = `${c.title || "Clip"}\n${c.hook || ""}`.trim();

  const video = $("#conclusionVideo");
  video.src = "/api/file/" + c.file + "?v=" + Date.now();
  video.load();

  $("#conclusion").hidden = false;
  window.scrollTo(0, 0);
}

function closeConclusion() {
  $("#conclusion").hidden = true;
  $("#conclusionVideo").pause();
  $("#conclusionVideo").removeAttribute("src");
}

document.addEventListener("DOMContentLoaded", () => {
  $("#conclusionClose").addEventListener("click", closeConclusion);
  $("#conclusionClose2").addEventListener("click", closeConclusion);
  $("#conclusion .conclusion-backdrop").addEventListener("click", closeConclusion);

  $("#conclusionEdit").addEventListener("click", () => {
    closeConclusion();
    if (activeClip) openModal(activeClip);
  });

  $("#conclusionOpenFolder").addEventListener("click", async () => {
    if (!activeClip) return;
    await api("/api/open/" + activeClip.file, { method: "POST" });
    toast("Carpeta abierta");
  });

  $("#conclusionOpenYT").addEventListener("click", async () => {
    if (!activeClip) return;
    try { await prepararClip(activeClip, "youtube", true); }
    catch (e) { toast(e.message); }
  });

  $("#conclusionOpenTT").addEventListener("click", async () => {
    if (!activeClip) return;
    try { await prepararClip(activeClip, "tiktok", true); }
    catch (e) { toast(e.message); }
  });

  $("#conclusionCopyText").addEventListener("click", async () => {
    const ok = await copyText($("#conclusionCaption").value);
    toast(ok ? "Texto copiado" : "No se pudo copiar");
  });

  $("#conclusionDownload").addEventListener("click", async () => {
    if (!activeClip) return;
    const a = document.createElement("a");
    a.href = "/api/file/" + activeClip.file;
    a.download = activeClip.file.split("/").pop();
    a.click();
    toast("Descargando...");
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#conclusion").hidden) closeConclusion();
  });

  const cv = $("#conclusionVideo");
  const overlay = cv.parentElement?.querySelector(".conclusion-overlay");
  if (cv && overlay) {
    cv.parentElement.addEventListener("mouseenter", () => cv.play().catch(()=>{}));
    cv.parentElement.addEventListener("mouseleave", () => cv.pause());
  }

  $("#copyCaption").addEventListener("click", async () => {
    const ok = await copyText($("#conclusionCaption").value);
    toast(ok ? "Texto copiado" : "No se pudo copiar");
  });
});

/* ---------------------- Navegación ---------------------- */
function showView(name) {
  if (!$("#view-" + name)) return;
  $$(".view").forEach(v => v.classList.remove("active"));
  $("#view-" + name).classList.add("active");
  $$(".nav").forEach(n => n.classList.toggle("active", n.dataset.view === name));
  $("#crumb").textContent = VIEW_NAMES[name] || name;
  if (name === "clips") loadLibrary();
}
$$(".nav").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
$$("[data-go]").forEach(b => b.addEventListener("click", () => showView(b.dataset.go)));

let appSettings = null;
let facecamRect = null;

function fillPhase1Settings(s) {
  const p1 = (s && s.phase1) || {};
  const set = (id, v) => { const el = $(id); if (el) el.checked = !!v; };
  const setv = (id, v) => { const el = $(id); if (el) el.value = v; };
  set("#p1Enabled", p1.enabled !== false);
  set("#p1Pre", p1.pretranscribe_enabled !== false);
  set("#p1Sem", p1.semantic_enabled !== false);
  set("#p1Snap", p1.phrase_snap_enabled !== false);
  setv("#p1PreModel", p1.pretranscribe_model || "tiny");
  const w = p1.weights || {};
  setv("#p1WSem", w.semantic ?? 0.45);
  setv("#p1WVol", w.volume ?? 0.30);
  setv("#p1WVis", w.visual ?? 0.25);
}

function fillPhase2Settings(s) {
  const p2 = (s && s.phase2) || {};
  const set = (id, v) => { const el = $(id); if (el) el.checked = !!v; };
  const setv = (id, v) => { const el = $(id); if (el) el.value = v; };
  set("#p2Enabled", p2.enabled !== false);
  setv("#p2Mode", p2.mode_default || "auto");
  setv("#p2Detector", p2.detector || "auto");
  setv("#p2Fps", p2.sample_fps ?? 5);
  setv("#p2Smooth", p2.smoothing || "moving_average");
  setv("#p2DeadZone", p2.dead_zone_pct ?? 8);
  set("#p2Speaker", p2.speaker_priority !== false);
}

function fillPhase3Settings(s) {
  const p3 = (s && s.phase3) || {};
  const set = (id, v) => { const el = $(id); if (el) el.checked = !!v; };
  const setv = (id, v) => { const el = $(id); if (el) el.value = v; };
  set("#p3Enabled", p3.enabled !== false);
  setv("#p3WindowDays", p3.source_window_days ?? 7);
  set("#p3Preview", p3.preview_enabled !== false);
  set("#p3Retrans", p3.auto_retranscribe_new_segments !== false);
}

async function loadSettings() {
  try {
    const data = await api("/api/settings", { timeoutMs: 8000 });
    appSettings = data.settings;
    if (data.phase4_templates) phase4Templates = data.phase4_templates;
    if (data.phase4_brand) phase4Brand = data.phase4_brand;
    fillPhase1Settings(appSettings);
    fillPhase2Settings(appSettings);
    fillPhase3Settings(appSettings);
    fillPhase4Settings(appSettings);
    fillPhase5Settings(appSettings);
    fillPhase6Settings(appSettings);
    renderTemplateOptions(); loadTemplateEditor(); await loadPhase4Assets(); await loadPhase5Status(); await loadPhase6Projects();
  } catch (e) { console.warn("settings", e); }
}

function phase1Payload() {
  return {
    enabled: $("#p1Enabled").checked,
    pretranscribe_enabled: $("#p1Pre").checked,
    pretranscribe_model: $("#p1PreModel").value,
    semantic_enabled: $("#p1Sem").checked,
    phrase_snap_enabled: $("#p1Snap").checked,
    weights: {
      semantic: parseFloat($("#p1WSem").value || "0"),
      volume: parseFloat($("#p1WVol").value || "0"),
      visual: parseFloat($("#p1WVis").value || "0"),
    },
  };
}

function phase2Payload() {
  return {
    enabled: $("#p2Enabled").checked,
    mode_default: $("#p2Mode").value,
    detector: $("#p2Detector").value,
    sample_fps: parseInt($("#p2Fps").value || "5", 10),
    smoothing: $("#p2Smooth").value,
    dead_zone_pct: parseFloat($("#p2DeadZone").value || "8"),
    speaker_priority: $("#p2Speaker").checked,
  };
}

function phase3Payload() {
  return {
    enabled: $("#p3Enabled") ? $("#p3Enabled").checked : true,
    source_window_days: parseInt($("#p3WindowDays")?.value || "7", 10),
    preview_enabled: $("#p3Preview") ? $("#p3Preview").checked : true,
    auto_retranscribe_new_segments: $("#p3Retrans") ? $("#p3Retrans").checked : true,
  };
}

function phase4Payload() {
  const val = (id, fallback="") => { const el=$(id); return el ? el.value : fallback; };
  const chk = (id, fallback=false) => { const el=$(id); return el ? !!el.checked : fallback; };
  const num = (id, fallback=0) => { const el=$(id); const v=parseFloat(el?.value); return Number.isFinite(v)?v:fallback; };
  const intval = (id, fallback=0) => { const el=$(id); const v=parseInt(el?.value,10); return Number.isFinite(v)?v:fallback; };
  return {
    enabled: chk("#p4Enabled", true),
    subtitle_template: val("#p4Template", "minimal") || "minimal",
    subtitle_keywords: chk("#p4Keywords", false),
    subtitle_emojis: chk("#p4Emojis", false),
    brand_enabled: chk("#p4BrandEnabled", false),
    brand_logo_enabled: chk("#p4LogoEnabled", false),
    brand_logo_position: val("#p4LogoPos", "bottom-right"),
    brand_logo_size_pct: intval("#p4LogoSize", 12),
    brand_logo_opacity: num("#p4LogoOpacity", 0.85),
    brand_color: val("#p4BrandColor", "#FFD54A"),
    brand_use_color_for_keywords: chk("#p4BrandKeywordColor", true),
    brand_intro_enabled: chk("#p4IntroEnabled", false),
    brand_outro_enabled: chk("#p4OutroEnabled", false),
    zoom_enabled: chk("#p4ZoomEnabled", false),
    zoom_amount_pct: intval("#p4ZoomAmount", 6),
    zoom_min_gap_s: num("#p4ZoomGap", 8),
    zoom_max_per_clip: intval("#p4ZoomMax", 3),
    audio_loudnorm_enabled: chk("#p4Loudnorm", true),
    audio_denoise_enabled: chk("#p4Denoise", false),
    audio_denoise_mode: val("#p4DenoiseMode", "auto"),
    audio_silence_trim_enabled: chk("#p4SilenceTrim", false),
    audio_silence_min_s: num("#p4SilenceMin", 0.8),
    audio_silence_keep_s: num("#p4SilenceKeep", 0.15),
    audio_music_enabled: chk("#p4MusicEnabled", false),
    audio_music_track: val("#p4MusicTrack", ""),
    audio_music_volume_db: num("#p4MusicVol", -18),
    audio_music_ducking: chk("#p4MusicDuck", true),
    progress_bar_enabled: chk("#p4Progress", false),
    progress_bar_position: val("#p4ProgressPos", "bottom"),
    progress_bar_height_px: intval("#p4ProgressH", 6),
    progress_bar_color: val("#p4ProgressColor", "#FFD54A"),
  };
}

function currentTemplateObj() {
  const id = $("#p4Template")?.value || "minimal";
  return phase4Templates.find(t => t.id === id) || phase4Templates[0] || {id:"minimal",name:"Minimal",predefined:true,font:"Arial",font_size:58,primary_color:"#FFFFFF",outline_color:"#000000",outline:4,shadow:1,position:"bottom",animation:"none",uppercase:false};
}

function renderTemplateOptions() {
  const sel = $("#p4Template");
  const edSel = $("#editorTemplate");
  const opts = (phase4Templates||[]).map(t => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}${t.predefined?"":" (propia)"}</option>`).join("");
  if (sel) { const cur = sel.value; sel.innerHTML = opts || '<option value="minimal">Minimal</option>'; if (cur) sel.value = cur; }
  if (edSel) { const cur = edSel.value; edSel.innerHTML = opts || '<option value="minimal">Minimal</option>'; if (cur) edSel.value = cur; }
}

function loadTemplateEditor() {
  const t = currentTemplateObj();
  const setv = (id,v)=>{ const el=$(id); if(el) el.value = v ?? ""; };
  const setc = (id,v)=>{ const el=$(id); if(el) el.checked = !!v; };
  setv("#p4TplName", t.name || "");
  setv("#p4TplFont", t.font || "Arial");
  setv("#p4TplSize", t.font_size ?? 58);
  setv("#p4TplColor", t.primary_color || "#FFFFFF");
  setv("#p4TplOutlineColor", t.outline_color || "#000000");
  setv("#p4TplOutline", t.outline ?? 4);
  setv("#p4TplShadow", t.shadow ?? 1);
  setv("#p4TplPos", t.position || "bottom");
  setv("#p4TplAnim", t.animation || "none");
  setc("#p4TplUpper", !!t.uppercase);
  const del = $("#btnP4TemplateDelete");
  if (del) del.disabled = !!t.predefined;
  renderTemplatePreview();
}

function renderTemplatePreview() {
  const box = $("#p4TplPreview");
  if (!box) return;
  const name = $("#p4TplName")?.value || "Plantilla";
  const font = $("#p4TplFont")?.value || "Arial";
  const size = Math.max(18, Math.min(48, parseInt($("#p4TplSize")?.value||"58",10) * 0.55));
  const color = $("#p4TplColor")?.value || "#FFFFFF";
  const outline = $("#p4TplOutlineColor")?.value || "#000000";
  const pos = $("#p4TplPos")?.value || "bottom";
  const upper = $("#p4TplUpper")?.checked;
  const anim = $("#p4TplAnim")?.value || "none";
  const sample = upper ? "EJEMPLO DE SUBTÍTULO" : "Ejemplo de subtítulo";
  const y = pos === "top" ? "12%" : pos === "center" ? "45%" : "72%";
  box.innerHTML = `<div style="position:relative;width:100%;max-width:320px;aspect-ratio:9/16;background:linear-gradient(180deg,#1f2937,#111827);border-radius:12px;overflow:hidden;margin:8px 0;">
    <div style="position:absolute;left:8%;right:8%;top:${y};text-align:center;font-family:${escapeHtml(font)},Arial,sans-serif;font-size:${size}px;font-weight:800;color:${escapeHtml(color)};text-shadow:0 0 2px ${escapeHtml(outline)},0 2px 0 ${escapeHtml(outline)},2px 0 0 ${escapeHtml(outline)};">${escapeHtml(sample)}</div>
    <div style="position:absolute;left:10px;bottom:10px;font-size:12px;color:#cbd5e1;">${escapeHtml(name)} · ${escapeHtml(anim)}</div>
  </div>`;
}

async function loadPhase4Assets() {
  try {
    const [m, b] = await Promise.all([api('/api/phase4/music'), api('/api/phase4/brand')]);
    if (m?.tracks) {
      const ms = $("#p4MusicTrack");
      if (ms) { const cur=ms.value; ms.innerHTML = `<option value="">(Sin música)</option>` + m.tracks.map(t=>`<option value="${escapeHtml(t.name)}">${escapeHtml(t.name)}</option>`).join(""); if (cur) ms.value = cur; }
    }
    if (b?.brand) {
      phase4Brand = b.brand;
      const st = $("#p4BrandStatus");
      if (st) st.textContent = `Logo: ${phase4Brand.has_logo?"sí":"no"} · Intro: ${phase4Brand.has_intro?"sí":"no"} · Outro: ${phase4Brand.has_outro?"sí":"no"}`;
    }
  } catch(e) { console.warn('phase4 assets', e); }
}

function fillPhase4Settings(s) {
  const p4 = (s && s.phase4) || {};
  const set = (id,v)=>{ const el=$(id); if(el) el.checked = !!v; };
  const setv = (id,v)=>{ const el=$(id); if(el && v !== undefined && v !== null) el.value = v; };
  set("#p4Enabled", p4.enabled !== false);
  setv("#p4Template", p4.subtitle_template || "minimal");
  set("#p4Keywords", !!p4.subtitle_keywords);
  set("#p4Emojis", !!p4.subtitle_emojis);
  set("#p4BrandEnabled", !!p4.brand_enabled);
  set("#p4LogoEnabled", !!p4.brand_logo_enabled);
  setv("#p4LogoPos", p4.brand_logo_position || "bottom-right");
  setv("#p4LogoSize", p4.brand_logo_size_pct ?? 12);
  setv("#p4LogoOpacity", p4.brand_logo_opacity ?? 0.85);
  setv("#p4BrandColor", p4.brand_color || "#FFD54A");
  set("#p4BrandKeywordColor", p4.brand_use_color_for_keywords !== false);
  set("#p4IntroEnabled", !!p4.brand_intro_enabled);
  set("#p4OutroEnabled", !!p4.brand_outro_enabled);
  set("#p4ZoomEnabled", !!p4.zoom_enabled);
  setv("#p4ZoomAmount", p4.zoom_amount_pct ?? 6);
  setv("#p4ZoomGap", p4.zoom_min_gap_s ?? 8);
  setv("#p4ZoomMax", p4.zoom_max_per_clip ?? 3);
  set("#p4Loudnorm", p4.audio_loudnorm_enabled !== false);
  set("#p4Denoise", !!p4.audio_denoise_enabled);
  setv("#p4DenoiseMode", p4.audio_denoise_mode || "auto");
  set("#p4SilenceTrim", !!p4.audio_silence_trim_enabled);
  setv("#p4SilenceMin", p4.audio_silence_min_s ?? 0.8);
  setv("#p4SilenceKeep", p4.audio_silence_keep_s ?? 0.15);
  set("#p4MusicEnabled", !!p4.audio_music_enabled);
  setv("#p4MusicTrack", p4.audio_music_track || "");
  setv("#p4MusicVol", p4.audio_music_volume_db ?? -18);
  set("#p4MusicDuck", p4.audio_music_ducking !== false);
  set("#p4Progress", !!p4.progress_bar_enabled);
  setv("#p4ProgressPos", p4.progress_bar_position || "bottom");
  setv("#p4ProgressH", p4.progress_bar_height_px ?? 6);
  setv("#p4ProgressColor", p4.progress_bar_color || "#FFD54A");
}

function phase5Payload() {
  const val = (id, fb="") => { const el=$(id); return el ? el.value : fb; };
  const chk = (id, fb=false) => { const el=$(id); return el ? !!el.checked : fb; };
  const num = (id, fb=0) => { const el=$(id); const v=parseInt(el?.value,10); return Number.isFinite(v)?v:fb; };
  return {
    enabled: chk("#p5Enabled", true),
    gpu_enabled: chk("#p5Gpu", true),
    encoder: val("#p5Encoder", "auto"),
    prefer_gpu_whisper: chk("#p5GpuWhisper", true),
    queue_enabled: chk("#p5Queue", true),
    queue_resume_on_start: chk("#p5Resume", true),
    batch_concurrency: num("#p5BatchConcurrency", 2),
    deps_check_on_start: chk("#p5DepsStart", true),
    log_enabled: chk("#p5Log", true),
    log_level: val("#p5LogLevel", "info"),
  };
}

function fillPhase5Settings(s) {
  const p5 = (s && s.phase5) || {};
  const set = (id,v)=>{ const el=$(id); if(el) el.checked = !!v; };
  const setv = (id,v)=>{ const el=$(id); if(el && v !== undefined && v !== null) el.value = v; };
  set("#p5Enabled", p5.enabled !== false);
  set("#p5Gpu", p5.gpu_enabled !== false);
  setv("#p5Encoder", p5.encoder || "auto");
  set("#p5GpuWhisper", p5.prefer_gpu_whisper !== false);
  set("#p5Queue", p5.queue_enabled !== false);
  set("#p5Resume", p5.queue_resume_on_start !== false);
  setv("#p5BatchConcurrency", p5.batch_concurrency ?? 2);
  set("#p5DepsStart", p5.deps_check_on_start !== false);
  set("#p5Log", p5.log_enabled !== false);
  setv("#p5LogLevel", p5.log_level || "info");
}

async function loadPhase5Status() {
  try {
    const [st, dp, lg] = await Promise.all([
      api("/api/phase5/status", {timeoutMs: 8000}),
      api("/api/phase5/deps", {timeoutMs: 10000}),
      api("/api/phase5/log?lines=60", {timeoutMs: 8000}),
    ]);
    const gpu = st.gpu || {};
    const enc = $("#p5Encoder");
    if (enc) enc.value = gpu.best_encoder || "auto";
    const q = $("#p5QueueStatus");
    if (q) q.textContent = "Cola (SQLite): " + JSON.stringify(st.queue || {});
    const d = $("#p5Deps");
    if (d) {
      const bad = (dp.items || []).filter(x => !x.ok);
      d.textContent = bad.length
        ? ("Pendiente: " + bad.map(x => `${x.name} (${x.fix || x.message})`).join(" · "))
        : "Todas las dependencias críticas están listas.";
    }
    const log = $("#p5LogLines");
    if (log) log.textContent = (lg.lines || []).slice(-40).join("\n") || "Sin entradas todavía.";
  } catch(e) { console.warn("phase5 status", e); }
}

function phase6Payload() {
  const val = (id, fb="") => { const el=$(id); return el ? el.value : fb; };
  const chk = (id, fb=false) => { const el=$(id); return el ? !!el.checked : fb; };
  return {
    enabled: chk("#p6Enabled", true),
    projects_enabled: chk("#p6Projects", true),
    export_enabled: chk("#p6Export", false),
    export_square: chk("#p6Square", true),
    export_wide: chk("#p6Wide", true),
    translate_enabled: chk("#p6Translate", false),
    translate_source_lang: val("#p6SourceLang", "es"),
    translate_target_lang: val("#p6TargetLang", "en"),
  };
}

function fillPhase6Settings(s) {
  const p6 = (s && s.phase6) || {};
  const set = (id,v)=>{ const el=$(id); if(el) el.checked = !!v; };
  const setv = (id,v)=>{ const el=$(id); if(el && v !== undefined && v !== null) el.value = v; };
  set("#p6Enabled", p6.enabled !== false);
  set("#p6Projects", p6.projects_enabled !== false);
  set("#p6Export", !!p6.export_enabled);
  set("#p6Square", p6.export_square !== false);
  set("#p6Wide", p6.export_wide !== false);
  set("#p6Translate", !!p6.translate_enabled);
  setv("#p6SourceLang", p6.translate_source_lang || "es");
  setv("#p6TargetLang", p6.translate_target_lang || "en");
}

async function loadPhase6Projects() {
  const box = $("#phase6Projects");
  if (!box) return;
  try {
    const r = await api("/api/phase6/projects", {timeoutMs: 8000});
    const projects = r.projects || [];
    if (!projects.length) { box.innerHTML = '<span class="muted">Sin proyectos todavía.</span>'; return; }
    box.innerHTML = projects.map(p => `
      <div class="project-row" style="padding:8px 0;border-bottom:1px solid #2c2c38">
        <b>${escapeHtml(p.title || "Proyecto")}</b>
        <span class="muted tiny">· ${p.count} clips · ${p.reuse_analysis ? "análisis reutilizable" : "sin ventana fuente"}</span>
        <div class="row">${(p.clips||[]).slice(0,6).map(c => `<button class="btn mini" data-clip-id="${escapeHtml(c.id)}">${escapeHtml((c.title||"Clip").slice(0,24))}</button>`).join("")}</div>
      </div>`).join("");
    box.querySelectorAll("[data-clip-id]").forEach(b => b.addEventListener("click", () => {
      const c = (window.__clipCache || []).find(x => x.id === b.dataset.clipId);
      if (c) openModal(c); else toast("Clip no disponible en esta sesión");
    }));
  } catch(e) { box.textContent = "No se pudieron cargar proyectos: " + e.message; }
}

async function saveSettings(msgId = "#settingsMsg") {
  const msg = $(msgId);
  if (msg) msg.textContent = "Guardando...";
  const payload = { phase1: phase1Payload(), phase2: phase2Payload(), phase3: phase3Payload(), phase4: phase4Payload(), phase5: phase5Payload(), phase6: phase6Payload() };
  try {
    const data = await api("/api/settings", { method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload), timeoutMs: 15000 });
    appSettings = data.settings;
    fillPhase1Settings(appSettings);
    fillPhase2Settings(appSettings);
    fillPhase3Settings(appSettings);
    fillPhase4Settings(appSettings);
    fillPhase5Settings(appSettings);
    fillPhase6Settings(appSettings);
    await loadPhase6Projects();
    if (msg) msg.textContent = "Ajustes guardados.";
    toast("Ajustes guardados");
    loadStatus();
  } catch (e) {
    if (msg) msg.textContent = "Error: " + e.message;
    toast("No se pudieron guardar ajustes: " + e.message);
  }
}

async function loadStatus() {
  try {
    const s = await api("/api/status", { timeoutMs: 8000 });
    $("#ledOllama").classList.toggle("on", s.ollama);
    $("#ollamaText").textContent = s.ollama ? "activa" : "no detectada";
    $("#ledFfmpeg").classList.toggle("on", s.ffmpeg);
    $("#ffmpegText").textContent = s.ffmpeg ? "listo" : "falta";
    const pie = document.querySelector(".version");
    if (pie) pie.textContent = `v${s.version} · edita título y gancho en Mis clips`;
    const p1 = s.phase1 || {};
    const p2 = s.phase2 || {};
    const deps = s.reframe_deps || {};
    $("#settingsInfo").innerHTML = `
      <span>Versión</span><b>${s.version}</b>
      <span>Carpeta de datos</span><b>${s.root}\\data</b>
      <span>Ollama</span><b>${s.ollama ? "activa · " + s.ollama_model : "no detectada"}</b>
      <span>Modelos locales</span><b>${(s.ollama_models || []).join(", ") || "—"}</b>
      <span>Whisper clips</span><b>${s.whisper_model} · ${s.language}</b>
      <span>Fase 1</span><b>${p1.enabled ? "activa" : "desactivada"}</b>
      <span>Fase 2</span><b>${p2.enabled ? "activa" : "desactivada"} · ${p2.mode_default || "auto"}</b>
      <span>Detectores</span><b>MP:${deps.mediapipe ? "sí" : "no"} YuNet:${deps.yunet ? "modelo" : "auto"} Haar:${deps.haar ? "sí" : "no"}</b>
      <span>FFmpeg</span><b>${s.ffmpeg ? "sí" : "no"}</b>
      <span>Encoder</span><b>${s.nvenc ? "NVIDIA NVENC" : "CPU x264"}</b>`;
    if (!appSettings) { appSettings = {phase1: s.phase1, phase2: s.phase2, phase3: s.phase3, phase4: s.phase4, phase5: s.phase5, phase6: s.phase6}; fillPhase1Settings(appSettings); fillPhase2Settings(appSettings); fillPhase3Settings(appSettings); fillPhase4Settings(appSettings); fillPhase5Settings(appSettings); fillPhase6Settings(appSettings); }
  } catch (e) { toast("No se pudo consultar el estado: " + e.message); }
}
function setFacecamMsg(msg){ const el=$("#facecamMsg"); if(el) el.textContent=msg; }
function drawFacecamRect(){
  const img=$("#facecamFrame"), box=$("#facecamRect");
  if(!img||!box||!facecamRect||!img.clientWidth||!img.clientHeight){ if(box) box.hidden=true; return; }
  box.hidden=false;
  box.style.left=(facecamRect.x*100)+"%";
  box.style.top=(facecamRect.y*100)+"%";
  box.style.width=(facecamRect.w*100)+"%";
  box.style.height=(facecamRect.h*100)+"%";
}
function initFacecamEditor(){
  const img=$("#facecamFrame"); if(!img) return;
  let dragging=false,start=null;
  const rel=(ev)=>{ const r=img.getBoundingClientRect(); const x=Math.min(1,Math.max(0,(ev.clientX-r.left)/r.width)); const y=Math.min(1,Math.max(0,(ev.clientY-r.top)/r.height)); return {x,y}; };
  img.addEventListener('mousedown',(ev)=>{ if(!img.src) return; dragging=true; start=rel(ev); facecamRect={x:start.x,y:start.y,w:0.01,h:0.01}; drawFacecamRect(); });
  window.addEventListener('mousemove',(ev)=>{ if(!dragging||!start) return; const cur=rel(ev); const x=Math.min(start.x,cur.x), y=Math.min(start.y,cur.y); const w=Math.max(0.02,Math.abs(cur.x-start.x)), h=Math.max(0.02,Math.abs(cur.y-start.y)); facecamRect={x,y,w:Math.min(w,1-x),h:Math.min(h,1-y)}; drawFacecamRect(); });
  window.addEventListener('mouseup',()=>{ if(dragging){ dragging=false; drawFacecamRect(); setFacecamMsg('Rectángulo listo. Pulsa Guardar facecam.'); }});
  window.addEventListener('resize', drawFacecamRect);
}
async function loadFacecamPreset(source){
  const src=(source||$("#facecamSource").value||$("#videoUrl").value||"").trim();
  if(!src){ setFacecamMsg('Indica una fuente para cargar preset.'); return; }
  $("#facecamSource").value=src;
  try{
    const data=await api(`/api/facecam/preset?source=${encodeURIComponent(src)}`);
    if(data.preset && data.preset.rect){ facecamRect=data.preset.rect; drawFacecamRect(); setFacecamMsg(`Preset cargado para ${data.channel}.`); }
    else { setFacecamMsg(`No hay preset guardado para ${data.channel}.`); }
  }catch(e){ setFacecamMsg('Error: '+e.message); }
}
async function loadFacecamFrame(){
  const src=($("#facecamSource").value||$("#videoUrl").value||"").trim();
  if(!src){ toast('Indica una fuente para cargar frame'); return; }
  $("#facecamSource").value=src;
  setFacecamMsg('Cargando frame...');
  try{
    const res=await fetch(`/api/frame?source=${encodeURIComponent(src)}&t=2`);
    if(!res.ok){ let err='No se pudo cargar frame'; try{ const j=await res.json(); err=j.error||err; }catch{} throw new Error(err); }
    const blob=await res.blob();
    const url=URL.createObjectURL(blob);
    const img=$("#facecamFrame"); img.onload=()=>{ drawFacecamRect(); URL.revokeObjectURL(url); };
    img.src=url;
    await loadFacecamPreset(src);
    setFacecamMsg('Frame cargado. Dibuja la facecam y guarda.');
  }catch(e){ setFacecamMsg('Error: '+e.message); toast(e.message); }
}
async function saveFacecamPreset(){
  const src=($("#facecamSource").value||$("#videoUrl").value||"").trim();
  if(!src){ toast('Falta fuente/canal'); return; }
  if(!facecamRect){ toast('Dibuja un rectángulo primero'); return; }
  try{
    const data=await api('/api/facecam/preset',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({source:src,rect:facecamRect})});
    setFacecamMsg(`Facecam guardada para ${data.preset.channel}.`);
    toast('Facecam guardada por canal');
  }catch(e){ setFacecamMsg('Error: '+e.message); }
}
async function deleteFacecamPreset(){
  const src=($("#facecamSource").value||$("#videoUrl").value||"").trim();
  if(!src){ return; }
  try{ await api(`/api/facecam/preset?source=${encodeURIComponent(src)}`,{method:'DELETE'}); facecamRect=null; drawFacecamRect(); setFacecamMsg('Preset eliminado.'); }catch(e){ setFacecamMsg('Error: '+e.message); }
}

loadStatus();
loadSettings();
initFacecamEditor();
const saveSettingsBtn = $("#btnSaveSettings");
if (saveSettingsBtn) saveSettingsBtn.addEventListener("click", () => saveSettings("#settingsMsg"));
const saveSettingsBtn2 = $("#btnSaveSettings2");
if (saveSettingsBtn2) saveSettingsBtn2.addEventListener("click", () => saveSettings("#settingsMsg2"));
const saveSettingsBtn3 = $("#btnSaveSettings3");
if (saveSettingsBtn3) saveSettingsBtn3.addEventListener("click", () => saveSettings("#settingsMsg3"));
const saveSettingsBtn4 = $("#btnSaveSettings4");
if (saveSettingsBtn4) saveSettingsBtn4.addEventListener("click", () => saveSettings("#settingsMsg4"));

// Fase 4 handlers
$("#p4Template")?.addEventListener("change", loadTemplateEditor);
["#p4TplName","#p4TplFont","#p4TplSize","#p4TplColor","#p4TplOutlineColor","#p4TplOutline","#p4TplShadow","#p4TplPos","#p4TplAnim","#p4TplUpper"].forEach(id => $(id)?.addEventListener("input", renderTemplatePreview));
$("#btnP4TemplateNew")?.addEventListener("click", () => { const el=$("#p4TplName"); if(el) el.value="Mi plantilla"; const s=$("#p4Template"); if(s) s.dataset.new="1"; renderTemplatePreview(); });
$("#btnP4TemplateSave")?.addEventListener("click", async () => {
  try {
    const cur = currentTemplateObj();
    const isPredef = !!cur.predefined;
    const tpl = { id: (isPredef || $("#p4Template").dataset.new==="1") ? "" : cur.id, name: $("#p4TplName").value || "Mi plantilla", font: $("#p4TplFont").value || "Arial", font_size: parseInt($("#p4TplSize").value||"58",10), primary_color: $("#p4TplColor").value || "#FFFFFF", outline_color: $("#p4TplOutlineColor").value || "#000000", outline: parseInt($("#p4TplOutline").value||"4",10), shadow: parseInt($("#p4TplShadow").value||"1",10), position: $("#p4TplPos").value || "bottom", animation: $("#p4TplAnim").value || "none", uppercase: $("#p4TplUpper").checked, karaoke: ($("#p4TplAnim").value||"none") === "karaoke" };
    const r = await api("/api/phase4/templates", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({template: tpl})});
    phase4Templates = r.templates || phase4Templates; renderTemplateOptions(); $("#p4Template").value = r.template.id; $("#p4Template").dataset.new="0"; loadTemplateEditor(); toast("Plantilla guardada");
  } catch(e){ toast("Error plantilla: " + e.message); }
});
$("#btnP4TemplateDelete")?.addEventListener("click", async () => {
  const cur=currentTemplateObj(); if(cur.predefined){ toast("Las plantillas predefinidas no se pueden borrar"); return; }
  if(!confirm(`¿Borrar plantilla "${cur.name}"?`)) return;
  try { const r=await api(`/api/phase4/templates/${encodeURIComponent(cur.id)}`, {method:"DELETE"}); phase4Templates=r.templates||[]; renderTemplateOptions(); loadTemplateEditor(); toast("Plantilla borrada"); } catch(e){ toast(e.message); }
});
async function uploadPhase4File(url, file, okMsg) {
  const fd = new FormData(); fd.append("file", file);
  const r = await api(url, {method:"POST", body: fd});
  if (r.brand) { phase4Brand=r.brand; const st=$("#p4BrandStatus"); if(st) st.textContent=`Logo: ${phase4Brand.has_logo?"sí":"no"} · Intro: ${phase4Brand.has_intro?"sí":"no"} · Outro: ${phase4Brand.has_outro?"sí":"no"}`; }
  if (r.tracks) { const ms=$("#p4MusicTrack"); if(ms){ const cur=ms.value; ms.innerHTML=`<option value="">(Sin música)</option>`+r.tracks.map(t=>`<option value="${escapeHtml(t.name)}">${escapeHtml(t.name)}</option>`).join(""); if(cur) ms.value=cur; } }
  toast(okMsg);
}
$("#btnP4LogoUpload")?.addEventListener("click", async ()=>{ const f=$("#p4LogoFile").files[0]; if(!f) return toast("Selecciona un PNG"); try{ await uploadPhase4File("/api/phase4/brand/logo", f, "Logo subido"); }catch(e){ toast(e.message);} });
$("#btnP4IntroUpload")?.addEventListener("click", async ()=>{ const f=$("#p4IntroFile").files[0]; if(!f) return toast("Selecciona intro"); try{ await uploadPhase4File("/api/phase4/brand/intro", f, "Intro subida"); }catch(e){ toast(e.message);} });
$("#btnP4OutroUpload")?.addEventListener("click", async ()=>{ const f=$("#p4OutroFile").files[0]; if(!f) return toast("Selecciona outro"); try{ await uploadPhase4File("/api/phase4/brand/outro", f, "Outro subida"); }catch(e){ toast(e.message);} });
$("#btnP4LogoDelete")?.addEventListener("click", async ()=>{ try{ await api("/api/phase4/brand/logo",{method:"DELETE"}); toast("Logo borrado"); await loadPhase4Assets(); }catch(e){ toast(e.message);} });
$("#btnP4IntroDelete")?.addEventListener("click", async ()=>{ try{ await api("/api/phase4/brand/intro",{method:"DELETE"}); toast("Intro borrada"); await loadPhase4Assets(); }catch(e){ toast(e.message);} });
$("#btnP4OutroDelete")?.addEventListener("click", async ()=>{ try{ await api("/api/phase4/brand/outro",{method:"DELETE"}); toast("Outro borrada"); await loadPhase4Assets(); }catch(e){ toast(e.message);} });
$("#btnP4MusicUpload")?.addEventListener("click", async ()=>{ const f=$("#p4MusicFile").files[0]; if(!f) return toast("Selecciona audio"); try{ await uploadPhase4File("/api/phase4/music/upload", f, "Música subida"); }catch(e){ toast(e.message);} });
// Fase 6 handlers
const saveSettingsBtn6 = $("#btnSaveSettings6");
if (saveSettingsBtn6) saveSettingsBtn6.addEventListener("click", () => saveSettings("#settingsMsg6"));
$("#btnP6RefreshProjects")?.addEventListener("click", async () => { await loadPhase6Projects(); toast("Proyectos actualizados"); });

async function phase6Export(aspect) {
  if (!activeClip) return toast("Abre un clip primero");
  try {
    const r = await api(`/api/phase6/export/${encodeURIComponent(activeClip.id)}`, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({aspect})
    });
    if (!r.ok) return toast(r.error || "No se pudo exportar");
    toast(`Exportado ${aspect}: ${r.path}`);
  } catch(e) { toast(e.message); }
}
$("#btnExportSquare")?.addEventListener("click", () => phase6Export("1:1"));
$("#btnExportWide")?.addEventListener("click", () => phase6Export("16:9"));
$("#btnTranslateSrt")?.addEventListener("click", async () => {
  if (!activeClip) return toast("Abre un clip primero");
  try {
    const target = $("#p6TargetLang")?.value || "en";
    const r = await api(`/api/phase6/translate/${encodeURIComponent(activeClip.id)}`, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({target_lang: target})
    });
    if (!r.ok) return toast(r.error || "No se pudo traducir");
    toast(`SRT ${target}: ${r.path}` + (r.warning ? ` (${r.warning})` : ""));
  } catch(e) { toast(e.message); }
});

// Fase 5 handlers
const saveSettingsBtn5 = $("#btnSaveSettings5");
if (saveSettingsBtn5) saveSettingsBtn5.addEventListener("click", () => saveSettings("#settingsMsg5"));
$("#btnP5CheckDeps")?.addEventListener("click", async () => { await loadPhase5Status(); toast("Dependencias comprobadas"); });
$("#btnP5UpdateYtdlp")?.addEventListener("click", async () => {
  try { const r = await api("/api/phase5/ytdlp/update", {method:"POST", timeoutMs: 60000}); toast(r.message || (r.ok ? "yt-dlp actualizado" : "No se pudo actualizar")); await loadPhase5Status(); }
  catch(e) { toast(e.message); }
});
$("#btnP5RefreshJobs")?.addEventListener("click", async () => { await loadPhase5Status(); toast("Cola actualizada"); });
$("#btnP5Batch")?.addEventListener("click", async () => {
  const raw = $("#p5BatchSources")?.value || "";
  const sources = raw.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  if (!sources.length) return toast("Pega una URL o ruta por línea");
  try { const r = await api("/api/phase5/batch", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({sources})}); toast(`Lote iniciado: ${(r.job_ids||[]).length} trabajos`); await loadPhase5Status(); }
  catch(e) { toast(e.message); }
});

$("#btnLoadFacecamFrame")?.addEventListener('click', loadFacecamFrame);
$("#btnLoadFacecamPreset")?.addEventListener('click', ()=>loadFacecamPreset());
$("#btnSaveFacecamPreset")?.addEventListener('click', saveFacecamPreset);
$("#btnDeleteFacecamPreset")?.addEventListener('click', deleteFacecamPreset);
$("#layout")?.addEventListener('change', ()=>{ const v=$("#layout").value; const h=$("#layoutHint"); if(h) h.textContent=v==='streamer'?'Streamer: usa facecam guardada por canal (puedes definirla en Ajustes).':v==='face'?'Seguir cara: recorte dinámico con suavizado.':v==='center'?'Centrado: recorte fijo.':'Automático: sigue cara si hay; si no, centrado.'; if(v==='streamer'){ const src=($("#videoUrl").value||'').trim(); if(src){ $("#facecamSource").value=src; loadFacecamPreset(src); } } });

/* ---------------------- Inicio: acceso rápido ---------------------- */
function startFromHome() {
  const v = $("#homeUrl").value.trim();
  if (!v) return toast("Pega primero un link de YouTube, Twitch o Kick");
  $("#videoUrl").value = v;
  showView("video");
  $("#btnMake").click();
}
$("#homeMake").addEventListener("click", startFromHome);
$("#homeUrl").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); startFromHome(); }
});

/* ---------------------- Modo video ---------------------- */
async function uploadFile(f) {
  if (!f) return;
  toast("Preparando video local…");
  const form = new FormData();
  form.append("file", f);
  try {
    const r = await api("/api/upload", { method: "POST", body: form });
    uploadedPath = r.path;
    $("#videoUrl").value = r.path;
    $("#uploadName").textContent = "✓ " + r.name + " · listo para recortar";
    toast("Video listo. Pulsa Hacer clips.");
  } catch (err) { toast(err.message); }
}

$("#videoFile").addEventListener("change", (e) => uploadFile(e.target.files[0]));

const drop = $("#dropZone");
["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, (e) => {
  e.preventDefault(); e.stopPropagation(); drop.classList.add("over");
}));
["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, (e) => {
  e.preventDefault(); e.stopPropagation(); drop.classList.remove("over");
}));
drop.addEventListener("drop", (e) => uploadFile(e.dataTransfer.files[0]));

$("#btnMake").addEventListener("click", async () => {
  const source = $("#videoUrl").value.trim();
  if (!source) return toast("Pega un link o sube un video primero");
  let lo = Math.max(60, +$("#minLen").value || 60);
  let hi = Math.max(lo, +$("#maxLen").value || 120);
  $("#minLen").value = lo;
  $("#maxLen").value = hi;
  const btn = $("#btnMake");
  btn.disabled = true;
  btn.textContent = "Preparando…";
  $("#progressPanel").hidden = false;
  $("#videoResults").innerHTML = "";
  lastJobClips = 0;
  $("#jobPreview").hidden = true;
  $("#jobPreviewVideo").pause();
  $("#jobPreviewVideo").removeAttribute("src");
  ["stepDownload", "stepAnalyze", "stepRender"].forEach(id => {
    $("#" + id).className = "";
  });
  $("#stepDownload").className = "on";
  try {
    const r = await api("/api/make", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: source,
        min_len: lo,
        max_len: hi,
        count: +$("#clipCount").value,
        layout: $("#layout").value,
      }),
    });
    activeJob = r.job_id;
    pollJob();
  } catch (e) {
    toast(e.message);
    btn.disabled = false;
    btn.textContent = MAKE_LABEL;
  }
});

function setStep(id, state) { $("#" + id).className = state; }

function showJobClip(c, count) {
  if (!c) return;
  const box = $("#jobPreview");
  box.hidden = false;
  $("#jobPreviewCount").textContent = count + (count === 1 ? " listo" : " listos");
  $("#jobPreviewTitle").textContent = c.title || "Clip";
  $("#jobPreviewMeta").textContent =
    `${c.duration || "—"} s · ${c.live ? "en vivo" : "video"} · listo ahora`;
  const src = "/api/file/" + c.file;
  const v = $("#jobPreviewVideo");
  if (v.getAttribute("src") !== src) v.src = src;
  const a = $("#jobPreviewDownload");
  a.href = src;
  a.download = (c.file || "clip.mp4").split("/").pop();
  v.play().catch(() => {});
  const lv = $("#lastClipVideo");
  if (lv.getAttribute("src") !== src) lv.src = src;
  lv.hidden = false;
  $("#lastClipEmpty").hidden = true;
  lastLiveClip = null;
  $("#lastClipDelete").hidden = true;
}

async function pollJob() {
  if (!activeJob) return;
  try {
    const j = await api("/api/job/" + activeJob);
    const p = j.progress || 0;
    $("#jobMsg").textContent = j.message || j.status;
    $("#jobPct").textContent = p + "%";
    $("#jobBar").style.width = p + "%";
    $("#jobLog").innerHTML = (j.log || []).slice(-9).map(x =>
      `<div>${x.t} · ${escapeHtml(x.msg)}</div>`).join("");

    setStep("stepDownload", p < 30 ? "on" : "done");
    setStep("stepAnalyze", p >= 30 && p < 62 ? "on" : (p >= 62 ? "done" : ""));
    setStep("stepRender", p >= 62 ? "on" : "");

    const done = (j.clips || []).length;
    if (done !== lastJobClips) {
      lastJobClips = done;
      if (done) {
        renderClips($("#videoResults"), j.clips);
        showJobClip(j.clips[done - 1], done);
      }
      loadLibrary();
    }
    if (j.status === "listo" || j.status === "error") {
      if (j.status === "listo") {
        toast(`Listo: ${j.clips.length} clips en tu biblioteca`);
        setStep("stepRender", "done");
        loadLibrary();
        if (j.clips && j.clips.length > 0) {
          showConclusion(j.clips[j.clips.length - 1]);
        }
      } else {
        toast("Error: " + (j.message || ""));
      }
      const b = $("#btnMake"); b.disabled = false; b.textContent = MAKE_LABEL;
      activeJob = null;
      return;
    }
  } catch (e) { /* servidor ocupado */ }
  setTimeout(pollJob, 1000);
}

/* ---------------------- Galería de clips ---------------------- */
function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function encodedFile(path) {
  return String(path || "").split("/").map(encodeURIComponent).join("/");
}

async function prepararClip(c, platform, abrir) {
  const r = await api(`/api/clips/${encodeURIComponent(c.id)}/publish?platform=${platform}`,
                      { method: "POST" });
  const ok = await copyText(r.caption);
  if (abrir) {
    api("/api/open/" + encodedFile(c.file), { method: "POST" }).catch(() => {});
    window.open(r.studio, "_blank", "noopener");
    await api(`/api/clips/${encodeURIComponent(c.id)}/published?platform=${platform}`,
              { method: "POST" }).catch(() => {});
  }
  return { r, ok };
}

async function deleteClip(c) {
  const r = await api("/api/clips/" + encodeURIComponent(c.id), { method: "DELETE" });
  const src = "/api/file/" + c.file;
  if (activeClip && activeClip.id === c.id) closeModal();
  const pv = $("#jobPreviewVideo");
  if (pv && pv.getAttribute("src") === src) {
    pv.pause();
    pv.removeAttribute("src");
    $("#jobPreview").hidden = true;
    if (activeJob && c.job === activeJob) lastJobClips = Math.max(0, lastJobClips - 1);
  }
  const lv = $("#lastClipVideo");
  if (lv && lv.getAttribute("src") === src) {
    lv.pause();
    lv.removeAttribute("src");
    lv.hidden = true;
    $("#lastClipEmpty").hidden = false;
    lastLiveClip = null;
  }
  loadLibrary();
  if (liveSession) pollLive();
  return r;
}

function clipCard(c) {
  const file = "/api/file/" + c.file;
  const thumb = "/api/file/" + (c.thumb || c.file);
  const pub = c.published || {};
  const el = document.createElement("div");
  el.className = "clip-card";
  el.innerHTML = `
    <div class="clip-thumb">
      <img src="${thumb}" alt="" loading="lazy">
      <div class="play-hint">▶</div>
      <span class="score">★ ${c.score ?? "—"}</span>
      <span class="type-tag">${c.live ? "EN VIVO" : "VIDEO"}</span>
    </div>
    <div class="clip-body">
      <h4>${escapeHtml(c.title || "Clip")}</h4>
      <div class="clip-meta">${c.duration || "—"} s · ${c.visual ? "imagen " + c.visual + "/100 · " : ""}${escapeHtml((c.hook || "").slice(0, 44))}
        ${pub.youtube ? '<span class="pub-ok">✓ YouTube</span>' : ""}
        ${pub.tiktok ? '<span class="pub-ok">✓ TikTok</span>' : ""}
      </div>
      <div class="clip-actions">
        <button class="playBtn">▶ Ver</button>
        <a href="${file}" download>⬇ MP4</a>
        <button class="pubBtn" data-platform="youtube">▶ YouTube</button>
        <button class="pubBtn" data-platform="tiktok">▶ TikTok</button>
        <button class="copyBtn">⬚ Texto</button>
        <button class="folderBtn" title="Abrir carpeta">📁</button>
        <button class="delBtn" title="Eliminar clip">🗑 Eliminar</button>
      </div>
    </div>`;

  el.querySelector(".clip-thumb").addEventListener("click", () => openModal(c));
  el.querySelector(".playBtn").addEventListener("click", () => openModal(c));

  el.querySelectorAll(".pubBtn").forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const { r, ok } = await prepararClip(c, b.dataset.platform, true);
      b.textContent = ok ? "✓ listo" : "Abrir estudio";
      toast(ok
        ? "Texto copiado. Arrastra el MP4 al estudio y pega (Ctrl+V)"
        : "Pega este texto: " + r.caption.slice(0, 70));
    } catch (e) { toast(e.message); }
    b.disabled = false;
  }));

  el.querySelector(".copyBtn").addEventListener("click", async () => {
    try {
      const { r, ok } = await prepararClip(c, "youtube", false);
      toast(ok ? "Texto copiado" : r.caption.slice(0, 70));
    } catch (e) { toast(e.message); }
  });

  el.querySelector(".folderBtn").addEventListener("click", async () => {
    try {
      const r = await api("/api/open/" + encodedFile(c.file), { method: "POST" });
      toast(r.ok ? "Carpeta abierta con el clip seleccionado" : "No se pudo abrir la carpeta");
    } catch (e) { toast(e.message); }
  });

  const del = el.querySelector(".delBtn");
  let armado = false, armTimer = null;
  del.addEventListener("click", async () => {
    if (!armado) {
      armado = true;
      del.textContent = "¿Seguro?";
      del.classList.add("armed");
      clearTimeout(armTimer);
      armTimer = setTimeout(() => {
        armado = false;
        del.textContent = "🗑 Eliminar";
        del.classList.remove("armed");
      }, 4000);
      return;
    }
    clearTimeout(armTimer);
    del.disabled = true;
    del.textContent = "Borrando…";
    try {
      await deleteClip(c);
      el.remove();
      toast("Clip eliminado");
    } catch (e) {
      toast("No se pudo eliminar: " + e.message);
      del.disabled = false;
      del.textContent = "🗑 Eliminar";
      armado = false;
      del.classList.remove("armed");
    }
  });
  return el;
}

function renderClips(container, clips) {
  if (!container) return;
  if (!clips || !clips.length) {
    container.innerHTML = '<div class="empty">Todavía no hay clips aquí.</div>';
    return;
  }
  container.innerHTML = "";
  clips.forEach(c => container.appendChild(clipCard(c)));
}

function filtered(list) {
  const q = clipQuery.trim().toLowerCase();
  return (list || []).filter(c => {
    if (clipFilter !== "todos" && (c.live ? "live" : "video") !== clipFilter) return false;
    if (!q) return true;
    return `${c.title || ""} ${c.hook || ""}`.toLowerCase().includes(q);
  });
}

async function loadLibrary() {
  try {
    const all = await api("/api/clips");
    window.__clipCache = all;
    $("#statClips").textContent = all.length;
    renderClips($("#allClips"), filtered(all));
    renderClips($("#recentClips"), all.slice(0, 4));
  } catch (e) { toast(e.message); }
}
loadLibrary();

$("#clipSearch")?.addEventListener("input", (e) => { clipQuery = e.target.value; loadLibrary(); });
$$(".filter").forEach(b => b.addEventListener("click", () => {
  clipFilter = b.dataset.filter;
  $$(".filter").forEach(x => x.classList.toggle("active", x === b));
  loadLibrary();
}));

/* ---------------------- Modal de clip ---------------------- */
function fmtSec(s){ s=Math.max(0,Number(s)||0); return s.toFixed(1)+'s'; }
function clipFileUrl(c){ return `/api/file/${c.file}?v=${encodeURIComponent(c.updated_at || c.created || Date.now())}`; }

function setModalClip(c) {
  activeClip = c;
  $("#modalTitle").textContent = c.title || "Clip";
  const extra = c.reframe_mode ? ` · encuadre ${c.reframe_mode}` : "";
  $("#modalMeta").textContent = `${c.duration || "?"} s · ${c.live ? "en vivo" : "video"} · puntuación ${c.score ?? "?"}${extra}`;
  $("#modalEditTitle").value = c.title || "";
  $("#modalEditHook").value = c.hook || "";
  $("#modalCaption").textContent = `${c.title || ""}\n${c.hook || ""}`.trim();
}

function setEditorMsg(msg, isErr=false){ const el=$("#editorMsg"); if(el){ el.textContent=msg||''; el.style.color=isErr?'#ff9b9b':''; } }
function setEditorStatus(msg){ const el=$("#editorStatus"); if(el) el.textContent=msg||''; }

function renderEditorTemplateOptions() {
  const sel=$("#editorTemplate"); if(!sel) return;
  const cur = sel.value || (appSettings?.phase4?.subtitle_template || "minimal");
  sel.innerHTML = phase4Templates.map(t=>`<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}${t.predefined?" (predefinida)":""}</option>`).join("");
  if (cur) sel.value = cur;
  renderEditorTemplatePreview();
}
function renderEditorTemplatePreview(){
  const p=$("#editorTemplatePreview"); if(!p) return;
  const id=$("#editorTemplate")?.value || "minimal";
  const t=phase4Templates.find(x=>x.id===id) || currentTemplateObj();
  p.style.fontFamily = (t.font||"Arial")+", Arial, sans-serif";
  p.style.fontSize = Math.max(18, Math.min(38, (t.font_size||58)/2)) + "px";
  p.style.color = t.primary_color||"#FFFFFF";
  p.style.textShadow = `0 0 ${Math.max(1,t.outline||4)}px ${t.outline_color||"#000000"}`;
  p.textContent = t.uppercase ? "EJEMPLO DE SUBTÍTULO" : "Ejemplo de subtítulo";
}
$("#editorTemplate")?.addEventListener("change", renderEditorTemplatePreview);

function drawWave(){
  const c=$("#editorWave"); if(!c) return; const ctx=c.getContext('2d');
  const w=c.width, h=c.height; ctx.clearRect(0,0,w,h); ctx.fillStyle='#0b1220'; ctx.fillRect(0,0,w,h);
  const wave=(editorState&&editorState.waveform)||[]; ctx.fillStyle='rgba(124,92,255,.65)';
  if(wave.length){ const bw=w/wave.length; for(let i=0;i<wave.length;i++){ const vh=Math.max(2, wave[i]*h); ctx.fillRect(i*bw,(h-vh)/2,Math.max(1,bw-1),vh); } }
  else { ctx.fillStyle='rgba(255,255,255,.08)'; ctx.fillRect(0,h/2-1,w,2); }
  if(!editorState) return;
  const minS=editorState.min_start, maxS=editorState.max_end, span=Math.max(0.1,maxS-minS);
  const sx=((Number($("#editorStartNum").value)-minS)/span)*w;
  const ex=((Number($("#editorEndNum").value)-minS)/span)*w;
  ctx.fillStyle='rgba(255,255,255,.08)'; ctx.fillRect(0,0,sx,h); ctx.fillRect(ex,0,w-ex,h);
  ctx.strokeStyle='rgba(255,215,0,.9)'; ctx.lineWidth=2; ctx.strokeRect(sx,1,Math.max(2,ex-sx),h-2);
  const curT=(($("#modalVideo").currentTime||0) - 2) + Number(editorState.clip_start||0);
  const cx=((curT-minS)/span)*w; ctx.strokeStyle='rgba(255,255,255,.9)'; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(cx,0); ctx.lineTo(cx,h); ctx.stroke();
}

function renderMarkers(){
  const box=$("#editorMarkers"); if(!box||!editorState) return; box.innerHTML='';
  const minS=editorState.min_start, maxS=editorState.max_end, span=Math.max(0.1,maxS-minS);
  (editorPhrases||[]).forEach(ph=>{ const t=Number(ph.start); if(t<minS||t>maxS) return; const m=document.createElement('div'); m.className='m'; m.style.left=`${((t-minS)/span)*100}%`; m.title=(ph.text||'').slice(0,60); box.appendChild(m); });
}

function syncEditorInputs(from){
  if(!editorState) return;
  const minS=editorState.min_start, maxS=editorState.max_end;
  let s=Number($("#editorStartNum").value), e=Number($("#editorEndNum").value);
  if(from==='range'){ s=Number($("#editorStart").value); e=Number($("#editorEnd").value); }
  if(!Number.isFinite(s)) s=editorState.clip_start; if(!Number.isFinite(e)) e=editorState.clip_end;
  s=Math.max(minS, Math.min(maxS-0.5, s)); e=Math.max(s+0.5, Math.min(maxS, e));
  $("#editorStart").min=minS; $("#editorStart").max=maxS; $("#editorEnd").min=minS; $("#editorEnd").max=maxS;
  $("#editorStart").value=s; $("#editorEnd").value=e; $("#editorStartNum").value=s.toFixed(1); $("#editorEndNum").value=e.toFixed(1);
  $("#editorStartLabel").textContent=fmtSec(s); $("#editorEndLabel").textContent=fmtSec(e);
  drawWave();
}

function renderSubtitleList(){
  const box=$("#subtitleList"); if(!box) return; box.innerHTML='';
  (editorPhrases||[]).forEach((ph,idx)=>{
    const div=document.createElement('div'); div.className='subtitle-item';
    const start=Number(ph.start||0).toFixed(2), end=Number(ph.end||0).toFixed(2);
    div.innerHTML=`<div class="meta"><span>${start}s - ${end}s</span><span>${(ph.words||[]).length} palabras</span></div>
      <textarea data-idx="${idx}">${(ph.text||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}</textarea>
      <div class="row"><button class="btn mini" data-split="${idx}">Dividir</button><button class="btn mini" data-join="${idx}">Unir con siguiente</button></div>`;
    box.appendChild(div);
  });
  box.querySelectorAll('textarea').forEach(ta=>ta.addEventListener('change', (e)=>{
    const i=Number(e.target.dataset.idx); const ph=editorPhrases[i]; if(!ph) return;
    ph.text=e.target.value;
    const words=ph.words||[]; const tok=(ph.text||'').trim().split(/\s+/).filter(Boolean);
    const total=Math.max(0.2, Number(ph.end)-Number(ph.start));
    if(tok.length){ let weights=words.length===tok.length?words.map(w=>Math.max(0.05,Number(w.end)-Number(w.start))):tok.map(t=>Math.max(1,t.length));
      const sum=weights.reduce((a,b)=>a+b,0)||tok.length; let cur=Number(ph.start); ph.words=tok.map((t,j)=>{ const dur=j===tok.length-1? (Number(ph.end)-cur): Math.max(0.06,total*(weights[j]/sum)); const we=j===tok.length-1?Number(ph.end):Math.min(Number(ph.end)-0.04,cur+dur); const w={text:t,start:+cur.toFixed(3),end:+we.toFixed(3)}; cur=we; return w; }); ph.words[ph.words.length-1].end=+Number(ph.end).toFixed(3); }
    renderMarkers(); drawWave();
  }));
  box.querySelectorAll('[data-split]').forEach(b=>b.addEventListener('click',()=>{
    const i=Number(b.dataset.split); const ph=editorPhrases[i]; if(!ph||!(ph.words||[]).length) return;
    const mid=Math.max(1,Math.floor(ph.words.length/2));
    const leftWords=ph.words.slice(0,mid), rightWords=ph.words.slice(mid);
    const mk=(ws)=>({start:ws[0].start,end:ws[ws.length-1].end,text:ws.map(w=>w.text).join(' '),words:ws});
    editorPhrases.splice(i,1,mk(leftWords),mk(rightWords)); renderSubtitleList(); renderMarkers(); drawWave();
  }));
  box.querySelectorAll('[data-join]').forEach(b=>b.addEventListener('click',()=>{
    const i=Number(b.dataset.join); if(i<0||i>=editorPhrases.length-1) return;
    const a=editorPhrases[i], b2=editorPhrases[i+1]; const words=[...(a.words||[]),...(b2.words||[])].sort((x,y)=>x.start-y.start);
    const joined={start:words.length?words[0].start:Math.min(a.start,b2.start), end:words.length?words[words.length-1].end:Math.max(a.end,b2.end), text:words.length?words.map(w=>w.text).join(' '):((a.text||'')+' '+(b2.text||'')).trim(), words};
    editorPhrases.splice(i,2,joined); renderSubtitleList(); renderMarkers(); drawWave();
  }));
}

async function loadEditorForClip(c){
  editorState=null; editorPhrases=[]; setEditorMsg(''); setEditorStatus('Cargando editor...');
  const pv=$("#editorPreviewVideo"); if(pv){ pv.hidden=true; pv.removeAttribute('src'); }
  try{
    const st=await api(`/api/clips/${encodeURIComponent(c.id)}/editor`,{timeoutMs:15000});
    editorState=st; editorPhrases=st.phrases||[];
    $("#editorStartNum").value=Number(st.clip_start).toFixed(1);
    $("#editorEndNum").value=Number(st.clip_end).toFixed(1);
    syncEditorInputs();
    renderSubtitleList(); renderMarkers(); drawWave();
    const notice=$("#editorNotice");
    if(!st.source_available){
      const exp=st.source_expires_at?new Date(st.source_expires_at*1000).toLocaleString():'';
      notice.hidden=false; notice.textContent=(st.source_limited_reason||'Fuente no disponible.') + (exp?` Fecha de expiración: ${exp}.`:'');
    } else {
      const exp=st.source_expires_at?new Date(st.source_expires_at*1000).toLocaleString():'';
      notice.hidden=!exp; notice.textContent=exp?`Ventana fuente disponible hasta: ${exp}.`:'';
    }
    $("#btnRestoreEdit").disabled=!st.can_restore;
    setEditorStatus(st.editor_enabled?'Listo':'Editor desactivado en Ajustes');
  }catch(e){ setEditorStatus('No se pudo cargar editor'); setEditorMsg(e.message,true); }
}

async function openModal(c) {
  setModalClip(c);
  $("#modalVideo").src = clipFileUrl(c);
  $("#modalDownload").href = "/api/file/" + c.file;
  $("#modalDownload").download = (c.file || "clip.mp4").split("/").pop();
  $("#modalEditHint").textContent = "Edita título, gancho, tiempos y subtítulos.";
  $("#modal").hidden = false;
  loadEditorForClip(c);
  api(`/api/clips/${encodeURIComponent(c.id)}/publish?platform=youtube`, { method: "POST" })
    .then(r => { if (activeClip && activeClip.id === c.id) $("#modalCaption").textContent = r.caption; })
    .catch(() => { if(activeClip && activeClip.id===c.id) $("#modalCaption").textContent = `${c.title || ""}\n${c.hook || ""}`.trim(); });
  $("#modalVideo").play().catch(() => {});
}

function stopEditorJobPoll(){ if(editorJobPoll){ clearInterval(editorJobPoll); editorJobPoll=null; } editorJobId=null; const b=$("#btnCancelEdit"); if(b) b.hidden=true; }
function closeModal() {
  stopEditorJobPoll();
  $("#modal").hidden = true;
  $("#modalVideo").pause();
  $("#modalVideo").removeAttribute("src");
  clearTimeout(modalTimer);
  modalArmado = false;
  $("#modalDelete").textContent = "Eliminar";
  $("#modalDelete").classList.remove("armed");
  $("#modalDelete").disabled = false;
  activeClip = null;
  editorState = null;
}
$("#modalClose").addEventListener("click", closeModal);
$("[data-close]").addEventListener("click", closeModal);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

$("#modalYt").addEventListener("click", async () => {
  if (!activeClip) return;
  try { await prepararClip(activeClip, "youtube", true); toast("YouTube listo: pega el texto y arrastra el MP4"); }
  catch (e) { toast(e.message); }
});
$("#modalTt").addEventListener("click", async () => {
  if (!activeClip) return;
  try { await prepararClip(activeClip, "tiktok", true); toast("TikTok listo: pega el texto y arrastra el MP4"); }
  catch (e) { toast(e.message); }
});
$("#modalCopy").addEventListener("click", async () => {
  const ok = await copyText($("#modalCaption").textContent);
  toast(ok ? "Texto copiado" : "Selecciona el texto y cópialo manualmente");
});
$("#modalFolder").addEventListener("click", async () => {
  if (!activeClip) return;
  const r = await api("/api/open/" + encodedFile(activeClip.file), { method: "POST" });
  toast(r.ok ? "Carpeta abierta" : "No se pudo abrir la carpeta");
});

async function saveEditorSubtitles() {
  if(!activeClip) return;
  setEditorMsg('Guardando subtítulos...');
  try{
    await api(`/api/clips/${encodeURIComponent(activeClip.id)}/subtitles`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({phrases:editorPhrases}),timeoutMs:20000});
    setEditorMsg('Subtítulos guardados.');
  }catch(e){ setEditorMsg(e.message,true); throw e; }
}

async function pollEditorJob(jobId, onDone){
  stopEditorJobPoll(); editorJobId=jobId; $("#btnCancelEdit").hidden=false;
  editorJobPoll=setInterval(async()=>{
    try{
      const j=await api(`/api/editor/jobs/${jobId}`,{timeoutMs:8000});
      const pct=Math.max(0,Math.min(100,Number(j.progress||0))); $("#editorBar").style.width=pct+'%';
      setEditorStatus(j.message||j.status||'Procesando...');
      if(j.status==='completado'){ stopEditorJobPoll(); $("#editorBar").style.width='100%'; onDone&&onDone(j); }
      if(j.status==='error'||j.status==='cancelado'){ stopEditorJobPoll(); setEditorMsg(j.message||j.status,true); }
    }catch(e){}
  },1200);
}

$("#modalSave").addEventListener("click", async () => {
  if (!activeClip) return;
  const btn = $("#modalSave");
  const title = $("#modalEditTitle").value.trim();
  const hook = $("#modalEditHook").value.trim();
  btn.disabled = true; btn.textContent = "Guardando...";
  setEditorMsg('Guardando cambios...');
  try {
    await saveEditorSubtitles();
    const r = await api("/api/clips/" + encodeURIComponent(activeClip.id), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title, hook }), timeoutMs:15000 });
    setModalClip({ ...activeClip, ...r });
    setEditorMsg("Cambios guardados.");
    toast("Clip actualizado");
    loadLibrary();
  } catch (e) {
    setEditorMsg(e.message || "No se pudo guardar", true);
    toast(e.message || "No se pudo guardar");
  } finally {
    btn.disabled = false; btn.textContent = "Guardar cambios";
  }
});

$("#btnPreviewEdit")?.addEventListener('click', async()=>{
  if(!activeClip) return;
  try{
    await saveEditorSubtitles();
    const body={start:Number($("#editorStartNum").value), end:Number($("#editorEndNum").value), title:$("#modalEditTitle").value.trim(), hook:$("#modalEditHook").value.trim(), phrases:editorPhrases, phase4: phase4Payload(), subtitle_template: $("#editorTemplate")?.value || phase4Payload().subtitle_template};
    const r=await api(`/api/clips/${encodeURIComponent(activeClip.id)}/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),timeoutMs:20000});
    setEditorMsg('Generando vista previa...');
    pollEditorJob(r.job_id,(j)=>{ const url=j.result?.preview_url; if(url){ const v=$("#editorPreviewVideo"); v.src=url; v.hidden=false; v.play().catch(()=>{}); } setEditorMsg('Vista previa lista.'); });
  }catch(e){ setEditorMsg(e.message,true); }
});

$("#btnRenderEdit")?.addEventListener('click', async()=>{
  if(!activeClip) return;
  if(!confirm('¿Re-renderizar el clip con los cambios actuales? Se conservará la versión anterior.')) return;
  try{
    await saveEditorSubtitles();
    const body={start:Number($("#editorStartNum").value), end:Number($("#editorEndNum").value), title:$("#modalEditTitle").value.trim(), hook:$("#modalEditHook").value.trim(), phrases:editorPhrases, phase4: phase4Payload(), subtitle_template: $("#editorTemplate")?.value || phase4Payload().subtitle_template};
    const r=await api(`/api/clips/${encodeURIComponent(activeClip.id)}/render`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),timeoutMs:20000});
    setEditorMsg('Re-renderizando clip...');
    pollEditorJob(r.job_id, async()=>{ setEditorMsg('Render completado.'); await loadLibrary(); const updated=(window.__clipCache||[]).find(x=>x.id===activeClip.id); if(updated){ setModalClip(updated); $("#modalVideo").src=clipFileUrl(updated); } else { $("#modalVideo").src=clipFileUrl(activeClip)+'&r='+Date.now(); } loadEditorForClip(activeClip); });
  }catch(e){ setEditorMsg(e.message,true); }
});

$("#btnCancelEdit")?.addEventListener('click', async()=>{
  if(!editorJobId) return;
  try{ await api(`/api/editor/jobs/${editorJobId}/cancel`,{method:'POST',timeoutMs:8000}); setEditorMsg('Cancelando...'); }catch(e){ setEditorMsg(e.message,true); }
});

$("#btnRestoreEdit")?.addEventListener('click', async()=>{
  if(!activeClip) return;
  if(!confirm('¿Restaurar la versión anterior de este clip?')) return.
  try{
    await api(`/api/clips/${encodeURIComponent(activeClip.id)}/restore`,{method:'POST',timeoutMs:20000});
    toast('Versión anterior restaurada');
    await loadLibrary();
    const updated=(window.__clipCache||[]).find(x=>x.id===activeClip.id); if(updated){ setModalClip(updated); $("#modalVideo").src=clipFileUrl(updated); }
    loadEditorForClip(activeClip);
  }catch(e){ setEditorMsg(e.message,true); }
});

$("#editorStart")?.addEventListener('input', ()=>syncEditorInputs('range'));
$("#editorEnd")?.addEventListener('input', ()=>syncEditorInputs('range'));
$("#editorStartNum")?.addEventListener('change', ()=>syncEditorInputs('num'));
$("#editorEndNum")?.addEventListener('change', ()=>syncEditorInputs('num'));
$("#modalVideo")?.addEventListener('timeupdate', ()=>{ if(editorState){ $("#editorPlayLabel").textContent=fmtSec(Math.max(0,($("#modalVideo").currentTime||0)-2)+Number(editorState.clip_start||0)); drawWave(); }});

document.addEventListener('keydown',(e)=>{
  if($("#modal").hidden) return; const tag=(e.target.tagName||'').toLowerCase(); if(tag==='input'||tag==='textarea'||tag==='select') return;
  if(e.code==='Space'){ e.preventDefault(); const v=$("#modalVideo"); if(v.paused) v.play().catch(()=>{}); else v.pause(); }
  if(e.key==='ArrowLeft'){ e.preventDefault(); $("#modalVideo").currentTime=Math.max(0,($("#modalVideo").currentTime||0)-0.1); }
  if(e.key==='ArrowRight'){ e.preventDefault(); $("#modalVideo").currentTime=Math.min($("#modalVideo").duration||1e9,($("#modalVideo").currentTime||0)+0.1); }
  if(e.key==='['){ e.preventDefault(); const t=Math.max(0,($("#modalVideo").currentTime||0)-2)+(editorState?.clip_start||0); $("#editorStartNum").value=t.toFixed(1); syncEditorInputs('num'); }
  if(e.key===']'){ e.preventDefault(); const t=Math.max(0,($("#modalVideo").currentTime||0)-2)+(editorState?.clip_start||0); $("#editorEndNum").value=t.toFixed(1); syncEditorInputs('num'); }
});

$("#modalYt").addEventListener("click", async () => {
  if (!activeClip) return;
  try { await prepararClip(activeClip, "youtube", true); toast("YouTube listo: pega el texto y arrastra el MP4"); }
  catch (e) { toast(e.message); }
});
$("#modalTt").addEventListener("click", async () => {
  if (!activeClip) return.
  try { await prepararClip(activeClip, "tiktok", true); toast("TikTok listo: pega el texto y arrastra el MP4"); }
  catch (e) { toast(e.message); }
});
$("#modalCopy").addEventListener("click", async () => {
  const ok = await copyText($("#modalCaption").textContent);
  toast(ok ? "Texto copiado" : "Selecciona el texto y cópialo manualmente");
});
$("#modalFolder").addEventListener("click", async () => {
  if (!activeClip) return;
  const r = await api("/api/open/" + encodedFile(activeClip.file), { method: "POST" });
  toast(r.ok ? "Carpeta abierta" : "No se pudo abrir la carpeta");
});

$("#modalSave").addEventListener("click", async () => {
  if (!activeClip) return;
  const b = $("#modalSave");
  const title = $("#modalEditTitle").value.trim();
  const hook = $("#modalEditHook").value.trim();
  if (!title) return toast("El título no puede quedar vacío");
  b.disabled = true;
  b.textContent = "Guardando…";
  try {
    const r = await api("/api/clips/" + encodeURIComponent(activeClip.id), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, hook }),
    });
    if (r.clip) setModalClip(r.clip);
    $("#modalEditHint").textContent = "Cambios guardados.";
    toast("Clip actualizado");
    loadLibrary();
    if (liveSession) pollLive();
  } catch (e) {
    toast("No se pudo guardar: " + e.message);
    $("#modalEditHint").textContent = "No se guardó. Intenta de nuevo.";
  }
  b.disabled = false;
  b.textContent = "💾 Guardar cambios";
});

let modalArmado = false, modalTimer = null;
$("#modalDelete").addEventListener("click", async () => {
  if (!activeClip) return;
  const b = $("#modalDelete");
  if (!modalArmado) {
    modalArmado = true;
    b.textContent = "¿Seguro?";
    b.classList.add("armed");
    clearTimeout(modalTimer);
    modalTimer = setTimeout(() => {
      modalArmado = false;
      b.textContent = "🗑 Eliminar";
      b.classList.remove("armed");
    }, 4000);
    return;
  }
  clearTimeout(modalTimer);
  b.disabled = true;
  b.textContent = "Borrando…";
  try {
    await deleteClip(activeClip);
    toast("Clip eliminado");
  } catch (e) {
    toast("No se pudo eliminar: " + e.message);
    b.disabled = false;
    b.textContent = "🗑 Eliminar";
  }
  modalArmado = false;
  b.classList.remove("armed");
});

/* ---------------------- Modo en vivo ---------------------- */
$$(".len").forEach(b => b.addEventListener("click", () => {
  liveSeconds = +b.dataset.sec;
  $$(".len").forEach(x => x.classList.toggle("active", x === b));
}));

function enlacePreview(raw) {
  const u = (raw || "").trim();
  const yt = u.match(/(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/);
  if (yt) return {
    kind: "youtube",
    titulo: "YouTube",
    abrir: `https://www.youtube.com/watch?v=${yt[1]}`,
    src: `https://www.youtube-nocookie.com/embed/${yt[1]}?autoplay=1&mute=1&playsinline=1&rel=0&enablejsapi=1`,
  };
  const vod = u.match(/twitch\.tv\/videos\/(\d+)/);
  if (vod) return {
    kind: "twitch",
    titulo: "Twitch · VOD",
    abrir: `https://www.twitch.tv/videos/${vod[1]}`,
    src: `https://player.twitch.tv/?video=${vod[1]}&parent=${location.hostname}&autoplay=true&muted=true`,
  };
  const canal = u.match(/(?:www\.)?twitch\.tv\/([a-z0-9_]{3,25})/i);
  if (canal && !["videos", "directory"].includes(canal[1].toLowerCase())) return {
    kind: "twitch",
    titulo: `Twitch · ${canal[1]}`,
    abrir: `https://www.twitch.tv/${canal[1]}`,
    src: `https://player.twitch.tv/?channel=${canal[1]}&parent=${location.hostname}&autoplay=true&muted=true`,
  };
  const kick = u.match(/(?:www\.)?kick\.com\/([a-z0-9_-]{2,25})/i);
  if (kick) return {
    kind: "kick",
    titulo: `Kick · ${kick[1]}`,
    abrir: `https://kick.com/${kick[1]}`,
    src: `https://player.kick.com/${kick[1]}?autoplay=true&muted=true`,
  };
  return null;
}

function updateLivePreview(raw, force = false) {
  const p = enlacePreview(raw);
  const frame = $("#liveFrame");
  const video = $("#liveVideo");
  const ph = $("#livePlaceholder");
  if (!p) {
    previewKind = "";
    frame.hidden = true;
    frame.removeAttribute("src");
    video.hidden = true;
    if (hls) { hls.destroy(); hls = null; }
    ph.style.display = "";
    $("#liveScreen").classList.remove("playing");
    $("#previewStatus").textContent = "Sin vista previa integrable; el recorte sí funciona";
    $("#liveOpen").href = "#";
    return null;
  }
  ph.style.display = "none";
  video.hidden = true;
  frame.hidden = false;
  if (force || frame.getAttribute("src") !== p.src) frame.src = p.src;
  previewKind = p.kind;
  $("#liveScreen").classList.add("playing");
  $("#previewStatus").textContent = `${p.titulo} · analizando momento a momento`;
  $("#liveOpen").href = p.abrir;
  return p;
}

function attachHls(url) {
  const v = $("#liveVideo");
  if (hls) { hls.destroy(); hls = null; }
  $("#liveFrame").hidden = true;
  v.hidden = false;
  $("#liveScreen").classList.add("playing");
  if (window.Hls && Hls.isSupported()) {
    hls = new Hls({ lowLatencyMode: true, backBufferLength: 30 });
    hls.loadSource(url);
    hls.attachMedia(v);
    hls.on(Hls.Events.MANIFEST_PARSED, () => v.play().catch(() => {}));
  } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
    v.src = url;
    v.play().catch(() => {});
  }
}

$("#liveUrl").addEventListener("input", (e) => {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => updateLivePreview(e.target.value), 350);
});
$("#liveUrl").addEventListener("change", (e) => updateLivePreview(e.target.value));

$("#btnLiveStart").addEventListener("click", async () => {
  const url = $("#liveUrl").value.trim();
  if (!url) return toast("Pega la URL del directo");
  const b = $("#btnLiveStart");
  b.disabled = true;
  b.textContent = "Conectando…";
  try {
    const r = await api("/api/live/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, auto: $("#liveAuto").checked, length: liveSeconds }),
    });
    liveSession = r.session_id;
    $("#btnLiveStop").hidden = false;
    $("#liveBadge").hidden = false;
    $("#liveStatus").hidden = false;
    $("#liveStatusText").textContent = "Analizando · Buscando clips virales…";
    hypeHistory.length = 0;
    const p = updateLivePreview(url, true);
    if (!p) attachHls(`/live/${liveSession}/index.m3u8`);
    toast("Grabando el directo");
    livePoll = setInterval(pollLive, 2000);
    pollLive();
  } catch (e) { toast(e.message); }
  b.disabled = false;
  b.textContent = "◉ Iniciar";
});

$("#btnLiveStop").addEventListener("click", async () => {
  if (!liveSession) return;
  try { await api(`/api/live/${liveSession}/stop`, { method: "POST" }); } catch (e) { toast(e.message); }
  clearInterval(livePoll);
  if (hls) { hls.destroy(); hls = null; }
  $("#liveFrame").hidden = true;
  $("#liveFrame").removeAttribute("src");
  $("#liveVideo").hidden = true;
  $("#liveVideo").removeAttribute("src");
  $("#liveScreen").classList.remove("playing");
  $("#livePlaceholder").style.display = "";
  $("#liveBadge").hidden = true;
  $("#btnLiveStop").hidden = true;
  $("#liveStatus").hidden = true;
  hypeHistory.length = 0;
  drawHypeChart();
  $("#previewStatus").textContent = "Pega un enlace para verlo aquí";
  $("#liveOpen").href = "#";
  $("#lastClipDelete").hidden = true;
  lastLiveClip = null;
  liveSession = null;
});

$("#btnClipNow").addEventListener("click", async () => {
  if (!liveSession) return toast("Inicia el directo primero");
  const b = $("#btnClipNow");
  b.disabled = true;
  b.textContent = "Cortando…";
  toast(`Cortando los últimos ${liveSeconds} s…`);
  try {
    const title = ($("#liveClipTitle").value || "").trim();
    const q = new URLSearchParams({ seconds: String(liveSeconds) });
    if (title) q.set("title", title);
    const r = await api(`/api/live/${liveSession}/clip?${q.toString()}`, { method: "POST" });
    toast(r.ok ? "Clip guardado en Mis clips" : (r.error || "No se pudo cortar: revisa los eventos de la sesión"));
    if (r.ok) $("#liveClipTitle").value = "";
    pollLive();
    loadLibrary();
  } catch (e) { toast(e.message); }
  b.disabled = false;
  b.textContent = "✂ Clip ahora";
});

$("#btnMute").addEventListener("click", () => {
  if (previewKind === "youtube") {
    $("#liveFrame").contentWindow?.postMessage('{"event":"command","func":"unMute","args":""}', "*");
    toast("Sonido activado");
  } else if (previewKind) {
    $("#liveFrame").focus();
    toast("Haz clic en el reproductor para oírlo");
  } else {
    const v = $("#liveVideo");
    v.muted = !v.muted;
    $("#btnMute").textContent = v.muted ? "🔇" : "🔊";
  }
});
$("#btnExpand").addEventListener("click", () => $("#liveScreen").requestFullscreen?.());

let liveArmado = false, liveTimer = null;
$("#lastClipDelete").addEventListener("click", async () => {
  if (!lastLiveClip) return;
  const b = $("#lastClipDelete");
  if (!liveArmado) {
    liveArmado = true;
    b.textContent = "¿Seguro?";
    clearTimeout(liveTimer);
    liveTimer = setTimeout(() => {
      liveArmado = false;
      b.textContent = "🗑 Eliminar este clip";
    }, 4000);
    return.
  }
  clearTimeout(liveTimer);
  b.disabled = true;
  b.textContent = "Borrando…";
  try {
    await deleteClip(lastLiveClip);
    lastLiveClip = null;
    $("#lastClipDelete").hidden = true;
    toast("Clip del directo eliminado");
    await pollLive();
  } catch (e) {
    toast("No se pudo eliminar: " + e.message);
  }
  b.disabled = false;
  liveArmado = false;
  b.textContent = "🗑 Eliminar este clip";
});

const hypeHistory = [];
const HYPE_MAX = 90;

function hypeColor(v) {
  return v >= 72 ? "#ff3d86" : v >= 50 ? "#ff7a1a" : v >= 25 ? "#ffc75a" : "#3ddad7";
}

function hexA(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function drawHypeChart() {
  const cv = $("#hypeChart");
  if (!cv) return;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
  }
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const padX = 6, padY = 10;
  const y = v => padY + (1 - Math.max(0, Math.min(100, v)) / 100) * (h - 2 * padY);
  const x = i => padX + (i / (HYPE_MAX - 1)) * (w - 2 * padX);

  g.lineWidth = 1;
  g.strokeStyle = "rgba(255,255,255,.05)";
  for (const v of [25, 50, 75]) {
    g.beginPath(); g.moveTo(padX, y(v)); g.lineTo(w - padX, y(v)); g.stroke();
  }
  g.save();
  g.setLineDash([4, 4]);
  g.strokeStyle = "rgba(255,61,134,.55)";
  g.beginPath(); g.moveTo(padX, y(72)); g.lineTo(w - padX, y(72)); g.stroke();
  g.restore();

  const pts = [];
  for (let i = 0; i < hypeHistory.length; i++) {
    if (hypeHistory[i] != null) {
      pts.push([x(HYPE_MAX - hypeHistory.length + i), y(hypeHistory[i]), hypeColor(hypeHistory[i])]);
    }
  }
  if (pts.length >= 2) {
    const grad = g.createLinearGradient(0, y(100), 0, y(0));
    grad.addColorStop(0, hexA(pts[pts.length - 1][2], 0.35));
    grad.addColorStop(1, hexA(pts[pts.length - 1][2], 0));
    g.beginPath();
    g.moveTo(pts[0][0], y(0));
    for (const p of pts) g.lineTo(p[0], p[1]);
    g.lineTo(pts[pts.length - 1][0], y(0));
    g.closePath();
    g.fillStyle = grad;
    g.fill();
    g.lineWidth = 2;
    g.lineJoin = "round";
    g.lineCap = "round";
    for (let i = 1; i < pts.length; i++) {
      g.strokeStyle = pts[i][2];
      g.beginPath();
      g.moveTo(pts[i - 1][0], pts[i - 1][1]);
      g.lineTo(pts[i][0], pts[i][1]);
      g.stroke();
    }
    const last = pts[pts.length - 1];
    g.fillStyle = last[2];
    g.shadowColor = last[2];
    g.shadowBlur = 8;
    g.beginPath();
    g.arc(last[0], last[1], 3, 0, Math.PI * 2);
    g.fill();
    g.shadowBlur = 0;
  } else {
    g.fillStyle = "rgba(147,147,166,.75)";
    g.font = '11px "Segoe UI", sans-serif';
    g.textAlign = "center";
    g.fillText("esperando muestras…", w / 2, h / 2 + 4);
  }
}

window.addEventListener("resize", drawHypeChart);

async function pollLive() {
  if (!liveSession) return;
  try {
    const s = await api("/api/live/" + liveSession);
    $("#hypeTag").textContent = s.level || "calibrando";
    if (s.ready) {
      const v = s.hype || 0;
      $("#hypeVal").textContent = v;
      $("#hypeVal").style.color = hypeColor(v);
      $("#hypeBar").style.width = v + "%";
      $("#hypeBar").style.background = hypeColor(v);
      $("#hypeLabel").textContent = s.level || "tranquilo";
      hypeHistory.push(v);
    } else {
      $("#hypeVal").textContent = "—";
      $("#hypeVal").style.color = "";
      $("#hypeBar").style.width = Math.min(100, s.elapsed || 0) + "%";
      $("#hypeBar").style.background = "";
      $("#hypeLabel").textContent = `calibrando · ${Math.max(0, 60 - (s.elapsed || 0))} s`;
      hypeHistory.push(null);
    }
    if (hypeHistory.length > HYPE_MAX) hypeHistory.shift();
    drawHypeChart();
    $("#bufferInfo").textContent = `Buffer ${s.buffered || 0} s`;
    if (!$("#liveStatus").hidden) {
      $("#liveStatusText").textContent = s.ready
        ? `Analizando · Buffer ${s.buffered || 0} s · Buscando clips virales…`
        : `Calibrando · Buscando clips virales…`;
    }
    $("#eventFeed").innerHTML = (s.events || []).length
      ? s.events.map(e => `<div class="feed-item"><time>${e.t}</time><span>${escapeHtml(e.msg)}</span></div>`).join("")
      : '<div class="muted">Sin eventos todavía.</div>';
    renderClips($("#liveClips"), s.clips || []);

    const last = (s.clips || [])[0];
    lastLiveClip = last || null;
    $("#lastClipDelete").hidden = !last;
    const lv = $("#lastClipVideo");
    if (last) {
      const src = "/api/file/" + last.file;
      if (lv.getAttribute("src") !== src) lv.src = src;
      lv.hidden = false;
      $("#lastClipEmpty").hidden = true;
    } else {
      lv.hidden = true;
      lv.removeAttribute("src");
      $("#lastClipEmpty").hidden = false;
    }
    if (s.error && !s.running) toast("Stream detenido: " + s.error);
  } catch (e) { /* ignorar */ }
}