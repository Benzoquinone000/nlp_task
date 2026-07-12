const modeLabels = {
  search: {
    label: "关键词",
    placeholder: "人工智能,校园生活",
  },
  detail: {
    label: "视频链接或 ID",
    placeholder: "https://www.douyin.com/video/...",
  },
  creator: {
    label: "创作者链接或 ID",
    placeholder: "https://www.douyin.com/user/...",
  },
};

const stateLabels = {
  idle: "空闲",
  starting: "启动中",
  running: "运行中",
  stopping: "停止中",
  stopped: "已停止",
  succeeded: "已完成",
  failed: "失败",
};

const modeNames = {
  search: "关键词",
  detail: "指定视频",
  creator: "创作者",
};

const elements = {
  form: document.querySelector("#crawlForm"),
  modeControl: document.querySelector("#modeControl"),
  loginControl: document.querySelector("#loginControl"),
  targetInput: document.querySelector("#targetInput"),
  targetLabel: document.querySelector("#targetLabel"),
  startPageRow: document.querySelector("#startPageRow"),
  startPage: document.querySelector("#startPage"),
  storage: document.querySelector("#storageSelect"),
  cookieField: document.querySelector("#cookieField"),
  cookieInput: document.querySelector("#cookieInput"),
  showCookie: document.querySelector("#showCookie"),
  loginWarning: document.querySelector("#loginWarning"),
  browserLogin: document.querySelector("#browserLogin"),
  browserLoginLink: document.querySelector("#browserLoginLink"),
  resetLoginButton: document.querySelector("#resetLoginButton"),
  comments: document.querySelector("#commentsToggle"),
  subComments: document.querySelector("#subCommentsToggle"),
  headless: document.querySelector("#headlessToggle"),
  startButton: document.querySelector("#startButton"),
  stopButton: document.querySelector("#stopButton"),
  formError: document.querySelector("#formError"),
  statusBadge: document.querySelector("#statusBadge"),
  statusText: document.querySelector("#statusText"),
  summaryState: document.querySelector("#summaryState"),
  summaryElapsed: document.querySelector("#summaryElapsed"),
  summaryMode: document.querySelector("#summaryMode"),
  summaryFiles: document.querySelector("#summaryFiles"),
  logOutput: document.querySelector("#logOutput"),
  autoScroll: document.querySelector("#autoScroll"),
  fileTableBody: document.querySelector("#fileTableBody"),
  refreshButton: document.querySelector("#refreshButton"),
  qrPreview: document.querySelector("#qrPreview"),
  qrImage: document.querySelector("#qrImage"),
  qrLink: document.querySelector("#qrLink"),
  toast: document.querySelector("#toast"),
};

let selectedMode = "search";
let selectedLogin = "cookie";
let toastTimer = null;
let lastLogSequence = -1;
let previousTaskActive = false;

function selectSegment(container, value) {
  container.querySelectorAll("button").forEach((button) => {
    button.setAttribute("aria-selected", String(button.dataset.value === value));
  });
}

function updateMode(value) {
  selectedMode = value;
  selectSegment(elements.modeControl, value);
  elements.targetLabel.textContent = modeLabels[value].label;
  elements.targetInput.placeholder = modeLabels[value].placeholder;
  elements.startPageRow.hidden = value !== "search";
}

function updateLogin(value) {
  selectedLogin = value;
  selectSegment(elements.loginControl, value);
  elements.cookieField.hidden = value !== "cookie";
  if (value !== "cookie") {
    elements.cookieInput.value = "";
  }
  const browserLogin = value === "qrcode";
  elements.browserLogin.hidden = !browserLogin;
  elements.headless.disabled = browserLogin;
  if (browserLogin) elements.headless.checked = false;
  updateLoginWarning();
}

function updateLoginWarning() {
  const showWarning = selectedLogin === "qrcode";
  elements.loginWarning.hidden = !showWarning;
  elements.loginWarning.textContent = showWarning
    ? "启动任务后打开登录浏览器，扫码或手动完成验证码。"
    : "";
}

function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.hidden = false;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    elements.toast.hidden = true;
  }, 3200);
}

function formatElapsed(totalSeconds) {
  const seconds = Math.max(0, Number(totalSeconds) || 0);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  const prefix = hours ? `${String(hours).padStart(2, "0")}:` : "";
  return `${prefix}${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function formatTime(value) {
  if (!value) return "-";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

function renderFiles(files) {
  elements.summaryFiles.textContent = String(files.length);
  if (!files.length) {
    elements.fileTableBody.innerHTML = '<tr><td colspan="4" class="empty-cell">暂无结果文件</td></tr>';
    return;
  }

  elements.fileTableBody.replaceChildren(...files.slice(0, 50).map((file) => {
    const row = document.createElement("tr");
    const nameCell = document.createElement("td");
    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = file.name;
    name.title = file.name;
    const path = document.createElement("span");
    path.className = "file-path";
    path.textContent = file.path;
    nameCell.append(name, path);

    const sizeCell = document.createElement("td");
    sizeCell.textContent = file.size_label;
    const timeCell = document.createElement("td");
    timeCell.textContent = formatTime(file.modified_at);
    const actionCell = document.createElement("td");
    const link = document.createElement("a");
    link.className = "download-link";
    link.href = file.download_url;
    link.textContent = file.name.endsWith(".png") ? "打开" : "下载";
    if (file.name.endsWith(".png")) {
      link.target = "_blank";
      link.rel = "noreferrer";
    }
    actionCell.append(link);
    row.append(nameCell, sizeCell, timeCell, actionCell);
    return row;
  }));
}

function renderLogs(logs) {
  const latestSequence = logs.length ? logs[logs.length - 1].sequence : 0;
  if (latestSequence === lastLogSequence) return;
  const nearBottom = elements.logOutput.scrollHeight - elements.logOutput.scrollTop - elements.logOutput.clientHeight < 60;
  elements.logOutput.textContent = logs.length
    ? logs.map((entry) => `[${formatTime(entry.timestamp)}] ${entry.text}`).join("\n")
    : "等待任务启动...";
  lastLogSequence = latestSequence;
  if (elements.autoScroll.checked || nearBottom) {
    elements.logOutput.scrollTop = elements.logOutput.scrollHeight;
  }
}

function renderStatus(status) {
  const label = stateLabels[status.state] || status.state;
  elements.statusBadge.dataset.state = status.state;
  elements.statusText.textContent = label;
  elements.summaryState.textContent = label;
  elements.summaryElapsed.textContent = formatElapsed(status.elapsed_seconds);
  elements.summaryMode.textContent = status.config ? modeNames[status.config.mode] : "未开始";
  elements.startButton.disabled = status.active;
  elements.stopButton.disabled = !status.active;
  if (previousTaskActive && !status.active && status.state === "failed") {
    showToast("采集失败，请查看运行日志");
  }
  previousTaskActive = status.active;
  renderLogs(status.logs || []);
  renderFiles(status.files || []);

  if (status.browser_login_url) {
    elements.browserLoginLink.href = status.browser_login_url;
  }

  const showQr = selectedLogin === "qrcode" && status.qr_ready;
  elements.qrPreview.hidden = !showQr;
  if (showQr) {
    const url = `${status.qr_url}?t=${Date.now()}`;
    elements.qrImage.src = url;
    elements.qrLink.href = url;
  }
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.error || `请求失败 (${response.status})`);
  }
  return payload;
}

async function refreshStatus(showErrors = false) {
  try {
    renderStatus(await requestJson("/api/status"));
  } catch (error) {
    if (showErrors) showToast(error.message);
  }
}

elements.modeControl.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-value]");
  if (button) updateMode(button.dataset.value);
});

elements.loginControl.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-value]");
  if (button) updateLogin(button.dataset.value);
});

elements.showCookie.addEventListener("change", () => {
  elements.cookieInput.type = elements.showCookie.checked ? "text" : "password";
});

elements.comments.addEventListener("change", () => {
  elements.subComments.disabled = !elements.comments.checked;
  if (!elements.comments.checked) elements.subComments.checked = false;
});

elements.headless.addEventListener("change", updateLoginWarning);

elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.formError.textContent = "";
  const payload = {
    mode: selectedMode,
    target: elements.targetInput.value.trim(),
    login_type: selectedLogin,
    cookie: elements.cookieInput.value,
    comments: elements.comments.checked,
    sub_comments: elements.subComments.checked,
    headless: elements.headless.checked,
    storage: elements.storage.value,
    start_page: Number(elements.startPage.value || 1),
  };

  try {
    const status = await requestJson("/api/crawls/start", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    elements.cookieInput.value = "";
    renderStatus(status);
    showToast(selectedLogin === "qrcode" ? "任务已启动，请打开登录浏览器" : "采集任务已启动");
  } catch (error) {
    elements.formError.textContent = error.message;
  }
});

elements.stopButton.addEventListener("click", async () => {
  try {
    renderStatus(await requestJson("/api/crawls/stop", {
      method: "POST",
      body: "{}",
    }));
    showToast("正在停止任务");
  } catch (error) {
    showToast(error.message);
  }
});

elements.resetLoginButton.addEventListener("click", async () => {
  if (!window.confirm("确认清除已保存的抖音登录状态？")) return;
  try {
    renderStatus(await requestJson("/api/login/reset", {
      method: "POST",
      body: "{}",
    }));
    showToast("登录状态已重置");
  } catch (error) {
    showToast(error.message);
  }
});

elements.refreshButton.addEventListener("click", () => refreshStatus(true));

updateMode("search");
updateLogin("cookie");
refreshStatus(true);
window.setInterval(() => refreshStatus(false), 1000);
