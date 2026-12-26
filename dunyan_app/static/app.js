/* 遁言（Dunyan APP）v2.0 前端交互逻辑 */
(function () {
  const PALACES = ["亲友", "学业", "事业", "财运", "婚姻", "运程", "健康", "性格"];
  let gjPalace = "事业";
  let drPalace = "事业";
  let localDeviceCode = "";
  let contactsCache = [];
  let burnInterval = null;
  let burnSecondsLeft = 0;
  let burnExtended = false;
  let burnPeekRevealed = false;
  let strengthTimer = null;
  let rotateConfirmTimer = null;
  let rotateArmed = false;
  let currentStyle = "classic";

  const metaEl = document.querySelector('meta[name="dunyan-token"]');
  const sessionToken = metaEl ? metaEl.getAttribute("content") || "" : "";
  if (metaEl) metaEl.remove();

  const $ = (id) => document.getElementById(id);

  function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {}, {
      "X-Dunyan-Token": sessionToken,
    });
    return fetch(url, Object.assign({}, options, { headers }));
  }

  async function copyToClipboard(text, opts = {}) {
    const sensitive = Boolean(opts.sensitive);
    const clearAfterSeconds = Number(opts.clearAfterSeconds || 30);
    if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.copyText) {
      window.webkit.messageHandlers.copyText.postMessage({
        text: String(text),
        sensitive,
        clearAfterSeconds,
      });
      return true;
    }
    if (window.chrome && window.chrome.webview && window.chrome.webview.postMessage) {
      window.chrome.webview.postMessage({
        type: "copyText",
        text: String(text),
        sensitive,
        clearAfterSeconds,
      });
      return true;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      if (sensitive) {
        setTimeout(() => {
          navigator.clipboard.writeText("").catch(() => {});
        }, clearAfterSeconds * 1000);
      }
      return true;
    }
    return false;
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function switchView(name) {
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    $(`view-${name}`).classList.add("active");
    if (name !== "duren") {
      burnPlaintextNow(true);
    }
  }

  function renderPalaceRow(containerId, activeName, onPick) {
    const box = $(containerId);
    box.textContent = "";
    PALACES.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "palace-pill" + (p === activeName ? " active" : "");
      btn.textContent = p;
      btn.addEventListener("click", () => {
        onPick(p);
        renderPalaceRow(containerId, p, onPick);
      });
      box.appendChild(btn);
    });
  }

  async function refreshStatus() {
    try {
      const res = await apiFetch("/api/status");
      const data = await res.json();
      if (!data.ok) return;

      localDeviceCode = data.local_device_code;
      contactsCache = data.contacts || [];

      $("home-bj-time").textContent = data.beijing_time_short;
      $("home-bazi").textContent = data.bazi_text;
      $("home-device-code").textContent = localDeviceCode;

      $("gj-bj-time").textContent = data.beijing_time_short;
      $("gj-bazi").textContent = data.bazi_text;
      const shichenWarnEl = $("gj-shichen-warn");
      if (shichenWarnEl) {
        if (typeof data.shichen_minutes_left === "number" && data.shichen_minutes_left <= 10) {
          shichenWarnEl.textContent = `距换时辰约 ${data.shichen_minutes_left} 分钟`;
          shichenWarnEl.classList.remove("hidden");
        } else {
          shichenWarnEl.textContent = "";
          shichenWarnEl.classList.add("hidden");
        }
      }

      $("p-year").textContent = data.pillars.year + "年";
      $("p-month").textContent = data.pillars.month + "月";
      $("p-day").textContent = data.pillars.day + "日";
      $("p-hour").textContent = data.pillars.hour + "时";

      if (!$("dr-time").value) {
        $("dr-time").value = data.beijing_time_short;
      }
      renderContactsDatalist();
    } catch (_) {
      // 忽略单次轮询异常
    }
  }

  function renderContactsDatalist() {
    const dl = $("saved-contacts-list");
    dl.textContent = "";
    const selfOpt = document.createElement("option");
    selfOpt.value = localDeviceCode;
    selfOpt.label = "本机印信";
    dl.appendChild(selfOpt);
    contactsCache.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c.device_code;
      opt.label = c.label;
      dl.appendChild(opt);
    });
  }

  async function checkPassphraseStrength(secret) {
    const bar = $("gj-strength-bar");
    const txt = $("gj-strength-text");
    if (!secret || !secret.trim()) {
      bar.className = "strength-bar";
      txt.className = "strength-text";
      txt.textContent = "建议 ≥52 bit 高熵名讳";
      return;
    }
    try {
      const res = await apiFetch("/api/passphrase/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name_secret: secret }),
      });
      const data = await res.json();
      if (!data.ok) return;
      bar.className = `strength-bar ${data.level}`;
      txt.className = `strength-text ${data.level}`;
      txt.textContent = data.label;
    } catch (_) {
      // 忽略瞬时检测异常
    }
  }

  // ==================== 观己：起卦批命 ====================
  async function generateRecommendedName(kind) {
    try {
      const res = await apiFetch(`/api/random-name?kind=${encodeURIComponent(kind)}`);
      const data = await res.json();
      if (!data.ok || !data.name) {
        showError("gj-error", "生成推荐名讳失败，请重试。");
        return;
      }
      const nameInput = $("gj-name");
      nameInput.value = data.name;
      nameInput.focus();
      nameInput.select();
      hideError("gj-error");
      checkPassphraseStrength(data.name);
      const label = kind === "zh" ? "纯汉字" : "字母数字符号";
      showToast(`已生成高熵${label}名讳（约 ${data.entropy_bits} bit），请点击「复制」或妥善记录`);
    } catch (err) {
      showError("gj-error", `生成失败：${err.message}`);
    }
  }

  function initGuanJi() {
    $("btn-gen-name-ascii").addEventListener("click", () => generateRecommendedName("ascii"));
    $("btn-gen-name-zh").addEventListener("click", () => generateRecommendedName("zh"));

    $("btn-copy-name").addEventListener("click", async () => {
      const val = $("gj-name").value;
      if (!val.trim()) {
        showToast("名讳框为空，请先填写或生成名讳");
        return;
      }
      await copyToClipboard(val, { sensitive: true, clearAfterSeconds: 30 });
      showToast("已隐私标记复制名讳（30 秒后自动清空剪贴板）");
    });

    $("gj-name").addEventListener("input", () => {
      clearTimeout(strengthTimer);
      const val = $("gj-name").value;
      strengthTimer = setTimeout(() => checkPassphraseStrength(val), 120);
    });

    const pt = $("gj-plaintext");
    const counter = $("gj-char-counter");
    const utf8Encoder = typeof TextEncoder !== "undefined" ? new TextEncoder() : null;
    pt.addEventListener("input", () => {
      const val = pt.value;
      if (/^[\x20-\x7E]*$/.test(val)) {
        counter.textContent = `${val.length} / 100 字符`;
        counter.classList.toggle("warn", val.length > 100);
        hideError("gj-error");
        return;
      }
      const hasForbidden = /[\uD800-\uDFFF\u2600-\u27BF\uFE0E\uFE0F\u200D\x00-\x1F\x7F]/.test(val);
      const byteLen = utf8Encoder ? utf8Encoder.encode(val).length : val.length * 3;
      counter.textContent = `UTF-8 ${byteLen} B（约 ≤87 B）`;
      counter.classList.toggle("warn", hasForbidden || byteLen > 120);
      if (hasForbidden) {
        showError("gj-error", "暂不支持 Emoji 或控制字符，请输入中文、英文、数字与常见标点。");
      } else {
        hideError("gj-error");
      }
    });

    $("btn-encrypt").addEventListener("click", async () => {
      hideError("gj-error");
      const plaintext = pt.value;
      const nameSecret = $("gj-name").value;
      const targetCode = $("gj-target-code").value.trim();

      if (!nameSecret.trim()) {
        showError("gj-error", "请填写求测人名讳。");
        return;
      }
      if (!plaintext) {
        showError("gj-error", "请填写求测事由。");
        return;
      }

      const btn = $("btn-encrypt");
      btn.disabled = true;
      btn.textContent = "推演中…";
      try {
        const res = await apiFetch("/api/guanji/encrypt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            plaintext,
            entry: gjPalace,
            name_secret: nameSecret,
            target_device_code: targetCode,
            use_llm: true,
          }),
        });
        const data = await res.json();
        if (!data.ok) {
          showError("gj-error", data.error || "排盘失败");
          return;
        }
        $("gj-result-title").textContent = `【${data.entry_name}宫批注】${data.bazi_text}`;
        $("gj-result-meta").textContent = `北京时间 ${data.beijing_time} · 排盘已成`;
        const out = $("gj-output");
        out.classList.remove("placeholder-text");
        out.textContent = data.fortune_text;
        $("btn-copy-fortune").disabled = false;
        currentStyle = "classic";
        document.querySelectorAll(".style-btn").forEach((b) => {
          b.disabled = false;
          b.classList.toggle("active", b.getAttribute("data-style") === "classic");
        });
        const rephraseBtn = $("btn-rephrase-fortune");
        if (rephraseBtn) rephraseBtn.disabled = false;
        $("gj-foot-note").textContent = "一时辰内卦象有效 · 排盘校核无误";

        if (data.weaver_mode === "llm") {
          showToast("排盘批注已成（自然语言润色校核通过）");
        } else if (data.weaver_mode === "offline_fallback" && data.llm_diagnostic) {
          showToast(`模型润色未生效：${data.llm_diagnostic}（已自动使用离线排盘）`);
        } else {
          showToast("排盘批注已成");
        }
      } catch (err) {
        const msg = String((err && err.message) || err);
        if (msg.includes("Load failed") || msg.includes("Failed to fetch")) {
          showError("gj-error", `请求失败：本地服务连接中断或模型响应超时（${msg}），建议切换更快的模型或使用纯本地离线模式`);
        } else {
          showError("gj-error", `请求失败：${msg}`);
        }
      } finally {
        btn.disabled = false;
        btn.textContent = "起卦批命";
      }
    });

    $("btn-copy-fortune").addEventListener("click", async () => {
      const text = $("gj-output").textContent;
      if (!text) return;
      await copyToClipboard(text, { sensitive: false });
      showToast("已复制批注全文，请在同一时辰内发送");
    });

    async function applyFortuneStyle(style) {
      const out = $("gj-output");
      if (!out || out.classList.contains("placeholder-text")) return;
      const currentText = out.textContent;
      if (!currentText.trim()) return;
      try {
        const res = await apiFetch("/api/guanji/reformat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fortune_text: currentText, style }),
        });
        const data = await res.json();
        if (!data.ok || !data.fortune_text) {
          showToast(data.error || "切换排版失败");
          return;
        }
        currentStyle = data.style || style;
        out.textContent = data.fortune_text;
        document.querySelectorAll(".style-btn").forEach((b) => {
          b.classList.toggle("active", b.getAttribute("data-style") === currentStyle);
        });
        showToast(
          style === currentStyle ? "已更新批注措辞与排版（密文核心未变）" : "已切换古风排版样式"
        );
      } catch (err) {
        showToast(`切换失败：${err.message}`);
      }
    }

    document.querySelectorAll(".style-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const st = btn.getAttribute("data-style") || "classic";
        applyFortuneStyle(st);
      });
    });

    const rephraseBtn = $("btn-rephrase-fortune");
    if (rephraseBtn) {
      rephraseBtn.addEventListener("click", () => applyFortuneStyle(currentStyle));
    }
  }

  // ==================== 读人：离线推演 + 阅后即焚 ====================
  function burnPlaintextNow(silent = false) {
    if (burnInterval) {
      clearInterval(burnInterval);
      burnInterval = null;
    }
    burnSecondsLeft = 0;
    burnExtended = false;
    burnPeekRevealed = false;
    const card = $("burn-card");
    const reveal = $("dr-reveal");
    card.classList.add("dormant");
    card.classList.remove("blurred");
    card.classList.remove("peek-masked");
    $("burn-timer").classList.add("hidden");
    $("btn-burn-now").classList.add("hidden");
    const peekBtn = $("btn-peek-toggle");
    if (peekBtn) {
      peekBtn.classList.add("hidden");
      peekBtn.textContent = "显示原意";
    }
    const extendBtn = $("btn-burn-extend");
    if (extendBtn) {
      extendBtn.classList.add("hidden");
      extendBtn.disabled = false;
      extendBtn.textContent = "+30s 续读";
    }
    reveal.textContent = silent
      ? "等待解卦推演……推演后将在此呈现原意，15 秒后自动焚毁清屏。"
      : "已焚毁清屏。此卦天机已泄，不可复测。";
  }

  function showRevealedPlaintext(englishText) {
    burnPlaintextNow(true);
    const card = $("burn-card");
    const reveal = $("dr-reveal");
    const timerEl = $("burn-timer");
    const burnBtn = $("btn-burn-now");

    card.classList.remove("dormant");
    card.classList.add("peek-masked");
    burnPeekRevealed = false;
    reveal.textContent = englishText;
    burnSecondsLeft = 15;
    timerEl.textContent = `倒计时 ${burnSecondsLeft}s`;
    timerEl.classList.remove("hidden");
    burnBtn.classList.remove("hidden");
    const peekBtn = $("btn-peek-toggle");
    if (peekBtn) {
      peekBtn.textContent = "显示原意";
      peekBtn.classList.remove("hidden");
    }
    const extendBtn = $("btn-burn-extend");
    if (extendBtn) {
      extendBtn.disabled = false;
      extendBtn.textContent = "+30s 续读";
      extendBtn.classList.remove("hidden");
    }

    burnInterval = setInterval(() => {
      burnSecondsLeft -= 1;
      if (burnSecondsLeft <= 0) {
        burnPlaintextNow(false);
        showToast("阅后即焚倒计时结束，已自动清屏");
      } else {
        timerEl.textContent = `倒计时 ${burnSecondsLeft}s`;
      }
    }, 1000);
  }

  function shiftBeijingTimeStr(str, deltaHours) {
    const m = /^(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?$/.exec((str || "").trim());
    if (!m) return null;
    const year = Number(m[1]);
    const month = Number(m[2]);
    const day = Number(m[3]);
    const hour = Number(m[4]);
    const minute = Number(m[5] || "0");
    const dt = new Date(Date.UTC(year, month - 1, day, hour + deltaHours, minute));
    const pad = (n) => String(n).padStart(2, "0");
    return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())} ${pad(dt.getUTCHours())}:${pad(dt.getUTCMinutes())}`;
  }

  function initDuRen() {
    const pasteBox = $("dr-fortune");
    const inspectEl = $("dr-paste-inspect");
    let inspectTimer = null;

    async function runInspect(text) {
      if (!inspectEl) return;
      if (!text.trim()) {
        inspectEl.textContent = "";
        inspectEl.className = "paste-inspect";
        return;
      }
      try {
        const res = await apiFetch("/api/duren/inspect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fortune_text: text }),
        });
        const data = await res.json();
        if (!data.ok) return;
        inspectEl.textContent = data.message || "";
        inspectEl.className =
          "paste-inspect " + (data.status === "ok" ? "ok" : data.status === "empty" ? "" : "warn");
      } catch (_) {
        // 忽略只读预扫瞬时异常
      }
    }

    pasteBox.addEventListener("input", () => {
      $("dr-paste-count").textContent = `字数：${pasteBox.value.length}`;
      clearTimeout(inspectTimer);
      const val = pasteBox.value;
      inspectTimer = setTimeout(() => runInspect(val), 200);
    });

    $("btn-clear-paste").addEventListener("click", () => {
      pasteBox.value = "";
      $("dr-paste-count").textContent = "字数：0";
      clearTimeout(inspectTimer);
      if (inspectEl) {
        inspectEl.textContent = "";
        inspectEl.className = "paste-inspect";
      }
      hideError("dr-error");
    });

    const shiftTime = (deltaHours) => {
      const timeInput = $("dr-time");
      const shifted = shiftBeijingTimeStr(timeInput.value, deltaHours);
      if (!shifted) {
        showError("dr-error", "北京时间格式无效，示例：2026-12-19 21:18");
        return;
      }
      hideError("dr-error");
      timeInput.value = shifted;
      showToast(`已调整为 ${shifted}（${deltaHours > 0 ? "+1" : "-1"} 时辰）`);
    };
    const prevBtn = $("btn-time-prev");
    const nextBtn = $("btn-time-next");
    if (prevBtn) prevBtn.addEventListener("click", () => shiftTime(-2));
    if (nextBtn) nextBtn.addEventListener("click", () => shiftTime(2));

    const burnCard = $("burn-card");
    burnCard.addEventListener("copy", (e) => e.preventDefault());
    burnCard.addEventListener("contextmenu", (e) => e.preventDefault());
    window.addEventListener("blur", () => {
      if (!burnCard.classList.contains("dormant")) {
        burnCard.classList.add("blurred");
      }
    });
    window.addEventListener("focus", () => burnCard.classList.remove("blurred"));
    document.addEventListener("visibilitychange", () => {
      if (document.hidden && !burnCard.classList.contains("dormant")) {
        burnCard.classList.add("blurred");
      }
    });

    $("btn-burn-now").addEventListener("click", () => {
      burnPlaintextNow(false);
      showToast("已立即焚毁并清屏");
    });

    const togglePeekMask = () => {
      if (burnCard.classList.contains("dormant")) return;
      burnPeekRevealed = !burnPeekRevealed;
      burnCard.classList.toggle("peek-masked", !burnPeekRevealed);
      const peekBtn = $("btn-peek-toggle");
      if (peekBtn) peekBtn.textContent = burnPeekRevealed ? "隐藏遮罩" : "显示原意";
    };
    const peekBtnEl = $("btn-peek-toggle");
    if (peekBtnEl) peekBtnEl.addEventListener("click", togglePeekMask);
    $("dr-reveal").addEventListener("click", togglePeekMask);

    const extendBtnEl = $("btn-burn-extend");
    if (extendBtnEl) {
      extendBtnEl.addEventListener("click", () => {
        if (burnExtended || burnSecondsLeft <= 0) return;
        burnExtended = true;
        burnSecondsLeft += 30;
        $("burn-timer").textContent = `倒计时 ${burnSecondsLeft}s`;
        extendBtnEl.disabled = true;
        extendBtnEl.textContent = "已续读";
        showToast("已延长 30 秒阅读时间（仅限一次）");
      });
    }

    $("btn-decrypt").addEventListener("click", async () => {
      hideError("dr-error");
      const fortuneText = pasteBox.value.trim();
      const nameSecret = $("dr-name").value;
      const sentTime = $("dr-time").value.trim();

      if (!fortuneText) {
        showError("dr-error", "请先粘贴命理批注全文。");
        return;
      }
      if (!nameSecret.trim()) {
        showError("dr-error", "请填写命主名讳。");
        return;
      }
      if (!sentTime) {
        showError("dr-error", "请填写起卦北京时间（如 2026-12-19 21:18）。");
        return;
      }

      const btn = $("btn-decrypt");
      btn.disabled = true;
      btn.textContent = "推演中…";
      try {
        const res = await apiFetch("/api/duren/decrypt", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            fortune_text: fortuneText,
            entry: drPalace,
            name_secret: nameSecret,
            sent_beijing_time: sentTime,
          }),
        });
        const data = await res.json();
        if (!data.ok) {
          showError("dr-error", data.error || "推演失败");
          return;
        }
        showRevealedPlaintext(data.english_plaintext);
        showToast("解卦成功，已开启 15 秒阅后即焚");
      } catch (err) {
        showError("dr-error", `请求失败：${err.message}`);
      } finally {
        btn.disabled = false;
        btn.textContent = "解卦推演";
      }
    });
  }

  // ==================== 设置弹窗 ====================
  function renderContactsList() {
    const ul = $("contacts-list");
    ul.textContent = "";
    contactsCache.forEach((c, idx) => {
      const li = document.createElement("li");
      const wrap = document.createElement("span");
      const strong = document.createElement("strong");
      strong.textContent = c.label;
      const sep = document.createTextNode(" · ");
      const code = document.createElement("code");
      code.textContent = c.device_code;
      wrap.appendChild(strong);
      wrap.appendChild(sep);
      wrap.appendChild(code);
      li.appendChild(wrap);
      const del = document.createElement("button");
      del.type = "button";
      del.className = "text-btn";
      del.textContent = "移除";
      del.addEventListener("click", () => {
        contactsCache.splice(idx, 1);
        renderContactsList();
      });
      li.appendChild(del);
      ul.appendChild(li);
    });
  }

  const LLM_PRESETS = {
    deepseek: { protocol: "openai", base_url: "https://api.deepseek.com", model: "deepseek-chat" },
    openai: { protocol: "openai", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    qwen: { protocol: "openai", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
    kimi: { protocol: "openai", base_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
    openrouter: { protocol: "openai", base_url: "https://openrouter.ai/api/v1", model: "openai/gpt-4o-mini" },
    anthropic: { protocol: "anthropic", base_url: "https://api.anthropic.com", model: "claude-3-5-sonnet-latest" },
    gemini: { protocol: "gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.5-flash" },
    ollama: { protocol: "openai", base_url: ["http:", "", "127.0.0.1:11434", "v1"].join("/"), model: "qwen2.5:7b" },
    lmstudio: { protocol: "openai", base_url: ["http:", "", "127.0.0.1:1234", "v1"].join("/"), model: "" },
    llamacpp: { protocol: "openai", base_url: ["http:", "", "127.0.0.1:8080", "v1"].join("/"), model: "" },
    vllm: { protocol: "openai", base_url: ["http:", "", "127.0.0.1:8000", "v1"].join("/"), model: "" },
  };
  const LOCAL_PRESET_KEYS = new Set(["ollama", "lmstudio", "llamacpp", "vllm"]);

  function detectPresetKey(llm) {
    const proto = (llm.protocol || "openai").toLowerCase();
    const url = (llm.base_url || "").trim().replace(/\/+$/, "").toLowerCase();
    if (!url) return "custom";
    for (const [key, preset] of Object.entries(LLM_PRESETS)) {
      const pUrl = preset.base_url.replace(/\/+$/, "").toLowerCase();
      if (preset.protocol === proto && (url === pUrl || url === pUrl.replace(/\/v1$/, ""))) {
        return key;
      }
    }
    return "custom";
  }

  function updateKeyPlaceholder(presetKey) {
    const keyInput = $("set-llm-key");
    if (!keyInput) return;
    keyInput.placeholder = LOCAL_PRESET_KEYS.has(presetKey)
      ? "本地部署无需 API Key（可留空）"
      : "sk-...";
  }

  function syncModePanel() {
    const isLlm = $("mode-llm").checked;
    $("llm-config-panel").classList.toggle("hidden", !isLlm);
  }

  function resetRotateButton() {
    rotateArmed = false;
    clearTimeout(rotateConfirmTimer);
    const btn = $("btn-rotate-identity");
    if (btn) btn.textContent = "轮换印信";
  }

  async function openSettings() {
    resetRotateButton();
    const res = await apiFetch("/api/settings");
    const data = await res.json();
    if (!data.ok) return;
    $("set-local-code").textContent = data.local_device_code;
    const mode = data.llm.mode === "llm" ? "llm" : "offline";
    $("mode-offline").checked = mode === "offline";
    $("mode-llm").checked = mode === "llm";
    const detectedPreset = detectPresetKey(data.llm);
    $("set-llm-preset").value = detectedPreset;
    $("set-llm-protocol").value = data.llm.protocol || "openai";
    $("set-llm-url").value = data.llm.base_url || "";
    $("set-llm-model").value = data.llm.model || "";
    $("set-llm-key").value = data.llm.api_key || "";
    updateKeyPlaceholder(detectedPreset);
    $("test-llm-status").textContent = "";
    $("test-llm-status").className = "test-llm-status";
    syncModePanel();
    contactsCache = data.contacts || [];
    renderContactsList();
    $("settings-modal").classList.remove("hidden");
  }

  function initSettings() {
    const openers = [$("btn-open-settings"), ...document.querySelectorAll(".open-settings-btn")];
    openers.forEach((el) => el && el.addEventListener("click", openSettings));

    $("mode-offline").addEventListener("change", syncModePanel);
    $("mode-llm").addEventListener("change", syncModePanel);

    $("set-llm-preset").addEventListener("change", () => {
      const key = $("set-llm-preset").value;
      updateKeyPlaceholder(key);
      const preset = LLM_PRESETS[key];
      if (!preset) return;
      $("set-llm-protocol").value = preset.protocol;
      $("set-llm-url").value = preset.base_url;
      $("set-llm-model").value = preset.model;
      if (LOCAL_PRESET_KEYS.has(key) && $("set-llm-key").value === "********") {
        $("set-llm-key").value = "";
      }
    });

    const discoverBtn = $("btn-discover-models");
    if (discoverBtn) {
      discoverBtn.addEventListener("click", async () => {
        const statusEl = $("test-llm-status");
        const datalist = $("discovered-models-list");
        discoverBtn.disabled = true;
        statusEl.className = "test-llm-status";
        statusEl.textContent = "正在探测可用模型…";
        try {
          const res = await apiFetch("/api/settings/discover-models", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              llm: {
                mode: "llm",
                protocol: $("set-llm-protocol").value,
                base_url: $("set-llm-url").value.trim(),
                model: $("set-llm-model").value.trim(),
                api_key: $("set-llm-key").value.trim(),
              },
            }),
          });
          const data = await res.json();
          if (!data.ok || !Array.isArray(data.models) || data.models.length === 0) {
            statusEl.className = "test-llm-status err";
            statusEl.textContent = data.message || "未发现可用模型";
            return;
          }
          datalist.textContent = "";
          data.models.forEach((m) => {
            const opt = document.createElement("option");
            opt.value = m;
            datalist.appendChild(opt);
          });
          if (!$("set-llm-model").value.trim()) {
            $("set-llm-model").value = data.models[0];
          }
          statusEl.className = "test-llm-status ok";
          statusEl.textContent = `${data.message}，可在模型框下拉选择`;
        } catch (err) {
          statusEl.className = "test-llm-status err";
          statusEl.textContent = `拉取失败：${err.message}`;
        } finally {
          discoverBtn.disabled = false;
        }
      });
    }

    $("btn-close-settings").addEventListener("click", () => {
      resetRotateButton();
      $("settings-modal").classList.add("hidden");
    });

    $("btn-copy-local-code").addEventListener("click", async () => {
      if (!localDeviceCode) return;
      await copyToClipboard(localDeviceCode, { sensitive: false });
      showToast("已复制本机 X25519 印信");
    });

    $("btn-copy-code-modal").addEventListener("click", async () => {
      if (!localDeviceCode) return;
      await copyToClipboard(localDeviceCode, { sensitive: false });
      showToast("已复制本机 X25519 印信");
    });

    $("btn-rotate-identity").addEventListener("click", async () => {
      const btn = $("btn-rotate-identity");
      if (!rotateArmed) {
        rotateArmed = true;
        const graceHours = Number($("set-rotate-grace") ? $("set-rotate-grace").value : 0);
        btn.textContent = graceHours > 0 ? "确认轮换(保留过渡)?" : "确认销毁旧私钥?";
        clearTimeout(rotateConfirmTimer);
        rotateConfirmTimer = setTimeout(resetRotateButton, 4000);
        return;
      }
      resetRotateButton();
      btn.disabled = true;
      try {
        const graceHours = Number($("set-rotate-grace") ? $("set-rotate-grace").value : 0);
        const res = await apiFetch("/api/identity/rotate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ grace_hours: graceHours }),
        });
        const data = await res.json();
        if (!data.ok || !data.local_device_code) {
          showToast(data.error || "轮换印信失败");
          return;
        }
        localDeviceCode = data.local_device_code;
        $("home-device-code").textContent = localDeviceCode;
        $("set-local-code").textContent = localDeviceCode;
        renderContactsDatalist();
        showToast(
          data.grace_hours > 0
            ? `已轮换本机印信，旧私钥将在 ${data.grace_hours} 小时后自动销毁`
            : "已轮换本机 X25519 印信，旧私钥已永久销毁"
        );
      } catch (err) {
        showToast(`轮换失败：${err.message}`);
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-add-contact").addEventListener("click", () => {
      const label = $("new-contact-label").value.trim();
      const code = $("new-contact-code").value.trim();
      if (!label || !code) return;
      contactsCache.push({ label, device_code: code });
      $("new-contact-label").value = "";
      $("new-contact-code").value = "";
      renderContactsList();
    });

    $("btn-test-llm").addEventListener("click", async () => {
      const statusEl = $("test-llm-status");
      const btn = $("btn-test-llm");
      btn.disabled = true;
      statusEl.className = "test-llm-status";
      statusEl.textContent = "正在直连测试…";
      try {
        const res = await apiFetch("/api/settings/test-llm", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            llm: {
              mode: "llm",
              protocol: $("set-llm-protocol").value,
              base_url: $("set-llm-url").value.trim(),
              model: $("set-llm-model").value.trim(),
              api_key: $("set-llm-key").value.trim(),
            },
          }),
        });
        const ct = res.headers.get("content-type") || "";
        if (!ct.includes("application/json")) {
          statusEl.className = "test-llm-status err";
          statusEl.textContent = "本地服务未重启，请重新启动遁言";
          return;
        }
        const data = await res.json();
        statusEl.className = "test-llm-status " + (data.ok ? "ok" : "err");
        statusEl.textContent = data.message || (data.ok ? "连接成功" : "连接失败");
      } catch (err) {
        statusEl.className = "test-llm-status err";
        statusEl.textContent = `测试失败：${err.message}`;
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-save-settings").addEventListener("click", async () => {
      const payload = {
        llm: {
          mode: $("mode-llm").checked ? "llm" : "offline",
          protocol: $("set-llm-protocol").value,
          base_url: $("set-llm-url").value.trim(),
          model: $("set-llm-model").value.trim(),
          api_key: $("set-llm-key").value.trim(),
        },
        contacts: contactsCache,
      };
      const res = await apiFetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        resetRotateButton();
        $("settings-modal").classList.add("hidden");
        renderContactsDatalist();
        showToast(payload.llm.mode === "llm" ? "已切换至自定义大模型润色模式" : "已切换至纯本地离线模式");
      } else {
        showToast(data.error || "保存失败");
      }
    });
  }

  function showError(id, msg) {
    const el = $(id);
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function hideError(id) {
    $(id).classList.add("hidden");
  }

  function initGuideModal() {
    const modal = $("guide-modal");
    if (!modal) return;
    const open = () => modal.classList.remove("hidden");
    const close = () => modal.classList.add("hidden");
    [$("btn-open-guide"), $("btn-open-guide-inline")].forEach((el) => el && el.addEventListener("click", open));
    [$("btn-close-guide"), $("btn-confirm-guide")].forEach((el) => el && el.addEventListener("click", close));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) close();
    });
  }

  // ==================== 启动初始化 ====================
  $("enter-guanji").addEventListener("click", () => switchView("guanji"));
  $("enter-duren").addEventListener("click", () => switchView("duren"));
  document.querySelectorAll("[data-nav='home']").forEach((btn) =>
    btn.addEventListener("click", () => switchView("home"))
  );

  renderPalaceRow("gj-palaces", gjPalace, (p) => (gjPalace = p));
  renderPalaceRow("dr-palaces", drPalace, (p) => (drPalace = p));
  initGuanJi();
  initDuRen();
  initSettings();
  initGuideModal();
  refreshStatus();
  setInterval(refreshStatus, 15000);
})();
