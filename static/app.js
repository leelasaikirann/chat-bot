const els = {
  appShell: document.getElementById("app-shell"),
  toggleSidebarBtn: document.getElementById("toggle-sidebar-btn"),
  themeToggleBtn: document.getElementById("theme-toggle-btn"),
  themeIcon: document.getElementById("theme-icon"),
  newChatBtn: document.getElementById("new-chat-btn"),
  chatHistoryList: document.getElementById("chat-history-list"),
  sidebarStatusDot: document.getElementById("sidebar-status-dot"),
  sidebarStatusText: document.getElementById("sidebar-status-text"),
  openSettingsBtn: document.getElementById("open-settings-btn"),
  emptyOpenSettingsBtn: document.getElementById("empty-open-settings-btn"),
  emptySetupActions: document.getElementById("empty-setup-actions"),
  emptyStateSubtitle: document.getElementById("empty-state-subtitle"),
  settingsModal: document.getElementById("setup-screen"),
  setupLogoutBtn: document.getElementById("setup-logout-btn"),
  setupReadinessText: document.getElementById("setup-readiness-text"),
  setupReadinessSpinner: document.getElementById("setup-readiness-spinner"),
  closeSettingsBtn: null,
  doneSettingsBtn: document.getElementById("done-settings-btn"),
  providerSelect: document.getElementById("provider-select"),
  providerHint: document.getElementById("provider-hint"),
  keySavedView: document.getElementById("key-saved-view"),
  savedKeyText: document.getElementById("saved-key-text"),
  keyEditView: document.getElementById("key-edit-view"),
  maskedKeyLabel: document.getElementById("masked-key-label"),
  changeKeyBtn: document.getElementById("change-key-btn"),
  cancelKeyBtn: document.getElementById("cancel-key-btn"),
  apiKeyInput: document.getElementById("api-key-input"),
  saveEnvRow: document.getElementById("save-env-row"),
  saveEnvCheckbox: document.getElementById("save-env-checkbox"),
  saveKeyBtn: document.getElementById("save-key-btn"),
  keyFeedback: document.getElementById("key-feedback"),
  pathTabBtn: document.querySelector('.tab-btn[data-tab="path"]'),
  pbiTabBtn: document.querySelector('.tab-btn[data-tab="pbi"]'),
  userMenuWrap: document.getElementById("user-menu-wrap"),
  userMenuBtn: document.getElementById("user-menu-btn"),
  userMenuLabel: document.getElementById("user-menu-label"),
  userMenuDropdown: document.getElementById("user-menu-dropdown"),
  dictMenuBtn: document.getElementById("dict-menu-btn"),
  pinsCountBadge: document.getElementById("pins-count-badge"),
  logoutBtn: document.getElementById("logout-btn"),
  loginModal: document.getElementById("login-screen"),
  loginForm: document.getElementById("login-form"),
  loginUsernameRow: document.getElementById("login-username-row"),
  loginUsernameInput: document.getElementById("login-username-input"),
  loginPasswordInput: document.getElementById("login-password-input"),
  loginFeedback: document.getElementById("login-feedback"),
  loginSubmitBtn: document.getElementById("login-submit-btn"),
  modelSelect: document.getElementById("model-select"),
  refreshModelsBtn: document.getElementById("refresh-models-btn"),
  privacyRadios: document.querySelectorAll('input[name="privacy_mode"]'),
  tabBtns: document.querySelectorAll(".tab-btn"),
  tabUpload: document.getElementById("tab-upload"),
  tabPbi: document.getElementById("tab-pbi"),
  tabPath: document.getElementById("tab-path"),
  pbiEnvBanner: document.getElementById("pbi-env-banner"),
  pbiMaskedClient: document.getElementById("pbi-masked-client"),
  pbiOverrideBtn: document.getElementById("pbi-override-btn"),
  pbiCredsBox: document.getElementById("pbi-creds-box"),
  pbiTenantInput: document.getElementById("pbi-tenant-input"),
  pbiClientInput: document.getElementById("pbi-client-input"),
  pbiSecretInput: document.getElementById("pbi-secret-input"),
  pbiLoadWorkspacesBtn: document.getElementById("pbi-load-workspaces-btn"),
  pbiCredsLoadBtn: document.getElementById("pbi-creds-load-btn"),
  pbiPickerBox: document.getElementById("pbi-picker-box"),
  pbiWorkspaceSelect: document.getElementById("pbi-workspace-select"),
  pbiDatasetSelect: document.getElementById("pbi-dataset-select"),
  pbiConnectBtn: document.getElementById("pbi-connect-btn"),
  onDiskRow: document.getElementById("on-disk-row"),
  dropZone: document.getElementById("drop-zone"),
  pbixFileInput: document.getElementById("pbix-file-input"),
  filePickLabel: document.getElementById("file-pick-label"),
  uploadPbixBtn: document.getElementById("upload-pbix-btn"),
  pbixPathInput: document.getElementById("pbix-path-input"),
  loadPathBtn: document.getElementById("load-path-btn"),
  onDiskCheckbox: document.getElementById("on-disk-checkbox"),
  pbixFeedback: document.getElementById("pbix-feedback"),
  modelOverview: document.getElementById("model-overview"),
  loadedFileName: document.getElementById("loaded-file-name"),
  loadedCounts: document.getElementById("loaded-counts"),
  modelDetailsList: document.getElementById("model-details-list"),
  glossaryInput: document.getElementById("glossary-input"),
  headerFilePill: document.getElementById("header-file-pill"),
  headerPrivacyPill: document.getElementById("header-privacy-pill"),
  openPinsBtn: document.getElementById("open-pins-btn"),
  exportChatBtn: document.getElementById("export-chat-btn"),
  clearChatBtn: document.getElementById("clear-chat-btn"),
  stopServerBtn: document.getElementById("stop-server-btn"),
  pinsModal: document.getElementById("pins-modal"),
  pinsList: document.getElementById("pins-list"),
  closePinsBtn: document.getElementById("close-pins-btn"),
  donePinsBtn: document.getElementById("done-pins-btn"),
  clearPinsBtn: document.getElementById("clear-pins-btn"),
  exportPinsBtn: document.getElementById("export-pins-btn"),
  chatFeed: document.getElementById("chat-feed"),
  emptyState: document.getElementById("empty-state"),
  starterPrompts: document.getElementById("starter-prompts"),
  chatForm: document.getElementById("chat-form"),
  questionInput: document.getElementById("question-input"),
  sendBtn: document.getElementById("send-btn"),
};

const PROVIDER_HINTS = {
  groq: '<a class="hint-link" href="https://console.groq.com/keys" target="_blank" rel="noopener noreferrer">Get a free API key ↗</a>',
  openrouter: '<a class="hint-link" href="https://openrouter.ai/keys" target="_blank" rel="noopener noreferrer">Get a free API key ↗</a>',
  gemini: '<a class="hint-link" href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">Get a free API key ↗</a>',
  ollama: "Runs locally via Ollama (no API key needed)",
};

let appState = {
  username: "",
  usersMode: false,
  provider: "gemini",
  providers: {},
  hasApiKey: false,
  loadedModel: null,
  connectingModelName: "",
  activeChatId: "",
  messageCount: 0,
  currentMessages: [],
  pinnedItems: loadPinnedItems(),
  pbiConfigured: false,
  pbiOverride: false,
  busy: false,
};

function loadPinnedItems() {
  try {
    const raw = localStorage.getItem("pbix_pinned_items");
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function savePinnedItems() {
  try {
    localStorage.setItem("pbix_pinned_items", JSON.stringify(appState.pinnedItems.slice(0, 40)));
  } catch {
    // Ignore storage quota errors.
  }
  updatePinsButton();
}

function updatePinsButton() {
  const count = appState.pinnedItems.length;
  if (els.pinsCountBadge) {
    els.pinsCountBadge.textContent = String(count);
  }
  if (els.openPinsBtn) {
    const tip = `Pinned insights (${count})`;
    els.openPinsBtn.title = tip;
    els.openPinsBtn.setAttribute("data-tip", tip);
  }
}

// Theme & Sidebar Controls
const savedTheme = localStorage.getItem("pbix_theme") || "light";
document.documentElement.setAttribute("data-theme", savedTheme);
if (els.themeIcon) {
  els.themeIcon.textContent = savedTheme === "dark" ? "☀" : "☾";
}

const CHART_PALETTE = [
  "#FFD23F",
  "#FF6B6B",
  "#74B9FF",
  "#88D498",
  "#FFA552",
  "#B8A9FA",
  "#7FDBDA",
  "#FF4444",
];

const activeCharts = [];

els.themeToggleBtn?.addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme");
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("pbix_theme", next);
  els.themeIcon.textContent = next === "dark" ? "☀" : "☾";
  activeCharts.forEach((entry) => entry.rerender?.());
});

els.toggleSidebarBtn?.addEventListener("click", () => {
  els.appShell.classList.toggle("sidebar-collapsed");
});

if (typeof marked !== "undefined") {
  marked.setOptions({ breaks: true, gfm: true });
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showFeedback(el, msg, isOk) {
  el.textContent = msg;
  el.className = `feedback ${isOk ? "ok" : "err"}`;
  el.classList.remove("hidden");
}

function hideFeedback(el) {
  el.classList.add("hidden");
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (resp.status === 401 && !url.startsWith("/api/auth/")) {
    showLoginModal();
  }
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data;
}

function setKeyUi(hasKey, maskedKey, requiresKey = true) {
  appState.hasApiKey = hasKey;
  if (!requiresKey) {
    els.savedKeyText.textContent = "Local Ollama (no API key needed)";
    els.keySavedView.classList.remove("hidden");
    els.keyEditView.classList.add("hidden");
    els.changeKeyBtn.classList.add("hidden");
    updateComposerState();
    return;
  }
  els.changeKeyBtn.classList.remove("hidden");
  if (hasKey) {
    els.savedKeyText.textContent = "API key configured";
    els.keySavedView.classList.remove("hidden");
    els.keyEditView.classList.add("hidden");
    els.cancelKeyBtn.classList.remove("hidden");
  } else {
    els.keySavedView.classList.add("hidden");
    els.keyEditView.classList.remove("hidden");
    els.cancelKeyBtn.classList.add("hidden");
  }
  updateComposerState();
}

function applyProviderUi(provider, selectedModel = null) {
  appState.provider = provider;
  els.providerSelect.value = provider;
  els.providerHint.innerHTML = PROVIDER_HINTS[provider] || "";
  const pInfo = appState.providers[provider] || {
    requires_key: true,
    has_key: false,
    masked_key: "",
    models: [],
    default_model: "",
  };
  setKeyUi(pInfo.has_key, pInfo.masked_key, pInfo.requires_key);
  const chosenModel =
    selectedModel && pInfo.models.includes(selectedModel) ? selectedModel : pInfo.default_model;
  populateModels(pInfo.models, chosenModel);
  updateSidebarStatus();
}

function populateModels(models, selected) {
  els.modelSelect.innerHTML = "";
  models.forEach((m) => {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    if (m === selected) opt.selected = true;
    els.modelSelect.appendChild(opt);
  });
}

function updatePrivacyHeader(mode) {
  if (mode === "schema_only") {
    els.headerPrivacyPill.textContent = "Private Mode";
    els.headerPrivacyPill.className = "pill pill-safe";
    const tip = "Only schema goes to AI; queries run on your data";
    els.headerPrivacyPill.title = tip;
    els.headerPrivacyPill.setAttribute("data-tip", tip);
  } else {
    els.headerPrivacyPill.textContent = "Full Summary";
    els.headerPrivacyPill.className = "pill pill-full";
    const tip = "Top query rows are sent to AI for summary";
    els.headerPrivacyPill.title = tip;
    els.headerPrivacyPill.setAttribute("data-tip", tip);
  }
}

const PROVIDER_LABELS = {
  groq: "Groq",
  openrouter: "OpenRouter",
  gemini: "Gemini",
  ollama: "Ollama",
};

function openSettingsModal() {
  els.loginModal?.classList.add("hidden");
  els.appShell?.classList.add("hidden");
  els.settingsModal?.classList.remove("hidden");
  updateComposerState();
}

function closeSettingsModal() {
  els.settingsModal?.classList.add("hidden");
  if (els.loginModal?.classList.contains("hidden")) {
    els.appShell?.classList.remove("hidden");
  }
}

function updateSidebarStatus() {
  const pLabel = PROVIDER_LABELS[appState.provider] || appState.provider;
  const ready = appState.hasApiKey && Boolean(appState.loadedModel);
  if (els.sidebarStatusDot) {
    els.sidebarStatusDot.classList.toggle("ready", ready);
  }
  if (els.sidebarStatusText) {
    if (appState.loadedModel) {
      els.sidebarStatusText.textContent = `Ready · ${pLabel}`;
      els.sidebarStatusText.title = `${pLabel} · ${appState.loadedModel.file_name}`;
    } else if (appState.hasApiKey) {
      els.sidebarStatusText.textContent = `${pLabel} · No model`;
      els.sidebarStatusText.title = "";
    } else {
      els.sidebarStatusText.textContent = "Setup needed";
      els.sidebarStatusText.title = "";
    }
  }
}

function setHeaderUser(username) {
  appState.username = username || "";
  if (els.userMenuLabel) {
    els.userMenuLabel.textContent = username ? `@${username}` : "Menu";
  }
}

function renderLoadedModel(model) {
  appState.loadedModel = model;
  if (!model) {
    els.modelOverview.classList.add("hidden");
    els.headerFilePill.textContent = "No model loaded";
    els.headerFilePill.className = "pill pill-muted";
    els.starterPrompts.classList.add("hidden");
    els.emptySetupActions?.classList.remove("hidden");
    if (els.emptyStateSubtitle) {
      els.emptyStateSubtitle.innerHTML =
        "Connect a Power BI Service semantic model or load a <code>.pbix</code> file in Settings to begin.";
    }
    updateComposerState();
    updateSidebarStatus();
    return;
  }

  const isService = model.source_type === "pbi_service";
  els.loadedFileName.textContent = isService
    ? `${model.file_name} (Power BI Service)`
    : model.file_name;
  els.loadedCounts.textContent = `${model.tables.length} tables, ${model.measures.length} measures`;

  const lines = [];
  model.tables.forEach((t) => {
    const counts = t.rows === null || t.rows === undefined
      ? `${t.cols} cols`
      : `${Number(t.rows).toLocaleString()} rows, ${t.cols} cols`;
    lines.push(`<div><strong>${escapeHtml(t.name)}</strong>: ${counts}</div>`);
  });
  if (model.measures.length > 0) {
    lines.push(
      `<div style="margin-top:6px;"><strong>Measures:</strong> ${model.measures.map(escapeHtml).join(", ")}</div>`
    );
  }
  els.modelDetailsList.innerHTML = lines.join("");
  els.modelOverview.classList.remove("hidden");

  els.headerFilePill.textContent = isService ? `${model.file_name} (Live)` : model.file_name;
  els.headerFilePill.className = "pill pill-loaded";
  els.starterPrompts.classList.remove("hidden");
  els.emptySetupActions?.classList.add("hidden");
  if (els.emptyStateSubtitle) {
    els.emptyStateSubtitle.innerHTML = isService
      ? `Connected to live semantic model <code>${escapeHtml(model.file_name)}</code>. Ask a question below or pick a starter prompt.`
      : `<code>${escapeHtml(model.file_name)}</code> is ready. Ask a question below or pick a starter prompt.`;
  }
  updateComposerState();
  updateSidebarStatus();
}

function updateComposerState() {
  const ready = Boolean(appState.loadedModel) && !appState.busy;
  const setupReady = Boolean(appState.hasApiKey) && Boolean(appState.loadedModel) && !appState.connectingModelName;
  if (els.doneSettingsBtn) {
    els.doneSettingsBtn.disabled = !setupReady;
  }
  if (els.setupReadinessSpinner) {
    els.setupReadinessSpinner.classList.toggle("hidden", !appState.connectingModelName);
  }
  if (els.setupReadinessText) {
    if (appState.connectingModelName) {
      els.setupReadinessText.textContent = `Reading schema for ${appState.connectingModelName}...`;
    } else if (setupReady) {
      els.setupReadinessText.textContent = `Ready to chat with ${appState.loadedModel.file_name}.`;
    } else if (!appState.hasApiKey && !appState.loadedModel) {
      els.setupReadinessText.textContent = "Save an API key and connect a Power BI model to continue.";
    } else if (!appState.hasApiKey) {
      els.setupReadinessText.textContent = "Save an API key to continue.";
    } else {
      els.setupReadinessText.textContent = "Connect a Power BI model or upload a .pbix file to continue.";
    }
  }
  els.questionInput.disabled = !ready;
  els.sendBtn.disabled = !ready || !els.questionInput.value.trim();
  if (!appState.loadedModel) {
    els.questionInput.placeholder = "Open Settings to connect Power BI or load a .pbix file...";
  } else if (!appState.hasApiKey) {
    els.questionInput.placeholder = "Open Settings to save your API key...";
  } else {
    els.questionInput.placeholder = `Ask a question about ${appState.loadedModel.file_name}...`;
  }
}

els.questionInput.addEventListener("input", () => {
  els.questionInput.style.height = "auto";
  els.questionInput.style.height = `${Math.min(els.questionInput.scrollHeight, 160)}px`;
  els.sendBtn.disabled = !els.questionInput.value.trim() || appState.busy || !appState.loadedModel;
});

function downloadCsv(columns, rows, filename) {
  const escapeCell = (val) => {
    const str = val === null || val === undefined ? "" : String(val);
    return /[",\n]/.test(str) ? `"${str.replaceAll('"', '""')}"` : str;
  };
  const lines = [columns.map(escapeCell).join(",")];
  rows.forEach((r) => lines.push(r.map(escapeCell).join(",")));
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function toPlotNumber(val) {
  if (typeof val === "number") return Number.isFinite(val) ? val : 0;
  if (val === null || val === undefined) return 0;
  const cleaned = String(val).replaceAll(",", "").trim();
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? parsed : 0;
}

function buildChartDatasets(result, chartCfg, chartType) {
  const xIdx = result.columns.indexOf(chartCfg.x_col);
  const yIdx = result.columns.indexOf(chartCfg.y_col);
  const sIdx = chartCfg.series_col ? result.columns.indexOf(chartCfg.series_col) : -1;

  if (xIdx === -1 || yIdx === -1) return null;

  const maxPoints = chartType === "pie" ? 12 : 40;
  const slicedRows = result.rows.slice(0, maxPoints);

  if (chartType === "scatter") {
    if (sIdx !== -1) {
      const grouped = new Map();
      slicedRows.forEach((r) => {
        const key = String(r[sIdx] ?? "Other");
        if (!grouped.has(key)) grouped.set(key, []);
        grouped.get(key).push({ x: toPlotNumber(r[xIdx]), y: toPlotNumber(r[yIdx]) });
      });
      const datasets = Array.from(grouped.entries()).map(([label, pts], i) => ({
        label,
        data: pts,
        backgroundColor: CHART_PALETTE[i % CHART_PALETTE.length],
        pointRadius: 5,
      }));
      return { labels: [], datasets };
    }
    return {
      labels: [],
      datasets: [
        {
          label: chartCfg.y_col,
          data: slicedRows.map((r) => ({ x: toPlotNumber(r[xIdx]), y: toPlotNumber(r[yIdx]) })),
          backgroundColor: CHART_PALETTE[0],
          pointRadius: 5,
        },
      ],
    };
  }

  if (sIdx !== -1 && chartType !== "pie") {
    const labels = [];
    const labelSet = new Set();
    const seriesMap = new Map();

    slicedRows.forEach((r) => {
      const xVal = String(r[xIdx] ?? "");
      const sVal = String(r[sIdx] ?? "Other");
      const yVal = toPlotNumber(r[yIdx]);
      if (!labelSet.has(xVal)) {
        labelSet.add(xVal);
        labels.push(xVal);
      }
      if (!seriesMap.has(sVal)) seriesMap.set(sVal, new Map());
      seriesMap.get(sVal).set(xVal, yVal);
    });

    const datasets = Array.from(seriesMap.entries()).map(([sName, valMap], i) => {
      const color = CHART_PALETTE[i % CHART_PALETTE.length];
      return {
        label: sName,
        data: labels.map((lbl) => valMap.get(lbl) ?? 0),
        backgroundColor: chartType === "area" ? `${color}33` : color,
        borderColor: color,
        borderWidth: 2,
        fill: chartType === "area",
        tension: 0.25,
        borderRadius: chartType === "bar" ? 5 : 0,
      };
    });
    return { labels, datasets };
  }

  const labels = slicedRows.map((r) => String(r[xIdx] ?? ""));
  const values = slicedRows.map((r) => toPlotNumber(r[yIdx]));
  const styles = getComputedStyle(document.documentElement);
  const inkColor = styles.getPropertyValue("--ink").trim() || "#000000";

  if (chartType === "pie") {
    return {
      labels,
      datasets: [
        {
          label: chartCfg.y_col,
          data: values,
          backgroundColor: labels.map((_, i) => CHART_PALETTE[i % CHART_PALETTE.length]),
          borderColor: inkColor,
          borderWidth: 2,
        },
      ],
    };
  }

  const color = CHART_PALETTE[0];
  return {
    labels,
    datasets: [
      {
        label: chartCfg.y_col,
        data: values,
        backgroundColor: chartType === "area" ? `${color}55` : color,
        borderColor: inkColor,
        borderWidth: 2,
        pointBackgroundColor: color,
        pointBorderColor: inkColor,
        pointRadius: 4,
        fill: chartType === "area",
        tension: 0.15,
        borderRadius: 0,
      },
    ],
  };
}

function renderFallbackBars(container, result, chartCfg) {
  const xIdx = result.columns.indexOf(chartCfg.x_col);
  const yIdx = result.columns.indexOf(chartCfg.y_col);
  const rows = result.rows.slice(0, 30);
  const vals = rows.map((r) => Math.max(0, toPlotNumber(r[yIdx])));
  const maxVal = Math.max(...vals, 1);
  container.innerHTML = rows
    .map((r, idx) => {
      const pct = Math.round((vals[idx] / maxVal) * 100);
      return `<div class="chart-row">
        <div class="chart-label" title="${escapeHtml(r[xIdx])}">${escapeHtml(r[xIdx])}</div>
        <div class="chart-track"><div class="chart-bar" style="width:${pct}%"></div></div>
        <div class="chart-val">${escapeHtml(
          toPlotNumber(r[yIdx]).toLocaleString(undefined, { maximumFractionDigits: 2 })
        )}</div>
      </div>`;
    })
    .join("");
}

function renderInteractiveChart(container, result, chartCfg, msgIndex) {
  const panel = document.createElement("div");
  panel.className = "chart-panel";

  const header = document.createElement("div");
  header.className = "chart-header";

  const titleEl = document.createElement("div");
  titleEl.className = "chart-title";
  titleEl.textContent = chartCfg.title || `${chartCfg.y_col} by ${chartCfg.x_col}`;

  const controls = document.createElement("div");
  controls.className = "chart-controls";

  const typeSelectWrap = document.createElement("div");
  typeSelectWrap.className = "select-wrap";
  const typeSelect = document.createElement("select");
  typeSelect.className = "chart-type-select";
  [
    ["bar", "Bar"],
    ["line", "Line"],
    ["area", "Area"],
    ["pie", "Pie"],
    ["scatter", "Scatter"],
  ].forEach(([val, label]) => {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = label;
    if (val === chartCfg.chart_type) opt.selected = true;
    typeSelect.appendChild(opt);
  });
  typeSelectWrap.appendChild(typeSelect);

  const pngBtn = document.createElement("button");
  pngBtn.type = "button";
  pngBtn.className = "btn btn-secondary btn-sm";
  pngBtn.textContent = "Download PNG";

  controls.append(typeSelectWrap, pngBtn);
  header.append(titleEl, controls);
  panel.appendChild(header);

  const canvasWrap = document.createElement("div");
  canvasWrap.className = "chart-canvas-wrap";
  const canvas = document.createElement("canvas");
  canvasWrap.appendChild(canvas);
  panel.appendChild(canvasWrap);

  let chartInstance = null;

  const drawChart = () => {
    const selectedType = typeSelect.value;
    if (typeof Chart === "undefined") {
      canvasWrap.className = "chart-box";
      renderFallbackBars(canvasWrap, result, chartCfg);
      pngBtn.classList.add("hidden");
      return;
    }

    if (chartInstance) {
      chartInstance.destroy();
      chartInstance = null;
    }

    const styles = getComputedStyle(document.documentElement);
    const textColor = styles.getPropertyValue("--text").trim() || "#2B2A27";
    const mutedColor = styles.getPropertyValue("--muted").trim() || "#6E6B63";
    const borderColor = styles.getPropertyValue("--border").trim() || "#E5E1D8";

    const dataObj = buildChartDatasets(result, chartCfg, selectedType);
    if (!dataObj) return;

    const chartJsType = selectedType === "area" ? "line" : selectedType;
    chartInstance = new Chart(canvas.getContext("2d"), {
      type: chartJsType,
      data: dataObj,
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: selectedType === "pie" || dataObj.datasets.length > 1,
            labels: { color: textColor, font: { size: 12 } },
          },
          tooltip: { mode: selectedType === "scatter" ? "nearest" : "index", intersect: false },
        },
        scales:
          selectedType === "pie"
            ? {}
            : {
                x: {
                  title: { display: true, text: chartCfg.x_col, color: mutedColor },
                  ticks: { color: mutedColor, maxRotation: 40 },
                  grid: { color: borderColor },
                },
                y: {
                  title: { display: true, text: chartCfg.y_col, color: mutedColor },
                  ticks: { color: mutedColor },
                  grid: { color: borderColor },
                },
              },
      },
    });
  };

  pngBtn.addEventListener("click", () => {
    if (!chartInstance) return;
    const link = document.createElement("a");
    link.href = chartInstance.toBase64Image("image/png", 1.0);
    link.download = `chart_${msgIndex}.png`;
    link.click();
  });

  typeSelect.addEventListener("change", drawChart);
  activeCharts.push({ rerender: drawChart });
  drawChart();

  container.appendChild(panel);
}

function isCurrencyColumn(colName) {
  if (!colName) return false;
  const lower = String(colName).toLowerCase();
  if (/(%|pct|percent|ratio|rate|qty|quantity|count|unit|days?|age|score|rank|index|year|month|week|code|\bid\b)/i.test(lower)) {
    return false;
  }
  return /(value|revenue|sales|cost|price|amount|spend|profit|budget|dollar|usd|val\b|\$)/i.test(lower);
}

function formatTableCell(cell, colName = "") {
  if (cell === null || cell === undefined || cell === "") {
    return { text: "N/A", isNumeric: false, isMuted: true };
  }
  if (typeof cell === "number") {
    if (!Number.isFinite(cell)) return { text: "N/A", isNumeric: false, isMuted: true };
    if (isCurrencyColumn(colName)) {
      const sign = cell < 0 ? "-" : "";
      const absFormatted = Math.abs(cell).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
      return { text: `${sign}$${absFormatted}`, isNumeric: true, isMuted: false };
    }
    if (Number.isInteger(cell)) {
      return { text: cell.toLocaleString(), isNumeric: true, isMuted: false };
    }
    const maxFrac = Math.abs(cell) > 0 && Math.abs(cell) < 0.05 ? 4 : 2;
    return {
      text: cell.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: maxFrac,
      }),
      isNumeric: true,
      isMuted: false,
    };
  }
  const str = String(cell).trim();
  if (/^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$/.test(str)) {
    const parsed = new Date(str.length === 10 ? `${str}T00:00:00` : str);
    if (!Number.isNaN(parsed.getTime())) {
      return {
        text: parsed.toLocaleDateString("en-US", {
          month: "short",
          day: "2-digit",
          year: "numeric",
        }),
        isNumeric: false,
        isMuted: false,
      };
    }
  }
  if (str.toLowerCase() === "nan" || str.toLowerCase() === "none" || str.toLowerCase() === "null") {
    return { text: "N/A", isNumeric: false, isMuted: true };
  }
  return { text: str, isNumeric: false, isMuted: false };
}

function renderResultBlock(result, msgIndex, defaultView = "numbers") {
  const frag = document.createDocumentFragment();
  if (!result) return frag;

  if (result.kind === "number") {
    const box = document.createElement("div");
    box.className = "metric-box";
    const formatted = result.is_float
      ? Number(result.value).toLocaleString(undefined, { maximumFractionDigits: 2 })
      : Number(result.value).toLocaleString();
    box.innerHTML = `<div class="metric-label">Result</div><div class="metric-value">${escapeHtml(formatted)}</div>`;
    frag.appendChild(box);
    return frag;
  }

  if (result.kind === "text") {
    const pre = document.createElement("div");
    pre.className = "metric-box";
    pre.textContent = result.value;
    frag.appendChild(pre);
    return frag;
  }

  if (result.kind === "table") {
    if (result.rows.length === 0) {
      const info = document.createElement("div");
      info.className = "muted";
      info.textContent = "Query returned 0 rows.";
      frag.appendChild(info);
      return frag;
    }

    const block = document.createElement("div");
    block.className = "result-block";

    const numbersPane = document.createElement("div");
    numbersPane.className = "stack-sm";

    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    const thead = `<tr>${result.columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;
    const tbody = result.rows
      .map(
        (r) =>
          `<tr>${r
            .map((cell, colIdx) => {
              const fmt = formatTableCell(cell, result.columns[colIdx]);
              const cls = fmt.isNumeric ? ' class="num-cell"' : fmt.isMuted ? ' class="muted-cell"' : "";
              return `<td${cls}>${escapeHtml(fmt.text)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
    wrap.innerHTML = `<table><thead>${thead}</thead><tbody>${tbody}</tbody></table>`;
    numbersPane.appendChild(wrap);

    const footer = document.createElement("div");
    footer.className = "table-footer";
    const countText = result.truncated
      ? `Showing first ${result.rows.length} of ${result.total_rows.toLocaleString()} rows`
      : `${result.total_rows.toLocaleString()} rows`;
    const span = document.createElement("span");
    span.textContent = countText;
    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "btn btn-secondary btn-sm";
    dlBtn.textContent = "Download CSV";
    dlBtn.addEventListener("click", () =>
      downloadCsv(result.columns, result.rows, `query_result_${msgIndex}.csv`)
    );
    footer.append(span, dlBtn);
    numbersPane.appendChild(footer);

    if (result.chart) {
      const graphPane = document.createElement("div");
      const toolbar = document.createElement("div");
      toolbar.className = "result-toolbar";

      const toggleGroup = document.createElement("div");
      toggleGroup.className = "view-toggle";

      const numbersBtn = document.createElement("button");
      numbersBtn.type = "button";
      numbersBtn.className = "view-toggle-btn";
      numbersBtn.textContent = "Numbers";

      const graphBtn = document.createElement("button");
      graphBtn.type = "button";
      graphBtn.className = "view-toggle-btn";
      graphBtn.textContent = "Graph";

      let graphRendered = false;
      const setView = (view, deferChart = false) => {
        const showGraph = view === "graph";
        numbersBtn.classList.toggle("active", !showGraph);
        graphBtn.classList.toggle("active", showGraph);
        numbersPane.classList.toggle("hidden", showGraph);
        graphPane.classList.toggle("hidden", !showGraph);
        if (showGraph && !graphRendered) {
          graphRendered = true;
          if (deferChart) {
            requestAnimationFrame(() => renderInteractiveChart(graphPane, result, result.chart, msgIndex));
          } else {
            renderInteractiveChart(graphPane, result, result.chart, msgIndex);
          }
        }
      };

      numbersBtn.addEventListener("click", () => setView("numbers"));
      graphBtn.addEventListener("click", () => setView("graph"));

      toggleGroup.append(numbersBtn, graphBtn);
      toolbar.appendChild(toggleGroup);
      block.append(toolbar, numbersPane, graphPane);

      setView(defaultView, true);
    } else {
      block.appendChild(numbersPane);
    }

    frag.appendChild(block);
  }

  return frag;
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return "";
  const ms = Date.now() - new Date(isoStr).getTime();
  if (Number.isNaN(ms) || ms < 45000) return "Just now";
  const mins = Math.floor(ms / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

function renderChatHistory(chats, activeChatId) {
  appState.activeChatId = activeChatId || "";
  els.chatHistoryList.innerHTML = "";
  if (!chats || chats.length === 0) {
    els.chatHistoryList.innerHTML = `<div class="muted" style="font-size:12px;">No saved chats yet.</div>`;
    return;
  }

  chats.forEach((chat) => {
    const item = document.createElement("div");
    item.className = `history-item${chat.id === appState.activeChatId ? " active" : ""}`;

    const main = document.createElement("div");
    main.className = "history-item-main";
    const turns = Math.floor((chat.message_count || 0) / 2);
    const timeLabel = formatRelativeTime(chat.updated_at);
    const rightMeta = timeLabel ? `${turns}q · ${timeLabel}` : `${turns} msgs`;
    const leftMeta = chat.pbix_file || "Chat";
    main.innerHTML = `<div class="history-item-title" title="${escapeHtml(chat.title)}">${escapeHtml(
      chat.title
    )}</div><div class="history-item-meta"><span class="history-meta-model" title="${escapeHtml(
      leftMeta
    )}">${escapeHtml(leftMeta)}</span><span class="history-meta-time">${escapeHtml(rightMeta)}</span></div>`;

    main.addEventListener("click", async () => {
      if (appState.busy || chat.id === appState.activeChatId) return;
      const res = await apiJson(`/api/chats/${encodeURIComponent(chat.id)}/select`, {
        method: "POST",
      }).catch(() => null);
      if (res) {
        renderChatHistory(res.chats, res.active_chat_id);
        renderMessages(res.active_messages);
      }
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "history-delete-btn";
    delBtn.title = "Delete chat";
    delBtn.textContent = "×";
    delBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (appState.busy) return;
      const res = await apiJson(`/api/chats/${encodeURIComponent(chat.id)}`, {
        method: "DELETE",
      }).catch(() => null);
      if (res) {
        renderChatHistory(res.chats, res.active_chat_id);
        renderMessages(res.active_messages);
      }
    });

    item.append(main, delBtn);
    els.chatHistoryList.appendChild(item);
  });
}

function renderMessages(messages) {
  resetChatView();
  if (!messages || messages.length === 0) return;

  appState.currentMessages = [...messages];
  messages.forEach((msg, idx) => {
    if (msg.role === "user") {
      appendUserMessage(msg.content || "", idx);
    } else {
      appendAssistantMessage(
        {
          answer_text: msg.content || "",
          python_code: msg.python_code || "",
          query_language: msg.query_language || "python",
          result: msg.result || null,
          default_view: msg.default_view || "numbers",
          follow_ups: msg.follow_ups || [],
          fallback_note: msg.fallback_note || "",
          dictionary_job_id: msg.dictionary_job_id || "",
        },
        idx
      );
    }
  });
  appState.messageCount = messages.length;
}

function openInlineEdit(msgDiv, originalText, editIndex) {
  if (appState.busy) return;
  msgDiv.innerHTML = "";

  const box = document.createElement("div");
  box.className = "msg-edit-box";

  const ta = document.createElement("textarea");
  ta.value = originalText;

  const actions = document.createElement("div");
  actions.className = "msg-edit-actions";

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn btn-secondary btn-sm";
  cancelBtn.textContent = "Cancel";
  cancelBtn.addEventListener("click", () => {
    renderUserBubbleContent(msgDiv, originalText, editIndex);
  });

  const saveBtn = document.createElement("button");
  saveBtn.type = "button";
  saveBtn.className = "btn btn-primary btn-sm";
  saveBtn.textContent = "Save & Send";
  saveBtn.addEventListener("click", () => {
    const updated = ta.value.trim();
    if (!updated) return;
    if (!appState.loadedModel) {
      openSettingsModal();
      showFeedback(els.pbixFeedback, "Load a .pbix file first to re-run this question.", false);
      return;
    }
    submitQuestion(updated, editIndex);
  });

  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      saveBtn.click();
    } else if (e.key === "Escape") {
      cancelBtn.click();
    }
  });

  actions.append(cancelBtn, saveBtn);
  box.append(ta, actions);
  msgDiv.appendChild(box);
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
}

function renderUserBubbleContent(div, text, msgIndex) {
  div.innerHTML = "";
  const row = document.createElement("div");
  row.className = "msg-user-row";

  const editBtn = document.createElement("button");
  editBtn.type = "button";
  editBtn.className = "msg-edit-trigger";
  editBtn.title = "Edit this question";
  editBtn.textContent = "Edit";
  editBtn.addEventListener("click", () => openInlineEdit(div, text, msgIndex));

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;

  row.append(editBtn, bubble);
  div.appendChild(row);
}

function appendUserMessage(text, msgIndex) {
  els.emptyState.classList.add("hidden");
  const div = document.createElement("div");
  div.className = "msg msg-user";
  div.dataset.msgIndex = String(msgIndex);
  renderUserBubbleContent(div, text, msgIndex);
  els.chatFeed.appendChild(div);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
  return div;
}

function getUserQuestionForIndex(msgIndex) {
  const prevIdx = msgIndex - 1;
  if (prevIdx >= 0 && appState.currentMessages[prevIdx]?.role === "user") {
    return appState.currentMessages[prevIdx].content || "";
  }
  const prevNode = els.chatFeed.querySelector(`.msg-user[data-msg-index="${prevIdx}"] .bubble`);
  return prevNode ? prevNode.textContent || "" : "";
}

function makePinId(question, answerText) {
  return `${appState.activeChatId}:${question.slice(0, 60)}:${(answerText || "").slice(0, 40)}`;
}

function isPinnedItem(pinId) {
  return appState.pinnedItems.some((item) => item.id === pinId);
}

function togglePinItem(entry) {
  if (isPinnedItem(entry.id)) {
    appState.pinnedItems = appState.pinnedItems.filter((item) => item.id !== entry.id);
    savePinnedItems();
    return false;
  }
  appState.pinnedItems.unshift(entry);
  savePinnedItems();
  return true;
}

function openPinsModal() {
  renderPinsModal();
  els.pinsModal?.classList.remove("hidden");
}

function closePinsModal() {
  els.pinsModal?.classList.add("hidden");
}

function renderPinsModal() {
  if (!els.pinsList) return;
  els.pinsList.innerHTML = "";
  if (appState.pinnedItems.length === 0) {
    els.pinsList.innerHTML =
      '<div class="muted" style="padding:18px 4px;text-align:center;">No pinned insights yet. Click <strong>Pin</strong> on any answer card to save it here.</div>';
    return;
  }

  appState.pinnedItems.forEach((item, idx) => {
    const card = document.createElement("div");
    card.className = "pin-card";

    const header = document.createElement("div");
    header.className = "pin-card-header";
    const metaText = [item.pbix_file, item.pinned_at ? new Date(item.pinned_at).toLocaleString() : ""]
      .filter(Boolean)
      .join(" · ");
    header.innerHTML = `<div><div class="pin-question">${escapeHtml(
      item.question || "Saved Insight"
    )}</div><div class="pin-meta">${escapeHtml(metaText)}</div></div>`;

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "btn btn-secondary btn-sm";
    rmBtn.textContent = "Remove";
    rmBtn.addEventListener("click", () => {
      appState.pinnedItems = appState.pinnedItems.filter((p) => p.id !== item.id);
      savePinnedItems();
      renderPinsModal();
      // Sync Pin button state in live chat feed.
      els.chatFeed.querySelectorAll(".pin-toggle-btn").forEach((btn) => {
        if (btn.dataset.pinId === item.id) {
          btn.classList.remove("is-pinned");
          btn.textContent = "Pin";
        }
      });
    });
    header.appendChild(rmBtn);
    card.appendChild(header);

    const ans = document.createElement("div");
    ans.className = "answer-text";
    if (typeof marked !== "undefined") {
      ans.innerHTML = marked.parse(item.answer_text || "");
    } else {
      ans.textContent = item.answer_text || "";
    }
    card.appendChild(ans);

    if (item.result) {
      card.appendChild(renderResultBlock(item.result, `pin_${idx}`, item.default_view || "numbers"));
    }
    els.pinsList.appendChild(card);
  });
}

function buildReportTableHtml(result) {
  if (!result) return "";
  if (result.kind === "number") {
    const val = result.is_float
      ? Number(result.value).toLocaleString(undefined, { maximumFractionDigits: 2 })
      : Number(result.value).toLocaleString();
    return `<div class="metric">${escapeHtml(val)}</div>`;
  }
  if (result.kind === "text") {
    return `<div class="metric">${escapeHtml(result.value)}</div>`;
  }
  if (result.kind === "table" && result.rows?.length) {
    const head = `<tr>${result.columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;
    const body = result.rows
      .slice(0, 100)
      .map(
        (r) =>
          `<tr>${r
            .map((cell) => {
              const fmt = formatTableCell(cell);
              return `<td>${escapeHtml(fmt.text)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
    let chartHtml = "";
    if (result.chart) {
      const xIdx = result.columns.indexOf(result.chart.x_col);
      const yIdx = result.columns.indexOf(result.chart.y_col);
      if (xIdx !== -1 && yIdx !== -1) {
        const rows = result.rows.slice(0, 20);
        const vals = rows.map((r) => Math.max(0, toPlotNumber(r[yIdx])));
        const maxVal = Math.max(...vals, 1);
        chartHtml = `<div class="bars"><h4>${escapeHtml(result.chart.title || "Chart")}</h4>${rows
          .map((r, i) => {
            const pct = Math.round((vals[i] / maxVal) * 100);
            return `<div class="bar-row"><span>${escapeHtml(r[xIdx])}</span><div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div><span>${escapeHtml(
              toPlotNumber(r[yIdx]).toLocaleString(undefined, { maximumFractionDigits: 2 })
            )}</span></div>`;
          })
          .join("")}</div>`;
      }
    }
    return `<table><thead>${head}</thead><tbody>${body}</tbody></table>${chartHtml}`;
  }
  return "";
}

function exportHtmlReport(entries, title, filePrefix) {
  if (!entries.length) return;
  const sections = entries
    .map((entry, idx) => {
      const imgHtml = entry.chartPng
        ? `<div class="chart-img"><img src="${entry.chartPng}" alt="Chart ${idx + 1}" /></div>`
        : "";
      const tableHtml = buildReportTableHtml(entry.result);
      return `<section class="card">
        <div class="q">Q${idx + 1}: ${escapeHtml(entry.question || "")}</div>
        <div class="a">${escapeHtml(entry.answer_text || "").replaceAll("\n", "<br/>")}</div>
        ${imgHtml}
        ${tableHtml}
      </section>`;
    })
    .join("\n");

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>${escapeHtml(title)}</title>
<style>
  body { font-family: Arial, sans-serif; background: #FFFDF5; color: #000; margin: 28px; }
  header { border: 3px solid #000; background: #FFD23F; padding: 16px 20px; box-shadow: 5px 5px 0 #000; margin-bottom: 24px; }
  h1 { margin: 0 0 4px; font-size: 22px; }
  .meta { font-family: monospace; font-size: 12px; }
  .card { border: 2px solid #000; background: #fff; padding: 16px 18px; margin-bottom: 18px; box-shadow: 4px 4px 0 #000; }
  .q { font-weight: 700; font-size: 15px; background: #FFF3C4; border: 2px solid #000; padding: 8px 10px; margin-bottom: 10px; }
  .a { line-height: 1.55; margin-bottom: 12px; }
  .metric { display: inline-block; font-family: monospace; font-size: 22px; font-weight: 700; border: 2px solid #000; background: #E3F2FD; padding: 8px 14px; }
  table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12.5px; }
  th, td { border: 1.5px solid #000; padding: 6px 8px; text-align: left; }
  th { background: #FFD23F; }
  .chart-img img { max-width: 100%; border: 2px solid #000; margin: 10px 0; background: #fff; }
  .bars { margin-top: 12px; border: 2px solid #000; padding: 10px; background: #f5f0e8; }
  .bars h4 { margin: 0 0 8px; font-size: 13px; }
  .bar-row { display: grid; grid-template-columns: 160px 1fr 90px; gap: 8px; align-items: center; font-size: 12px; margin-bottom: 5px; }
  .bar-track { border: 1.5px solid #000; background: #fff; height: 11px; }
  .bar-fill { background: #FFD23F; height: 100%; }
</style>
</head>
<body>
  <header>
    <h1>${escapeHtml(title)}</h1>
    <div class="meta">Generated: ${escapeHtml(new Date().toLocaleString())}</div>
  </header>
  ${sections}
</body>
</html>`;

  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const stamp = new Date().toISOString().slice(0, 10);
  a.href = url;
  a.download = `${filePrefix}_${stamp}.html`;
  a.click();
  URL.revokeObjectURL(url);
}

function renderDictionaryJobBlock(jobId) {
  const box = document.createElement("div");
  box.className = "dict-job-box";

  const statusLine = document.createElement("div");
  statusLine.className = "history-item-title";
  statusLine.textContent = "Generating Excel Data Dictionary...";

  const logEl = document.createElement("div");
  logEl.className = "dict-job-log";
  logEl.textContent = "Starting...";

  const downloadLink = document.createElement("a");
  downloadLink.className = "btn btn-primary btn-sm dict-download-btn hidden";
  downloadLink.textContent = "Download Excel (.xlsx)";

  box.append(statusLine, logEl, downloadLink);

  let stopped = false;
  const startedMs = Date.now();
  const formatElapsed = (sec) => {
    if (sec >= 60) {
      const m = Math.floor(sec / 60);
      const r = Math.floor(sec % 60);
      return `${m}m ${r}s`;
    }
    return `${sec.toFixed(1)}s`;
  };

  const poll = async () => {
    if (stopped) return;
    try {
      const st = await apiJson(`/api/dictionary/status/${encodeURIComponent(jobId)}`);
      if (Array.isArray(st.logs) && st.logs.length) {
        logEl.textContent = st.logs.slice(-5).join("\n");
      }
      if (st.status === "done") {
        stopped = true;
        const s = st.summary || {};
        const dur = s.duration_label || formatElapsed((Date.now() - startedMs) / 1000);
        statusLine.textContent = `Ready: ${st.filename || "Data Dictionary"} (${dur})`;
        const lhInfo = s.lakehouse_path ? `\nSaved to Fabric: ${s.lakehouse_path}` : "";
        logEl.textContent =
          `Time: ${dur} | ` +
          `Tables: ${s.tables ?? 0} | ` +
          `Columns: ${s.columns ?? 0} (AI: ${s.columns_ai ?? 0}, Cached: ${s.columns_reused ?? 0}) | ` +
          `Measures: ${s.measures ?? 0} (AI: ${s.measures_ai ?? 0}, Cached: ${s.measures_reused ?? 0}) | ` +
          `Relationships: ${s.relationships ?? 0}${lhInfo}`;
        downloadLink.href = st.download_url;
        downloadLink.setAttribute("download", st.filename || "Data_Dictionary.xlsx");
        downloadLink.textContent = `Download ${st.filename || "Data_Dictionary.xlsx"}`;
        downloadLink.classList.remove("hidden");
        return;
      }
      const liveElapsed = Math.floor((Date.now() - startedMs) / 1000);
      statusLine.textContent = `Generating Excel Data Dictionary... (${liveElapsed}s)`;
      if (st.status === "error") {
        stopped = true;
        statusLine.textContent = "Data Dictionary Failed";
        logEl.textContent = st.error || "Generation failed.";
        return;
      }
      setTimeout(poll, 2000);
    } catch (err) {
      stopped = true;
      statusLine.textContent = "Data Dictionary Status Unavailable";
      logEl.textContent = err.message || "Could not check job status (session may have reset).";
    }
  };

  setTimeout(poll, 400);
  return box;
}

function appendAssistantMessage(data, msgIndex, isThinking = false) {
  els.emptyState.classList.add("hidden");
  const div = document.createElement("div");
  div.className = "msg msg-assistant";
  div.dataset.msgIndex = String(msgIndex);

  const card = document.createElement("div");
  card.className = "card";

  if (isThinking) {
    card.innerHTML = `<div class="typing-dots" aria-label="Analyzing"><span></span><span></span><span></span></div>`;
  } else {
    const answer = document.createElement("div");
    answer.className = "answer-text";
    const rawText = data.answer_text || "";
    if (typeof marked !== "undefined") {
      answer.innerHTML = marked.parse(rawText);
    } else {
      answer.textContent = rawText;
    }
    card.appendChild(answer);

    if (data.result) {
      card.appendChild(renderResultBlock(data.result, msgIndex, data.default_view || "numbers"));
    }

    if (data.python_code) {
      const details = document.createElement("details");
      details.className = "code-details";

      const isDax = data.query_language === "dax";
      const summary = document.createElement("summary");
      summary.textContent = isDax ? "Generated DAX query" : "Generated Python / Pandas code";

      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";

      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.className = isDax ? "language-sql" : "language-python";
      code.textContent = data.python_code;
      pre.appendChild(code);

      if (typeof hljs !== "undefined") {
        hljs.highlightElement(code);
      }

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "copy-code-btn";
      copyBtn.textContent = "Copy";
      copyBtn.addEventListener("click", () => {
        navigator.clipboard.writeText(data.python_code);
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1500);
      });

      wrap.append(pre, copyBtn);
      details.append(summary, wrap);
      card.appendChild(details);
    }

    if (data.dictionary_job_id) {
      card.appendChild(renderDictionaryJobBlock(data.dictionary_job_id));
    }

    if (data.fallback_note) {
      const fbBadge = document.createElement("div");
      fbBadge.className = "fallback-note";
      fbBadge.textContent = data.fallback_note;
      card.appendChild(fbBadge);
    }

    const userQuestion = getUserQuestionForIndex(msgIndex);
    const actionsRow = document.createElement("div");
    actionsRow.className = "card-actions";

    if (userQuestion && !data.isErrorCard) {
      const pinId = makePinId(userQuestion, rawText);
      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = `card-action-btn pin-toggle-btn${isPinnedItem(pinId) ? " is-pinned" : ""}`;
      pinBtn.dataset.pinId = pinId;
      pinBtn.textContent = isPinnedItem(pinId) ? "Pinned" : "Pin";
      pinBtn.addEventListener("click", () => {
        const pinned = togglePinItem({
          id: pinId,
          question: userQuestion,
          answer_text: rawText,
          result: data.result || null,
          default_view: data.default_view || "numbers",
          pbix_file: appState.loadedModel?.file_name || "",
          pinned_at: new Date().toISOString(),
        });
        pinBtn.classList.toggle("is-pinned", pinned);
        pinBtn.textContent = pinned ? "Pinned" : "Pin";
      });
      actionsRow.appendChild(pinBtn);
    }

    if (userQuestion && msgIndex >= 1) {
      const regenBtn = document.createElement("button");
      regenBtn.type = "button";
      regenBtn.className = "card-action-btn";
      regenBtn.title = "Re-run this question";
      regenBtn.textContent = "↻ Regenerate";
      regenBtn.addEventListener("click", () => {
        if (appState.busy) return;
        if (!appState.loadedModel) {
          openSettingsModal();
          showFeedback(els.pbixFeedback, "Load a .pbix file first to regenerate this answer.", false);
          return;
        }
        submitQuestion(userQuestion, msgIndex - 1);
      });
      actionsRow.appendChild(regenBtn);
    }

    if (actionsRow.children.length > 0) {
      card.appendChild(actionsRow);
    }

    const followUps = Array.isArray(data.follow_ups) ? data.follow_ups.filter(Boolean) : [];
    if (followUps.length > 0) {
      const fuRow = document.createElement("div");
      fuRow.className = "follow-up-row";
      followUps.slice(0, 3).forEach((qText) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "follow-up-chip";
        chip.textContent = qText;
        chip.addEventListener("click", () => {
          if (appState.busy) return;
          if (!appState.loadedModel) {
            openSettingsModal();
            showFeedback(els.pbixFeedback, "Load a .pbix file first.", false);
            return;
          }
          submitQuestion(qText);
        });
        fuRow.appendChild(chip);
      });
      card.appendChild(fuRow);
    }
  }

  div.appendChild(card);
  els.chatFeed.appendChild(div);
  els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
  return div;
}

async function waitForRestartAndReload() {
  for (let i = 0; i < 15; i += 1) {
    await new Promise((r) => setTimeout(r, 350));
    try {
      const s = await apiJson("/api/status");
      if (!s.stale) {
        window.location.reload();
        return;
      }
    } catch {
      // Server still restarting.
    }
  }
}

function showLoginModal() {
  if (els.loginUsernameInput) {
    els.loginUsernameInput.placeholder = appState.usersMode
      ? "Enter your username..."
      : "Your name (optional)...";
  }
  els.appShell?.classList.add("hidden");
  els.settingsModal?.classList.add("hidden");
  els.loginModal?.classList.remove("hidden");
  setTimeout(() => {
    if (els.loginUsernameInput) {
      els.loginUsernameInput.focus();
    } else {
      els.loginPasswordInput?.focus();
    }
  }, 50);
}

function hideLoginModal() {
  els.loginModal?.classList.add("hidden");
  if (els.loginUsernameInput) els.loginUsernameInput.value = "";
  if (els.loginPasswordInput) els.loginPasswordInput.value = "";
  hideFeedback(els.loginFeedback);
}

function resetWorkspaceToBlank() {
  appState.activeChatId = "";
  appState.currentMessages = [];
  appState.messageCount = 0;
  setHeaderUser("");
  renderLoadedModel(null);
  resetChatView();
  if (els.chatHistoryList) els.chatHistoryList.innerHTML = "";
  if (els.modelDetailsList) els.modelDetailsList.innerHTML = "";
  if (els.glossaryInput) els.glossaryInput.value = "";
  hideFeedback(els.pbixFeedback);
  closeSettingsModal();
  closePinsModal();
}

function selectSourceTab(target) {
  els.tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.tab === target));
  els.tabUpload?.classList.toggle("hidden", target !== "upload");
  els.tabPbi?.classList.toggle("hidden", target !== "pbi");
  els.tabPath?.classList.toggle("hidden", target !== "path");
  els.onDiskRow?.classList.toggle("hidden", target === "pbi");
}

async function refreshPbiConfigUi() {
  try {
    const cfg = await apiJson("/api/pbi/config");
    appState.pbiConfigured = Boolean(cfg.configured);
    const showBanner = Boolean(cfg.has_env_credentials) && !appState.pbiOverride;
    els.pbiEnvBanner?.classList.toggle("hidden", !showBanner);
    els.pbiCredsBox?.classList.toggle("hidden", showBanner);
    if (els.pbiMaskedClient) {
      els.pbiMaskedClient.textContent = cfg.masked_client_id || "Configured";
    }
  } catch {
    // Ignore if unauthenticated yet.
  }
}

function applyCloudModeUi(cloudMode, authRequired) {
  if (els.logoutBtn) {
    els.logoutBtn.classList.toggle("hidden", !authRequired);
  }
  if (els.setupLogoutBtn) {
    els.setupLogoutBtn.classList.toggle("hidden", !authRequired);
  }
  if (!cloudMode) return;

  els.stopServerBtn?.classList.add("hidden");
  els.pathTabBtn?.classList.add("hidden");
  els.tabPath?.classList.add("hidden");
  els.saveEnvRow?.classList.add("hidden");
  const ollamaOpt = els.providerSelect?.querySelector('option[value="ollama"]');
  if (ollamaOpt) ollamaOpt.remove();
}

async function tryAutoConnectFromUrl(status) {
  if (status.loaded_model) return;
  const params = new URLSearchParams(window.location.search);
  const workspaceId = (params.get("workspaceId") || "").trim();
  const datasetId = (params.get("datasetId") || "").trim();
  if (!workspaceId || !datasetId || !status.pbi_configured) return;

  showFeedback(els.pbixFeedback, "Connecting to Power BI Service model from link...", true);
  try {
    const data = await apiJson("/api/pbi/connect", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: workspaceId,
        workspace_name: params.get("workspaceName") || "",
        dataset_id: datasetId,
        dataset_name: params.get("datasetName") || "Power BI Semantic Model",
      }),
    });
    renderLoadedModel(data.loaded_model);
    renderChatHistory(data.chats || [], data.active_chat_id);
    renderMessages(data.active_messages || []);
    showFeedback(els.pbixFeedback, `Connected to ${data.loaded_model.file_name}.`, true);
  } catch (err) {
    showFeedback(els.pbixFeedback, err.message, false);
    openSettingsModal();
    selectSourceTab("pbi");
  }
}

async function loadInitialApp() {
  const status = await apiJson("/api/status");
  if (status.stale) {
    await apiJson("/api/restart", { method: "POST" }).catch(() => {});
    await waitForRestartAndReload();
    return;
  }
  appState.usersMode = Boolean(status.users_mode);
  setHeaderUser(status.username || "");
  applyCloudModeUi(Boolean(status.cloud_mode), Boolean(status.auth_required));
  appState.providers = status.providers || {};
  applyProviderUi(status.provider || "gemini", status.model_name);
  els.privacyRadios.forEach((r) => {
    r.checked = r.value === status.privacy_mode;
  });
  updatePrivacyHeader(status.privacy_mode);
  if (els.glossaryInput) els.glossaryInput.value = "";
  if (els.pbixPathInput) els.pbixPathInput.value = "";
  if (els.onDiskCheckbox) els.onDiskCheckbox.checked = false;
  renderLoadedModel(status.loaded_model);
  renderChatHistory(status.chats || [], status.active_chat_id);
  renderMessages(status.active_messages || []);
  updatePinsButton();
  await refreshPbiConfigUi();
  selectSourceTab("pbi");
  if (appState.pbiConfigured && !appState.pbiOverride) {
    loadPbiWorkspaces({ silent: true }).catch(() => {});
  }
  await tryAutoConnectFromUrl(status);
  // Show the full-page side-by-side setup screen right after login / initial load.
  openSettingsModal();
  // Refresh active models silently so inactive/retired models are filtered out.
  if (appState.hasApiKey) {
    apiJson(`/api/settings/refresh-models?provider=${encodeURIComponent(appState.provider)}`, {
      method: "POST",
    })
      .then((res) => {
        if (res?.available_models?.length && appState.providers[appState.provider]) {
          appState.providers[appState.provider].models = res.available_models;
          populateModels(res.available_models, els.modelSelect.value);
        }
      })
      .catch(() => {});
  }
}

async function init() {
  try {
    const auth = await apiJson("/api/auth/status");
    appState.usersMode = Boolean(auth.users_mode);
    setHeaderUser(auth.username || "");
    applyCloudModeUi(Boolean(auth.cloud_mode), Boolean(auth.auth_required));
    if (auth.auth_required && !auth.authenticated) {
      resetWorkspaceToBlank();
      showLoginModal();
      return;
    }
    await loadInitialApp();
  } catch (err) {
    showFeedback(els.keyFeedback, `Failed to connect to local server: ${err.message}`, false);
  }
}

els.loginForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = els.loginUsernameInput?.value.trim() || "";
  const pw = els.loginPasswordInput?.value || "";
  if (appState.usersMode && !username) {
    showFeedback(els.loginFeedback, "Enter your username.", false);
    return;
  }
  if (!pw.trim()) {
    showFeedback(els.loginFeedback, "Enter your password.", false);
    return;
  }
  els.loginSubmitBtn.disabled = true;
  els.loginSubmitBtn.textContent = "Checking...";
  hideFeedback(els.loginFeedback);
  try {
    await apiJson("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password: pw }),
    });
    hideLoginModal();
    await loadInitialApp();
  } catch (err) {
    showFeedback(els.loginFeedback, err.message, false);
  } finally {
    els.loginSubmitBtn.disabled = false;
    els.loginSubmitBtn.textContent = "Sign In";
  }
});

async function handleLogout() {
  closeUserMenu();
  await apiJson("/api/auth/logout", { method: "POST" }).catch(() => {});
  resetWorkspaceToBlank();
  showLoginModal();
}

els.logoutBtn?.addEventListener("click", handleLogout);
els.setupLogoutBtn?.addEventListener("click", handleLogout);

function closeUserMenu() {
  els.userMenuDropdown?.classList.add("hidden");
  els.userMenuBtn?.setAttribute("aria-expanded", "false");
}

els.userMenuBtn?.addEventListener("click", (e) => {
  e.stopPropagation();
  const isOpen = !els.userMenuDropdown?.classList.contains("hidden");
  if (isOpen) {
    closeUserMenu();
  } else {
    els.userMenuDropdown?.classList.remove("hidden");
    els.userMenuBtn?.setAttribute("aria-expanded", "true");
  }
});

document.addEventListener("click", (e) => {
  if (els.userMenuWrap && !els.userMenuWrap.contains(e.target)) {
    closeUserMenu();
  }
});

els.newChatBtn?.addEventListener("click", async () => {
  if (appState.busy) return;
  const res = await apiJson("/api/chats/new", { method: "POST" }).catch(() => null);
  if (res) {
    renderChatHistory(res.chats, res.active_chat_id);
    renderMessages(res.active_messages);
  }
});

els.openSettingsBtn?.addEventListener("click", openSettingsModal);
els.emptyOpenSettingsBtn?.addEventListener("click", openSettingsModal);
els.closeSettingsBtn?.addEventListener("click", closeSettingsModal);
els.doneSettingsBtn?.addEventListener("click", closeSettingsModal);
els.settingsModal?.addEventListener("click", (e) => {
  if (e.target === els.settingsModal) closeSettingsModal();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeUserMenu();
    if (els.settingsModal && !els.settingsModal.classList.contains("hidden")) closeSettingsModal();
    if (els.pinsModal && !els.pinsModal.classList.contains("hidden")) closePinsModal();
  }
});

els.openPinsBtn?.addEventListener("click", openPinsModal);
els.closePinsBtn?.addEventListener("click", closePinsModal);
els.donePinsBtn?.addEventListener("click", closePinsModal);
els.pinsModal?.addEventListener("click", (e) => {
  if (e.target === els.pinsModal) closePinsModal();
});

els.clearPinsBtn?.addEventListener("click", () => {
  appState.pinnedItems = [];
  savePinnedItems();
  renderPinsModal();
  els.chatFeed.querySelectorAll(".pin-toggle-btn").forEach((btn) => {
    btn.classList.remove("is-pinned");
    btn.textContent = "Pin";
  });
});

els.exportPinsBtn?.addEventListener("click", () => {
  if (!appState.pinnedItems.length) return;
  const enriched = appState.pinnedItems.map((item, idx) => {
    const canvas = els.pinsList?.querySelectorAll(".pin-card canvas")[idx];
    let chartPng = "";
    try {
      if (canvas) chartPng = canvas.toDataURL("image/png");
    } catch {
      chartPng = "";
    }
    return { ...item, chartPng };
  });
  exportHtmlReport(enriched, "Pinned Power BI Insights", "powerbi_pinned_report");
});

els.exportChatBtn?.addEventListener("click", () => {
  const msgs = appState.currentMessages || [];
  const entries = [];
  for (let i = 0; i < msgs.length; i += 2) {
    const u = msgs[i];
    const a = msgs[i + 1];
    if (!u || !a) continue;
    const msgCard = els.chatFeed.querySelector(`.msg-assistant[data-msg-index="${i + 1}"]`);
    const canvas = msgCard?.querySelector("canvas");
    let chartPng = "";
    try {
      if (canvas) chartPng = canvas.toDataURL("image/png");
    } catch {
      chartPng = "";
    }
    entries.push({
      question: u.content || "",
      answer_text: a.content || "",
      result: a.result || null,
      chartPng,
    });
  }
  if (!entries.length) {
    showFeedback(els.pbixFeedback, "No chat messages to export yet.", false);
    openSettingsModal();
    return;
  }
  const pbixLabel = appState.loadedModel?.file_name || "Power BI Chat";
  exportHtmlReport(entries, `${pbixLabel} Report`, "powerbi_chat_report");
});

els.providerSelect.addEventListener("change", async () => {
  hideFeedback(els.keyFeedback);
  const provider = els.providerSelect.value;
  applyProviderUi(provider);
  await savePreferences();
});

els.changeKeyBtn.addEventListener("click", () => {
  els.keySavedView.classList.add("hidden");
  els.keyEditView.classList.remove("hidden");
  els.apiKeyInput.focus();
});

els.cancelKeyBtn.addEventListener("click", () => {
  els.apiKeyInput.value = "";
  hideFeedback(els.keyFeedback);
  const pInfo = appState.providers[appState.provider] || {};
  setKeyUi(Boolean(pInfo.has_key), pInfo.masked_key || "", pInfo.requires_key !== false);
});

els.saveKeyBtn.addEventListener("click", async () => {
  const apiKey = els.apiKeyInput.value.trim();
  const provider = els.providerSelect.value;
  if (!apiKey) {
    showFeedback(els.keyFeedback, "Paste an API key first.", false);
    return;
  }
  els.saveKeyBtn.disabled = true;
  els.saveKeyBtn.textContent = "Checking...";
  hideFeedback(els.keyFeedback);
  try {
    const res = await apiJson("/api/settings/api-key", {
      method: "POST",
      body: JSON.stringify({
        provider,
        api_key: apiKey,
        save_to_env: els.saveEnvCheckbox.checked,
      }),
    });
    els.apiKeyInput.value = "";
    appState.providers = res.providers || appState.providers;
    applyProviderUi(res.provider, res.model_name);
    showFeedback(
      els.keyFeedback,
      `Connected to ${provider}. Loaded ${res.available_models.length} models.`,
      true
    );
  } catch (err) {
    showFeedback(els.keyFeedback, err.message, false);
  } finally {
    els.saveKeyBtn.disabled = false;
    els.saveKeyBtn.textContent = "Save & Connect";
  }
});

els.refreshModelsBtn.addEventListener("click", async () => {
  hideFeedback(els.keyFeedback);
  els.refreshModelsBtn.disabled = true;
  const provider = els.providerSelect.value;
  try {
    const res = await apiJson(
      `/api/settings/refresh-models?provider=${encodeURIComponent(provider)}`,
      { method: "POST" }
    );
    if (appState.providers[provider]) {
      appState.providers[provider].models = res.available_models;
    }
    populateModels(res.available_models, els.modelSelect.value);
    showFeedback(els.keyFeedback, `Loaded ${res.available_models.length} models.`, true);
  } catch (err) {
    showFeedback(els.keyFeedback, err.message, false);
  } finally {
    els.refreshModelsBtn.disabled = false;
  }
});

async function savePreferences() {
  const privacy = document.querySelector('input[name="privacy_mode"]:checked')?.value || "schema_only";
  updatePrivacyHeader(privacy);
  await apiJson("/api/settings/preferences", {
    method: "POST",
    body: JSON.stringify({
      provider: els.providerSelect.value,
      model_name: els.modelSelect.value,
      privacy_mode: privacy,
      glossary: "",
      on_disk: false,
    }),
  }).catch(() => {});
}

els.modelSelect.addEventListener("change", savePreferences);
els.privacyRadios.forEach((r) => r.addEventListener("change", savePreferences));
els.glossaryInput?.addEventListener("blur", savePreferences);

els.tabBtns.forEach((btn) => {
  btn.addEventListener("click", () => selectSourceTab(btn.dataset.tab));
});

els.pbiOverrideBtn?.addEventListener("click", () => {
  appState.pbiOverride = true;
  els.pbiEnvBanner?.classList.add("hidden");
  els.pbiCredsBox?.classList.remove("hidden");
});

async function loadDatasetsForWorkspace(workspaceId) {
  if (!workspaceId || !els.pbiDatasetSelect) return;
  els.pbiDatasetSelect.innerHTML = "<option value=''>Loading models...</option>";
  const res = await apiJson(`/api/pbi/workspaces/${encodeURIComponent(workspaceId)}/datasets`);
  const datasets = res.datasets || [];
  els.pbiDatasetSelect.innerHTML = "";
  if (!datasets.length) {
    els.pbiDatasetSelect.innerHTML = "<option value=''>No semantic models found</option>";
    return;
  }
  datasets.forEach((ds) => {
    const opt = document.createElement("option");
    opt.value = ds.id;
    opt.textContent = ds.name;
    els.pbiDatasetSelect.appendChild(opt);
  });
}

async function loadPbiWorkspaces({ silent = false } = {}) {
  if (!silent) hideFeedback(els.pbixFeedback);
  if (els.pbiLoadWorkspacesBtn) {
    els.pbiLoadWorkspacesBtn.disabled = true;
    els.pbiLoadWorkspacesBtn.textContent = "Loading...";
  }
  if (els.pbiCredsLoadBtn) {
    els.pbiCredsLoadBtn.disabled = true;
    els.pbiCredsLoadBtn.textContent = "Connecting...";
  }
  try {
    const res = await apiJson("/api/pbi/workspaces", {
      method: "POST",
      body: JSON.stringify({
        tenant_id: els.pbiTenantInput?.value.trim() || "",
        client_id: els.pbiClientInput?.value.trim() || "",
        client_secret: els.pbiSecretInput?.value.trim() || "",
      }),
    });
    const workspaces = res.workspaces || [];
    els.pbiWorkspaceSelect.innerHTML = "";
    if (!workspaces.length) {
      els.pbiPickerBox?.classList.remove("hidden");
      els.pbiWorkspaceSelect.innerHTML = "<option value=''>No workspaces found</option>";
      if (!silent) {
        showFeedback(
          els.pbixFeedback,
          "Connected, but no workspaces found. Add your Azure App (Service Principal) as a Member or Viewer to a Power BI workspace.",
          false
        );
      }
      return;
    }
    workspaces.forEach((ws) => {
      const opt = document.createElement("option");
      opt.value = ws.id;
      opt.textContent = ws.name;
      els.pbiWorkspaceSelect.appendChild(opt);
    });
    els.pbiPickerBox?.classList.remove("hidden");
    await loadDatasetsForWorkspace(workspaces[0].id);
    if (!silent) {
      showFeedback(els.pbixFeedback, `Found ${workspaces.length} workspace(s). Pick a semantic model and click Connect.`, true);
    }
  } catch (err) {
    if (!silent) showFeedback(els.pbixFeedback, err.message, false);
  } finally {
    if (els.pbiLoadWorkspacesBtn) {
      els.pbiLoadWorkspacesBtn.disabled = false;
      els.pbiLoadWorkspacesBtn.textContent = "Refresh";
    }
    if (els.pbiCredsLoadBtn) {
      els.pbiCredsLoadBtn.disabled = false;
      els.pbiCredsLoadBtn.textContent = "Load workspaces";
    }
  }
}

els.pbiLoadWorkspacesBtn?.addEventListener("click", () => loadPbiWorkspaces({ silent: false }));
els.pbiCredsLoadBtn?.addEventListener("click", () => loadPbiWorkspaces({ silent: false }));

els.pbiWorkspaceSelect?.addEventListener("change", async () => {
  hideFeedback(els.pbixFeedback);
  try {
    await loadDatasetsForWorkspace(els.pbiWorkspaceSelect.value);
  } catch (err) {
    showFeedback(els.pbixFeedback, err.message, false);
  }
});

els.pbiConnectBtn?.addEventListener("click", async () => {
  const wsOpt = els.pbiWorkspaceSelect?.selectedOptions?.[0];
  const dsOpt = els.pbiDatasetSelect?.selectedOptions?.[0];
  const wsId = wsOpt?.value || "";
  const dsId = dsOpt?.value || "";
  if (!wsId || !dsId) {
    showFeedback(els.pbixFeedback, "Select a workspace and a semantic model first.", false);
    return;
  }
  els.pbiConnectBtn.disabled = true;
  els.pbiConnectBtn.textContent = "Reading schema...";
  appState.connectingModelName = dsOpt.textContent || "semantic model";
  updateComposerState();
  hideFeedback(els.pbixFeedback);
  try {
    const data = await apiJson("/api/pbi/connect", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: wsId,
        workspace_name: wsOpt.textContent || "",
        dataset_id: dsId,
        dataset_name: dsOpt.textContent || "",
        tenant_id: els.pbiTenantInput?.value.trim() || "",
        client_id: els.pbiClientInput?.value.trim() || "",
        client_secret: els.pbiSecretInput?.value.trim() || "",
      }),
    });
    appState.connectingModelName = "";
    renderLoadedModel(data.loaded_model);
    renderChatHistory(data.chats || [], data.active_chat_id);
    renderMessages(data.active_messages || []);
    showFeedback(els.pbixFeedback, `Connected to ${data.loaded_model.file_name}.`, true);
  } catch (err) {
    appState.connectingModelName = "";
    updateComposerState();
    showFeedback(els.pbixFeedback, err.message, false);
  } finally {
    appState.connectingModelName = "";
    els.pbiConnectBtn.disabled = false;
    els.pbiConnectBtn.textContent = "Connect semantic model";
    updateComposerState();
  }
});

els.pbixFileInput.addEventListener("change", () => {
  const f = els.pbixFileInput.files?.[0];
  els.filePickLabel.textContent = f ? f.name : "Click to choose or drop a .pbix file";
});

els.dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.dropZone.classList.add("drag-over");
});

els.dropZone.addEventListener("dragleave", () => els.dropZone.classList.remove("drag-over"));

els.dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.dropZone.classList.remove("drag-over");
  if (e.dataTransfer.files?.length) {
    els.pbixFileInput.files = e.dataTransfer.files;
    els.filePickLabel.textContent = e.dataTransfer.files[0].name;
  }
});

els.uploadPbixBtn.addEventListener("click", async () => {
  const file = els.pbixFileInput.files?.[0];
  if (!file) {
    showFeedback(els.pbixFeedback, "Choose a .pbix file first.", false);
    return;
  }
  els.uploadPbixBtn.disabled = true;
  els.uploadPbixBtn.textContent = "Loading...";
  hideFeedback(els.pbixFeedback);
  try {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("on_disk", "false");
    const resp = await fetch("/api/pbix/upload", { method: "POST", body: formData });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Upload failed");
    renderLoadedModel(data.loaded_model);
    renderChatHistory(data.chats || [], data.active_chat_id);
    renderMessages(data.active_messages || []);
    showFeedback(els.pbixFeedback, `Loaded ${data.loaded_model.file_name}.`, true);
  } catch (err) {
    showFeedback(els.pbixFeedback, err.message, false);
  } finally {
    els.uploadPbixBtn.disabled = false;
    els.uploadPbixBtn.textContent = "Load Selected File";
  }
});

els.loadPathBtn?.addEventListener("click", async () => {
  const path = els.pbixPathInput?.value.trim() || "";
  if (!path) {
    showFeedback(els.pbixFeedback, "Enter a .pbix file path.", false);
    return;
  }
  els.loadPathBtn.disabled = true;
  els.loadPathBtn.textContent = "Loading...";
  hideFeedback(els.pbixFeedback);
  try {
    const data = await apiJson("/api/pbix/load-path", {
      method: "POST",
      body: JSON.stringify({ file_path: path, on_disk: false }),
    });
    renderLoadedModel(data.loaded_model);
    renderChatHistory(data.chats || [], data.active_chat_id);
    renderMessages(data.active_messages || []);
    showFeedback(els.pbixFeedback, `Loaded ${data.loaded_model.file_name}.`, true);
  } catch (err) {
    showFeedback(els.pbixFeedback, err.message, false);
  } finally {
    els.loadPathBtn.disabled = false;
    els.loadPathBtn.textContent = "Load from Path";
  }
});

function resetChatView() {
  activeCharts.length = 0;
  appState.messageCount = 0;
  appState.currentMessages = [];
  els.chatFeed.querySelectorAll(".msg").forEach((m) => m.remove());
  els.emptyState.classList.remove("hidden");
}

els.dictMenuBtn?.addEventListener("click", async () => {
  closeUserMenu();
  if (!appState.loadedModel) {
    openSettingsModal();
    showFeedback(els.pbixFeedback, "Connect a Power BI model or load a .pbix file first.", false);
    return;
  }
  if (!appState.hasApiKey) {
    openSettingsModal();
    showFeedback(els.keyFeedback, "Save an API key for the selected provider first.", false);
    return;
  }
  try {
    const res = await apiJson("/api/dictionary/start", {
      method: "POST",
      body: JSON.stringify({}),
    });
    const idx = appState.messageCount;
    appendAssistantMessage(
      {
        answer_text: `Generating AI Data Dictionary for **${appState.loadedModel.file_name}** using your configured model rules.`,
        dictionary_job_id: res.job_id,
        isErrorCard: true,
      },
      idx
    );
    appState.messageCount = idx + 1;
  } catch (err) {
    const idx = appState.messageCount;
    appendAssistantMessage({ answer_text: `Error: ${err.message}`, isErrorCard: true }, idx);
    appState.messageCount = idx + 1;
  }
});

els.clearChatBtn.addEventListener("click", async () => {
  closeUserMenu();
  const res = await apiJson("/api/chat/clear", { method: "POST" }).catch(() => null);
  resetChatView();
  if (res?.chats) {
    renderChatHistory(res.chats, res.active_chat_id);
  }
});

els.stopServerBtn.addEventListener("click", async () => {
  closeUserMenu();
  await apiJson("/api/shutdown", { method: "POST" }).catch(() => {});
  document.body.innerHTML =
    '<div style="display:flex;align-items:center;justify-content:center;height:100vh;font-family:Inter,sans-serif;background:var(--bg);color:var(--text);">' +
    '<div style="text-align:center;"><h2 style="font-family:Source Serif 4,serif;font-weight:500;">Chatbot stopped</h2><p style="color:var(--muted);">You can close this browser tab.</p></div></div>';
});

let msgCounter = 0;

async function submitQuestion(text, editIndex = null) {
  const q = text.trim();
  if (!q || appState.busy) return;
  if (!appState.hasApiKey) {
    openSettingsModal();
    showFeedback(els.keyFeedback, "Save an API key for the selected provider first.", false);
    return;
  }

  appState.busy = true;
  updateComposerState();

  if (editIndex !== null) {
    els.chatFeed.querySelectorAll(".msg").forEach((node) => {
      const idx = Number(node.dataset.msgIndex);
      if (!Number.isNaN(idx) && idx >= editIndex) {
        node.remove();
      }
    });
    appState.messageCount = editIndex;
    appState.currentMessages = appState.currentMessages.slice(0, editIndex);
  }

  const userMsgIdx = appState.messageCount;
  appState.currentMessages[userMsgIdx] = { role: "user", content: q };
  appendUserMessage(q, userMsgIdx);
  if (editIndex === null) {
    els.questionInput.value = "";
    els.questionInput.style.height = "auto";
  }

  const assistantMsgIdx = userMsgIdx + 1;
  const thinkingNode = appendAssistantMessage({}, assistantMsgIdx, true);
  const privacy = document.querySelector('input[name="privacy_mode"]:checked')?.value || "schema_only";

  try {
    const res = await apiJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        question: q,
        provider: els.providerSelect.value,
        model_name: els.modelSelect.value,
        privacy_mode: privacy,
        glossary: "",
        edit_index: editIndex,
      }),
    });
    thinkingNode.remove();
    appState.currentMessages[assistantMsgIdx] = {
      role: "assistant",
      content: res.answer_text || "",
      python_code: res.python_code || "",
      query_language: res.query_language || "python",
      result: res.result || null,
      default_view: res.default_view || "numbers",
      follow_ups: res.follow_ups || [],
      fallback_note: res.fallback_note || "",
      dictionary_job_id: res.dictionary_job_id || "",
    };
    appendAssistantMessage(res, assistantMsgIdx);
    appState.messageCount = assistantMsgIdx + 1;
    if (res.chats) {
      renderChatHistory(res.chats, res.chat_id || appState.activeChatId);
    }
  } catch (err) {
    thinkingNode.remove();
    appState.currentMessages = appState.currentMessages.slice(0, userMsgIdx);
    appendAssistantMessage({ answer_text: `Error: ${err.message}`, isErrorCard: true }, assistantMsgIdx);
  } finally {
    appState.busy = false;
    updateComposerState();
    els.questionInput.focus();
  }
}

els.chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  submitQuestion(els.questionInput.value);
});

els.questionInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    submitQuestion(els.questionInput.value);
  }
});

els.starterPrompts.addEventListener("click", (e) => {
  const btn = e.target.closest(".chip");
  if (btn?.dataset.prompt) submitQuestion(btn.dataset.prompt);
});

init();