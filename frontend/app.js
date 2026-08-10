/* ═══════════════════════════════════════════════════
   P-CON CLIPS — Frontend Application Logic
   ═══════════════════════════════════════════════════ */

// API_BASE: em produção usa a URL do Railway (definida no index.html via meta tag)
// Em desenvolvimento usa localhost automaticamente
const API_BASE = (() => {
  const meta = document.querySelector('meta[name="api-url"]');
  if (meta && meta.content && meta.content !== "{{API_URL}}") return meta.content.replace(/\/$/, "");
  return "http://localhost:8000";
})();

// ── State ─────────────────────────────────────────────────────────────────
let currentJobId = null;
let ws = null;
let pingInterval = null;

// ── DOM Elements ──────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);

const inputSection    = $("input-section");
const progressSection = $("progress-section");
const resultsSection  = $("results-section");
const errorSection    = $("error-section");

const urlInput       = $("youtube-url");
const processBtn     = $("process-btn");
const clearBtn       = $("clear-btn");
const cancelBtn      = $("cancel-btn");
const retryBtn       = $("retry-btn");
const newVideoBtn    = $("new-video-btn");

const progressBar    = $("progress-bar");
const progressPct    = $("progress-pct");
const progressMsg    = $("progress-message");
const statusBadge    = $("status-badge");
const statusText     = $("status-text");
const videoPreview   = $("video-preview");
const videoThumb     = $("video-thumb");
const videoTitleEl   = $("video-title-display");
const videoUploader  = $("video-uploader");
const errorMessage   = $("error-message");
const clipsGrid      = $("clips-grid");
const resultsDesc    = $("results-desc");

// ── Steps mapping ──────────────────────────────────────────────────────────
const STEP_MAP = {
  "fetching_info":        "step-fetch",
  "fetching_transcript":  "step-fetch",
  "analyzing":            "step-analyze",
  "downloading":          "step-download",
  "cutting":              "step-cut",
  "done":                 "step-cut",
};

// ── Utility ────────────────────────────────────────────────────────────────
function formatSeconds(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

function show(...sections) {
  [inputSection, progressSection, resultsSection, errorSection].forEach((s) => {
    s.classList.toggle("hidden", !sections.includes(s));
  });
}

// ── URL Input handling ─────────────────────────────────────────────────────
urlInput.addEventListener("input", () => {
  clearBtn.style.display = urlInput.value ? "block" : "none";
});
urlInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") startProcessing();
});
clearBtn.addEventListener("click", () => {
  urlInput.value = "";
  clearBtn.style.display = "none";
  urlInput.focus();
});

// ── Main Actions ───────────────────────────────────────────────────────────
processBtn.addEventListener("click", startProcessing);
cancelBtn.addEventListener("click", handleCancel);
retryBtn.addEventListener("click", () => show(inputSection));
newVideoBtn.addEventListener("click", () => {
  clipsGrid.innerHTML = "";
  urlInput.value = "";
  clearBtn.style.display = "none";
  show(inputSection);
});

async function startProcessing() {
  const url = urlInput.value.trim();
  if (!url) {
    urlInput.focus();
    urlInput.classList.add("shake");
    setTimeout(() => urlInput.classList.remove("shake"), 400);
    return;
  }

  if (!url.includes("youtube.com") && !url.includes("youtu.be")) {
    showError("URL inválida. Por favor, insira um link do YouTube.");
    return;
  }

  // Reset state
  resetProgress();
  show(progressSection);

  try {
    // Start job via REST
    const res = await fetch(`${API_BASE}/api/process`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Erro ao iniciar o processamento.");
    }

    const data = await res.json();
    currentJobId = data.job_id;

    // Connect WebSocket for real-time updates
    connectWebSocket(currentJobId);
  } catch (err) {
    showError(err.message);
  }
}

function connectWebSocket(jobId) {
  const wsUrl = `ws://localhost:8000/ws/${jobId}`;
  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    console.log("WebSocket connected for job:", jobId);
    // Keep-alive ping
    pingInterval = setInterval(() => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send("ping");
      }
    }, 20000);
  };

  ws.onmessage = (event) => {
    if (event.data === "pong") return;
    try {
      const job = JSON.parse(event.data);
      handleJobUpdate(job);
    } catch (e) {
      console.warn("WS parse error:", e);
    }
  };

  ws.onerror = (err) => {
    console.error("WebSocket error:", err);
    // Fall back to polling
    pollJobStatus(jobId);
  };

  ws.onclose = () => {
    clearInterval(pingInterval);
    console.log("WebSocket closed.");
  };
}

// Fallback polling if WebSocket fails
async function pollJobStatus(jobId) {
  while (currentJobId === jobId) {
    try {
      const res = await fetch(`${API_BASE}/api/jobs/${jobId}`);
      if (res.ok) {
        const job = await res.json();
        handleJobUpdate(job);
        if (job.status === "done" || job.status === "error") break;
      }
    } catch (e) {
      console.warn("Poll error:", e);
    }
    await new Promise((r) => setTimeout(r, 2000));
  }
}

function handleJobUpdate(job) {
  if (!job) return;

  // Update video info display
  if (job.video_info && !videoPreview.style.display.includes("flex")) {
    const info = job.video_info;
    if (info.thumbnail) videoThumb.src = info.thumbnail;
    if (info.title) videoTitleEl.textContent = info.title;
    if (info.uploader) videoUploader.textContent = info.uploader;
    videoPreview.style.display = "flex";
  }

  // Update progress bar
  if (typeof job.progress === "number") {
    progressBar.style.width = `${job.progress}%`;
    progressPct.textContent = `${job.progress}%`;
  }

  // Update message
  if (job.message) progressMsg.textContent = job.message;

  // Update steps
  updateSteps(job.status);

  // Handle terminal states
  if (job.status === "done") {
    closeWebSocket();
    setStatusBadge("done", "Concluído!");
    renderClips(job.clips, job.video_info);
  } else if (job.status === "error") {
    closeWebSocket();
    setStatusBadge("error", "Erro");
    showError(job.error || "Erro desconhecido.");
  }
}

function updateSteps(status) {
  const activeStepId = STEP_MAP[status];
  const steps = document.querySelectorAll(".step");
  const stepOrder = ["step-fetch", "step-analyze", "step-download", "step-cut"];
  const activeIdx = stepOrder.indexOf(activeStepId);

  steps.forEach((el, i) => {
    el.classList.remove("active", "done");
    if (i < activeIdx) el.classList.add("done");
    else if (i === activeIdx) el.classList.add("active");
  });
}

function setStatusBadge(type, text) {
  statusBadge.className = `status-badge status-${type}`;
  statusText.textContent = text;
}

function closeWebSocket() {
  if (ws) { ws.close(); ws = null; }
  clearInterval(pingInterval);
}

function handleCancel() {
  currentJobId = null;
  closeWebSocket();
  show(inputSection);
}

function resetProgress() {
  progressBar.style.width = "0%";
  progressPct.textContent = "0%";
  progressMsg.textContent = "Iniciando...";
  videoPreview.style.display = "none";
  videoThumb.src = "";
  videoTitleEl.textContent = "";
  videoUploader.textContent = "";
  statusBadge.className = "status-badge status-processing";
  statusText.textContent = "Processando...";
  document.querySelectorAll(".step").forEach((el) => el.classList.remove("active", "done"));
}

function showError(msg) {
  errorMessage.textContent = msg;
  show(errorSection);
}

// ── Render Clips ───────────────────────────────────────────────────────────
function renderClips(clips, videoInfo) {
  if (!clips || clips.length === 0) {
    showError("Nenhum clipe foi gerado. Tente com outro vídeo.");
    return;
  }

  clipsGrid.innerHTML = "";
  const template = document.getElementById("clip-card-template");

  clips.forEach((clip, idx) => {
    const clone = template.content.cloneNode(true);

    const video = clone.querySelector(".clip-video");
    const source = clone.querySelector("source");
    const badge = clone.querySelector(".clip-badge");
    const title = clone.querySelector(".clip-title");
    const reason = clone.querySelector(".clip-reason");
    const durationEl = clone.querySelector(".clip-duration");
    const timeEl = clone.querySelector(".clip-time");
    const dlBtn = clone.querySelector(".download-btn");

    const clipUrl = `${API_BASE}/clips/${clip.id}.mp4`;
    source.src = clipUrl;
    badge.textContent = `CLIP ${idx + 1}`;
    title.textContent = clip.title;
    reason.textContent = clip.reason;
    durationEl.textContent = `⏱ ${formatSeconds(clip.duration)}`;
    timeEl.textContent = `🕐 ${formatSeconds(clip.start)} → ${formatSeconds(clip.end)}`;
    dlBtn.href = `${API_BASE}/api/clips/${clip.id}/download`;
    dlBtn.download = `${clip.title.replace(/[^a-z0-9]/gi, "_")}.mp4`;

    // Stagger animation
    const card = clone.querySelector(".clip-card");
    card.style.animationDelay = `${idx * 0.08}s`;

    clipsGrid.appendChild(clone);
  });

  resultsDesc.textContent = `${clips.length} corte${clips.length > 1 ? "s" : ""} gerado${clips.length > 1 ? "s" : ""} com IA • ${videoInfo?.title || ""}`;
  show(resultsSection);
}

// ── Shake animation (CSS injection) ───────────────────────────────────────
const styleEl = document.createElement("style");
styleEl.textContent = `
@keyframes shake {
  0%, 100% { transform: translateX(0); }
  20%, 60% { transform: translateX(-6px); }
  40%, 80% { transform: translateX(6px); }
}
.shake { animation: shake 0.4s ease; }
`;
document.head.appendChild(styleEl);

// ── Tab Navigation ─────────────────────────────────────────────────────────
function switchTab(tab) {
  const pageHome    = document.getElementById("page-home");
  const pageHistory = document.getElementById("page-history");
  const tabHome     = document.getElementById("tab-home");
  const tabHistory  = document.getElementById("tab-history");

  if (tab === "home") {
    pageHome.classList.remove("hidden");
    pageHistory.classList.add("hidden");
    tabHome.classList.add("active");
    tabHome.setAttribute("aria-selected", "true");
    tabHistory.classList.remove("active");
    tabHistory.setAttribute("aria-selected", "false");
  } else {
    pageHome.classList.add("hidden");
    pageHistory.classList.remove("hidden");
    tabHome.classList.remove("active");
    tabHome.setAttribute("aria-selected", "false");
    tabHistory.classList.add("active");
    tabHistory.setAttribute("aria-selected", "true");
    loadHistory();
  }
}

// ── History ────────────────────────────────────────────────────────────────
async function loadHistory() {
  const loading = document.getElementById("history-loading");
  const empty   = document.getElementById("history-empty");
  const list    = document.getElementById("history-list");
  const badge   = document.getElementById("history-badge");

  loading.classList.remove("hidden");
  empty.classList.add("hidden");
  list.innerHTML = "";

  try {
    const res = await fetch(`${API_BASE}/api/history`);
    if (!res.ok) throw new Error("Falha ao carregar histórico.");
    const history = await res.json();

    loading.classList.add("hidden");

    if (!history || history.length === 0) {
      empty.classList.remove("hidden");
      badge.classList.add("hidden");
      return;
    }

    // Update badge
    badge.textContent = history.length;
    badge.classList.remove("hidden");

    history.forEach((entry, ei) => {
      const info   = entry.video_info || {};
      const clips  = entry.clips || [];
      const date   = entry.created_at
        ? new Date(entry.created_at).toLocaleString("pt-BR")
        : "";

      const entryEl = document.createElement("div");
      entryEl.className = "history-entry";
      entryEl.style.animationDelay = `${ei * 0.06}s`;

      // Header
      const header = document.createElement("div");
      header.className = "history-entry-header";

      const thumb = document.createElement("img");
      thumb.className = "history-thumb";
      thumb.src = info.thumbnail || "";
      thumb.alt = "Thumbnail";

      const videoInfo = document.createElement("div");
      videoInfo.className = "history-video-info";
      videoInfo.innerHTML = `
        <div class="history-video-title">${info.title || "Vídeo sem título"}</div>
        <div class="history-video-meta">${clips.length} corte${clips.length !== 1 ? "s" : ""} • ${date}</div>
      `;

      const delBtn = document.createElement("button");
      delBtn.className = "history-delete-btn";
      delBtn.textContent = "🗑 Excluir";
      delBtn.onclick = () => deleteHistoryEntry(entry.id, entryEl);

      header.appendChild(thumb);
      header.appendChild(videoInfo);
      header.appendChild(delBtn);
      entryEl.appendChild(header);

      // Clips grid
      if (clips.length > 0) {
        const clipsGrid = document.createElement("div");
        clipsGrid.className = "history-clips-grid";

        const template = document.getElementById("clip-card-template");

        clips.forEach((clip, idx) => {
          const clone = template.content.cloneNode(true);

          const video  = clone.querySelector(".clip-video");
          const source = clone.querySelector("source");
          const badge2 = clone.querySelector(".clip-badge");
          const title  = clone.querySelector(".clip-title");
          const reason = clone.querySelector(".clip-reason");
          const durEl  = clone.querySelector(".clip-duration");
          const timeEl = clone.querySelector(".clip-time");
          const dlBtn  = clone.querySelector(".download-btn");

          const clipExists = clip.exists !== false;
          const clipUrl = `${API_BASE}/clips/${clip.id}.mp4`;

          if (clipExists) {
            source.src = clipUrl;
          } else {
            video.style.opacity = "0.35";
          }

          badge2.textContent = `CLIP ${idx + 1}`;
          title.textContent  = clip.title   || `Corte ${idx + 1}`;
          reason.textContent = clip.reason  || "";
          durEl.textContent  = `⏱ ${formatSeconds(clip.duration || 0)}`;
          timeEl.textContent = `🕐 ${formatSeconds(clip.start || 0)} → ${formatSeconds(clip.end || 0)}`;

          if (clipExists) {
            dlBtn.href     = `${API_BASE}/api/clips/${clip.id}/download`;
            dlBtn.download = `${(clip.title || clip.id).replace(/[^a-z0-9]/gi, "_")}.mp4`;
          } else {
            dlBtn.style.opacity = "0.4";
            dlBtn.style.pointerEvents = "none";
            dlBtn.querySelector("span:last-child").textContent = "Arquivo removido";
          }

          const card = clone.querySelector(".clip-card");
          card.style.animationDelay = `${idx * 0.05}s`;

          clipsGrid.appendChild(clone);
        });

        entryEl.appendChild(clipsGrid);
      }

      list.appendChild(entryEl);
    });

  } catch (err) {
    loading.classList.add("hidden");
    const errEl = document.createElement("p");
    errEl.style.cssText = "color:var(--red);text-align:center;padding:2rem;";
    errEl.textContent = `Erro ao carregar histórico: ${err.message}`;
    list.appendChild(errEl);
  }
}

async function deleteHistoryEntry(jobId, entryEl) {
  if (!confirm("Excluir este registro e os clipes do histórico?")) return;
  try {
    const res = await fetch(`${API_BASE}/api/history/${jobId}`, { method: "DELETE" });
    if (!res.ok) throw new Error("Falha ao excluir.");
    entryEl.style.transition = "opacity 0.3s, transform 0.3s";
    entryEl.style.opacity = "0";
    entryEl.style.transform = "translateX(30px)";
    setTimeout(() => { entryEl.remove(); loadHistory(); }, 300);
  } catch (err) {
    alert(`Erro: ${err.message}`);
  }
}

// ── Init ───────────────────────────────────────────────────────────────────
console.log("🎬 P-CON CLIPS loaded. Backend:", API_BASE);

// Load history badge count on startup (without switching tab)
(async () => {
  try {
    const res = await fetch(`${API_BASE}/api/history`);
    if (res.ok) {
      const data = await res.json();
      const badge = document.getElementById("history-badge");
      if (data && data.length > 0) {
        badge.textContent = data.length;
        badge.classList.remove("hidden");
      }
    }
  } catch (_) { /* silent */ }
})();
