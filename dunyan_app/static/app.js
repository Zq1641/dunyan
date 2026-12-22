/* 遁言（Dunyan APP）v2.0 前端交互逻辑 */
(function () {
  const PALACES = ["亲友", "学业", "事业", "财运", "婚姻", "运程", "健康", "性格"];
  let gjPalace = "事业";
  let drPalace = "事业";
  let localDeviceCode = "";
  let contactsCache = [];
  let burnInterval = null;
  let burnSecondsLeft = 0;
  let strengthTimer = null;
  let rotateConfirmTimer = null;
  let rotateArmed = false;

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
    pt.addEventListener("input", () => {
      const val = pt.value;
      counter.textContent = `${val.length} / 100`;
      const hasNonAscii = /[^\x20-\x7E]/.test(val);
      counter.classList.toggle("warn", hasNonAscii || val.length > 100);
      if (hasNonAscii) {
        showError("gj-error", "所填字符格式不符，请检查输入内容。");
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
        $("gj-foot-note").textContent = "一时辰内卦象有效 · 排盘校核无误";

        if (data.weaver_mode === "llm") {
          showToast("排盘批注已成（自然语言润色校核通过）");
        } else if (data.weaver_mode === "offline_fallback" && data.llm_diagnostic) {
          showToast(`模型润色未生效：${data.llm_diagnostic}（已自动使用离线排盘）`);
        } else {
          showToast("排盘批注已成");
        }
      } catch (err) {
        showError("gj-error", `请求失败：${err.message}`);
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
  }

  // ==================== 读人：离线推演 + 阅后即焚 ====================
  function burnPlaintextNow(silent = false) {
    if (burnInterval) {
      clearInterval(burnInterval);
      burnInterval = null;
    }
    burnSecondsLeft = 0;
    const card = $("burn-card");
    const reveal = $("dr-reveal");
    card.classList.add("dormant");
    card.classList.remove("blurred");
    $("burn-timer").classList.add("hidden");
    $("btn-burn-now").classList.add("hidden");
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
    reveal.textContent = englishText;
    burnSecondsLeft = 15;
    timerEl.textContent = `倒计时 ${burnSecondsLeft}s`;
    timerEl.classList.remove("hidden");
    burnBtn.classList.remove("hidden");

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

  function initDuRen() {
    const pasteBox = $("dr-fortune");
    pasteBox.addEventListener("input", () => {
      $("dr-paste-count").textContent = `字数：${pasteBox.value.length}`;
    });

    $("btn-clear-paste").addEventListener("click", () => {
      pasteBox.value = "";
      $("dr-paste-count").textContent = "字数：0";
      hideError("dr-error");
    });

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
  };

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
    $("set-llm-preset").value = "custom";
    $("set-llm-protocol").value = data.llm.protocol || "openai";
    $("set-llm-url").value = data.llm.base_url || "";
    $("set-llm-model").value = data.llm.model || "";
    $("set-llm-key").value = data.llm.api_key || "";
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
      const preset = LLM_PRESETS[key];
      if (!preset) return;
      $("set-llm-protocol").value = preset.protocol;
      $("set-llm-url").value = preset.base_url;
      $("set-llm-model").value = preset.model;
    });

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
        btn.textContent = "确认销毁旧私钥?";
        clearTimeout(rotateConfirmTimer);
        rotateConfirmTimer = setTimeout(resetRotateButton, 4000);
        return;
      }
      resetRotateButton();
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/identity/rotate", { method: "POST", body: "{}" });
        const data = await res.json();
        if (!data.ok || !data.local_device_code) {
          showToast(data.error || "轮换印信失败");
          return;
        }
        localDeviceCode = data.local_device_code;
        $("home-device-code").textContent = localDeviceCode;
        $("set-local-code").textContent = localDeviceCode;
        renderContactsDatalist();
        showToast("已轮换本机 X25519 印信，旧私钥已永久销毁");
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
  refreshStatus();
  setInterval(refreshStatus, 15000);
})();
