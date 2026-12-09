const state = {
  currentRunId: null,
  currentRun: null,
  activeTab: "summary",
  pollTimer: null,
  runs: [],
  modelConfig: null,
  selectedProvider: "ollama",
  clearOpenAIKey: false,
  clearOpenRouterKey: false
};

const els = {
  form: document.getElementById("researchForm"),
  topic: document.getElementById("topicInput"),
  depth: document.getElementById("depthSelect"),
  runButton: document.getElementById("runButton"),
  briefTitle: document.getElementById("briefTitle"),
  runState: document.getElementById("runState"),
  progressBar: document.getElementById("progressBar"),
  progressLabel: document.getElementById("progressLabel"),
  briefContent: document.getElementById("briefContent"),
  workflowList: document.getElementById("workflowList"),
  signalList: document.getElementById("signalList"),
  videoGrid: document.getElementById("videoGrid"),
  runHistory: document.getElementById("runHistory"),
  llmStatus: document.getElementById("llmStatus"),
  metricVideos: document.getElementById("metricVideos"),
  metricCoverage: document.getElementById("metricCoverage"),
  metricLatency: document.getElementById("metricLatency"),
  metricSteps: document.getElementById("metricSteps"),
  todayLabel: document.getElementById("todayLabel"),
  refreshButton: document.getElementById("refreshButton"),
  settingsTopButton: document.getElementById("settingsTopButton"),
  crumbChip: document.getElementById("crumbChip"),
  crumbMuted: document.getElementById("crumbMuted"),
  settingsView: document.getElementById("settingsView"),
  settingsProviderBadge: document.getElementById("settingsProviderBadge"),
  settingsStatusChip: document.getElementById("settingsStatusChip"),
  ollamaModel: document.getElementById("ollamaModel"),
  openaiModel: document.getElementById("openaiModel"),
  openrouterModel: document.getElementById("openrouterModel"),
  openaiKey: document.getElementById("openaiKey"),
  openrouterKey: document.getElementById("openrouterKey"),
  openaiKeyState: document.getElementById("openaiKeyState"),
  openrouterKeyState: document.getElementById("openrouterKeyState"),
  clearOpenAIKey: document.getElementById("clearOpenAIKey"),
  clearOpenRouterKey: document.getElementById("clearOpenRouterKey"),
  saveModelSettings: document.getElementById("saveModelSettings"),
  testModelSettings: document.getElementById("testModelSettings"),
  settingsMessage: document.getElementById("settingsMessage"),
  activeProviderTitle: document.getElementById("activeProviderTitle"),
  activeProviderValue: document.getElementById("activeProviderValue"),
  activeModelValue: document.getElementById("activeModelValue"),
  activeStatusValue: document.getElementById("activeStatusValue")
};

const workflowOrder = ["plan", "search", "retrieve", "analyze", "finalize"];

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function inlineMarkdown(text) {
  let out = escapeHtml(text);
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return out;
}

function renderMarkdownLite(markdown) {
  const lines = String(markdown || "").split(/\r?\n/);
  const html = [];
  let inList = false;
  let ordered = false;
  const closeList = () => {
    if (inList) {
      html.push(ordered ? "</ol>" : "</ul>");
      inList = false;
      ordered = false;
    }
  };
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      continue;
    }
    const heading = line.match(/^(#{1,3})\s+(.*)$/);
    if (heading) {
      closeList();
      const level = Math.min(3, heading[1].length + 1);
      html.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      continue;
    }
    const bullet = line.match(/^[-*]\s+(.*)$/);
    if (bullet) {
      if (!inList || ordered) {
        closeList();
        html.push("<ul>");
        inList = true;
        ordered = false;
      }
      html.push(`<li>${inlineMarkdown(bullet[1])}</li>`);
      continue;
    }
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (numbered) {
      if (!inList || !ordered) {
        closeList();
        html.push("<ol>");
        inList = true;
        ordered = true;
      }
      html.push(`<li>${inlineMarkdown(numbered[1])}</li>`);
      continue;
    }
    closeList();
    html.push(`<p>${inlineMarkdown(line)}</p>`);
  }
  closeList();
  return html.join("");
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  return response.json();
}

function formatPercent(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${Math.round(Number(value) * 100)}%`;
}

function formatSeconds(value) {
  if (!value && value !== 0) return "—";
  return `${Number(value).toFixed(value >= 10 ? 0 : 1)}s`;
}

function formatDuration(seconds) {
  if (!seconds) return "";
  seconds = Number(seconds);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function compactNumber(value) {
  if (!value) return "—";
  return Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

function setToday() {
  const formatter = new Intl.DateTimeFormat("en", { weekday: "short", month: "short", day: "numeric" });
  els.todayLabel.textContent = ` · ${formatter.format(new Date())}`;
}

function providerLabel(provider) {
  return { ollama: "Ollama", openai: "OpenAI", openrouter: "OpenRouter" }[provider] || "Model";
}

function updateHealthChip(llm) {
  const label = providerLabel(llm.provider);
  if (llm.available) {
    els.llmStatus.className = "status-chip";
    els.llmStatus.textContent = `${label} ready · ${llm.model}`;
  } else {
    els.llmStatus.className = "status-chip warning";
    els.llmStatus.textContent = llm.reason === "missing api key" ? `${label} key missing` : `Fallback · ${label} unavailable`;
    els.llmStatus.title = llm.reason || "Model provider is not available";
  }
}

async function loadHealth() {
  try {
    const health = await api("/api/health");
    updateHealthChip(health.llm || {});
  } catch (error) {
    els.llmStatus.className = "status-chip warning";
    els.llmStatus.textContent = "Runtime status unavailable";
  }
}

function setView(view) {
  const showingSettings = view === "settings";
  document.querySelectorAll(".hero-card, .metric-grid, .workspace-grid, .evidence-section").forEach(section => {
    section.hidden = showingSettings;
  });
  els.settingsView.hidden = !showingSettings;
  document.querySelectorAll("[data-view-link]").forEach(link => {
    link.classList.toggle("active", link.dataset.viewLink === view);
  });
  els.crumbChip.textContent = showingSettings ? "Settings" : "Nexus";
  els.crumbMuted.textContent = showingSettings ? "Model configuration" : "Research desk";
  if (showingSettings) loadModelSettings();
}

function setSettingsMessage(text, type = "") {
  els.settingsMessage.className = `settings-message ${type}`.trim();
  els.settingsMessage.textContent = text;
}

function updateProviderPanels() {
  document.querySelectorAll(".provider-option").forEach(button => {
    button.classList.toggle("active", button.dataset.provider === state.selectedProvider);
  });
  document.querySelectorAll(".provider-panel").forEach(panel => {
    panel.hidden = panel.dataset.panel !== state.selectedProvider;
  });
  els.settingsProviderBadge.textContent = providerLabel(state.selectedProvider);
}

function credentialState(credential) {
  return credential && credential.configured ? `Key configured · ${credential.masked}` : "No key configured";
}

function renderModelSettings(data) {
  const config = data.config || {};
  const models = config.models || {};
  const credentials = config.credentials || {};
  state.modelConfig = config;
  state.selectedProvider = config.provider || "ollama";
  state.clearOpenAIKey = false;
  state.clearOpenRouterKey = false;
  els.ollamaModel.value = models.ollama || "qwen3.5:9b";
  els.openaiModel.value = models.openai || "gpt-4o-mini";
  els.openrouterModel.value = models.openrouter || "openai/gpt-4o-mini";
  els.openaiKey.value = "";
  els.openrouterKey.value = "";
  els.openaiKeyState.textContent = credentialState(credentials.openai);
  els.openrouterKeyState.textContent = credentialState(credentials.openrouter);
  updateProviderPanels();
  renderActiveModelStatus(data.status || {});
}

function renderActiveModelStatus(status) {
  const provider = status.provider || state.selectedProvider;
  const label = providerLabel(provider);
  els.activeProviderTitle.textContent = label;
  els.activeProviderValue.textContent = label;
  els.activeModelValue.textContent = status.model || "—";
  els.activeStatusValue.textContent = status.reason || (status.available ? "ready" : "unavailable");
  els.settingsStatusChip.className = `status-chip ${status.available ? "" : "warning"}`;
  els.settingsStatusChip.textContent = status.available ? "Ready" : "Attention";
}

async function loadModelSettings() {
  try {
    const data = await api("/api/settings/model");
    renderModelSettings(data);
  } catch (error) {
    setSettingsMessage("Could not load model settings.", "error");
  }
}

async function saveModelSettings() {
  els.saveModelSettings.disabled = true;
  setSettingsMessage("Saving model configuration…");
  try {
    const payload = {
      provider: state.selectedProvider,
      ollama_model: els.ollamaModel.value.trim(),
      openai_model: els.openaiModel.value.trim(),
      openrouter_model: els.openrouterModel.value.trim(),
      clear_openai_key: state.clearOpenAIKey,
      clear_openrouter_key: state.clearOpenRouterKey
    };
    if (els.openaiKey.value.trim()) payload.openai_api_key = els.openaiKey.value.trim();
    if (els.openrouterKey.value.trim()) payload.openrouter_api_key = els.openrouterKey.value.trim();
    const data = await api("/api/settings/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    renderModelSettings(data);
    updateHealthChip(data.status || {});
    setSettingsMessage("Model configuration saved. New research runs will use this provider.", "success");
  } catch (error) {
    setSettingsMessage("Could not save model configuration.", "error");
  } finally {
    els.saveModelSettings.disabled = false;
  }
}

async function testModelSettings() {
  els.testModelSettings.disabled = true;
  setSettingsMessage("Testing the saved model configuration…");
  try {
    const data = await api("/api/settings/test", { method: "POST" });
    renderActiveModelStatus(data.status || {});
    if (data.ok) {
      setSettingsMessage(`Connection successful. Model response: ${data.response}`, "success");
    } else {
      setSettingsMessage(`Connection failed: ${data.error || "unknown error"}`, "error");
    }
  } catch (error) {
    setSettingsMessage("Connection test failed.", "error");
  } finally {
    els.testModelSettings.disabled = false;
  }
}

async function loadRuns(selectLatest = false) {
  try {
    const data = await api("/api/runs");
    state.runs = data.runs || [];
    renderRunHistory();
    if (selectLatest && state.runs.length && !state.currentRunId) {
      selectRun(state.runs[0].id);
    }
  } catch (error) {
    console.error(error);
  }
}

function renderRunHistory() {
  if (!state.runs.length) {
    els.runHistory.innerHTML = "";
    return;
  }
  els.runHistory.innerHTML = state.runs.slice(0, 5).map(run => `
    <button class="history-chip ${run.id === state.currentRunId ? "active" : ""}" data-run-id="${escapeHtml(run.id)}" title="${escapeHtml(run.topic)}">
      ${escapeHtml(run.topic)}
    </button>
  `).join("");
  els.runHistory.querySelectorAll(".history-chip").forEach(button => {
    button.addEventListener("click", () => selectRun(button.dataset.runId));
  });
}

async function selectRun(runId) {
  state.currentRunId = runId;
  renderRunHistory();
  clearInterval(state.pollTimer);
  await pollRun();
  state.pollTimer = setInterval(pollRun, 1400);
}

async function pollRun() {
  if (!state.currentRunId) return;
  try {
    const run = await api(`/api/runs/${state.currentRunId}`);
    if (run.id !== state.currentRunId) return;
    state.currentRun = run;
    renderRun(run);
    if (!["queued", "running"].includes(run.status)) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      loadRuns(false);
    }
  } catch (error) {
    console.error(error);
  }
}

function renderRun(run) {
  const status = run.status || "idle";
  els.briefTitle.textContent = run.topic || "Research brief";
  els.runState.className = `run-state ${status}`;
  els.runState.innerHTML = `<span></span> ${escapeHtml(status)}`;

  const steps = run.steps || [];
  const doneCount = status === "completed" ? workflowOrder.length : steps.filter(s => s.status === "completed").length;
  const progress = status === "completed" ? 100 : Math.min(96, Math.round((doneCount / workflowOrder.length) * 100));
  els.progressBar.style.width = `${progress}%`;
  els.progressLabel.textContent = `${progress}%`;

  renderWorkflow(steps);
  renderMetrics(run);
  renderSignals(run);
  renderVideos(run);
  renderBrief(run);
  els.runButton.disabled = ["queued", "running"].includes(status) && run.id === state.currentRunId;
}

function renderWorkflow(steps) {
  const byName = new Map();
  steps.forEach(step => {
    if (!byName.has(step.step) || step.id > byName.get(step.step).id) byName.set(step.step, step);
  });
  els.workflowList.innerHTML = workflowOrder.map(name => {
    const step = byName.get(name);
    const status = step ? step.status : "pending";
    const duration = step && step.duration_ms !== null && step.duration_ms !== undefined ? `${(step.duration_ms / 1000).toFixed(1)}s` : "—";
    const detail = step ? (step.error || step.status) : "waiting";
    return `<li class="${escapeHtml(status)}"><span></span><div><strong>${escapeHtml(name)}</strong><small>${escapeHtml(detail)}</small></div><em>${escapeHtml(duration)}</em></li>`;
  }).join("");
}

function renderMetrics(run) {
  const stats = run.stats || {};
  const videos = stats.videos_analyzed ?? (run.videos || []).length;
  els.metricVideos.textContent = videos || (run.status === "running" ? "…" : "—");
  els.metricCoverage.textContent = formatPercent(stats.transcript_coverage);
  els.metricLatency.textContent = formatSeconds(stats.latency_seconds);
  els.metricSteps.textContent = (run.steps || []).length || "—";
}

function renderSignals(run) {
  const report = run.report || {};
  const caveats = report.caveats || [];
  const stats = run.stats || {};
  const items = [];
  if (run.error) items.push({ type: "warning", text: run.error.split("\n")[0] });
  caveats.slice(0, 3).forEach(text => items.push({ type: text.includes("coverage is good") ? "good" : "warning", text }));
  if (!items.length && run.status === "completed") items.push({ type: "good", text: "Run completed with local trace coverage." });
  if (!items.length && run.status !== "completed") items.push({ type: "neutral", text: "Agent is collecting evidence. Quality signals update when synthesis completes." });
  if (stats.llm && !stats.llm.available) items.push({ type: "neutral", text: "Ollama is optional; deterministic extractive synthesis is active." });
  els.signalList.innerHTML = items.slice(0, 4).map(item => `<div class="signal-item ${item.type}">${escapeHtml(item.text)}</div>`).join("");
}

function renderVideos(run) {
  const videos = run.videos || [];
  if (!videos.length) {
    els.videoGrid.innerHTML = `<div class="video-placeholder">${run.status === "running" ? "Searching and retrieving video evidence…" : "Video evidence will appear here after the retrieval step."}</div>`;
    return;
  }
  els.videoGrid.innerHTML = videos.map(video => {
    const raw = video.raw || {};
    const highlights = findHighlights(run, video.video_id);
    const thumb = `https://i.ytimg.com/vi/${encodeURIComponent(video.video_id)}/mqdefault.jpg`;
    const statusClass = video.transcript_status === "transcript" ? "transcript" : "metadata";
    return `
      <article class="video-card">
        <div class="video-top">
          <a class="thumb" href="${escapeHtml(video.url)}" target="_blank" rel="noreferrer">
            <img src="${thumb}" alt="" loading="lazy" onerror="this.remove()">
            ${video.duration ? `<span class="duration">${formatDuration(video.duration)}</span>` : ""}
          </a>
          <div class="video-meta">
            <h3><a href="${escapeHtml(video.url)}" target="_blank" rel="noreferrer">${escapeHtml(video.title)}</a></h3>
            <p>${escapeHtml(video.channel || "Unknown channel")} · ${compactNumber(video.view_count)} views · ${escapeHtml(statusClass)}</p>
          </div>
        </div>
        <div class="video-body">
          <p class="video-summary">${escapeHtml(video.summary || raw.description || "Evidence summary is being generated.")}</p>
          <div class="timestamp-row">
            ${highlights.slice(0, 3).map(h => `<a class="timestamp-link" href="${escapeHtml(h.url)}" target="_blank" rel="noreferrer">${formatDuration(h.timestamp || 0)} evidence</a>`).join("")}
          </div>
        </div>
      </article>
    `;
  }).join("");
}

function findHighlights(run, videoId) {
  const notes = ((run.report || {}).video_notes) || [];
  const note = notes.find(item => item.video_id === videoId);
  return note ? (note.highlights || []) : [];
}

function renderBrief(run) {
  if (!run.report && ["queued", "running"].includes(run.status)) {
    els.briefContent.className = "brief-content empty-state";
    els.briefContent.innerHTML = `
      <div class="empty-orb"></div>
      <h3>Agent workflow in progress.</h3>
      <p>Searching YouTube, retrieving transcripts, and assembling source-grounded evidence. This usually takes less than a minute depending on source count and transcript availability.</p>
    `;
    return;
  }
  if (!run.report) {
    els.briefContent.className = "brief-content empty-state";
    els.briefContent.innerHTML = `
      <div class="empty-orb"></div>
      <h3>Start with a question worth researching.</h3>
      <p>Prism will assemble a source-grounded brief, extract timestamped evidence, and expose each decision in the workflow trace.</p>
    `;
    return;
  }
  els.briefContent.className = state.activeTab === "narrative" ? "brief-content narrative-content" : "brief-content";
  if (state.activeTab === "narrative") {
    els.briefContent.innerHTML = renderMarkdownLite(run.report.narrative_markdown || "No narrative was generated.");
  } else if (state.activeTab === "sources") {
    els.briefContent.innerHTML = renderSources(run.report);
  } else {
    els.briefContent.innerHTML = renderSummary(run.report);
  }
}

function renderSummary(report) {
  const executive = report.executive_summary || [];
  const themes = report.key_themes || [];
  const consensus = report.consensus || [];
  const caveats = report.caveats || [];
  const next = report.next_steps || [];
  return `
    <div class="summary-grid">
      <section class="brief-block">
        <h3>Executive summary</h3>
        <ul>${executive.map(item => `<li>${inlineMarkdown(item)}</li>`).join("")}</ul>
      </section>
      <section class="brief-block">
        <h3>Key themes</h3>
        <div class="theme-list">${themes.slice(0, 8).map(theme => `<span class="theme-pill">${escapeHtml(theme.theme)} · ${theme.support || 0} sources</span>`).join("")}</div>
      </section>
      <section class="brief-block">
        <h3>Consensus</h3>
        <ul>${consensus.map(item => `<li>${inlineMarkdown(item)}</li>`).join("")}</ul>
      </section>
      <section class="brief-block">
        <h3>Caveats and next steps</h3>
        <ul>${caveats.concat(next).map(item => `<li>${inlineMarkdown(item)}</li>`).join("")}</ul>
      </section>
    </div>
  `;
}

function renderSources(report) {
  const notes = report.video_notes || [];
  if (!notes.length) return `<div class="video-placeholder">No source notes were generated.</div>`;
  return `<div class="source-list">${notes.map((note, index) => `
    <article class="source-row">
      <h4>${index + 1}. <a class="source-inline-link" href="${escapeHtml(note.url)}" target="_blank" rel="noreferrer">${escapeHtml(note.title)}</a></h4>
      <p>${escapeHtml(note.channel)} · ${escapeHtml(note.transcript_status || "metadata")}</p>
      <p>${escapeHtml(note.summary || "")}</p>
      <div class="timestamp-row">
        ${(note.highlights || []).slice(0, 4).map(h => `<a class="timestamp-link" href="${escapeHtml(h.url)}" target="_blank" rel="noreferrer">${formatDuration(h.timestamp || 0)} evidence</a>`).join("")}
      </div>
    </article>
  `).join("")}</div>`;
}

els.form.addEventListener("submit", async event => {
  event.preventDefault();
  const topic = els.topic.value.trim();
  if (topic.length < 3) {
    els.topic.focus();
    return;
  }
  els.runButton.disabled = true;
  try {
    const created = await api("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic, max_videos: Number(els.depth.value) })
    });
    state.currentRunId = created.id;
    state.activeTab = "summary";
    document.querySelectorAll(".tab").forEach(tab => tab.classList.toggle("active", tab.dataset.tab === "summary"));
    await loadRuns(false);
    renderRunHistory();
    await selectRun(created.id);
  } catch (error) {
    console.error(error);
    els.runButton.disabled = false;
  }
});

document.querySelectorAll(".sample-prompt").forEach(button => {
  button.addEventListener("click", () => {
    els.topic.value = button.textContent.trim();
    els.topic.focus();
  });
});

document.querySelectorAll(".tab").forEach(button => {
  button.addEventListener("click", () => {
    state.activeTab = button.dataset.tab;
    document.querySelectorAll(".tab").forEach(tab => tab.classList.toggle("active", tab === button));
    if (state.currentRun) renderBrief(state.currentRun);
  });
});

els.refreshButton.addEventListener("click", () => {
  loadRuns(false);
  loadHealth();
  if (state.currentRunId) pollRun();
});

document.querySelectorAll("[data-view-link]").forEach(link => {
  link.addEventListener("click", event => {
    event.preventDefault();
    setView(link.dataset.viewLink);
  });
});

els.settingsTopButton.addEventListener("click", () => {
  setView(els.settingsView.hidden ? "settings" : "research");
});

document.querySelectorAll(".provider-option").forEach(button => {
  button.addEventListener("click", () => {
    state.selectedProvider = button.dataset.provider;
    updateProviderPanels();
  });
});

els.saveModelSettings.addEventListener("click", saveModelSettings);
els.testModelSettings.addEventListener("click", testModelSettings);

els.clearOpenAIKey.addEventListener("click", () => {
  state.clearOpenAIKey = true;
  els.openaiKey.value = "";
  els.openaiKeyState.textContent = "Key will be cleared when saved";
});

els.clearOpenRouterKey.addEventListener("click", () => {
  state.clearOpenRouterKey = true;
  els.openrouterKey.value = "";
  els.openrouterKeyState.textContent = "Key will be cleared when saved";
});

els.openaiKey.addEventListener("input", () => {
  if (els.openaiKey.value) state.clearOpenAIKey = false;
});

els.openrouterKey.addEventListener("input", () => {
  if (els.openrouterKey.value) state.clearOpenRouterKey = false;
});

setToday();
loadHealth();
loadRuns(true);
