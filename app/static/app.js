const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const state = {
  config: {},
  providers: [],
  status: null,
  wizardStep: 1,
  polling: false,
  qrcodeTimer: null,
};

const pageMeta = {
  dashboard: ["运行总览", "查看连接状态与最近活动"],
  model: ["模型服务", "配置 API、模型和生成参数"],
  channels: ["平台接入", "管理 QQ、钉钉与 Telegram"],
  napcat: ["NapCat 管理", "安装、登录和检查 OneBot 连接"],
  logs: ["运行日志", "查看本地进程与消息事件"],
};

const categoryLabels = {
  "official-cn": "国内官方服务",
  "official-global": "国际官方服务",
  "aggregator-global": "聚合服务",
  relay: "中转服务",
  "local-gateway": "本地网关",
  "local-model": "本地模型",
  custom: "自定义接口",
};

function configBool(value) {
  return value === true || ["1", "true", "yes", "on"].includes(String(value || "").toLowerCase());
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    data = { detail: `请求失败（HTTP ${response.status}）` };
  }
  if (!response.ok) {
    throw new Error(data.detail || data.message || `请求失败（HTTP ${response.status}）`);
  }
  return data;
}

function icon(name) {
  return `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

function toast(message, type = "success") {
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  element.innerHTML = `${icon(type === "error" ? "alert" : "check")}<span></span>`;
  $("span", element).textContent = message;
  $("#toast-region").append(element);
  window.setTimeout(() => element.remove(), 4200);
}

function setButtonBusy(button, busy, busyLabel = "处理中") {
  if (!button) return;
  if (busy) {
    button.dataset.original = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `${icon("refresh")}<span>${busyLabel}</span>`;
  } else {
    button.disabled = false;
    if (button.dataset.original) button.innerHTML = button.dataset.original;
  }
}

function switchView(view) {
  const target = pageMeta[view] ? view : "dashboard";
  $$(".view").forEach((section) => section.classList.toggle("active", section.id === `view-${target}`));
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === target));
  $("#page-title").textContent = pageMeta[target][0];
  $("#page-subtitle").textContent = pageMeta[target][1];
  $("#sidebar").classList.remove("open");
  $("#mobile-scrim").classList.remove("open");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function populateProviders(select) {
  select.replaceChildren();
  const groups = new Map();
  state.providers.forEach((provider) => {
    if (!groups.has(provider.category)) {
      const group = document.createElement("optgroup");
      group.label = categoryLabels[provider.category] || provider.category;
      groups.set(provider.category, group);
      select.append(group);
    }
    const option = document.createElement("option");
    option.value = provider.id;
    option.textContent = provider.name;
    groups.get(provider.category).append(option);
  });
}

function providerById(id) {
  return state.providers.find((provider) => provider.id === id);
}

function applyProviderPreset(prefix) {
  const provider = providerById($(`#${prefix}-provider`).value);
  if (!provider) return;
  $(`#${prefix}-protocol`).value = provider.protocol;
  $(`#${prefix}-base-url`).value = provider.base_url;
  $(`#${prefix === "model" ? "model-name" : "wizard-model"}`).value = provider.default_model;
  if (prefix === "model") {
    updateModelSuggestions(provider);
    applyMediaPreset(provider);
  }
}

function applyMediaPreset(provider) {
  if ($("#image-enabled").checked) return;
  if (provider.id === "zai") {
    $("#image-base-url").value = provider.base_url;
    $("#image-model").value = "glm-image";
    $("#image-size").value = "1280x1280";
    $("#image-quality").value = "";
  } else if (provider.id === "openai") {
    $("#image-base-url").value = provider.base_url;
    $("#image-model").value = "gpt-image-2";
    $("#image-size").value = "1024x1024";
    $("#image-quality").value = "";
  }
}

function updateModelSuggestions(provider) {
  const list = $("#model-suggestions");
  list.replaceChildren();
  (provider?.models || []).forEach((model) => {
    const option = document.createElement("option");
    option.value = model;
    list.append(option);
  });
}

function fillForms() {
  const config = state.config;
  populateProviders($("#model-provider"));
  populateProviders($("#wizard-provider"));

  $("#model-provider").value = config.LLM_PROVIDER || "deepseek";
  $("#model-protocol").value = config.LLM_PROTOCOL || "openai-compatible";
  $("#model-name").value = config.LLM_MODEL || "";
  $("#model-base-url").value = config.LLM_BASE_URL || "";
  $("#model-api-key").value = "";
  $("#model-api-key").placeholder = config.LLM_API_KEY_SET ? "已保存，留空保持不变" : "输入 API Key";
  $("#api-key-hint").textContent = config.LLM_API_KEY_SET ? "API Key 已保存在本机 .env" : "尚未设置 API Key";
  $("#clear-api-key").hidden = !config.LLM_API_KEY_SET;
  $("#model-temperature").value = config.LLM_TEMPERATURE || "0.7";
  $("#model-timeout").value = config.LLM_TIMEOUT_SECONDS || "45";
  $("#model-reasoning").value = config.LLM_REASONING_EFFORT || "";
  $("#model-history").value = config.MAX_HISTORY_MESSAGES || "12";
  $("#model-system-prompt").value = config.SYSTEM_PROMPT || "";
  updateModelSuggestions(providerById(config.LLM_PROVIDER));

  $("#image-enabled").checked = configBool(config.IMAGE_GENERATION_ENABLED);
  $("#image-base-url").value = config.IMAGE_API_BASE || "";
  $("#image-model").value = config.IMAGE_MODEL || "gpt-image-1";
  $("#image-size").value = config.IMAGE_SIZE || "1024x1024";
  $("#image-quality").value = config.IMAGE_QUALITY || "";
  $("#image-api-key").value = "";
  $("#image-api-key").placeholder = config.IMAGE_API_KEY_SET ? "已保存，留空保持不变" : "留空复用文本 API Key";
  $("#image-key-hint").textContent = config.IMAGE_API_KEY_SET ? "图片 Key 已保存在本机" : "复用文本 Key";
  $("#clear-image-key").hidden = !config.IMAGE_API_KEY_SET;

  $("#tts-enabled").checked = configBool(config.TTS_ENABLED);
  $("#tts-base-url").value = config.TTS_API_BASE || "";
  $("#tts-model").value = config.TTS_MODEL || "gpt-4o-mini-tts";
  $("#tts-voice").value = config.TTS_VOICE || "alloy";
  $("#tts-format").value = config.TTS_RESPONSE_FORMAT || "mp3";
  $("#tts-instructions").value = config.TTS_INSTRUCTIONS || "";
  $("#tts-api-key").value = "";
  $("#tts-api-key").placeholder = config.TTS_API_KEY_SET ? "已保存，留空保持不变" : "留空复用文本 API Key";
  $("#tts-key-hint").textContent = config.TTS_API_KEY_SET ? "语音 Key 已保存在本机" : "复用文本 Key";
  $("#clear-tts-key").hidden = !config.TTS_API_KEY_SET;
  toggleMediaSettings();

  const platforms = new Set(config.ENABLED_PLATFORMS || []);
  $("#platform-onebot").checked = platforms.has("onebot");
  $("#platform-dingtalk").checked = platforms.has("dingtalk");
  $("#platform-telegram").checked = platforms.has("telegram");
  $("#onebot-api-base").value = config.ONEBOT_API_BASE || "http://127.0.0.1:5700";
  $("#onebot-group-reply-mode").value = config.ONEBOT_GROUP_REPLY_MODE || "mention";
  $("#onebot-token").value = "";
  $("#onebot-token").placeholder = config.ONEBOT_ACCESS_TOKEN_SET ? "已保存，留空保持不变" : "可选";
  $("#onebot-token-hint").textContent = config.ONEBOT_ACCESS_TOKEN_SET ? "Token 已保存在本机" : "可留空";
  $("#clear-onebot-token").hidden = !config.ONEBOT_ACCESS_TOKEN_SET;
  $("#qq-login-command").value = config.QQ_LOGIN_COMMAND || "";
  $("#dingtalk-secret").value = "";
  $("#dingtalk-secret").placeholder = config.DINGTALK_SIGNING_SECRET_SET ? "已保存，留空保持不变" : "输入 Signing Secret";
  $("#dingtalk-secret-hint").textContent = config.DINGTALK_SIGNING_SECRET_SET ? "Secret 已保存在本机" : "";
  $("#clear-dingtalk-secret").hidden = !config.DINGTALK_SIGNING_SECRET_SET;
  $("#telegram-token").value = "";
  $("#telegram-token").placeholder = config.TELEGRAM_BOT_TOKEN_SET ? "已保存，留空保持不变" : "输入 Bot Token";
  $("#telegram-token-hint").textContent = config.TELEGRAM_BOT_TOKEN_SET ? "Token 已保存在本机" : "";
  $("#clear-telegram-token").hidden = !config.TELEGRAM_BOT_TOKEN_SET;
  $("#server-host").value = config.HOST || "127.0.0.1";
  $("#server-port").value = config.PORT || "8000";
  $("#public-base-url").value = config.PUBLIC_BASE_URL || "";
  togglePlatformFields();

  $("#wizard-provider").value = config.LLM_PROVIDER || "deepseek";
  $("#wizard-protocol").value = config.LLM_PROTOCOL || "openai-compatible";
  $("#wizard-model").value = config.LLM_MODEL || "";
  $("#wizard-base-url").value = config.LLM_BASE_URL || "";
  $("#wizard-api-key").value = "";
  $("#wizard-api-key").placeholder = config.LLM_API_KEY_SET ? "已保存，留空保持不变" : "输入 API Key";
  $("#wizard-onebot").checked = platforms.has("onebot") || platforms.size === 0;
  $("#wizard-dingtalk").checked = platforms.has("dingtalk");
  $("#wizard-telegram").checked = platforms.has("telegram");
  $("#wizard-onebot-api").value = config.ONEBOT_API_BASE || "http://127.0.0.1:5700";
  $("#wizard-onebot-token").value = "";
  $("#wizard-webui-url").value = config.NAPCAT_WEBUI_URL || "http://127.0.0.1:6099/webui/";
}

function togglePlatformFields() {
  $("#onebot-fields").hidden = !$("#platform-onebot").checked;
  $("#dingtalk-fields").hidden = !$("#platform-dingtalk").checked;
  $("#telegram-fields").hidden = !$("#platform-telegram").checked;
}

function toggleMediaSettings() {
  const imageEnabled = $("#image-enabled").checked;
  const ttsEnabled = $("#tts-enabled").checked;
  $("#image-settings").classList.toggle("disabled", !imageEnabled);
  $("#tts-settings").classList.toggle("disabled", !ttsEnabled);
  $("#test-image-button").disabled = !imageEnabled;
  $("#test-tts-button").disabled = !ttsEnabled;
}

function modelPayload() {
  return {
    LLM_PROVIDER: $("#model-provider").value,
    LLM_PROTOCOL: $("#model-protocol").value,
    LLM_BASE_URL: $("#model-base-url").value,
    LLM_MODEL: $("#model-name").value,
    LLM_API_KEY: $("#model-api-key").value,
    LLM_TEMPERATURE: $("#model-temperature").value,
    LLM_TIMEOUT_SECONDS: $("#model-timeout").value,
    LLM_REASONING_EFFORT: $("#model-reasoning").value,
    SYSTEM_PROMPT: $("#model-system-prompt").value,
    MAX_HISTORY_MESSAGES: $("#model-history").value,
    IMAGE_GENERATION_ENABLED: $("#image-enabled").checked,
    IMAGE_API_BASE: $("#image-base-url").value,
    IMAGE_API_KEY: $("#image-api-key").value,
    IMAGE_MODEL: $("#image-model").value,
    IMAGE_SIZE: $("#image-size").value,
    IMAGE_QUALITY: $("#image-quality").value,
    TTS_ENABLED: $("#tts-enabled").checked,
    TTS_API_BASE: $("#tts-base-url").value,
    TTS_API_KEY: $("#tts-api-key").value,
    TTS_MODEL: $("#tts-model").value,
    TTS_VOICE: $("#tts-voice").value,
    TTS_RESPONSE_FORMAT: $("#tts-format").value,
    TTS_INSTRUCTIONS: $("#tts-instructions").value,
  };
}

function renderMediaTest(containerId, media, message = "") {
  const container = $(containerId);
  container.classList.remove("error");
  container.classList.add("success");
  if (media?.type === "image" && media.browser_url) {
    container.innerHTML = `<img src="${escapeHtml(media.browser_url)}" alt="图片生成测试结果">`;
  } else if (media?.type === "audio" && media.browser_url) {
    container.innerHTML = `<audio controls src="${escapeHtml(media.browser_url)}"></audio>`;
  } else {
    container.textContent = message || "测试成功";
  }
}

function renderMediaTestError(containerId, message) {
  const container = $(containerId);
  container.classList.remove("success");
  container.classList.add("error");
  container.textContent = message;
}

async function testMedia(kind, button) {
  const endpoint = kind === "image" ? "/api/admin/test-image" : "/api/admin/test-tts";
  const resultId = kind === "image" ? "#image-test-result" : "#tts-test-result";
  const payload = kind === "image"
    ? { prompt: $("#image-test-prompt").value }
    : { text: $("#tts-test-text").value };
  setButtonBusy(button, true, "生成中");
  try {
    const saved = await api("/api/admin/config", { method: "PUT", body: JSON.stringify(modelPayload()) });
    state.config = saved.config;
    state.status = saved.status;
    fillForms();
    const result = await api(endpoint, { method: "POST", body: JSON.stringify(payload) });
    renderMediaTest(resultId, result.media, result.message);
    toast(result.message);
  } catch (error) {
    renderMediaTestError(resultId, error.message);
    toast(error.message, "error");
  } finally {
    setButtonBusy(button, false);
  }
}

function channelsPayload() {
  const platforms = [];
  if ($("#platform-onebot").checked) platforms.push("onebot");
  if ($("#platform-dingtalk").checked) platforms.push("dingtalk");
  if ($("#platform-telegram").checked) platforms.push("telegram");
  return {
    ENABLED_PLATFORMS: platforms,
    ONEBOT_API_BASE: $("#onebot-api-base").value,
    ONEBOT_GROUP_REPLY_MODE: $("#onebot-group-reply-mode").value,
    ONEBOT_ACCESS_TOKEN: $("#onebot-token").value,
    QQ_LOGIN_COMMAND: $("#qq-login-command").value,
    DINGTALK_SIGNING_SECRET: $("#dingtalk-secret").value,
    TELEGRAM_BOT_TOKEN: $("#telegram-token").value,
    HOST: $("#server-host").value,
    PORT: $("#server-port").value,
    PUBLIC_BASE_URL: $("#public-base-url").value,
  };
}

async function saveConfig(payload, button) {
  setButtonBusy(button, true, "保存中");
  try {
    const result = await api("/api/admin/config", { method: "PUT", body: JSON.stringify(payload) });
    state.config = result.config;
    state.status = result.status;
    fillForms();
    renderStatus();
    toast(result.restart_required ? "配置已保存，端口变更需重启控制台" : result.message);
    return result;
  } finally {
    setButtonBusy(button, false);
  }
}

function renderCard(id, tone, title, detail) {
  const card = $(id);
  card.classList.remove("good", "warn", "bad");
  card.classList.add(tone);
  $("strong", card).textContent = title;
  $("small", card).textContent = detail;
}

function modelIsReady() {
  return state.config.LLM_PROTOCOL === "ollama" || Boolean(state.config.LLM_API_KEY_SET);
}

function renderStatus() {
  if (!state.status) return;
  const status = state.status;
  const napcat = status.napcat;
  const llmReady = modelIsReady();
  const onebot = napcat.onebot || {};

  renderCard("#status-bot", "good", "运行中", formatUptime(status.app.uptime_seconds));
  renderCard("#status-llm", llmReady ? "good" : "warn", llmReady ? status.app.model : "待配置", status.app.provider || "模型接口");
  renderCard("#status-napcat", napcat.running ? "good" : napcat.installed ? "warn" : "bad", napcat.running ? "运行中" : napcat.installed ? "已安装" : "未安装", napcat.version || "QQ 接入层");
  renderCard("#status-onebot", onebot.connected ? "good" : "warn", onebot.connected ? (onebot.nickname || String(onebot.qq || "已登录")) : "未连接", onebot.connected ? `QQ ${onebot.qq || ""}` : "OneBot v11");

  const ready = llmReady && onebot.connected;
  const top = $("#top-status");
  top.classList.toggle("ready", ready);
  top.lastChild.textContent = ready ? " 可以接收消息" : " 等待配置";
  $("#chat-model").textContent = status.app.model || "未配置";
  $("#log-count").textContent = String(status.events.length);

  renderNextAction(llmReady, napcat, onebot);
  renderChecklist(llmReady, napcat, onebot);
  renderActivity(status.events);
  renderNapcat(napcat, status.events);
  renderLogs(status.events);
}

function renderNextAction(llmReady, napcat, onebot) {
  let number = "01";
  let title = "配置模型接口";
  let description = "填写服务商、模型名称和 API Key。";
  let label = "前往配置";
  let action = "model";
  let disabled = false;

  if (llmReady) {
    number = "02";
    title = "安装 NapCat";
    description = "下载 QQ 接入运行时。";
    label = "安装并启动";
    action = "install";
  }
  if (napcat.install?.running) {
    title = "正在安装 NapCat";
    description = "下载与解压正在后台进行，可在日志中查看进度。";
    label = "安装中";
    disabled = true;
  } else if (llmReady && napcat.installed && !napcat.running) {
    number = "03";
    title = "启动 NapCat";
    description = "运行 QQ 接入层并准备扫码登录。";
    label = "启动 NapCat";
    action = "start";
  } else if (llmReady && napcat.running && !napcat.config_count) {
    number = "04";
    title = "扫码登录 QQ";
    description = "在 NapCat 本地页面完成扫码登录。";
    label = "打开登录页";
    action = "webui";
  } else if (llmReady && napcat.running && napcat.config_count && !napcat.configured) {
    number = "05";
    title = "配置 OneBot 连接";
    description = "把消息回调与主动发送接口写入 NapCat。";
    label = "自动配置";
    action = "configure";
  } else if (llmReady && napcat.running && napcat.configured && !onebot.connected) {
    number = "06";
    title = "重启 NapCat";
    description = "加载刚写入的 OneBot HTTP 配置。";
    label = "重启并检查";
    action = "restart";
  } else if (llmReady && onebot.connected) {
    number = "OK";
    title = "机器人已经就绪";
    description = "QQ、OneBot 和模型接口均可用。";
    label = "查看日志";
    action = "logs";
  }

  $(".next-index", $("#next-action")).textContent = number;
  $("h2", $("#next-action")).textContent = title;
  $("p", $("#next-action")).textContent = description;
  const button = $("#next-action-button");
  button.dataset.action = action;
  button.disabled = disabled;
  button.innerHTML = `${icon(action === "webui" ? "external" : "chevron")}<span>${label}</span>`;
}

function renderChecklist(llmReady, napcat, onebot) {
  const items = [
    [true, "Bot 服务", "控制台与 Webhook 已启动"],
    [llmReady, "模型接口", llmReady ? `${state.status.app.provider} / ${state.status.app.model}` : "等待 API Key"],
    [napcat.installed, "NapCat 运行时", napcat.installed ? (napcat.version || "已安装") : "尚未安装"],
    [napcat.running, "NapCat 进程", napcat.running ? "进程可用" : "尚未启动"],
    [napcat.configured, "OneBot 配置", napcat.configured ? "Webhook 与 API 已写入" : "等待登录后配置"],
    [onebot.connected, "QQ 登录", onebot.connected ? `${onebot.nickname || "QQ"} ${onebot.qq || ""}` : "尚未连接"],
  ];
  $("#checklist").innerHTML = items.map(([done, title, detail]) => `
    <div class="check-item ${done ? "done" : ""}">
      <span class="check-icon">${icon(done ? "check" : "alert")}</span>
      <span><strong>${escapeHtml(title)}</strong><small>${escapeHtml(detail)}</small></span>
      <span class="check-state">${done ? "完成" : "待处理"}</span>
    </div>`).join("");
}

function renderActivity(events) {
  const container = $("#recent-activity");
  const recent = [...events].reverse().slice(0, 6);
  if (!recent.length) {
    container.innerHTML = '<div class="empty-row">暂无运行事件</div>';
    return;
  }
  container.innerHTML = recent.map((event) => `
    <div class="activity-row">
      <span class="activity-time">${formatTime(event.timestamp)}</span>
      <span class="activity-source">${escapeHtml(event.source)}</span>
      <span class="activity-message">${escapeHtml(event.message)}</span>
    </div>`).join("");
}

function renderNapcat(napcat, events) {
  $("#napcat-version").textContent = napcat.installed ? `版本 ${napcat.version || "已安装"}` : "尚未安装";
  $("#napcat-process-state").textContent = napcat.running ? (napcat.external ? "外部运行" : "运行中") : "未运行";
  $("#napcat-login-state").textContent = napcat.onebot.connected ? `${napcat.onebot.nickname || "已登录"}` : "未连接";
  $("#napcat-config-state").textContent = napcat.configured ? "已配置" : napcat.config_count ? "待写入" : "未生成";
  $("#open-napcat-webui").disabled = !napcat.running;

  const main = $("#napcat-main-action");
  if (napcat.running && !napcat.external) {
    main.dataset.action = "stop";
    main.innerHTML = `${icon("square")}<span>停止</span>`;
  } else {
    main.dataset.action = napcat.installed ? "start" : "install";
    main.innerHTML = `${icon(napcat.installed ? "play" : "download")}<span>${napcat.installed ? "启动" : "安装并启动"}</span>`;
  }
  $("#install-napcat").disabled = Boolean(napcat.install?.running);
  $("#install-napcat").innerHTML = napcat.install?.running ? `${icon("refresh")}<span>安装中</span>` : `${icon("download")}<span>${napcat.installed ? "重新检查" : "安装"}</span>`;

  const output = events.filter((event) => String(event.source).includes("NapCat")).slice(-80);
  $("#napcat-console").textContent = output.length
    ? output.map((event) => `[${formatTime(event.timestamp)}] ${event.message}`).join("\n")
    : "等待进程输出...";
  $("#napcat-console").scrollTop = $("#napcat-console").scrollHeight;
}

function renderLogs(events) {
  const source = $("#log-source").value;
  const rows = [...events].reverse().filter((event) => !source || String(event.source).includes(source));
  const body = $("#log-table-body");
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="4" class="empty-row">暂无匹配日志</td></tr>';
    return;
  }
  body.innerHTML = rows.map((event) => `
    <tr><td>${formatTime(event.timestamp)}</td><td><span class="log-level ${event.level}">${levelLabel(event.level)}</span></td><td>${escapeHtml(event.source)}</td><td>${escapeHtml(event.message)}</td></tr>`).join("");
}

function levelLabel(level) {
  return { success: "成功", error: "错误", warning: "警告", info: "信息" }[level] || level;
}

function formatTime(timestamp) {
  if (!timestamp) return "--:--:--";
  return new Date(timestamp * 1000).toLocaleTimeString("zh-CN", { hour12: false });
}

function formatUptime(seconds) {
  if (seconds < 60) return `${seconds} 秒`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟`;
  return `${Math.floor(seconds / 3600)} 小时 ${Math.floor((seconds % 3600) / 60)} 分`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[char]));
}

async function refreshStatus(showToast = false) {
  if (state.polling) return;
  state.polling = true;
  const button = $("#refresh-button");
  button?.classList.add("spinning");
  try {
    state.status = await api("/api/admin/status");
    renderStatus();
    if (showToast) toast("状态已刷新");
  } catch (error) {
    if (showToast) toast(error.message, "error");
  } finally {
    state.polling = false;
    button?.classList.remove("spinning");
  }
}

async function runNapcatAction(action, button) {
  if (action === "model") return switchView("model");
  if (action === "logs") return switchView("logs");
  if (action === "webui") {
    openNapcatLogin();
    return;
  }
  const endpoint = {
    install: "/api/admin/napcat/install",
    start: "/api/admin/napcat/start",
    stop: "/api/admin/napcat/stop",
    configure: "/api/admin/napcat/configure",
    restart: "/api/admin/napcat/restart",
    test: "/api/admin/napcat/test",
  }[action];
  if (!endpoint) return;
  setButtonBusy(button, true);
  try {
    const body = action === "install" ? JSON.stringify({ start_after_install: true }) : undefined;
    const result = await api(endpoint, { method: "POST", body });
    if (result.status) state.status = result.status;
    toast(result.message, result.ok ? "success" : "error");
    renderStatus();
    window.setTimeout(() => refreshStatus(), 900);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setButtonBusy(button, false);
  }
}

function openNapcatLogin() {
  const napcat = state.status?.napcat || {};
  if (!napcat.running) {
    toast("请先启动 NapCat，再打开 QQ 登录页面", "error");
    return;
  }
  $("#napcat-login-qrcode").hidden = true;
  $("#napcat-qr-wait").hidden = false;
  $("#napcat-login-foot").textContent = "请使用手机 QQ 扫描二维码，图片会自动刷新。";
  $("#napcat-login-dialog").showModal();
  refreshNapcatQrcode();
  window.clearInterval(state.qrcodeTimer);
  state.qrcodeTimer = window.setInterval(refreshNapcatQrcode, 2000);
}

function closeNapcatLogin() {
  const dialog = $("#napcat-login-dialog");
  window.clearInterval(state.qrcodeTimer);
  state.qrcodeTimer = null;
  dialog.close();
  $("#napcat-login-qrcode").removeAttribute("src");
}

function refreshNapcatQrcode() {
  const image = $("#napcat-login-qrcode");
  image.onload = () => {
    image.hidden = false;
    $("#napcat-qr-wait").hidden = true;
    $("#napcat-login-foot").textContent = state.status?.napcat?.onebot?.connected
      ? "QQ 已登录，可以关闭此窗口。"
      : "请使用手机 QQ 扫描二维码，图片会自动刷新。";
  };
  image.onerror = () => {
    image.hidden = true;
    $("#napcat-qr-wait").hidden = false;
  };
  image.src = `/api/admin/napcat/qrcode?t=${Date.now()}`;
}

function setWizardStep(step) {
  state.wizardStep = Math.max(1, Math.min(4, step));
  $$(".setup-page").forEach((page) => page.classList.toggle("active", Number(page.dataset.step) === state.wizardStep));
  $$(".setup-steps li").forEach((item) => {
    const itemStep = Number(item.dataset.step);
    item.classList.toggle("active", itemStep === state.wizardStep);
    item.classList.toggle("done", itemStep < state.wizardStep);
  });
  $("#wizard-back").style.visibility = state.wizardStep === 1 ? "hidden" : "visible";
  $("#wizard-position").textContent = `${state.wizardStep} / 4`;
  $("#wizard-next").innerHTML = state.wizardStep === 4
    ? `${icon("play")}<span>保存并启动</span>`
    : `<span>下一步</span>${icon("chevron")}`;
  if (state.wizardStep === 4) renderWizardSummary();
}

function validateWizardStep() {
  if (state.wizardStep === 1) {
    const fields = [$("#wizard-base-url"), $("#wizard-model")];
    const provider = providerById($("#wizard-provider").value);
    if (provider?.needs_key && !state.config.LLM_API_KEY_SET) fields.push($("#wizard-api-key"));
    return fields.every((field) => field.reportValidity());
  }
  if (state.wizardStep === 2) {
    const selected = [$("#wizard-onebot"), $("#wizard-dingtalk"), $("#wizard-telegram")].some((input) => input.checked);
    if (!selected) toast("请至少选择一个接入平台", "error");
    return selected;
  }
  if (state.wizardStep === 3 && $("#wizard-onebot").checked) {
    return $("#wizard-onebot-api").reportValidity() && $("#wizard-webui-url").reportValidity();
  }
  return true;
}

function renderWizardSummary() {
  const selected = [];
  if ($("#wizard-onebot").checked) selected.push("QQ");
  if ($("#wizard-dingtalk").checked) selected.push("钉钉");
  if ($("#wizard-telegram").checked) selected.push("Telegram");
  const provider = providerById($("#wizard-provider").value);
  $("#wizard-summary").innerHTML = `
    <div class="finish-row"><span>模型服务</span><strong>${escapeHtml(provider?.name || $("#wizard-provider").value)}</strong></div>
    <div class="finish-row"><span>模型</span><strong>${escapeHtml($("#wizard-model").value)}</strong></div>
    <div class="finish-row"><span>接入平台</span><strong>${escapeHtml(selected.join("、"))}</strong></div>
    <div class="finish-row"><span>启动方式</span><strong>控制台自动管理</strong></div>`;
}

function wizardPayload() {
  const platforms = [];
  if ($("#wizard-onebot").checked) platforms.push("onebot");
  if ($("#wizard-dingtalk").checked) platforms.push("dingtalk");
  if ($("#wizard-telegram").checked) platforms.push("telegram");
  return {
    LLM_PROVIDER: $("#wizard-provider").value,
    LLM_PROTOCOL: $("#wizard-protocol").value,
    LLM_BASE_URL: $("#wizard-base-url").value,
    LLM_MODEL: $("#wizard-model").value,
    LLM_API_KEY: $("#wizard-api-key").value,
    ENABLED_PLATFORMS: platforms,
    ONEBOT_API_BASE: $("#wizard-onebot-api").value,
    ONEBOT_GROUP_REPLY_MODE: "mention",
    ONEBOT_ACCESS_TOKEN: $("#wizard-onebot-token").value,
    NAPCAT_WEBUI_URL: $("#wizard-webui-url").value,
  };
}

async function completeWizard() {
  const button = $("#wizard-next");
  setButtonBusy(button, true, "正在保存");
  try {
    const saved = await api("/api/admin/config", { method: "PUT", body: JSON.stringify(wizardPayload()) });
    state.config = saved.config;
    state.status = saved.status;
    fillForms();
    renderStatus();
    const started = await api("/api/admin/start-all", { method: "POST" });
    state.status = started.status;
    $("#setup-dialog").close();
    switchView("dashboard");
    renderStatus();
    toast(started.message);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setButtonBusy(button, false);
    setWizardStep(4);
  }
}

function bindEvents() {
  $$(".nav-item").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));
  $$('[data-view-target]').forEach((button) => button.addEventListener("click", () => switchView(button.dataset.viewTarget)));
  $("#menu-button").addEventListener("click", () => {
    $("#sidebar").classList.add("open");
    $("#mobile-scrim").classList.add("open");
  });
  $("#mobile-scrim").addEventListener("click", () => {
    $("#sidebar").classList.remove("open");
    $("#mobile-scrim").classList.remove("open");
  });

  $("#model-provider").addEventListener("change", () => applyProviderPreset("model"));
  $("#wizard-provider").addEventListener("change", () => applyProviderPreset("wizard"));
  $("#toggle-key").addEventListener("click", () => {
    const input = $("#model-api-key");
    input.type = input.type === "password" ? "text" : "password";
  });

  const secretButtons = {
    "clear-api-key": "LLM_API_KEY",
    "clear-image-key": "IMAGE_API_KEY",
    "clear-tts-key": "TTS_API_KEY",
    "clear-onebot-token": "ONEBOT_ACCESS_TOKEN",
    "clear-dingtalk-secret": "DINGTALK_SIGNING_SECRET",
    "clear-telegram-token": "TELEGRAM_BOT_TOKEN",
  };
  Object.entries(secretButtons).forEach(([buttonId, key]) => {
    $(`#${buttonId}`).addEventListener("click", async (event) => {
      if (!window.confirm("确定清除这个本地密钥吗？")) return;
      try {
        await saveConfig({ CLEAR_SECRETS: [key] }, event.currentTarget);
      } catch (error) {
        toast(error.message, "error");
      }
    });
  });

  $("#model-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try { await saveConfig(modelPayload(), event.submitter); } catch (error) { toast(error.message, "error"); }
  });
  $("#channels-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try { await saveConfig(channelsPayload(), event.submitter); } catch (error) { toast(error.message, "error"); }
  });
  ["#platform-onebot", "#platform-dingtalk", "#platform-telegram"].forEach((id) => $(id).addEventListener("change", togglePlatformFields));
  ["#image-enabled", "#tts-enabled"].forEach((id) => $(id).addEventListener("change", toggleMediaSettings));
  $("#test-image-button").addEventListener("click", (event) => testMedia("image", event.currentTarget));
  $("#test-tts-button").addEventListener("click", (event) => testMedia("audio", event.currentTarget));

  $("#test-llm-button").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    setButtonBusy(button, true, "测试中");
    try {
      const saved = await api("/api/admin/config", { method: "PUT", body: JSON.stringify(modelPayload()) });
      state.config = saved.config;
      state.status = saved.status;
      fillForms();
      const result = await api("/api/admin/test-llm", { method: "POST", body: JSON.stringify({}) });
      $("#llm-test-state").textContent = result.ok ? "连接成功" : "连接失败";
      $("#llm-test-result").textContent = result.answer;
      toast(result.ok ? "模型连接成功" : result.answer, result.ok ? "success" : "error");
    } catch (error) {
      $("#llm-test-state").textContent = "连接失败";
      $("#llm-test-result").textContent = error.message;
      toast(error.message, "error");
    } finally {
      setButtonBusy(button, false);
    }
  });

  $("#chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("#chat-input");
    const message = input.value.trim();
    if (!message) return;
    const stream = $("#chat-stream");
    $(".chat-empty", stream)?.remove();
    stream.insertAdjacentHTML("beforeend", `<div class="chat-bubble user">${escapeHtml(message)}</div>`);
    input.value = "";
    stream.scrollTop = stream.scrollHeight;
    try {
      const result = await api("/api/admin/chat", { method: "POST", body: JSON.stringify({ message }) });
      stream.insertAdjacentHTML("beforeend", `<div class="chat-bubble assistant">${escapeHtml(result.reply)}</div>`);
      if (result.media?.type === "image" && result.media.browser_url) {
        stream.insertAdjacentHTML("beforeend", `<div class="chat-media"><img src="${escapeHtml(result.media.browser_url)}" alt="生成图片"></div>`);
      } else if (result.media?.type === "audio" && result.media.browser_url) {
        stream.insertAdjacentHTML("beforeend", `<div class="chat-media"><audio controls src="${escapeHtml(result.media.browser_url)}"></audio></div>`);
      }
    } catch (error) {
      stream.insertAdjacentHTML("beforeend", `<div class="chat-bubble assistant">${escapeHtml(error.message)}</div>`);
    }
    stream.scrollTop = stream.scrollHeight;
    refreshStatus();
  });

  $("#chat-image-mode").addEventListener("click", () => {
    $("#chat-input").value = "/image ";
    $("#chat-input").focus();
    $("#chat-image-mode").classList.add("active");
    $("#chat-voice-mode").classList.remove("active");
  });
  $("#chat-voice-mode").addEventListener("click", () => {
    $("#chat-input").value = "/voice ";
    $("#chat-input").focus();
    $("#chat-voice-mode").classList.add("active");
    $("#chat-image-mode").classList.remove("active");
  });

  $("#refresh-button").addEventListener("click", () => refreshStatus(true));
  $("#napcat-refresh").addEventListener("click", () => refreshStatus(true));
  $("#logs-refresh").addEventListener("click", () => refreshStatus(true));
  $("#log-source").addEventListener("change", () => renderLogs(state.status.events));
  $("#next-action-button").addEventListener("click", (event) => runNapcatAction(event.currentTarget.dataset.action, event.currentTarget));
  $("#napcat-main-action").addEventListener("click", (event) => runNapcatAction(event.currentTarget.dataset.action, event.currentTarget));
  $("#install-napcat").addEventListener("click", (event) => runNapcatAction("install", event.currentTarget));
  $("#open-napcat-webui").addEventListener("click", openNapcatLogin);
  $("#napcat-login-close").addEventListener("click", closeNapcatLogin);
  $("#napcat-login-dialog").addEventListener("cancel", (event) => {
    event.preventDefault();
    closeNapcatLogin();
  });
  $("#configure-napcat").addEventListener("click", (event) => runNapcatAction("configure", event.currentTarget));
  $("#restart-napcat").addEventListener("click", (event) => runNapcatAction("restart", event.currentTarget));
  $("#test-napcat").addEventListener("click", (event) => runNapcatAction("test", event.currentTarget));
  $("#start-all-button").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    setButtonBusy(button, true, "启动中");
    try {
      const result = await api("/api/admin/start-all", { method: "POST" });
      state.status = result.status;
      renderStatus();
      toast(result.message);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setButtonBusy(button, false);
    }
  });

  $("#wizard-back").addEventListener("click", () => setWizardStep(state.wizardStep - 1));
  $("#wizard-next").addEventListener("click", () => {
    if (!validateWizardStep()) return;
    if (state.wizardStep === 4) completeWizard();
    else setWizardStep(state.wizardStep + 1);
  });
  $("#setup-close").addEventListener("click", () => $("#setup-dialog").close());
}

async function initialize() {
  try {
    const boot = await api("/api/admin/bootstrap");
    state.config = boot.config;
    state.providers = boot.providers;
    state.status = boot.status;
    fillForms();
    bindEvents();
    renderStatus();
    setWizardStep(1);
    const skipSetupPreview = new URLSearchParams(window.location.search).has("skip-setup");
    if (!modelIsReady() && !skipSetupPreview) $("#setup-dialog").showModal();
    window.setInterval(() => refreshStatus(), 3000);
  } catch (error) {
    toast(`控制台载入失败：${error.message}`, "error");
  }
}

document.addEventListener("DOMContentLoaded", initialize);
