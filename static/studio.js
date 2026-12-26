/* ==========================================================================
   KathaCast Lab v2 — Studio Modules (studio.js)
   Workspace 2: Model Duel Arena
   Workspace 3: Prism Hook Lab & Leaderboard Vault
   Workspace 4: Reel Voiceover (Mayura + Bulbul Cached) & Content Studio
   Workspace 5: Content Calendar Kanban Board (Drag + Toggle)
   Workspace 6: Creator Growth Analytics (16-Week Heatmap + SVG Charts)
   ========================================================================== */

(() => {
  "use strict";

  const KC = window.KC;
  if (!KC) return;

  const esc = KC.escapeHtml;
  const toast = KC.showToast;

  const s = {
    hookPlatform: "x",
    hookSort: "score",
    lastRewrite: "",
    activeDuelId: null,
    duelOutA: "",
    duelOutB: "",
    dragItemId: null,
  };

  // ---------- Workspace Lifecycle Hook ----------

  KC.onViewChange = (view) => {
    if (view === "duel") loadDuelHistory();
    else if (view === "hooks") loadHookLeaderboard();
    else if (view === "reel") {
      loadVoiceovers();
      loadContentStudioStatus();
    } else if (view === "calendar") loadCalendar();
    else if (view === "analytics") loadAnalytics();
  };

  // =========================================================================
  // WORKSPACE 2: MODEL DUEL ARENA
  // =========================================================================

  KC.populateDuelModels = (models) => {
    const selA = document.getElementById("duel-model-a");
    const selB = document.getElementById("duel-model-b");
    if (!selA || !selB) return;
    const opts = models.map((m) => `<option value="${esc(m.id)}">${esc(m.id)}</option>`).join("");
    selA.innerHTML = opts;
    selB.innerHTML = opts;
    selA.value = "sarvam-105b-conversations";
    selB.value = models.find((m) => m.id === "deepseekv4.1-flash-1017")?.id || models[1]?.id || models[0].id;
  };

  function displayDuel(duel, modelA, modelB, latA, latB, outA, outB) {
    s.activeDuelId = duel?.id || null;
    s.duelOutA = outA || "";
    s.duelOutB = outB || "";
    document.getElementById("duel-a-model").textContent = modelA;
    document.getElementById("duel-b-model").textContent = modelB;
    document.getElementById("duel-a-latency").textContent = `${latA || 0} ms`;
    document.getElementById("duel-b-latency").textContent = `${latB || 0} ms`;
    document.getElementById("duel-a-output").textContent = outA || "";
    document.getElementById("duel-b-output").textContent = outB || "";

    const cardA = document.querySelector(".duel-card.corner-a");
    const cardB = document.querySelector(".duel-card.corner-b");
    cardA?.classList.toggle("winner", duel?.winner === "model_a");
    cardB?.classList.toggle("winner", duel?.winner === "model_b");
    document.getElementById("vote-a-btn").disabled = !s.activeDuelId;
    document.getElementById("vote-b-btn").disabled = !s.activeDuelId;
  }

  async function runDuel() {
    const prompt = document.getElementById("duel-prompt").value.trim();
    const errNode = document.getElementById("duel-error");
    if (prompt.length < 8) { KC.setError(errNode, "Enter a prompt (8+ chars)."); return; }
    KC.setError(errNode, "");

    const btn = document.getElementById("run-duel-btn");
    const spin = document.getElementById("duel-spinner");
    btn.disabled = true;
    spin.classList.remove("hidden");

    try {
      const resp = await fetch("/api/duel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt,
          model_a: document.getElementById("duel-model-a").value,
          model_b: document.getElementById("duel-model-b").value,
          platform: document.getElementById("duel-platform").value,
          tone: document.getElementById("duel-tone").value,
          brand_voice_id: document.getElementById("brand-voice-select")?.value || null,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Duel failed");
      displayDuel(
        data.duel,
        data.a.used_model,
        data.b.used_model,
        data.a.latency_ms,
        data.b.latency_ms,
        data.a.text,
        data.b.text
      );
      toast("Duel complete — pick a winner!");
      loadDuelHistory();
    } catch (err) {
      KC.setError(errNode, err.message || "Could not run duel.");
    } finally {
      btn.disabled = false;
      spin.classList.add("hidden");
    }
  }

  async function voteDuel(winner) {
    if (!s.activeDuelId) return;
    const resp = await fetch(`/api/duel/${encodeURIComponent(s.activeDuelId)}/vote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ winner }),
    });
    if (resp.ok) {
      const data = await resp.json();
      displayDuel(
        data.duel,
        data.duel.model_a,
        data.duel.model_b,
        data.duel.latency_a_ms,
        data.duel.latency_b_ms,
        data.duel.output_a,
        data.duel.output_b
      );
      toast(`Crowned ${winner === "model_a" ? "Corner A" : "Corner B"}!`);
      loadDuelHistory();
    }
  }

  async function loadDuelHistory() {
    const list = document.getElementById("duel-history-list");
    if (!list) return;
    try {
      const resp = await fetch("/api/duels");
      const data = await resp.json();
      const duels = data.duels || [];
      if (!duels.length) { list.innerHTML = '<p class="muted-empty">No duels yet.</p>'; return; }
      list.innerHTML = duels
        .map((d) => {
          const wBadge = d.winner === "model_a" ? `★ ${d.model_a}` : d.winner === "model_b" ? `★ ${d.model_b}` : "Unvoted";
          return `
            <div class="duel-history-item" data-duel-id="${esc(d.id)}">
              <div style="min-width:0">
                <div class="vault-item-title">${esc(d.prompt.slice(0, 72))}</div>
                <div class="vault-item-meta">${esc(d.model_a)} (${d.latency_a_ms}ms) vs ${esc(d.model_b)} (${d.latency_b_ms}ms)</div>
              </div>
              <span class="mini-status ${d.winner ? "published" : "draft"}">${esc(wBadge)}</span>
            </div>`;
        })
        .join("");

      list.querySelectorAll("[data-duel-id]").forEach((row) => {
        row.addEventListener("click", () => {
          const found = duels.find((x) => x.id === row.dataset.duelId);
          if (found) displayDuel(found, found.model_a, found.model_b, found.latency_a_ms, found.latency_b_ms, found.output_a, found.output_b);
        });
      });
    } catch {}
  }

  // =========================================================================
  // WORKSPACE 3: PRISM HOOK LAB & LEADERBOARD
  // =========================================================================

  function setHookPlatform(p) {
    s.hookPlatform = p;
    document.querySelectorAll("[data-hook-platform]").forEach((c) => c.classList.toggle("active", c.dataset.hookPlatform === p));
  }

  function renderProbBars(container, map, topKey, labelMap = null) {
    const entries = Object.entries(map || {}).sort((a, b) => Number(b[1]) - Number(a[1]));
    container.innerHTML = entries
      .map(([k, v]) => {
        const pct = Math.round(Number(v || 0) * 100);
        const label = labelMap ? labelMap[k] || k : k;
        const isTop = String(k) === String(topKey);
        return `
          <div class="prob-row">
            <span class="prob-label">${esc(label)}</span>
            <div class="prob-track"><div class="prob-fill ${isTop ? "top" : ""}" style="width:${pct}%"></div></div>
            <span class="prob-pct">${pct}%</span>
          </div>`;
      })
      .join("");
  }

  async function scoreHook(forcePlatform = null) {
    if (forcePlatform) setHookPlatform(forcePlatform);
    const input = document.getElementById("hook-input");
    const errNode = document.getElementById("hook-error");
    const hook = input.value.trim();
    if (hook.length < 5) { KC.setError(errNode, "Paste a hook line to score."); input.focus(); return; }
    KC.setError(errNode, "");

    const btn = document.getElementById("score-hook-btn");
    const spin = document.getElementById("score-spinner");
    btn.disabled = true;
    spin.classList.remove("hidden");

    try {
      const resp = await fetch("/api/score-hook", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hook,
          platform: s.hookPlatform,
          campaign_id: KC.state.activeCampaignId,
          save: true,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Scoring failed");

      document.getElementById("prism-results").classList.remove("hidden");
      document.getElementById("prism-model-pill").textContent = data.fallback_used ? `${data.scorer_model} (fallback)` : data.scorer_model;
      document.getElementById("prism-latency-pill").textContent = `${data.latency_ms || 0} ms`;

      const pct = Math.round((data.stop_scroll_prob || 0) * 100);
      document.getElementById("stop-scroll-pct").textContent = `${pct}%`;
      const arc = document.getElementById("stop-scroll-arc");
      if (arc) {
        const dash = 151 - (151 * pct) / 100;
        arc.style.strokeDashoffset = String(dash);
        arc.style.stroke = pct >= 72 ? "var(--emerald)" : pct >= 48 ? "var(--indigo)" : "var(--amber)";
      }
      const bar = document.getElementById("stop-scroll-bar");
      bar.style.width = `${pct}%`;
      bar.className = `bar-fill ${pct >= 72 ? "emerald" : pct >= 48 ? "indigo" : "amber"}`;
      document.getElementById("stop-scroll-verdict").textContent =
        pct >= 75 ? "Strong scroll-stopper" : pct >= 52 ? "Solid — sharpen tension" : "Too soft — add specifics";

      document.getElementById("virality-score-val").textContent = `${Number(data.virality_tier_score || 0).toFixed(2)} / 3 · ${data.virality_tier_label}`;
      const legend = data.virality_legend || { 0: "Scroll-Past", 1: "Niche Interest", 2: "Strong Share", 3: "Breakout Viral" };
      const topV = Object.entries(data.virality_probabilities || {}).sort((a, b) => Number(b[1]) - Number(a[1]))[0]?.[0];
      renderProbBars(document.getElementById("virality-bars"), data.virality_probabilities, topV, legend);

      document.getElementById("best-platform-pill").textContent = data.best_platform || s.hookPlatform;
      renderProbBars(document.getElementById("platform-bars"), data.platform_probabilities, data.best_platform, {
        x: "X / Twitter", linkedin: "LinkedIn", instagram: "Instagram", devto: "DEV.to",
      });

      s.lastRewrite = data.rewrite || hook;
      document.getElementById("rewrite-text").textContent = s.lastRewrite;
      document.getElementById("rewrite-rationale").textContent = data.rewrite_rationale || "";
      toast(`Scored ${pct}% & saved to Hook Vault`);
      await loadHookLeaderboard();
      await KC.refreshOverviewBadges();
    } catch (err) {
      KC.setError(errNode, err.message || "Could not score hook.");
    } finally {
      btn.disabled = false;
      spin.classList.add("hidden");
    }
  }
  KC.scoreHook = scoreHook;

  async function loadHookLeaderboard() {
    const box = document.getElementById("hook-leaderboard");
    if (!box) return;
    try {
      const resp = await fetch(`/api/hooks?sort=${encodeURIComponent(s.hookSort)}`);
      const data = await resp.json();
      const hooks = data.hooks || [];
      if (!hooks.length) { box.innerHTML = '<p class="muted-empty">No hooks scored yet.</p>'; return; }
      box.innerHTML = hooks
        .map((h) => {
          const pct = Math.round(Number(h.stop_scroll_prob || 0) * 100);
          const tierCls = pct >= 75 ? "high" : pct >= 50 ? "mid" : "low";
          return `
            <div class="lb-item">
              <div class="lb-top">
                <span class="lb-score ${tierCls}">${pct}%</span>
                <span class="plat-badge ${esc(h.best_platform || h.platform)}">${esc(h.best_platform || h.platform)}</span>
                <span class="mono meta-pill">${esc(h.virality_tier)}</span>
                <button class="icon-btn" style="margin-left:auto" data-del-hook="${esc(h.id)}" type="button" title="Delete">✕</button>
              </div>
              <p class="lb-text">${esc(h.hook_text)}</p>
              ${h.rewrite_text ? `<p class="lb-rewrite">↳ <strong>Rewrite:</strong> ${esc(h.rewrite_text)}</p>` : ""}
              <div class="lb-foot">
                <span class="mono">${esc(h.scorer_model)} · ${esc((h.created_at || "").slice(0, 10))}</span>
                <button class="link-btn accent" data-use-hook="${esc(h.rewrite_text || h.hook_text)}" type="button">Use in Tweet #1</button>
              </div>
            </div>`;
        })
        .join("");

      box.querySelectorAll("[data-del-hook]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await fetch(`/api/hooks/${encodeURIComponent(btn.dataset.delHook)}`, { method: "DELETE" });
          loadHookLeaderboard();
          KC.refreshOverviewBadges();
        });
      });
      box.querySelectorAll("[data-use-hook]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const t = btn.dataset.useHook;
          if (!Array.isArray(KC.state.currentPack.x_thread) || !KC.state.currentPack.x_thread.length) {
            KC.state.currentPack.x_thread = [t];
          } else {
            KC.state.currentPack.x_thread[0] = t;
          }
          KC.renderXThread();
          KC.switchView("campaign");
          toast("Applied hook to Tweet #1");
        });
      });
    } catch {}
  }

  // =========================================================================
  // WORKSPACE 4: REEL VOICEOVER & CONTENT STUDIO
  // =========================================================================

  KC.populateSpeakers = (speakers) => {
    const sel = document.getElementById("speaker-select");
    if (!sel) return;
    sel.innerHTML = speakers.map((sp) => `<option value="${esc(sp.id)}">${esc(sp.label)} — ${esc(sp.style || "")}</option>`).join("");
  };

  KC.renderContentStudio = (cs) => {
    const badge = document.getElementById("cs-status-badge");
    const box = document.getElementById("content-studio-cards");
    if (!box || !cs) return;
    const ready = cs.api_configured && cs.sdk_ready;
    if (badge) {
      badge.textContent = ready ? "SDK READY" : "HOOK CONFIGURED";
      badge.className = `origin-badge ${ready ? "live" : "amber"}`;
    }
    const items = [cs.dubbing, cs.voice_cloning].filter(Boolean);
    box.innerHTML = items
      .map(
        (it) => `
          <div class="hook-card">
            <div class="hook-card-title mono">
              <span>${esc(it.namespace)}</span>
              <span class="mini-status ${it.status === "ready" ? "published" : "scheduled"}">${esc(it.status)}</span>
            </div>
            <p>${esc(it.description)}</p>
            <span class="mono hook-methods">${esc((it.methods || []).join(" · "))}</span>
          </div>`
      )
      .join("");
  };

  async function loadContentStudioStatus() {
    try {
      const resp = await fetch("/api/content-studio/status");
      if (resp.ok) KC.renderContentStudio(await resp.json());
    } catch {}
  }

  async function loadVoiceovers() {
    const list = document.getElementById("voiceover-history-list");
    const pill = document.getElementById("cache-count-pill");
    if (!list) return;
    try {
      const [voResp, ovResp] = await Promise.all([fetch("/api/voiceovers"), fetch("/api/overview")]);
      const voData = await voResp.json();
      const ovData = await ovResp.json();
      if (pill) pill.textContent = `${ovData.cached_audios ?? 0} cached`;
      const items = voData.voiceovers || [];
      if (!items.length) {
        list.innerHTML = '<p class="muted-empty">Generated voiceovers are archived here and cached by SHA-256 in SQLite.</p>';
        return;
      }
      list.innerHTML = items
        .map(
          (v) => `
            <div class="vo-item">
              <div class="vo-item-head">
                <span>${esc(v.language_code)} · ${esc(v.speaker)} · ${esc(v.pace)}×</span>
                <span>${esc((v.created_at || "").slice(0, 10))}</span>
              </div>
              <div class="vo-item-text">${esc(v.translated_text || v.script_text)}</div>
            </div>`
        )
        .join("");
    } catch {}
  }

  async function generateVoiceover() {
    const script = document.getElementById("reel-script-input").value.trim();
    const errNode = document.getElementById("voice-error");
    if (script.length < 5) { KC.setError(errNode, "Add a spoken reel script first."); return; }
    KC.setError(errNode, "");

    const btn = document.getElementById("voiceover-btn");
    const spin = document.getElementById("voice-spinner");
    const lbl = document.getElementById("voiceover-btn-text");
    btn.disabled = true;
    spin.classList.remove("hidden");
    lbl.textContent = "Synthesizing...";

    try {
      const resp = await fetch("/api/voiceover", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          script,
          target_language_code: document.getElementById("voice-lang-select").value || "en-IN",
          speaker: document.getElementById("speaker-select").value || "shubh",
          pace: parseFloat(document.getElementById("pace-slider").value) || 1.05,
          translate: document.getElementById("translate-toggle").checked,
          mode: document.getElementById("translate-mode-select").value || "modern-colloquial",
          campaign_id: KC.state.activeCampaignId,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Voiceover synthesis failed");

      const dataUrl = `data:${data.mime_type || "audio/mpeg"};base64,${data.audio_base64}`;
      const audio = document.getElementById("voice-audio");
      const dl = document.getElementById("voice-download-link");
      audio.src = dataUrl;
      dl.href = dataUrl;
      dl.download = `kathacast-${data.language_code}-${data.speaker}.${data.codec || "mp3"}`;

      document.getElementById("voice-used-badge").textContent = `${data.tts_model} · ${data.speaker} · ${data.language_code}`;
      const cacheBadge = document.getElementById("voice-cache-badge");
      cacheBadge.textContent = data.cache_hit ? "SQLITE CACHE HIT" : "FRESH SYNTH";
      cacheBadge.className = `mono origin-badge ${data.cache_hit ? "live" : "amber"}`;
      document.getElementById("voice-latency-badge").textContent = `${data.latency_ms || 0} ms`;

      const tBox = document.getElementById("translated-box");
      if (data.translation_used && data.spoken_text) {
        document.getElementById("trans-model-label").textContent = data.translation_model || "mayura:v1";
        document.getElementById("translated-script-text").textContent = data.spoken_text;
        tBox.classList.remove("hidden");
      } else {
        tBox.classList.add("hidden");
      }

      document.getElementById("voice-output").classList.remove("hidden");
      audio.play().catch(() => {});
      toast(data.cache_hit ? "Instant replay from SQLite cache!" : "Voiceover synthesized & cached!");
      loadVoiceovers();
    } catch (err) {
      KC.setError(errNode, err.message || "Could not synthesize voiceover.");
    } finally {
      btn.disabled = false;
      spin.classList.add("hidden");
      lbl.textContent = "Synthesize & Cache Voiceover";
    }
  }

  // =========================================================================
  // WORKSPACE 5: CONTENT CALENDAR KANBAN
  // =========================================================================

  const NEXT_STATUS = { draft: "scheduled", scheduled: "published", published: "draft" };

  async function loadCalendar() {
    try {
      const resp = await fetch("/api/calendar");
      const data = await resp.json();
      const items = data.items || [];
      const groups = { draft: [], scheduled: [], published: [] };
      for (const it of items) {
        (groups[it.status] || groups.draft).push(it);
      }

      ["draft", "scheduled", "published"].forEach((st) => {
        const col = document.getElementById(`cal-col-${st}`);
        const cnt = document.getElementById(`cal-count-${st}`);
        if (cnt) cnt.textContent = String(groups[st].length);
        if (!col) return;
        col.innerHTML = groups[st].length
          ? groups[st]
              .map(
                (it) => `
                  <article class="cal-card" draggable="true" data-cal-id="${esc(it.id)}" data-cal-status="${esc(it.status)}">
                    <div class="cal-card-top">
                      <span class="plat-badge ${esc(it.platform)}">${esc(it.platform)}</span>
                      <button class="icon-btn" style="padding:2px 6px;font-size:10px" data-cal-del="${esc(it.id)}" type="button">✕</button>
                    </div>
                    <div class="cal-title">${esc(it.title)}</div>
                    ${it.notes ? `<div class="cal-notes">${esc(it.notes)}</div>` : ""}
                    <div class="cal-foot">
                      <span class="cal-date">${esc(it.publish_date)}</span>
                      <button class="cal-advance-btn" data-cal-next="${esc(it.id)}" data-next-st="${NEXT_STATUS[it.status]}" type="button">
                        → ${NEXT_STATUS[it.status]}
                      </button>
                    </div>
                  </article>`
              )
              .join("")
          : '<p class="muted-empty">Drop items here.</p>';

        col.querySelectorAll(".cal-card").forEach((card) => {
          card.addEventListener("dragstart", () => {
            s.dragItemId = card.dataset.calId;
            card.classList.add("dragging");
          });
          card.addEventListener("dragend", () => card.classList.remove("dragging"));
        });
        col.querySelectorAll("[data-cal-next]").forEach((btn) => {
          btn.addEventListener("click", () => updateCalStatus(btn.dataset.calNext, btn.dataset.nextSt));
        });
        col.querySelectorAll("[data-cal-del]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await fetch(`/api/calendar/${encodeURIComponent(btn.dataset.calDel)}`, { method: "DELETE" });
            loadCalendar();
            KC.refreshOverviewBadges();
          });
        });
      });
    } catch {}
  }

  async function updateCalStatus(id, status) {
    const resp = await fetch(`/api/calendar/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    if (resp.ok) {
      toast(`Moved to ${status}`);
      loadCalendar();
      KC.refreshOverviewBadges();
    }
  }

  // =========================================================================
  // WORKSPACE 6: CREATOR GROWTH ANALYTICS (SVG Charts + 16-Week Heatmap)
  // =========================================================================

  async function loadAnalytics() {
    try {
      const resp = await fetch("/api/analytics");
      const data = await resp.json();
      const ov = data.overview || {};

      document.getElementById("analytics-kpi-grid").innerHTML = [
        { lbl: "CAMPAIGNS", val: ov.campaigns ?? 0, sub: `${ov.published ?? 0} published` },
        { lbl: "HOOKS SCORED", val: ov.hooks_scored ?? 0, sub: `Prism calibrated` },
        { lbl: "AVG STOP-SCROLL", val: `${ov.avg_stop_scroll ?? 0}%`, sub: "Hook Lab mean" },
        { lbl: "CACHED AUDIOS", val: ov.cached_audios ?? 0, sub: "SHA-256 Bulbul v3" },
        { lbl: "UPCOMING QUEUE", val: ov.upcoming_queue ?? 0, sub: `${ov.duels ?? 0} model duels` },
      ]
        .map(
          (k) => `
            <div class="kpi-card">
              <div class="kpi-label">${esc(k.lbl)}</div>
              <div class="kpi-value">${esc(k.val)}</div>
              <div class="kpi-sub">${esc(k.sub)}</div>
            </div>`
        )
        .join("");

      // 16-week heatmap
      document.getElementById("active-days-label").textContent = `${data.active_days ?? 0} active days`;
      const hm = document.getElementById("heatmap-grid");
      hm.innerHTML = (data.heatmap || [])
        .map((c) => {
          const lv = c.count === 0 ? 0 : c.count === 1 ? 1 : c.count === 2 ? 2 : c.count <= 4 ? 3 : 4;
          return `<span class="hm-cell lv-${lv}" title="${esc(c.date)}: ${c.count} items"></span>`;
        })
        .join("");

      // Platform Mix SVG Bar Chart
      const plats = data.platform_distribution || [];
      const pMax = Math.max(1, ...plats.map((x) => x.count));
      const pColors = { x: "#6366F1", linkedin: "#0A66C2", instagram: "#F43F5E", devto: "#10B981", reel: "#F59E0B" };
      const pBars = plats
        .map((p, i) => {
          const w = Math.round((p.count / pMax) * 240);
          const y = 20 + i * 34;
          return `
            <text x="8" y="${y + 16}" fill="var(--ink-soft)" font-size="11" font-family="JetBrains Mono" font-weight="600">${esc(p.platform.toUpperCase())}</text>
            <rect x="96" y="${y + 2}" width="240" height="18" rx="9" fill="var(--mist)" />
            <rect x="96" y="${y + 2}" width="${Math.max(10, w)}" height="18" rx="9" fill="${pColors[p.platform] || "#6366F1"}" />
            <text x="348" y="${y + 16}" fill="var(--ink)" font-size="11" font-family="JetBrains Mono" font-weight="700">${p.count}</text>`;
        })
        .join("");
      document.getElementById("platform-chart").innerHTML = plats.length
        ? `<svg viewBox="0 0 390 ${Math.max(120, plats.length * 34 + 28)}" role="img" aria-label="Platform distribution">${pBars}</svg>`
        : '<p class="muted-empty">No scheduled posts yet.</p>';

      // Hook Stop-Scroll Trend SVG Line/Area Chart
      const trend = data.hook_trend || [];
      if (trend.length) {
        const W = 400;
        const H = 180;
        const padX = 28;
        const padY = 20;
        const stepX = trend.length > 1 ? (W - padX * 2) / (trend.length - 1) : 0;
        const pts = trend.map((pt, i) => ({
          x: padX + i * stepX,
          y: H - padY - ((pt.score_pct || 0) / 100) * (H - padY * 2),
          label: `${pt.score_pct}%`,
        }));
        const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
        const areaPath = `${linePath} L${pts[pts.length - 1].x.toFixed(1)},${H - padY} L${pts[0].x.toFixed(1)},${H - padY} Z`;
        const dots = pts
          .map(
            (p) =>
              `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4.5" fill="var(--coral)" stroke="var(--surface)" stroke-width="2" />
               <text x="${p.x.toFixed(1)}" y="${(p.y - 9).toFixed(1)}" text-anchor="middle" fill="var(--ink-soft)" font-size="9.5" font-family="JetBrains Mono">${p.label}</text>`
          )
          .join("");
        document.getElementById("hook-trend-chart").innerHTML = `
          <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Hook score trend">
            <line x1="${padX}" y1="${H - padY}" x2="${W - padX}" y2="${H - padY}" stroke="var(--border)" stroke-width="1" />
            <path d="${areaPath}" fill="var(--indigo-soft)" opacity="0.65" />
            <path d="${linePath}" fill="none" stroke="var(--indigo)" stroke-width="2.5" stroke-linejoin="round" />
            ${dots}
          </svg>`;
      } else {
        document.getElementById("hook-trend-chart").innerHTML = '<p class="muted-empty">Score hooks to chart your trend.</p>';
      }

      // Model Usage Bars
      const mu = data.model_usage || [];
      const mMax = Math.max(1, ...mu.map((m) => m.count));
      document.getElementById("model-usage-chart").innerHTML = mu.length
        ? mu
            .map(
              (m) => `
                <div class="mu-row">
                  <span class="mono" style="color:var(--ink)">${esc(m.model)}</span>
                  <div class="mu-track"><div class="mu-fill" style="width:${Math.round((m.count / mMax) * 100)}%"></div></div>
                  <span class="mono" style="text-align:right;color:var(--muted)">${m.count}</span>
                </div>`
            )
            .join("")
        : '<p class="muted-empty">No model runs logged yet.</p>';
    } catch {}
  }

  // =========================================================================
  // Bind Studio Events
  // =========================================================================

  async function runHookTournament() {
    const errEl = document.getElementById("hook-error");
    const spinner = document.getElementById("tournament-spinner");
    const btn = document.getElementById("run-tournament-btn");
    const box = document.getElementById("tournament-results");
    const list = document.getElementById("tournament-list");
    KC.setError(errEl, "");

    const rawInput = (document.getElementById("hook-input")?.value || "").trim();
    const lines = rawInput
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter((l) => l.length >= 5);
    const buildLog = (document.getElementById("build-log-input")?.value || "").trim();

    if (lines.length < 2 && buildLog.length < 10) {
      KC.setError(errEl, "Paste 2+ hooks (one per line) or load a build log to auto-generate 4 angles.");
      return;
    }

    spinner?.classList.remove("hidden");
    if (btn) btn.disabled = true;
    try {
      const resp = await fetch("/api/hook-tournament", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          hooks: lines.length >= 2 ? lines : [],
          build_log: buildLog,
          platform: s.hookPlatform || "x",
          campaign_id: KC.state.activeCampaignId || null,
          auto_generate: lines.length < 2,
          save: true,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Tournament failed");

      box?.classList.remove("hidden");
      document.getElementById("tournament-latency-pill").textContent = `${data.latency_ms} ms`;
      list.innerHTML = (data.ranked_hooks || [])
        .map((item, idx) => {
          const pct = Math.round((item.stop_scroll_prob || 0) * 100);
          return `
            <div class="tourn-item ${idx === 0 ? "winner" : ""}">
              <div class="tourn-top">
                <span class="mono">${idx === 0 ? "🏆 #1 WINNER" : `#${item.rank}`} · ${esc(item.angle || "Angle")}</span>
                <span class="mono" style="color:var(--indigo);font-weight:700">${pct}% stop-scroll · ${item.virality_tier_score}/3</span>
              </div>
              <div class="tourn-hook-text">${esc(item.hook)}</div>
              <div class="tourn-actions">
                <button class="btn-secondary tourn-apply-btn" type="button" data-hook="${esc(item.hook)}">Apply to Tweet #1</button>
              </div>
            </div>`;
        })
        .join("");

      list.querySelectorAll(".tourn-apply-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const h = b.dataset.hook;
          if (!Array.isArray(KC.state.currentPack.x_thread) || !KC.state.currentPack.x_thread.length) {
            KC.state.currentPack.x_thread = [h];
          } else {
            KC.state.currentPack.x_thread[0] = h;
          }
          KC.renderXThread();
          KC.switchView("campaign");
          toast("Applied tournament hook to Tweet #1");
        });
      });

      await loadHookLeaderboard();
    } catch (e) {
      KC.setError(errEl, e.message);
    } finally {
      spinner?.classList.add("hidden");
      if (btn) btn.disabled = false;
    }
  }

  async function listClonedVoices() {
    const out = document.getElementById("cs-wb-output");
    if (!out) return;
    out.classList.remove("hidden");
    out.textContent = "Loading cloned voices...";
    try {
      const resp = await fetch("/api/content-studio/voices");
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Could not list voices");
      const voices = data.voices || [];
      if (!voices.length) {
        out.innerHTML = '<span class="muted-empty">No cloned voices yet. Upload a sample to create one.</span>';
        return;
      }
      out.innerHTML = voices
        .map((v) => `<div style="padding:4px 0;border-bottom:1px solid var(--border)"><strong>${esc(v.name || v.id || "Voice")}</strong> <span class="mono">${esc(v.id || "")}</span></div>`)
        .join("");
    } catch (e) {
      out.innerHTML = `<span style="color:var(--coral)">${esc(e.message)}</span>`;
    }
  }

  async function handleCloneUpload(file) {
    const out = document.getElementById("cs-wb-output");
    if (!file || !out) return;
    const name = prompt("Name your creator voice clone:", "Creator Voice") || "Creator Voice";
    out.classList.remove("hidden");
    out.textContent = `Creating voice clone "${name}"...`;
    try {
      const fd = new FormData();
      fd.append("name", name);
      fd.append("audio", file);
      const resp = await fetch("/api/content-studio/voices", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Clone failed");
      out.innerHTML = `<span style="color:var(--emerald)">✓ Voice cloned:</span> <code class="mono">${esc(JSON.stringify(data.voice))}</code>`;
    } catch (e) {
      out.innerHTML = `<span style="color:var(--coral)">${esc(e.message)}</span>`;
    }
  }

  async function handleDubUpload(file) {
    const out = document.getElementById("cs-wb-output");
    const lang = document.getElementById("cs-dub-lang")?.value || "hi-IN";
    if (!file || !out) return;
    out.classList.remove("hidden");
    out.textContent = `Starting dubbing job (${lang})...`;
    try {
      const fd = new FormData();
      fd.append("target_language", lang);
      fd.append("video", file);
      const resp = await fetch("/api/content-studio/dubbing/create", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Dubbing failed");
      out.innerHTML = `<span style="color:var(--emerald)">✓ Dubbing job created:</span> <code class="mono">${esc(JSON.stringify(data.dubbing_job))}</code>`;
    } catch (e) {
      out.innerHTML = `<span style="color:var(--coral)">${esc(e.message)}</span>`;
    }
  }

  function bindStudioEvents() {
    // Model Duel
    document.getElementById("run-duel-btn")?.addEventListener("click", runDuel);
    document.getElementById("duel-load-active-btn")?.addEventListener("click", () => {
      const log = document.getElementById("build-log-input")?.value.trim();
      if (log) {
        document.getElementById("duel-prompt").value = `Turn this build log into one sharp post:\n${log}`;
        toast("Loaded active campaign log");
      }
    });
    document.getElementById("vote-a-btn")?.addEventListener("click", () => voteDuel("model_a"));
    document.getElementById("vote-b-btn")?.addEventListener("click", () => voteDuel("model_b"));
    document.getElementById("copy-duel-a")?.addEventListener("click", () => KC.copyText(s.duelOutA, "Corner A copied"));
    document.getElementById("copy-duel-b")?.addEventListener("click", () => KC.copyText(s.duelOutB, "Corner B copied"));

    // Hook Lab
    document.querySelectorAll("[data-hook-platform]").forEach((chip) => {
      chip.addEventListener("click", () => setHookPlatform(chip.dataset.hookPlatform));
    });
    document.getElementById("score-hook-btn")?.addEventListener("click", () => scoreHook(null));
    document.getElementById("run-tournament-btn")?.addEventListener("click", runHookTournament);
    document.getElementById("cs-load-voices-btn")?.addEventListener("click", listClonedVoices);
    document.getElementById("cs-clone-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) handleCloneUpload(f);
      e.target.value = "";
    });
    document.getElementById("cs-dub-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) handleDubUpload(f);
      e.target.value = "";
    });
    document.getElementById("auto-schedule-cal-btn")?.addEventListener("click", () => {
      if (KC.autoScheduleCampaign) KC.autoScheduleCampaign();
    });
    document.getElementById("copy-rewrite-btn")?.addEventListener("click", () => {
      if (s.lastRewrite) KC.copyText(s.lastRewrite, "Rewrite copied");
    });
    document.getElementById("apply-rewrite-btn")?.addEventListener("click", () => {
      if (!s.lastRewrite) return;
      if (!Array.isArray(KC.state.currentPack.x_thread) || !KC.state.currentPack.x_thread.length) {
        KC.state.currentPack.x_thread = [s.lastRewrite];
      } else {
        KC.state.currentPack.x_thread[0] = s.lastRewrite;
      }
      KC.renderXThread();
      KC.switchView("campaign");
      toast("Applied rewrite to Tweet #1");
    });
    document.querySelectorAll("[data-hook-sort]").forEach((btn) => {
      btn.addEventListener("click", () => {
        s.hookSort = btn.dataset.hookSort;
        document.querySelectorAll("[data-hook-sort]").forEach((b) => b.classList.toggle("active", b === btn));
        loadHookLeaderboard();
      });
    });

    // Reel Voiceover
    const pace = document.getElementById("pace-slider");
    pace?.addEventListener("input", () => {
      document.getElementById("pace-value").textContent = `${Number(pace.value).toFixed(2)}×`;
    });
    document.getElementById("regen-reel-btn")?.addEventListener("click", () => KC.regenerateReelScript());
    document.getElementById("voiceover-btn")?.addEventListener("click", generateVoiceover);

    // Calendar Kanban Drag & Drop
    document.querySelectorAll(".kanban-col").forEach((col) => {
      col.addEventListener("dragover", (e) => { e.preventDefault(); col.classList.add("drag-over"); });
      col.addEventListener("dragleave", () => col.classList.remove("drag-over"));
      col.addEventListener("drop", (e) => {
        e.preventDefault();
        col.classList.remove("drag-over");
        if (s.dragItemId) {
          updateCalStatus(s.dragItemId, col.dataset.statusCol);
          s.dragItemId = null;
        }
      });
    });

    // Add Calendar Modal
    const calModal = document.getElementById("cal-modal");
    document.getElementById("open-add-cal-btn")?.addEventListener("click", () => {
      const dateInput = document.getElementById("cal-date");
      if (dateInput && !dateInput.value) dateInput.value = new Date().toISOString().slice(0, 10);
      calModal?.classList.remove("hidden");
    });
    document.getElementById("close-cal-modal-btn")?.addEventListener("click", () => calModal?.classList.add("hidden"));
    calModal?.addEventListener("click", (e) => { if (e.target === calModal) calModal.classList.add("hidden"); });
    document.getElementById("cal-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const resp = await fetch("/api/calendar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: document.getElementById("cal-title").value.trim(),
          platform: document.getElementById("cal-platform").value,
          publish_date: document.getElementById("cal-date").value,
          status: document.getElementById("cal-status").value,
          campaign_id: document.getElementById("cal-campaign").value || null,
          notes: document.getElementById("cal-notes").value.trim(),
        }),
      });
      if (resp.ok) {
        e.target.reset();
        calModal?.classList.add("hidden");
        toast("Post scheduled!");
        loadCalendar();
        KC.refreshOverviewBadges();
      }
    });

    // Analytics
    document.getElementById("refresh-analytics-btn")?.addEventListener("click", loadAnalytics);
  }

  bindStudioEvents();
})();
