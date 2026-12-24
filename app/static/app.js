"use strict";
const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- state
let doc = null;            // {id, title, sentences, paragraphs, chapters}
let cur = 0;               // current sentence index
let playing = false;
let loadedIndex = -1;      // sentence currently loaded in the <audio>
let loadedVoice = null;
let playToken = 0;
let follow = true;
let paraEnd = new Set();   // sentence ids that end a paragraph
let headingIds = new Set();
let spans = [];
let voice = localStorage.getItem("voice") || "af_heart";
let rate = parseFloat(localStorage.getItem("rate") || "1");
let fontSize = parseInt(localStorage.getItem("fontSize") || "20", 10);
let modelReady = false;

const audio = new Audio();
audio.preservesPitch = true;

// ---------------------------------------------------------------- helpers
function toast(msg, ms = 3500) {
  const t = $("toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), ms);
}
const isPhone = () => window.matchMedia("(max-width: 700px)").matches;
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (r.status === 401) { location.reload(); throw new Error("Please sign in."); }
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).error || msg; } catch {}
    throw new Error(msg);
  }
  const ct = r.headers.get("Content-Type") || "";
  return ct.includes("json") ? r.json() : r;
}
function debounce(fn, ms) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec));
  const all = Math.round(sec / 60), h = Math.floor(all / 60), m = all % 60;
  if (h) return `${h}h ${m}m`;
  return m ? `${m} min` : "< 1 min";
}
const about = (sec) => (sec < 30 ? "under a minute" : "about " + fmtDuration(sec));
const short = (t, n = 60) => (t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t);
function escapeHtml(s) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// ---------------------------------------------------------------- audio clips (fetch + prefetch)
const clips = new Map(); // "voice|i" -> Promise<blobURL>
const clipUrls = new Map();

function getClip(i, v = voice) {
  const k = `${v}|${i}`;
  let p = clips.get(k);
  if (!p) {
    p = fetch(`/api/tts?doc=${doc.id}&i=${i}&voice=${encodeURIComponent(v)}`)
      .then(async (r) => {
        if (!r.ok) {
          let msg = r.statusText;
          try { msg = (await r.json()).error || msg; } catch {}
          throw new Error(msg);
        }
        return r.blob();
      })
      .then((b) => { const u = URL.createObjectURL(b); clipUrls.set(k, u); return u; });
    p.catch(() => clips.delete(k));
    clips.set(k, p);
    trimClips();
  }
  return p;
}
function trimClips() {
  if (clips.size < 80) return;
  for (const k of [...clips.keys()]) {
    const [v, iStr] = k.split("|"); const i = +iStr;
    if (v !== voice || i < cur - 3 || i > cur + 12) {
      const u = clipUrls.get(k);
      if (u && !(loadedIndex === i && loadedVoice === v)) { URL.revokeObjectURL(u); clipUrls.delete(k); }
      clips.delete(k);
    }
  }
}
function clearClips() {
  for (const u of clipUrls.values()) URL.revokeObjectURL(u);
  clips.clear(); clipUrls.clear();
}
let prefetching = false;
async function prefetch() {
  if (prefetching || !doc) return;
  prefetching = true;
  try {
    for (let j = 1; j <= 4; j++) {
      const i = cur + j;
      if (i >= doc.sentences.length) break;
      await getClip(i).catch(() => {});
    }
  } finally { prefetching = false; }
}

// ---------------------------------------------------------------- playback
async function playSentence(i) {
  if (!doc) return;
  const token = ++playToken;
  setCurrent(i);
  playing = true;
  updatePlayButton(true);
  let url;
  try {
    url = await getClip(i);
  } catch (e) {
    if (token !== playToken) return;
    playing = false; updatePlayButton();
    toast(e.message);
    return;
  }
  if (token !== playToken || !playing) return;
  audio.src = url;
  loadedIndex = i; loadedVoice = voice;
  audio.defaultPlaybackRate = rate;
  audio.playbackRate = rate;
  try { await audio.play(); } catch (e) { if (token === playToken) { playing = false; toast("Couldn't start audio: " + e.message); } }
  updatePlayButton();
  prefetch();
}

audio.addEventListener("ended", () => {
  if (!playing || !doc) return;
  const next = cur + 1;
  if (next >= doc.sentences.length) {
    playing = false; updatePlayButton(); toast("Finished. 🎉");
    return;
  }
  // The server trims the voice's own silence, so these are the whole pause (same pacing as PDA on Android).
  let gap = headingIds.has(cur) ? 900 : paraEnd.has(cur) ? 660 : 330;
  const token = playToken;
  setTimeout(() => { if (playing && token === playToken) playSentence(next); }, gap / rate);
});

function play() {
  if (!doc || !modelReady) return;
  if (loadedIndex === cur && loadedVoice === voice && audio.src && !audio.ended && audio.currentTime > 0) {
    playing = true;
    audio.playbackRate = rate;
    audio.play().then(() => updatePlayButton()).catch((e) => toast(e.message));
    updatePlayButton();
  } else {
    playSentence(cur);
  }
}
function pause() {
  playing = false;
  playToken++;
  audio.pause();
  updatePlayButton();
  saveState();
}
function toggle() { playing ? pause() : play(); }

function jumpTo(i, { autoplay = playing } = {}) {
  if (!doc) return;
  i = Math.max(0, Math.min(doc.sentences.length - 1, i));
  follow = true; $("followBtn").hidden = true;
  if (autoplay) {
    audio.pause();
    playSentence(i);
  } else {
    playToken++;
    audio.pause();
    loadedIndex = -1;
    setCurrent(i);
    getClip(i).catch(() => {});   // warm it up so Play starts instantly
  }
}
function back() {
  if (loadedIndex === cur && audio.currentTime > 2.5) {
    audio.currentTime = 0;
    if (!playing) play();
  } else jumpTo(cur - 1);
}
function forward() { jumpTo(cur + 1); }

function updatePlayButton(loading = false) {
  const b = $("playBtn");
  b.disabled = !doc || !modelReady;
  b.classList.toggle("playing", playing);
  b.classList.toggle("loading", loading && playing);
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = playing ? "playing" : "paused";
}

// ---------------------------------------------------------------- current sentence / UI
function setCurrent(i) {
  if (spans[cur]) spans[cur].classList.remove("cur");
  cur = i;
  const el = spans[cur];
  if (el) {
    el.classList.add("cur");
    if (follow) scrollToCurrent();
  }
  $("seek").value = cur;
  drawWave();
  updateProgressText();
  updateChapterHighlight();
  saveStateSoon();
}
function scrollToCurrent(force = false) {
  const el = spans[cur]; if (!el) return;
  const sc = $("scroller");
  const r = el.getBoundingClientRect(), sr = sc.getBoundingClientRect();
  const top = r.top - sr.top;
  if (force || top < sr.height * 0.18 || r.bottom - sr.top > sr.height * 0.72) {
    sc.scrollTo({ top: sc.scrollTop + top - sr.height * 0.33, behavior: force ? "auto" : "smooth" });
  }
}

let charsAfter = [];  // chars remaining from sentence i to end
function updateProgressText() {
  if (!doc) { $("progressText").innerHTML = "&nbsp;"; return; }
  const n = doc.sentences.length;
  const pct = Math.round((cur / Math.max(1, n - 1)) * 100);
  const secsLeft = charsAfter[cur] / 15 / rate;   // Kokoro speaks ~15 characters a second at 1×
  const ch = currentChapter();
  $("progressText").textContent =
    `${ch ? ch.title + " · " : ""}${pct}% · about ${fmtDuration(secsLeft)} left`;
}
function currentChapter() {
  if (!doc || !doc.chapters.length) return null;
  let found = null;
  for (const c of doc.chapters) { if (c.start <= cur) found = c; else break; }
  return found;
}
function updateChapterHighlight() {
  const c = currentChapter();
  document.querySelectorAll("#chapters li").forEach((li) => {
    li.classList.toggle("active", c && +li.dataset.start === c.start);
  });
}

// ---------------------------------------------------------------- waveform scrubber (PDA look)
// Decorative bars like the PDA Android player: stable per document, played part in orange.
let waveBars = [];
function buildWave() {
  const w = $("wave");
  w.innerHTML = "";
  waveBars = [];
  if (!doc) { w.classList.add("off"); return; }
  w.classList.remove("off");
  const n = Math.max(40, Math.min(110, Math.round(w.clientWidth / 9) || 80));
  let seed = 0;
  for (const c of String(doc.id)) seed = (seed * 31 + c.charCodeAt(0)) >>> 0;
  let x = seed || 1;
  const frag = document.createDocumentFragment();
  for (let i = 0; i < n; i++) {
    x = (Math.imul(x, 1664525) + 1013904223) >>> 0;
    const noise = (x >>> 8) / 16777216;
    const env = 0.55 + 0.45 * Math.abs(Math.sin(i * 0.37 + (seed % 7)));
    const h = Math.min(1, Math.max(0.12, 0.18 + 0.82 * noise * env));
    const b = document.createElement("i");
    b.style.height = (h * 90).toFixed(1) + "%";
    frag.appendChild(b);
    waveBars.push(b);
  }
  const t = document.createElement("div"); t.className = "thumb";
  frag.appendChild(t);
  w.appendChild(frag);
  drawWave();
}
function drawWave(frac) {
  if (!doc || !waveBars.length) return;
  if (frac === undefined) frac = cur / Math.max(1, doc.sentences.length - 1);
  const n = waveBars.length;
  waveBars.forEach((b, i) => b.classList.toggle("on", (i + 0.5) / n <= frac));
  const t = $("wave").querySelector(".thumb");
  if (t) t.style.left = (frac * 100).toFixed(2) + "%";
}
function wireWave() {
  const w = $("wave"), seek = $("seek");
  let dragging = false;
  const fracAt = (e) => { const r = w.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width))); };
  const preview = (e) => {
    const f = fracAt(e);
    seek.value = Math.round(f * (doc.sentences.length - 1));
    drawWave(f);
    seek.dispatchEvent(new Event("input"));
  };
  w.addEventListener("pointerdown", (e) => {
    if (!doc) return;
    dragging = true; w.classList.add("drag"); w.setPointerCapture(e.pointerId); preview(e);
  });
  w.addEventListener("pointermove", (e) => { if (dragging) preview(e); });
  const end = (e) => {
    if (!dragging) return;
    dragging = false; w.classList.remove("drag");
    preview(e);
    seek.dispatchEvent(new Event("change"));
  };
  w.addEventListener("pointerup", end);
  w.addEventListener("pointercancel", () => { dragging = false; w.classList.remove("drag"); drawWave(); updateProgressText(); });
  window.addEventListener("resize", debounce(() => { if (doc) buildWave(); }, 200));
}

// ---------------------------------------------------------------- render document
function renderDoc() {
  const reader = $("reader");
  reader.innerHTML = "";
  spans = new Array(doc.sentences.length);
  paraEnd = new Set(); headingIds = new Set();
  const frag = document.createDocumentFragment();
  for (const p of doc.paragraphs) {
    const el = document.createElement(p.type === "h" ? "h2" : "p");
    p.ids.forEach((id, k) => {
      const s = document.createElement("span");
      s.className = "s"; s.dataset.i = id;
      s.textContent = doc.sentences[id];
      spans[id] = s;
      el.appendChild(s);
      if (k < p.ids.length - 1) el.appendChild(document.createTextNode(" "));
    });
    paraEnd.add(p.ids[p.ids.length - 1]);
    if (p.type === "h") p.ids.forEach((id) => headingIds.add(id));
    frag.appendChild(el);
  }
  reader.appendChild(frag);

  charsAfter = new Array(doc.sentences.length + 1).fill(0);
  for (let i = doc.sentences.length - 1; i >= 0; i--) charsAfter[i] = charsAfter[i + 1] + doc.sentences[i].length + 1;

  const ch = $("chapters");
  ch.innerHTML = "";
  for (const c of doc.chapters) {
    const li = document.createElement("li");
    li.dataset.start = c.start;
    li.textContent = c.title;
    li.onclick = () => jumpTo(c.start);
    ch.appendChild(li);
  }
  $("chaptersSection").hidden = !doc.chapters.length;
  $("docTitle").textContent = doc.title;
  document.title = doc.title + " · PDA";
  const seek = $("seek");
  seek.max = doc.sentences.length - 1; seek.disabled = false;
  buildWave();
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({ title: doc.title, artist: "PDA" });
  }
}

async function openDoc(id) {
  if (playing) pause();
  try {
    const d = await api(`/api/doc/${id}`);
    doc = d;
    clearClips();
    loadedIndex = -1;
    renderDoc();
    cur = 0;
    const st = d.state || {};
    follow = true;
    if (st.convert && st.voice && st.voice !== voice) {
      voice = st.voice; $("voice").value = voice;   // keep the voice this book was converted in
    }
    setCurrent(Math.min(st.pos || 0, doc.sentences.length - 1));
    requestAnimationFrame(() => scrollToCurrent(true));
    localStorage.setItem("lastDoc", id);
    if (st.voice !== voice) saveState({ voice });
    $("downloadBtn").disabled = false;
    if (isPhone()) $("app").classList.add("no-side");
    loadNotes();
    renderLibrary();
    updatePlayButton();
    if (modelReady) getClip(cur).catch(() => {});
    setTimeout(refreshProgress, 1500);
  } catch (e) {
    toast("Couldn't open: " + e.message);
  }
}

// ---------------------------------------------------------------- save position
const saveStateSoon = debounce(() => saveState(), 1500);
function saveState(extra = {}) {
  if (!doc) return;
  fetch(`/api/doc/${doc.id}/state`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pos: cur, ...extra }),
  }).catch(() => {});
  const li = document.querySelector(`#library li[data-id="${doc.id}"] .bar i`);
  if (li) li.style.width = `${Math.round((cur / Math.max(1, doc.sentences.length - 1)) * 100)}%`;
}
window.addEventListener("beforeunload", () => {
  if (doc) navigator.sendBeacon?.(`/api/doc/${doc.id}/state`, new Blob([JSON.stringify({ pos: cur })], { type: "application/json" }));
});

// ---------------------------------------------------------------- library
function convText(it) {
  if (it.converted >= it.count) return `<span class="ready">Audio ready</span>`;
  const c = it.converting;
  if (c) return `Converting ${c.whole ? "" : "chapters "}${Math.floor((c.done / Math.max(1, c.count)) * 100)}%`;
  return it.converted ? "Ready to play" : "Converts as you listen";
}
async function renderLibrary() {
  const ul = $("library");
  let items = [];
  try { items = await api("/api/library"); } catch {}
  ul.innerHTML = "";
  if (!items.length) { ul.innerHTML = `<li class="empty">Nothing yet. Open or drop a file.</li>`; return; }
  for (const it of items) {
    const li = document.createElement("li");
    li.dataset.id = it.id;
    if (doc && doc.id === it.id) li.classList.add("active");
    const pct = Math.round((it.pos / Math.max(1, it.count - 1)) * 100);
    li.innerHTML = `<div class="cover"><span>${escapeHtml(it.title)}</span></div>
      <div class="grow"><span class="title">${escapeHtml(it.title)}</span>
      <span class="sub">${pct ? pct + "% listened" : "not started"} · ${convText(it)}</span>
      <div class="bar"><i style="width:${pct}%"></i></div></div>
      <button class="del" title="Remove from library">×</button>`;
    li.onclick = (e) => {
      if (e.target.classList.contains("del")) return;
      if (!doc || doc.id !== it.id) openDoc(it.id);
    };
    li.querySelector(".del").onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`Remove "${it.title}" and its notes from the library?`)) return;
      await api(`/api/doc/${it.id}`, { method: "DELETE" }).catch((err) => toast(err.message));
      if (doc && doc.id === it.id) location.reload(); else renderLibrary();
    };
    ul.appendChild(li);
  }
}

async function uploadFile(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  if (!["pdf", "docx", "epub", "txt", "md"].includes(ext)) {
    toast("That file type isn't supported. Use PDF, DOCX, EPUB, TXT or MD.");
    return;
  }
  toast(`Opening ${file.name}…`, 60000);
  try {
    const r = await api("/api/open", {
      method: "POST", headers: { "X-Filename": encodeURIComponent(file.name) }, body: file,
    });
    $("toast").hidden = true;
    await openDoc(r.id);
  } catch (e) {
    toast(e.message, 6000);
  }
}

// ---------------------------------------------------------------- notes
const saveNotes = debounce(async () => {
  if (!doc) return;
  try {
    await fetch(`/api/doc/${doc.id}/notes`, { method: "PUT", body: $("notesText").value });
    $("notesStatus").textContent = "Saved";
  } catch { $("notesStatus").textContent = "Couldn't save"; }
}, 700);

async function loadNotes() {
  $("notesText").value = "";
  if (!doc) return;
  try {
    const r = await fetch(`/api/doc/${doc.id}/notes`);
    $("notesText").value = await r.text();
    $("notesStatus").textContent = "";
  } catch {}
}
function addQuote() {
  if (!doc) return;
  showNotes(true);
  const ta = $("notesText");
  const ch = currentChapter();
  let q = `> ${doc.sentences[cur]}\n`;
  if (ch) q += `> — ${ch.title}\n`;
  const sep = ta.value && !ta.value.endsWith("\n\n") ? (ta.value.endsWith("\n") ? "\n" : "\n\n") : "";
  ta.value += sep + q + "\n";
  saveNotes();
  ta.focus();
  ta.selectionStart = ta.selectionEnd = ta.value.length;
  ta.scrollTop = ta.scrollHeight;
}
function showNotes(on) {
  $("notes").hidden = !on;
  $("notesToggle").classList.toggle("on", on);
  localStorage.setItem("notesOpen", on ? "1" : "");
}

// ---------------------------------------------------------------- wiring
function wire() {
  wireWave();
  $("playBtn").onclick = toggle;
  $("prevBtn").onclick = back;
  $("nextBtn").onclick = forward;
  $("openBtn").onclick = () => $("fileInput").click();
  $("fileInput").onchange = (e) => { const f = e.target.files[0]; if (f) uploadFile(f); e.target.value = ""; };
  $("sideToggle").onclick = () => {
    $("app").classList.toggle("no-side");
    localStorage.setItem("noSide", $("app").classList.contains("no-side") ? "1" : "");
  };
  $("notesToggle").onclick = () => showNotes($("notes").hidden);
  $("downloadBtn").onclick = openDownloads;
  $("booksBtn").onclick = openBooks;
  $("kiwixBtn").onclick = openKiwix;
  $("modalClose").onclick = closeModal;
  $("modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  $("sideClose").onclick = () => { $("app").classList.add("no-side"); };
  $("quoteBtn").onclick = addQuote;
  $("exportBtn").onclick = () => {
    if (!doc) return;
    const blob = new Blob([`# Notes: ${doc.title}\n\n` + $("notesText").value], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${doc.title} - notes.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("notesText").addEventListener("input", () => { $("notesStatus").textContent = "Saving…"; saveNotes(); });
  $("notesText").addEventListener("focus", () => { if ($("pauseOnType").checked && playing) pause(); });
  $("pauseOnType").checked = localStorage.getItem("pauseOnType") !== "0";
  $("pauseOnType").onchange = (e) => localStorage.setItem("pauseOnType", e.target.checked ? "1" : "0");

  $("reader").addEventListener("click", (e) => {
    const s = e.target.closest(".s");
    if (!s || !doc) return;
    if (window.getSelection().toString()) return;   // let people select text to copy
    jumpTo(+s.dataset.i, { autoplay: true });
  });

  const seek = $("seek");
  seek.addEventListener("input", () => {
    if (!doc) return;
    const i = +seek.value;
    const s = doc.sentences[i];
    $("progressText").textContent = `Jump to: “${s.slice(0, 70)}${s.length > 70 ? "…" : ""}”`;
  });
  seek.addEventListener("change", () => jumpTo(+seek.value));

  const rateSel = $("rate");
  if (![...rateSel.options].some((o) => +o.value === rate)) rate = 1;
  rateSel.value = String(rate);
  rateSel.onchange = () => {
    rate = parseFloat(rateSel.value);
    localStorage.setItem("rate", rate);
    audio.playbackRate = rate; audio.defaultPlaybackRate = rate;
    updateProgressText();
  };
  $("voice").onchange = (e) => {
    voice = e.target.value;
    localStorage.setItem("voice", voice);
    saveState({ voice });
    if (playing) { audio.pause(); playSentence(cur); }
    else { loadedIndex = -1; if (doc) getClip(cur).catch(() => {}); }
  };

  const applyFont = () => { document.documentElement.style.setProperty("--read-size", fontSize + "px"); localStorage.setItem("fontSize", fontSize); };
  $("smaller").onclick = () => { fontSize = Math.max(14, fontSize - 2); applyFont(); };
  $("bigger").onclick = () => { fontSize = Math.min(34, fontSize + 2); applyFont(); };
  applyFont();

  // Stop auto-scrolling when the reader scrolls on their own.
  const sc = $("scroller");
  const userScroll = () => { if (doc && playing) { follow = false; $("followBtn").hidden = false; } };
  sc.addEventListener("wheel", userScroll, { passive: true });
  sc.addEventListener("touchmove", userScroll, { passive: true });
  $("followBtn").onclick = () => { follow = true; $("followBtn").hidden = true; scrollToCurrent(true); };

  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (!$("modal").hidden) { if (e.key === "Escape") closeModal(); return; }
    if (t.tagName === "TEXTAREA" || t.tagName === "INPUT" && t.type !== "range" || t.tagName === "SELECT") {
      if (e.key === "Escape") t.blur();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === " ") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); back(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); forward(); }
    else if (e.key === "n" || e.key === "N") { e.preventDefault(); addQuote(); }
  });

  // Mac media keys / headphone buttons / Control Center.
  if ("mediaSession" in navigator) {
    const ms = navigator.mediaSession;
    ms.setActionHandler("play", play);
    ms.setActionHandler("pause", pause);
    ms.setActionHandler("previoustrack", back);
    ms.setActionHandler("nexttrack", forward);
    try { ms.setActionHandler("stop", pause); } catch {}
  }
  // If something else (e.g. the OS) pauses the audio, reflect it.
  audio.addEventListener("pause", () => {
    if (playing && !audio.ended && audio.currentTime < audio.duration - 0.05) { playing = false; updatePlayButton(); saveState(); }
  });

  // Drag and drop anywhere.
  let dragDepth = 0;
  window.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types.includes("Files")) { dragDepth++; $("dropOverlay").hidden = false; } });
  window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("dropOverlay").hidden = true; } });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => {
    e.preventDefault(); dragDepth = 0; $("dropOverlay").hidden = true;
    const f = e.dataTransfer.files[0];
    if (f) uploadFile(f);
  });

  if (localStorage.getItem("noSide")) $("app").classList.add("no-side");
  if (localStorage.getItem("notesOpen")) showNotes(true);
}

async function waitForModel() {
  for (;;) {
    try {
      const s = await api("/api/status");
      if (s.error) { toast(s.error, 1e9); return; }
      showSources(s);
      if (s.ready) {
        const sel = $("voice");
        sel.innerHTML = s.voices.map((v) => `<option value="${v.id}">${escapeHtml(v.name)}</option>`).join("");
        if (!s.voices.some((v) => v.id === voice)) voice = s.default_voice;
        sel.value = voice;
        modelReady = true;
        $("toast").hidden = true;
        updatePlayButton();
        if (doc) getClip(cur).catch(() => {});
        return;
      }
      toast("Loading the voice model…", 1e9);
    } catch {
      toast("Can't reach PDA on your NOMAD. Check it's running in the Supply Depot.", 1e9);
    }
    await new Promise((r) => setTimeout(r, 700));
  }
}

(async function init() {
  wire();
  await renderLibrary();
  const last = localStorage.getItem("lastDoc");
  if (last && document.querySelector(`#library li[data-id="${last}"]`)) await openDoc(last);
  if (!doc && isPhone()) $("app").classList.remove("no-side");
  waitForModel();
  setInterval(refreshProgress, 10000);
})();

// ---------------------------------------------------------------- NOMAD: status, sources, downloads
function showSources(s) {
  $("version").textContent = s.version || "";
  $("booksBtn").hidden = !s.books;
  $("kiwixBtn").hidden = !s.kiwix;
  $("nomadSection").hidden = !(s.books || s.kiwix);
  const c = s.converting;
  let line = "";
  if (c) {
    const a = c.kind === "asked" && c.asked;
    line = a ? `Converting “${short(c.title)}” ${Math.floor((a.done / Math.max(1, a.count)) * 100)}%` : `Preparing “${short(c.title)}”`;
    if (c.waiting === "disk") line = "Not converting: your NOMAD's disk is nearly full";
    else if (c.waiting === "busy") line += " · waiting for NOMAD's other apps";
    else if (s.speed) line += ` · voice runs at ${s.speed}× real time`;
  } else if (s.speed) line = `Voice runs at ${s.speed}× real time`;
  $("convStatus").textContent = line;
}
async function refreshProgress() {
  if (document.hidden) return;
  try { showSources(await api("/api/status")); } catch { return; }
  if (!$("sidebar").offsetParent) return;   // library hidden: nothing to update
  renderLibrary();
}

function openModal(title) {
  $("modalTitle").textContent = title;
  $("modalTools").innerHTML = "";
  $("modalList").innerHTML = "";
  $("modal").hidden = false;
}
function closeModal() { $("modal").hidden = true; }
function modalMessage(text) {
  $("modalList").innerHTML = `<li class="empty">${escapeHtml(text)}</li>`;
}
function modalItem(title, sub, onclick, off = false) {
  const li = document.createElement("li");
  li.innerHTML = `<span class="grow"><span class="title">${escapeHtml(title)}</span>` +
    (sub ? `<span class="sub">${sub}</span>` : "") + `</span>`;
  if (off) li.classList.add("off"); else li.onclick = onclick;
  $("modalList").appendChild(li);
  return li;
}
async function importVia(path, body, label) {
  closeModal();
  toast(`Opening ${label}…`, 60000);
  try {
    const r = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    $("toast").hidden = true;
    await openDoc(r.id);
  } catch (e) { toast(e.message, 6000); }
}

async function openBooks() {
  openModal("Books folder");
  const inp = document.createElement("input");
  inp.placeholder = "Filter by name";
  $("modalTools").appendChild(inp);
  modalMessage("Loading…");
  let books = [];
  try { books = await api("/api/books"); } catch (e) { modalMessage(e.message); return; }
  const fmtSize = (b) => b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
  const draw = () => {
    const f = inp.value.trim().toLowerCase();
    const list = books.filter((b) => !f || b.path.toLowerCase().includes(f));
    $("modalList").innerHTML = "";
    if (!list.length) return modalMessage(books.length ? "No matches." : "No PDF, EPUB, Word or text files in the books folder yet. Add some with File Browser.");
    for (const b of list.slice(0, 300)) {
      modalItem(b.name, `${b.type.toUpperCase()} · ${fmtSize(b.size)} · ${escapeHtml(b.path)}`,
        () => importVia("/api/books/open", { path: b.path }, b.name));
    }
  };
  inp.addEventListener("input", debounce(draw, 150));
  draw();
  if (!isPhone()) inp.focus();
}

async function openKiwix() {
  openModal("Information Library");
  const sel = document.createElement("select");
  const inp = document.createElement("input");
  inp.placeholder = "Search this book";
  inp.type = "search";
  const bar = document.createElement("div");
  bar.className = "letters";
  $("modalTools").append(sel, inp, bar);
  modalMessage("Loading…");
  let books = [];
  try { books = await api("/api/kiwix/books"); } catch (e) { modalMessage("Couldn't reach the Information Library: " + e.message); return; }
  if (!books.length) { modalMessage("No content in the Information Library yet."); return; }
  sel.innerHTML = books.map((b) => `<option value="${escapeHtml(b.name)}">${escapeHtml(b.title)}</option>`).join("");
  const last = localStorage.getItem("kiwixBook");
  if (last && books.some((b) => b.name === last)) sel.value = last;
  let token = 0;
  const addRow = (r) => modalItem(r.title, escapeHtml(r.snippet), () => importVia("/api/kiwix/open", { path: r.path }, r.title));
  const drawLetters = (r) => {
    bar.innerHTML = "";
    if (!r.letters) return;
    const row = (labels, current) => {
      const div = document.createElement("div");
      for (const [label, value] of labels) {
        const b = document.createElement("button");
        b.textContent = label;
        if (value === current) b.setAttribute("aria-current", "true");
        b.onclick = () => browse(value);
        div.appendChild(b);
      }
      bar.appendChild(div);
    };
    const abc = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"], first = r.letter[0];
    row([...abc.map((c) => [c, c]), ["0–9 …", "#"]], first);
    if (r.second) row([["All " + first, first], ...abc.map((c) => [first + c.toLowerCase(), first + c.toLowerCase()])], r.letter);
  };
  const browse = async (letter = "", start = 0) => {   // the book's articles, A to Z
    const my = ++token;
    if (!start) modalMessage("Loading…");
    let r;
    try { r = await api(`/api/kiwix/browse?book=${encodeURIComponent(sel.value)}&letter=${encodeURIComponent(letter)}&start=${start}`); }
    catch (e) { if (my === token) modalMessage(e.message); return; }
    if (my !== token) return;
    if (!start) { drawLetters(r); $("modalList").innerHTML = ""; $("modalList").scrollTop = 0; }
    if (r.note) return modalMessage(r.note);
    r.items.forEach(addRow);
    if (r.next !== null) {
      const more = modalItem("Show more", "", () => { more.remove(); browse(r.letter, r.next); });
      more.classList.add("more");
    } else if (!$("modalList").children.length) modalMessage("No articles here. Try another letter, or search.");
  };
  const search = async () => {
    const q = inp.value.trim();
    localStorage.setItem("kiwixBook", sel.value);
    if (q.length < 2) return browse();
    const my = ++token;
    bar.innerHTML = "";
    modalMessage("Searching…");
    let res = [];
    try { res = await api(`/api/kiwix/search?book=${encodeURIComponent(sel.value)}&q=${encodeURIComponent(q)}`); }
    catch (e) { if (my === token) modalMessage(e.message); return; }
    if (my !== token) return;
    $("modalList").innerHTML = "";
    if (!res.length) return modalMessage("No articles found.");
    res.forEach(addRow);
  };
  inp.addEventListener("input", debounce(search, 350));
  sel.onchange = () => { inp.value = ""; search(); };
  search();
  if (!isPhone()) inp.focus();
}

async function openDownloads() {
  if (!doc) return;
  openModal("Download as MP3");
  modalMessage("Checking converted audio…");
  const d = doc;
  let a;
  try { a = await api(`/api/doc/${d.id}/audio`); } catch (e) { modalMessage(e.message); return; }
  if (doc !== d) return;
  const n = d.sentences.length;
  const note = document.createElement("p");
  note.className = "note";
  note.textContent = "Pick what you want as an MP3. PDA converts it first if it hasn't yet.";
  $("modalTools").replaceChildren(note);
  $("modalList").innerHTML = "";
  const wanted = (chapter) => a.parts.includes(chapter) || a.parts.includes(null);
  let working = false;
  const add = (title, x, y, chapter) => {
    let have = 0;
    for (let i = x; i < y; i++) if (a.done[i] === "1") have++;
    const secs = charsBetween(x, y) / 15, full = have >= y - x;
    // Time left to convert: what's missing, at the speed measured on this box.
    const left = secs * (1 - have / Math.max(1, y - x)) / (a.speed || 1);
    if (!full && wanted(chapter)) working = true;
    const sub = `${about(secs)} of audio · ` + (full ? `<span class="ready">Ready</span>`
      : wanted(chapter) ? `Converting ${Math.floor((have / (y - x)) * 100)}% · ${about(left)} to go`
      : `takes ${about(left)} to convert`);
    modalItem(title, sub, () => full ? downloadMp3(d, chapter) : askConvert(d, chapter, title, secs, left), !full && wanted(chapter));
  };
  add("Whole document", 0, n, null);
  d.chapters.forEach((c, k) => add(c.title, c.start, k + 1 < d.chapters.length ? d.chapters[k + 1].start : n, k));
  if (working) {
    const b = document.createElement("button");
    b.className = "btn pill"; b.id = "stopConvert"; b.textContent = "Stop converting";
    b.onclick = async () => {
      try { await api(`/api/doc/${d.id}/convert`, { method: "DELETE" }); toast("Stopped. What's converted so far is kept."); }
      catch (e) { toast(e.message); }
      openDownloads(); refreshProgress();
    };
    $("modalTools").appendChild(b);
  }
}
const ASK_FIRST = 15 * 60;   // seconds of work that need a yes first
async function askConvert(d, chapter, title, secs, left) {
  if (left > ASK_FIRST && !confirm(
    `Convert ${chapter === null ? `all of "${short(d.title)}"` : `"${short(title)}"`}?\n\nIt's about ${fmtDuration(secs)} of audio and takes about ${fmtDuration(left)} on this NOMAD, ` +
    "longer while other apps are busy. You can listen meanwhile, and stop it from the Download window.")) return;
  try {
    await api(`/api/doc/${d.id}/convert`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chapter }),
    });
    toast("Converting. Come back to Download when it's done.", 5000);
  } catch (e) { toast(e.message, 6000); }
  openDownloads(); refreshProgress();
}
async function downloadMp3(d, chapter) {
  closeModal();
  try {
    for (;;) {   // putting a long book together takes minutes
      const r = await api(`/api/doc/${d.id}/export`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ chapter }),
      });
      if (r.ready) break;
      toast(`Preparing the MP3… ${r.percent}%`, 10000);
      await new Promise((ok) => setTimeout(ok, 1000));
    }
  } catch (e) { toast(e.message, 6000); return; }
  $("toast").hidden = true;
  const link = document.createElement("a");
  link.href = `/api/doc/${d.id}/download${chapter === null ? "" : `?chapter=${chapter}`}`;
  link.download = "";
  document.body.appendChild(link); link.click(); link.remove();
}
function charsBetween(x, y) { return charsAfter[x] - charsAfter[y]; }
