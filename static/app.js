/* ==========================================================================
   KathaCast Lab v2 — Core OS Controller (app.js)
   Theme · Workspace Router · ⌘K FTS5 Search · Campaign Studio · Brand Voices
   Saaras v4 Voice-to-Log Capture · Exports (.md / .json)
   ========================================================================== */

(() => {
  "use strict";

  const THEME_KEY = "kathacast_v2_theme";

  const PRESETS = {
    mandi: [
      "- Built a voice-first helper for neighborhood mandi vendors in 18 hours",
      "- Vendors speak prices in mixed Hindi + English; app prints crisp daily ledgers",
      "- Cut audio-to-reply latency from 2.9s to 720ms by trimming silence chunks",
      "- Hit a brutal 3 AM bug where 'das kilo pyaaz' parsed as 2 items",
      "- Used Sarvam 105B for cleanup, Mayura for regional text & Bulbul v3 for confirmation",
      "- Tested with 2 shop owners outside the venue — both asked for WhatsApp export",
    ].join("\n"),
    ocr: [
      "- Built an instant handwritten-notes-to-flashcards pipeline during the hackathon",
      "- First version hallucinated math symbols and took 6 seconds per page",
      "- Switched to structured JSON extraction + smaller prompt window -> 1.4s per page",
      "- Added confidence check so shaky lines get flagged instead of silently guessed",
      "- Turned 12 pages of organic chemistry notes into 38 study cards in one demo",
    ].join("\n"),
    debugger: [
      "- Shipped PR Whisperer: turns chaotic hackathon git diffs into 3-line reviewer summaries",
      "- Added Sarvam Prism hook scoring to catch vague commit titles before merge",
      "- Found that engineers actually prefer blunt risk callouts over polite paragraphs",
      "- Zero dashboards — lives right inside a crisp single-page web studio",
      "- 4 teammates used it on our own repo during the final 3 hours before submission",
    ].join("\n"),
  };

  const FALLBACK_MODELS = [
    { id: "sarvam-105b-conversations", label: "Sarvam 105B", sublabel: "Conversations" },
    { id: "sarvam-105b", label: "Sarvam 105B", sublabel: "Reasoning" },
    { id: "glm5.3-flash", label: "GLM 5.3", sublabel: "Flash" },
    { id: "gemma4", label: "Gemma 4", sublabel: "Open" },
    { id: "qwen38-27b", label: "Qwen 3.8", sublabel: "27B" },
    { id: "deepseekv4.1-flash-1017", label: "DeepSeek V4.1", sublabel: "Flash" },
  ];

  const FALLBACK_LANGS = [
    { code: "en-IN", label: "English (India)" },
    { code: "hi-IN", label: "Hindi / Hinglish" },
    { code: "bn-IN", label: "Bengali" },
    { code: "ta-IN", label: "Tamil" },
    { code: "te-IN", label: "Telugu" },
    { code: "kn-IN", label: "Kannada" },
    { code: "ml-IN", label: "Malayalam" },
    { code: "mr-IN", label: "Marathi" },
    { code: "gu-IN", label: "Gujarati" },
    { code: "pa-IN", label: "Punjabi" },
    { code: "od-IN", label: "Odia" },
  ];

  const state = {
    activeView: "campaign",
    models: FALLBACK_MODELS.slice(),
    languages: FALLBACK_LANGS.slice(),
    speakers: [{ id: "shubh", label: "Shubh", style: "Warm · Creator Default" }],
    selectedModel: "sarvam-105b-conversations",
    tone: "build-in-public",
    campaigns: [],
    activeCampaignId: null,
    voiceProfiles: [],
    currentPack: {
      x_thread: [],
      linkedin_post: "",
      carousel_slides: [],
      devto_draft: { title: "", tags: [], body_md: "" },
      reel_script: "",
    },
    isLive: false,
    usedModel: "sarvam-105b-conversations",
    slideIndex: 0,
    devtoRawMode: false,
    mediaRecorder: null,
    mediaChunks: [],
    recording: false,
    toastTimer: null,
    cmdTimer: null,
  };

  // Expose minimal bridge for studio.js
  const KC = (window.KC = {
    state,
    escapeHtml,
    showToast,
    copyText,
    setError,
    switchView,
    renderAllMockups,
    loadCampaigns,
    refreshOverviewBadges,
    loadCampaignById,
    renderXThread,
  });

  // ---------- Helpers ----------

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg) {
    const node = document.getElementById("toast");
    if (!node) return;
    node.textContent = msg;
    node.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => node.classList.add("hidden"), 2400);
  }

  function setError(node, message) {
    if (!node) return;
    if (!message) {
      node.classList.add("hidden");
      node.textContent = "";
      return;
    }
    node.textContent = message;
    node.classList.remove("hidden");
  }

  async function copyText(text, label = "Copied") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`${label} to clipboard`);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      showToast(`${label} to clipboard`);
    }
  }

  function renderSimpleMarkdown(md) {
    const lines = String(md || "").split(/\r?\n/);
    const html = [];
    let inList = false;
    const fmt = (txt) =>
      escapeHtml(txt)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>");

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        if (inList) { html.push("</ul>"); inList = false; }
        continue;
      }
      if (line.startsWith("### ")) {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<h3>${fmt(line.slice(4))}</h3>`);
      } else if (line.startsWith("## ") || line.startsWith("# ")) {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<h2>${fmt(line.replace(/^#+\s+/, ""))}</h2>`);
      } else if (line.startsWith("- ") || line.startsWith("* ")) {
        if (!inList) { html.push("<ul>"); inList = true; }
        html.push(`<li>${fmt(line.slice(2))}</li>`);
      } else {
        if (inList) { html.push("</ul>"); inList = false; }
        html.push(`<p>${fmt(line)}</p>`);
      }
    }
    if (inList) html.push("</ul>");
    return html.join("");
  }

  // ---------- DOM Cache ----------

  const el = {
    themeBtn: document.getElementById("theme-toggle-btn"),
    themeIcon: document.getElementById("theme-icon"),
    modelPills: document.getElementById("model-pills"),
    healthDot: document.getElementById("health-dot"),
    healthLabel: document.getElementById("health-label"),
    voicesOpenBtn: document.getElementById("voices-open-btn"),
    voicesCountChip: document.getElementById("voices-count-chip"),
    manageVoicesInline: document.getElementById("manage-voices-inline"),
    navHooksCount: document.getElementById("nav-hooks-count"),
    navCalCount: document.getElementById("nav-cal-count"),

    titleInput: document.getElementById("campaign-title-input"),
    buildLog: document.getElementById("build-log-input"),
    logCharCount: document.getElementById("log-char-count"),
    clearLogBtn: document.getElementById("clear-log-btn"),
    micBtn: document.getElementById("mic-record-btn"),
    micBtnLabel: document.getElementById("mic-btn-label"),
    micStatusBar: document.getElementById("mic-status-bar"),
    micStatusText: document.getElementById("mic-status-text"),
    tonePills: document.getElementById("tone-pills"),
    brandVoiceSelect: document.getElementById("brand-voice-select"),
    audienceInput: document.getElementById("audience-input"),
    targetLangSelect: document.getElementById("target-lang-select"),
    includeMetrics: document.getElementById("include-metrics-toggle"),
    generateBtn: document.getElementById("generate-btn"),
    generateSpinner: document.getElementById("generate-spinner"),
    generateBtnText: document.getElementById("generate-btn-text"),
    composerError: document.getElementById("composer-error"),
    campaignVaultList: document.getElementById("campaign-vault-list"),
    newCampaignBtn: document.getElementById("new-campaign-btn"),

    originBadge: document.getElementById("pack-origin-badge"),
    statusSelect: document.getElementById("campaign-status-select"),
    usedModelBadge: document.getElementById("used-model-badge"),
    latencyBadge: document.getElementById("latency-badge"),
    fallbackBanner: document.getElementById("fallback-banner"),
    fallbackBannerText: document.getElementById("fallback-banner-text"),
    exportMdBtn: document.getElementById("export-md-btn"),
    exportJsonBtn: document.getElementById("export-json-btn"),
    saveCampaignBtn: document.getElementById("save-campaign-btn"),
    copyAllBtn: document.getElementById("copy-all-btn"),

    xThreadBody: document.getElementById("x-thread-body"),
    xMeta: document.getElementById("x-meta"),
    linkedinBody: document.getElementById("linkedin-body"),
    liCharCount: document.getElementById("li-char-count"),
    igSlideViewport: document.getElementById("ig-slide-viewport"),
    igSlideBadge: document.getElementById("ig-slide-badge"),
    igSlideHeading: document.getElementById("ig-slide-heading"),
    igSlideBody: document.getElementById("ig-slide-body"),
    igMeta: document.getElementById("ig-meta"),
    igDots: document.getElementById("ig-dots"),
    igThumbStrip: document.getElementById("ig-thumb-strip"),
    igPrevBtn: document.getElementById("ig-prev-btn"),
    igNextBtn: document.getElementById("ig-next-btn"),
    devtoTitle: document.getElementById("devto-title"),
    devtoTags: document.getElementById("devto-tags"),
    devtoRendered: document.getElementById("devto-rendered"),
    devtoRaw: document.getElementById("devto-raw"),
    devtoReadTime: document.getElementById("devto-read-time"),
    devtoModeToggle: document.getElementById("devto-mode-toggle"),

    // Command Palette
    openCmdBtn: document.getElementById("open-cmd-btn"),
    cmdModal: document.getElementById("cmd-modal"),
    cmdInput: document.getElementById("cmd-search-input"),
    cmdResults: document.getElementById("cmd-results"),

    // Brand Voices Drawer
    voicesDrawer: document.getElementById("voices-drawer"),
    closeVoicesBtn: document.getElementById("close-voices-btn"),
    vpForm: document.getElementById("voice-profile-form"),
    vpId: document.getElementById("vp-id"),
    vpName: document.getElementById("vp-name"),
    vpRules: document.getElementById("vp-rules"),
    vpForbidden: document.getElementById("vp-forbidden"),
    vpCta: document.getElementById("vp-cta"),
    vpExample: document.getElementById("vp-example"),
    vpResetBtn: document.getElementById("vp-reset-btn"),
    voicesDrawerList: document.getElementById("voices-drawer-list"),
  };

  // ---------- Theme Toggle (Gallery White / Midnight Broadcast) ----------

  function applyTheme(theme) {
    const t = theme === "midnight" ? "midnight" : "gallery";
    document.documentElement.setAttribute("data-theme", t);
    if (el.themeIcon) el.themeIcon.textContent = t === "midnight" ? "☀" : "☾";
    try { localStorage.setItem(THEME_KEY, t); } catch {}
  }

  function initTheme() {
    let saved = "gallery";
    try { saved = localStorage.getItem(THEME_KEY) || "gallery"; } catch {}
    applyTheme(saved);
  }

  // ---------- Workspace Router ----------

  function switchView(viewName) {
    state.activeView = viewName;
    document.querySelectorAll(".ws-tab").forEach((tab) => {
      tab.classList.toggle("active", tab.dataset.view === viewName);
    });
    document.querySelectorAll(".workspace-view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    if (KC.onViewChange) KC.onViewChange(viewName);
  }

  // ---------- Model Pills & Language Selects ----------

  function renderModelPills(models) {
    state.models = models;
    el.modelPills.innerHTML = models
      .map((m) => {
        const active = m.id === state.selectedModel;
        const shortSub = (m.sublabel || "").slice(0, 6);
        return `
          <button class="model-pill ${active ? "active" : ""}" type="button" role="radio"
            aria-checked="${active}" data-model-id="${escapeHtml(m.id)}"
            title="${escapeHtml(m.id)} — ${escapeHtml(m.hint || "")}">
            <span>${escapeHtml(m.label)}</span>
            ${shortSub ? `<span class="pill-sub">${escapeHtml(shortSub)}</span>` : ""}
          </button>`;
      })
      .join("");

    el.modelPills.querySelectorAll(".model-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedModel = btn.dataset.modelId;
        el.modelPills.querySelectorAll(".model-pill").forEach((b) => {
          const on = b.dataset.modelId === state.selectedModel;
          b.classList.toggle("active", on);
          b.setAttribute("aria-checked", String(on));
        });
        showToast(`Model: ${state.selectedModel}`);
      });
    });

    if (KC.populateDuelModels) KC.populateDuelModels(models);
  }

  function populateLanguages(langs) {
    state.languages = langs;
    const opts = langs.map((l) => `<option value="${escapeHtml(l.code)}">${escapeHtml(l.label)}</option>`).join("");
    el.targetLangSelect.innerHTML = opts;
    el.targetLangSelect.value = "hi-IN";
    const voiceLang = document.getElementById("voice-lang-select");
    if (voiceLang) {
      voiceLang.innerHTML = opts;
      voiceLang.value = "hi-IN";
    }
  }

  // ---------- Mockup Renderers ----------

  function renderXThread() {
    const tweets = Array.isArray(state.currentPack.x_thread) ? state.currentPack.x_thread : [];
    el.xMeta.textContent = `${tweets.length} tweet${tweets.length === 1 ? "" : "s"} · thread ready`;
    el.xThreadBody.innerHTML = tweets.length
      ? tweets
          .map((text, idx) => {
            const len = String(text || "").length;
            const cls = len > 280 ? "over" : len > 250 ? "warn" : "";
            return `
              <div class="tweet-item">
                <div class="tweet-gutter">
                  <div class="avatar avatar-x">KC</div>
                  ${idx < tweets.length - 1 ? '<div class="thread-line"></div>' : ""}
                </div>
                <div class="tweet-content">
                  <div class="tweet-author">
                    <strong>You</strong>
                    <span class="verified-dot">✓</span>
                    <span class="tweet-handle">@builder · ${idx + 1}/${tweets.length}</span>
                  </div>
                  <p class="tweet-text">${escapeHtml(text)}</p>
                  <div class="tweet-foot">
                    <span class="tweet-actions-mock"><span>💬</span><span>↻</span><span>♡</span></span>
                    <span class="char-badge ${cls}">${len}/280</span>
                  </div>
                </div>
              </div>`;
          })
          .join("")
      : '<p class="muted-empty">No tweets yet. Hit Remake Into Posts.</p>';
  }

  function renderLinkedIn() {
    const post = String(state.currentPack.linkedin_post || "");
    el.linkedinBody.textContent = post;
    el.liCharCount.textContent = `${post.length} / 3000 chars`;
  }

  function renderCarousel() {
    const slides = Array.isArray(state.currentPack.carousel_slides) ? state.currentPack.carousel_slides : [];
    if (!slides.length) {
      el.igSlideHeading.textContent = "No slides yet";
      el.igSlideBody.textContent = "Generate a campaign to preview your deck.";
      el.igMeta.textContent = "0 slides";
      el.igDots.innerHTML = "";
      el.igThumbStrip.innerHTML = "";
      return;
    }
    state.slideIndex = Math.max(0, Math.min(slides.length - 1, state.slideIndex));
    const s = slides[state.slideIndex];
    el.igSlideViewport.className = `ig-slide theme-${state.slideIndex % 5}`;
    el.igSlideBadge.textContent = `${String(state.slideIndex + 1).padStart(2, "0")} / ${String(slides.length).padStart(2, "0")}`;
    el.igMeta.textContent = `Slide ${state.slideIndex + 1} of ${slides.length}`;
    el.igSlideHeading.textContent = s.heading || "";
    el.igSlideBody.textContent = s.body || "";

    el.igDots.innerHTML = slides
      .map((_, i) => `<button class="ig-dot ${i === state.slideIndex ? "active" : ""}" data-slide="${i}" type="button"></button>`)
      .join("");
    el.igThumbStrip.innerHTML = slides
      .map((sl, i) => `<button class="ig-thumb ${i === state.slideIndex ? "active" : ""}" data-slide="${i}" type="button">${i + 1}. ${escapeHtml(sl.heading || "Slide")}</button>`)
      .join("");
    el.igDots.querySelectorAll("[data-slide]").forEach((b) =>
      b.addEventListener("click", () => { state.slideIndex = Number(b.dataset.slide); renderCarousel(); })
    );
    el.igThumbStrip.querySelectorAll("[data-slide]").forEach((b) =>
      b.addEventListener("click", () => { state.slideIndex = Number(b.dataset.slide); renderCarousel(); })
    );
  }

  function renderDevto() {
    const d = state.currentPack.devto_draft || { title: "", tags: [], body_md: "" };
    el.devtoTitle.textContent = d.title || "Untitled Draft";
    const tags = Array.isArray(d.tags) ? d.tags : [];
    el.devtoTags.innerHTML = tags.map((t) => `<span class="devto-tag">#${escapeHtml(t)}</span>`).join("");
    const words = String(d.body_md || "").trim().split(/\s+/).filter(Boolean).length;
    el.devtoReadTime.textContent = `${Math.max(1, Math.round(words / 180))} min read · ${words} words`;
    el.devtoRendered.innerHTML = renderSimpleMarkdown(d.body_md || "");
    const fm = `---\ntitle: "${d.title || ""}"\npublished: false\ntags: ${tags.join(", ")}\n---\n\n`;
    el.devtoRaw.textContent = fm + (d.body_md || "");
    el.devtoRendered.classList.toggle("hidden", state.devtoRawMode);
    el.devtoRaw.classList.toggle("hidden", !state.devtoRawMode);
    el.devtoModeToggle.classList.toggle("active", state.devtoRawMode);
  }

  function renderAllMockups() {
    renderXThread();
    renderLinkedIn();
    renderCarousel();
    renderDevto();
    const reelInput = document.getElementById("reel-script-input");
    if (reelInput && state.currentPack.reel_script) {
      reelInput.value = state.currentPack.reel_script;
    }
    el.originBadge.textContent = state.isLive ? "LIVE GENERATION" : "SQLITE CAMPAIGN";
    el.originBadge.className = `origin-badge ${state.isLive ? "live" : "sample"}`;
    el.usedModelBadge.textContent = `model: ${state.usedModel}`;
  }

  // ---------- Campaign Vault (SQLite) ----------

  function applyCampaignToStudio(camp) {
    if (!camp) return;
    state.activeCampaignId = camp.id;
    state.titleInputValue = camp.title;
    el.titleInput.value = camp.title || "";
    el.buildLog.value = camp.build_log || "";
    el.logCharCount.textContent = `${el.buildLog.value.length} chars`;
    state.tone = camp.tone || "build-in-public";
    el.tonePills.querySelectorAll(".tone-pill").forEach((b) => b.classList.toggle("active", b.dataset.tone === state.tone));
    el.audienceInput.value = camp.audience || "builders, AI engineers & indie hackers";
    el.brandVoiceSelect.value = camp.brand_voice_id || "";
    if (camp.target_language) el.targetLangSelect.value = camp.target_language;
    el.statusSelect.value = camp.status || "draft";
    state.usedModel = camp.model_used || state.selectedModel;
    state.isLive = false;
    state.slideIndex = 0;
    state.currentPack = {
      x_thread: camp.x_thread || [],
      linkedin_post: camp.linkedin_post || "",
      carousel_slides: camp.carousel_slides || [],
      devto_draft: camp.devto_draft || { title: camp.title, tags: [], body_md: "" },
      reel_script: camp.reel_script || "",
    };
    const hookInput = document.getElementById("hook-input");
    if (hookInput && state.currentPack.x_thread[0]) hookInput.value = state.currentPack.x_thread[0];
    renderAllMockups();
    renderCampaignVault();
  }

  function renderCampaignVault() {
    if (!state.campaigns.length) {
      el.campaignVaultList.innerHTML = '<p class="muted-empty">No campaigns yet.</p>';
      return;
    }
    el.campaignVaultList.innerHTML = state.campaigns
      .map((c) => {
        const active = c.id === state.activeCampaignId;
        return `
          <button type="button" class="vault-item ${active ? "active" : ""}" data-camp-id="${escapeHtml(c.id)}">
            <div class="vault-item-top">
              <span class="vault-item-title">${escapeHtml(c.title)}</span>
              <span class="mini-status ${escapeHtml(c.status)}">${escapeHtml(c.status)}</span>
            </div>
            <div class="vault-item-meta">${escapeHtml(c.tone)} · ${escapeHtml(c.model_used)}</div>
          </button>`;
      })
      .join("");
    el.campaignVaultList.querySelectorAll("[data-camp-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const found = state.campaigns.find((x) => x.id === btn.dataset.campId);
        if (found) applyCampaignToStudio(found);
      });
    });

    // Keep calendar campaign select synced
    const calCamp = document.getElementById("cal-campaign");
    if (calCamp) {
      const prev = calCamp.value;
      calCamp.innerHTML =
        '<option value="">None</option>' +
        state.campaigns.map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.title)}</option>`).join("");
      calCamp.value = prev;
    }
  }

  async function loadCampaigns(selectFirst = false) {
    try {
      const resp = await fetch("/api/campaigns");
      const data = await resp.json();
      state.campaigns = data.campaigns || [];
      renderCampaignVault();
      if (selectFirst && state.campaigns.length && !state.activeCampaignId) {
        applyCampaignToStudio(state.campaigns[0]);
      }
    } catch {
      el.campaignVaultList.innerHTML = '<p class="muted-empty">Failed to load campaigns.</p>';
    }
  }

  async function loadCampaignById(id) {
    try {
      const resp = await fetch(`/api/campaigns/${encodeURIComponent(id)}`);
      if (!resp.ok) return;
      const data = await resp.json();
      if (data.campaign) {
        applyCampaignToStudio(data.campaign);
        switchView("campaign");
      }
    } catch {}
  }

  async function saveCurrentCampaign() {
    const title = el.titleInput.value.trim() || state.currentPack.devto_draft?.title || "Untitled Campaign";
    const payload = {
      title,
      build_log: el.buildLog.value.trim(),
      tone: state.tone,
      audience: el.audienceInput.value.trim() || "builders, AI engineers & indie hackers",
      model_used: state.usedModel,
      brand_voice_id: el.brandVoiceSelect.value || null,
      target_language: el.targetLangSelect.value || "en-IN",
      status: el.statusSelect.value || "draft",
      x_thread: state.currentPack.x_thread || [],
      linkedin_post: state.currentPack.linkedin_post || "",
      carousel_slides: state.currentPack.carousel_slides || [],
      devto_draft: state.currentPack.devto_draft || {},
      reel_script: document.getElementById("reel-script-input")?.value || state.currentPack.reel_script || "",
    };

    const url = state.activeCampaignId ? `/api/campaigns/${encodeURIComponent(state.activeCampaignId)}` : "/api/campaigns";
    const method = state.activeCampaignId ? "PATCH" : "POST";
    try {
      const resp = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Save failed");
      state.activeCampaignId = data.campaign.id;
      showToast("Saved to SQLite vault");
      await loadCampaigns(false);
      await refreshOverviewBadges();
    } catch (err) {
      showToast(err.message || "Could not save campaign");
    }
  }

  // ---------- Generation & Single-Card Regenerate ----------

  async function generateContent(platformOnly = null) {
    const buildLog = el.buildLog.value.trim();
    if (buildLog.length < 10) {
      setError(el.composerError, "Add a few build-log bullets or record a voice log first.");
      el.buildLog.focus();
      return;
    }
    setError(el.composerError, "");
    const targetCard = platformOnly
      ? document.querySelector(`.mockup-card[data-platform-key="${platformOnly}"]`)
      : null;

    if (targetCard) {
      targetCard.classList.add("loading");
    } else {
      el.generateBtn.disabled = true;
      el.generateSpinner.classList.remove("hidden");
      el.generateBtnText.textContent = "Remaking...";
    }

    try {
      const endpoint = platformOnly ? "/api/regenerate-card" : "/api/generate";
      const body = platformOnly
        ? {
            campaign_id: state.activeCampaignId,
            build_log: buildLog,
            platform: platformOnly,
            tone: state.tone,
            model: state.selectedModel,
            audience: el.audienceInput.value.trim() || "builders, AI engineers & indie hackers",
            include_metrics: el.includeMetrics.checked,
            target_language: el.targetLangSelect.value || "en-IN",
            brand_voice_id: el.brandVoiceSelect.value || null,
          }
        : {
            title: el.titleInput.value.trim() || null,
            build_log: buildLog,
            tone: state.tone,
            model: state.selectedModel,
            audience: el.audienceInput.value.trim() || "builders, AI engineers & indie hackers",
            include_metrics: el.includeMetrics.checked,
            target_language: el.targetLangSelect.value || "en-IN",
            brand_voice_id: el.brandVoiceSelect.value || null,
            campaign_id: state.activeCampaignId,
            save_to_db: true,
          };

      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || `Request failed (${resp.status})`);

      if (platformOnly) {
        if (data[platformOnly] !== undefined) state.currentPack[platformOnly] = data[platformOnly];
        if (platformOnly === "carousel_slides") state.slideIndex = 0;
        showToast(`Regenerated ${platformOnly.replace("_", " ")}`);
      } else {
        state.currentPack = {
          x_thread: data.x_thread || [],
          linkedin_post: data.linkedin_post || "",
          carousel_slides: data.carousel_slides || [],
          devto_draft: data.devto_draft || { title: "", tags: [], body_md: "" },
          reel_script: data.reel_script || "",
        };
        if (data.campaign) {
          state.activeCampaignId = data.campaign.id;
          el.titleInput.value = data.campaign.title;
        }
        state.slideIndex = 0;
        showToast("Campaign generated & saved to SQLite!");
        await loadCampaigns(false);
        await refreshOverviewBadges();
      }

      state.isLive = true;
      state.usedModel = data.used_model || state.selectedModel;
      el.latencyBadge.textContent = `${data.latency_ms || 0} ms`;
      el.latencyBadge.classList.remove("hidden");

      if (data.fallback_used && data.fallback_reason) {
        el.fallbackBannerText.textContent = data.fallback_reason;
        el.fallbackBanner.classList.remove("hidden");
      } else {
        el.fallbackBanner.classList.add("hidden");
      }

      renderAllMockups();
    } catch (err) {
      setError(el.composerError, err.message || "Generation failed.");
    } finally {
      if (targetCard) targetCard.classList.remove("loading");
      el.generateBtn.disabled = false;
      el.generateSpinner.classList.add("hidden");
      el.generateBtnText.textContent = "Remake Into Posts";
    }
  }

  // ---------- Saaras v4 Voice-to-Log Mic Capture ----------

  async function toggleVoiceRecording() {
    if (state.recording && state.mediaRecorder) {
      state.mediaRecorder.stop();
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      showToast("Microphone API unavailable in this browser");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.mediaChunks = [];
      const mr = new MediaRecorder(stream);
      state.mediaRecorder = mr;
      mr.ondataavailable = (ev) => { if (ev.data.size > 0) state.mediaChunks.push(ev.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        state.recording = false;
        el.micBtn.classList.remove("recording");
        el.micBtnLabel.textContent = "Voice Log";
        el.micStatusText.textContent = "Transcribing with Saaras v4...";

        const blob = new Blob(state.mediaChunks, { type: mr.mimeType || "audio/webm" });
        const fd = new FormData();
        fd.append("file", blob, "build_log.webm");
        fd.append("mode", "codemix");
        try {
          const resp = await fetch("/api/transcribe-log", { method: "POST", body: fd });
          const data = await resp.json();
          if (!resp.ok) throw new Error(data.detail || "Transcription failed");
          const text = (data.transcript || "").trim();
          if (text) {
            const sep = el.buildLog.value.trim() ? "\n" : "";
            el.buildLog.value = `${el.buildLog.value.trim()}${sep}- ${text}`;
            el.logCharCount.textContent = `${el.buildLog.value.length} chars`;
            showToast(`Transcribed in ${data.latency_ms || 0} ms`);
          }
          el.micStatusBar.classList.add("hidden");
        } catch (err) {
          el.micStatusBar.classList.add("hidden");
          setError(el.composerError, err.message || "Saaras voice capture failed.");
        }
      };
      mr.start();
      state.recording = true;
      el.micBtn.classList.add("recording");
      el.micBtnLabel.textContent = "Stop Rec";
      el.micStatusText.textContent = "Recording... click Stop when done";
      el.micStatusBar.classList.remove("hidden");
    } catch {
      showToast("Microphone permission denied");
    }
  }

  // ---------- Brand Voice Profiles CRUD ----------

  async function loadVoiceProfiles() {
    try {
      const resp = await fetch("/api/voice-profiles");
      const data = await resp.json();
      state.voiceProfiles = data.profiles || [];
      el.voicesCountChip.textContent = String(state.voiceProfiles.length);

      const prev = el.brandVoiceSelect.value;
      el.brandVoiceSelect.innerHTML =
        '<option value="">None (Default KathaCast voice)</option>' +
        state.voiceProfiles.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
      el.brandVoiceSelect.value = prev;

      el.voicesDrawerList.innerHTML = state.voiceProfiles
        .map(
          (p) => `
            <div class="draft-card">
              <div class="draft-card-title">${escapeHtml(p.name)}</div>
              <div class="draft-card-meta">${escapeHtml(p.style_rules || "No rules")}</div>
              <div class="draft-card-actions">
                <button class="btn-secondary" data-vp-edit="${escapeHtml(p.id)}" type="button">Edit</button>
                <button class="icon-btn" data-vp-del="${escapeHtml(p.id)}" type="button">Delete</button>
              </div>
            </div>`
        )
        .join("");

      el.voicesDrawerList.querySelectorAll("[data-vp-edit]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const found = state.voiceProfiles.find((x) => x.id === btn.dataset.vpEdit);
          if (!found) return;
          el.vpId.value = found.id;
          el.vpName.value = found.name || "";
          el.vpRules.value = found.style_rules || "";
          el.vpForbidden.value = found.forbidden_words || "";
          el.vpCta.value = found.cta_style || "";
          el.vpExample.value = found.example_post || "";
        });
      });
      el.voicesDrawerList.querySelectorAll("[data-vp-del]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await fetch(`/api/voice-profiles/${encodeURIComponent(btn.dataset.vpDel)}`, { method: "DELETE" });
          showToast("Voice profile deleted");
          await loadVoiceProfiles();
        });
      });
    } catch {}
  }

  // ---------- ⌘K Command Palette (FTS5 Search) ----------

  function openCmd() {
    el.cmdModal.classList.remove("hidden");
    el.cmdInput.value = "";
    el.cmdInput.focus();
    renderCmdQuickActions();
  }

  function closeCmd() {
    el.cmdModal.classList.add("hidden");
  }

  function renderCmdQuickActions() {
    const actions = [
      { label: "Campaign Studio", meta: "Workspace 1", view: "campaign" },
      { label: "Model Duel Arena", meta: "Workspace 2 · Compare 2 models", view: "duel" },
      { label: "Prism Hook Lab & Vault", meta: "Workspace 3 · Score hooks", view: "hooks" },
      { label: "Reel Voiceover & Content Studio", meta: "Workspace 4 · Bulbul v3", view: "reel" },
      { label: "Content Calendar & Queue", meta: "Workspace 5 · Kanban board", view: "calendar" },
      { label: "Creator Growth Analytics", meta: "Workspace 6 · 16-week heatmap", view: "analytics" },
    ];
    el.cmdResults.innerHTML = actions
      .map(
        (a) => `
          <button class="cmd-result-item" type="button" data-cmd-view="${a.view}">
            <div class="cmd-res-top">
              <span class="cmd-res-title">${escapeHtml(a.label)}</span>
              <span class="mono meta-pill">${escapeHtml(a.meta)}</span>
            </div>
          </button>`
      )
      .join("");
    el.cmdResults.querySelectorAll("[data-cmd-view]").forEach((b) =>
      b.addEventListener("click", () => { switchView(b.dataset.cmdView); closeCmd(); })
    );
  }

  async function runCmdSearch(q) {
    if (!q.trim()) { renderCmdQuickActions(); return; }
    try {
      const resp = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
      const data = await resp.json();
      const results = data.results || [];
      if (!results.length) {
        el.cmdResults.innerHTML = '<p class="muted-empty" style="padding:12px">No FTS5 matches found.</p>';
        return;
      }
      el.cmdResults.innerHTML = results
        .map(
          (r) => `
            <button class="cmd-result-item" type="button" data-res-type="${escapeHtml(r.entity_type)}" data-res-camp="${escapeHtml(r.campaign_id || "")}">
              <div class="cmd-res-top">
                <span class="cmd-res-title">${escapeHtml(r.title)}</span>
                <span class="mono meta-pill">${escapeHtml(r.entity_type)}</span>
              </div>
              <div class="cmd-res-snippet">${r.snippet || ""}</div>
            </button>`
        )
        .join("");

      el.cmdResults.querySelectorAll(".cmd-result-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          const type = btn.dataset.resType;
          const campId = btn.dataset.resCamp;
          closeCmd();
          if (type === "hook") switchView("hooks");
          else if (type === "brand_voice") el.voicesDrawer.classList.remove("hidden");
          else if (campId) loadCampaignById(campId);
          else switchView("campaign");
        });
      });
    } catch {
      el.cmdResults.innerHTML = '<p class="muted-empty" style="padding:12px">Search error.</p>';
    }
  }

  // ---------- Health & Badges ----------

  async function refreshOverviewBadges() {
    try {
      const resp = await fetch("/api/overview");
      const data = await resp.json();
      if (el.navHooksCount) el.navHooksCount.textContent = String(data.hooks_scored ?? 0);
      if (el.navCalCount) el.navCalCount.textContent = String(data.upcoming_queue ?? 0);
    } catch {}
  }

  async function checkHealth() {
    try {
      const resp = await fetch("/api/health");
      if (!resp.ok) throw new Error();
      const data = await resp.json();
      state.selectedModel = data.default_model || state.selectedModel;
      renderModelPills(data.models?.length ? data.models : FALLBACK_MODELS);
      populateLanguages(data.languages?.length ? data.languages : FALLBACK_LANGS);
      if (Array.isArray(data.speakers)) {
        state.speakers = data.speakers;
        if (KC.populateSpeakers) KC.populateSpeakers(data.speakers);
      }
      if (data.content_studio && KC.renderContentStudio) {
        KC.renderContentStudio(data.content_studio);
      }
      if (data.api_key_configured) {
        el.healthDot.className = "status-dot ok";
        el.healthLabel.textContent = "API Ready";
      } else {
        el.healthDot.className = "status-dot warn";
        el.healthLabel.textContent = "Local / No Key";
      }
    } catch {
      renderModelPills(FALLBACK_MODELS);
      populateLanguages(FALLBACK_LANGS);
      el.healthDot.className = "status-dot warn";
      el.healthLabel.textContent = "Offline";
    }
  }

  // ---------- Events ----------

  function bindEvents() {
    el.themeBtn.addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme") || "gallery";
      applyTheme(cur === "midnight" ? "gallery" : "midnight");
    });

    document.querySelectorAll(".ws-tab").forEach((tab) => {
      tab.addEventListener("click", () => switchView(tab.dataset.view));
    });

    el.buildLog.addEventListener("input", () => {
      el.logCharCount.textContent = `${el.buildLog.value.length} chars`;
    });
    el.clearLogBtn.addEventListener("click", () => {
      el.buildLog.value = "";
      el.logCharCount.textContent = "0 chars";
    });
    el.buildLog.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); generateContent(null); }
    });

    document.querySelectorAll(".preset-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.preset;
        if (PRESETS[key]) {
          el.buildLog.value = PRESETS[key];
          el.logCharCount.textContent = `${el.buildLog.value.length} chars`;
          showToast(`Loaded "${btn.textContent}" preset`);
        }
      });
    });

    el.tonePills.querySelectorAll(".tone-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.tone = btn.dataset.tone;
        el.tonePills.querySelectorAll(".tone-pill").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });

    el.micBtn.addEventListener("click", toggleVoiceRecording);
    el.generateBtn.addEventListener("click", () => generateContent(null));
    el.saveCampaignBtn.addEventListener("click", saveCurrentCampaign);
    el.newCampaignBtn.addEventListener("click", () => {
      state.activeCampaignId = null;
      el.titleInput.value = "";
      el.buildLog.value = "";
      el.statusSelect.value = "draft";
      el.logCharCount.textContent = "0 chars";
      renderCampaignVault();
      el.titleInput.focus();
      showToast("Ready for a new campaign");
    });

    el.statusSelect.addEventListener("change", async () => {
      if (!state.activeCampaignId) return;
      await fetch(`/api/campaigns/${encodeURIComponent(state.activeCampaignId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: el.statusSelect.value }),
      });
      await loadCampaigns(false);
      await refreshOverviewBadges();
      showToast(`Status → ${el.statusSelect.value}`);
    });

    el.exportMdBtn.addEventListener("click", () => {
      if (!state.activeCampaignId) { showToast("Save or generate a campaign first"); return; }
      window.open(`/api/export/markdown/${encodeURIComponent(state.activeCampaignId)}`, "_blank");
    });
    el.exportJsonBtn.addEventListener("click", () => {
      if (!state.activeCampaignId) { showToast("Save or generate a campaign first"); return; }
      window.open(`/api/export/json/${encodeURIComponent(state.activeCampaignId)}`, "_blank");
    });

    el.copyAllBtn.addEventListener("click", () => {
      const p = state.currentPack;
      const slides = (p.carousel_slides || []).map((s, i) => `Slide ${i + 1}: ${s.heading}\n${s.body}`).join("\n\n");
      const all = [
        "=== X THREAD ===",
        (p.x_thread || []).map((t, i) => `${i + 1}/ ${t}`).join("\n\n"),
        "\n=== LINKEDIN ===",
        p.linkedin_post || "",
        "\n=== INSTAGRAM CAROUSEL ===",
        slides,
        "\n=== DEV.TO ===",
        `# ${p.devto_draft?.title || ""}\n\n${p.devto_draft?.body_md || ""}`,
      ].join("\n");
      copyText(all, "Full publish pack copied");
    });

    document.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const action = btn.dataset.action;
        const target = btn.dataset.target;
        const p = state.currentPack;
        if (action === "regen" && target) {
          generateContent(target);
        } else if (action === "copy" && target) {
          if (target === "x_thread") copyText((p.x_thread || []).join("\n\n---\n\n"), "X thread copied");
          else if (target === "linkedin_post") copyText(p.linkedin_post || "", "LinkedIn copied");
          else if (target === "carousel_slides") {
            copyText((p.carousel_slides || []).map((s, i) => `Slide ${i + 1}: ${s.heading}\n${s.body}`).join("\n\n"), "Carousel copied");
          } else if (target === "devto_draft") {
            copyText(`# ${p.devto_draft?.title || ""}\n\n${p.devto_draft?.body_md || ""}`, "DEV.to Markdown copied");
          }
        } else if (action === "score-x") {
          const hook = p.x_thread?.[0] || "";
          const hi = document.getElementById("hook-input");
          if (hi) hi.value = hook;
          switchView("hooks");
          if (KC.scoreHook) KC.scoreHook("x");
        } else if (action === "score-li") {
          const line = (p.linkedin_post || "").split("\n")[0] || "";
          const hi = document.getElementById("hook-input");
          if (hi) hi.value = line;
          switchView("hooks");
          if (KC.scoreHook) KC.scoreHook("linkedin");
        }
      });
    });

    el.igPrevBtn.addEventListener("click", () => {
      const len = (state.currentPack.carousel_slides || []).length;
      if (!len) return;
      state.slideIndex = (state.slideIndex - 1 + len) % len;
      renderCarousel();
    });
    el.igNextBtn.addEventListener("click", () => {
      const len = (state.currentPack.carousel_slides || []).length;
      if (!len) return;
      state.slideIndex = (state.slideIndex + 1) % len;
      renderCarousel();
    });
    el.igSlideViewport.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") el.igPrevBtn.click();
      if (e.key === "ArrowRight") el.igNextBtn.click();
    });
    el.devtoModeToggle.addEventListener("click", () => { state.devtoRawMode = !state.devtoRawMode; renderDevto(); });

    // Command Palette
    el.openCmdBtn.addEventListener("click", openCmd);
    el.cmdModal.addEventListener("click", (e) => { if (e.target === el.cmdModal) closeCmd(); });
    el.cmdInput.addEventListener("input", () => {
      clearTimeout(state.cmdTimer);
      state.cmdTimer = setTimeout(() => runCmdSearch(el.cmdInput.value), 120);
    });

    // Brand Voices Drawer
    const openVoices = () => el.voicesDrawer.classList.remove("hidden");
    const closeVoices = () => el.voicesDrawer.classList.add("hidden");
    el.voicesOpenBtn.addEventListener("click", openVoices);
    el.manageVoicesInline.addEventListener("click", openVoices);
    el.closeVoicesBtn.addEventListener("click", closeVoices);
    el.voicesDrawer.addEventListener("click", (e) => { if (e.target === el.voicesDrawer) closeVoices(); });
    el.vpResetBtn.addEventListener("click", () => { el.vpForm.reset(); el.vpId.value = ""; });

    el.vpForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = el.vpId.value.trim();
      const payload = {
        name: el.vpName.value.trim(),
        style_rules: el.vpRules.value.trim(),
        forbidden_words: el.vpForbidden.value.trim(),
        cta_style: el.vpCta.value.trim(),
        example_post: el.vpExample.value.trim(),
      };
      const resp = await fetch(id ? `/api/voice-profiles/${encodeURIComponent(id)}` : "/api/voice-profiles", {
        method: id ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.ok) {
        el.vpForm.reset();
        el.vpId.value = "";
        showToast("Brand voice saved");
        await loadVoiceProfiles();
      } else {
        const d = await resp.json().catch(() => ({}));
        showToast(d.detail || "Could not save profile");
      }
    });

    // Global Keyboard Shortcuts
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (el.cmdModal.classList.contains("hidden")) openCmd();
        else closeCmd();
      } else if (e.key === "Escape") {
        closeCmd();
        closeVoices();
        document.getElementById("cal-modal")?.classList.add("hidden");
      }
    });
  }

  // Expose helper so studio.js can trigger fresh reel script generation
  KC.regenerateReelScript = () => generateContent("reel_script");

  async function runPreflightLint() {
    const p = state.currentPack || {};
    const panel = document.getElementById("preflight-panel");
    if (!panel) return;
    try {
      const resp = await fetch("/api/lint-campaign", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          campaign_id: state.activeCampaignId,
          x_thread: p.x_thread || [],
          linkedin_post: p.linkedin_post || "",
          carousel_slides: p.carousel_slides || [],
          devto_draft: p.devto_draft || {},
          reel_script: p.reel_script || "",
        }),
      });
      if (!resp.ok) throw new Error("Lint failed");
      const data = await resp.json();
      panel.classList.remove("hidden");
      document.getElementById("preflight-grade-badge").textContent = `${data.score} · ${data.grade}`;
      document.getElementById("preflight-summary").textContent = data.summary;
      const pillsEl = document.getElementById("preflight-platform-pills");
      pillsEl.innerHTML = Object.entries(data.platform_scores || {})
        .map(([k, v]) => `<span class="mono meta-pill">${escapeHtml(k.toUpperCase())}: ${v}%</span>`)
        .join("");
      const checksEl = document.getElementById("preflight-checks");
      checksEl.innerHTML = (data.checks || [])
        .map(
          (c) => `
            <div class="pf-check-item ${escapeHtml(c.severity)}">
              <div class="pf-check-title">
                <span>${c.passed ? "✓" : c.severity === "error" ? "✕" : "!"} ${escapeHtml(c.label)}</span>
                <span class="mono">${escapeHtml(c.platform.toUpperCase())}</span>
              </div>
              <div class="pf-check-detail">${escapeHtml(c.detail)}</div>
            </div>`
        )
        .join("");
    } catch {
      showToast("Pre-Flight check failed");
    }
  }

  async function autoScheduleCampaign() {
    if (!state.activeCampaignId) {
      showToast("Save or select a campaign first");
      return;
    }
    const resp = await fetch("/api/calendar/auto-schedule", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ campaign_id: state.activeCampaignId }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      showToast(data.detail || "Auto-schedule failed");
      return;
    }
    showToast(`Scheduled ${data.total_created} post(s) across 3-day cadence`);
    await refreshOverviewBadges();
    if (KC.loadCalendar) KC.loadCalendar();
  }

  KC.autoScheduleCampaign = autoScheduleCampaign;
  KC.runPreflightLint = runPreflightLint;

  document.getElementById("lint-campaign-btn")?.addEventListener("click", runPreflightLint);
  document.getElementById("preflight-close-btn")?.addEventListener("click", () => {
    document.getElementById("preflight-panel")?.classList.add("hidden");
  });
  document.getElementById("auto-schedule-btn")?.addEventListener("click", autoScheduleCampaign);
  document.getElementById("export-deck-btn")?.addEventListener("click", () => {
    if (!state.activeCampaignId) {
      showToast("Save or select a campaign first");
      return;
    }
    window.open(`/api/export/carousel-deck/${encodeURIComponent(state.activeCampaignId)}`, "_blank");
  });

  async function init() {
    initTheme();
    bindEvents();
    await checkHealth();
    await Promise.all([loadVoiceProfiles(), loadCampaigns(true), refreshOverviewBadges()]);
  }

  init();
})();
