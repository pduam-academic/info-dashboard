(() => {
  "use strict";

  const TZ = "Asia/Kolkata";

  const state = {
    notices: [],
    news: [],
    categories: [],
    directPortals: [],
    status: null,
    search: "",
    source: "all",
    noticeChip: "all",
    newsTab: "all",
    dateRange: "all",
  };

  const els = {
    lastUpdated: document.getElementById("last-updated"),
    healthToggle: document.getElementById("health-toggle"),
    healthPanel: document.getElementById("health-panel"),
    healthClose: document.getElementById("health-close"),
    healthGrid: document.getElementById("health-grid"),
    portalsBar: document.getElementById("portals-bar"),
    portalLinks: document.getElementById("portal-links"),
    searchInput: document.getElementById("search-input"),
    sourceFilter: document.getElementById("source-filter"),
    dateButtons: document.querySelectorAll(".date-btn"),
    resetBtn: document.getElementById("reset-filters"),
    noticesCount: document.getElementById("notices-count"),
    noticesChips: document.getElementById("notices-chips"),
    noticesList: document.getElementById("notices-list"),
    newsCount: document.getElementById("news-count"),
    newsTabs: document.getElementById("news-tabs"),
    newsList: document.getElementById("news-list"),
  };

  /* ---------- Utilities ---------- */

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    if (typeof url === "string" && /^https?:\/\//i.test(url.trim())) {
      return url.trim();
    }
    return "#";
  }

  function toIstDateKey(dateObj) {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: TZ,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(dateObj);
  }

  function getIstDayKeys() {
    const now = new Date();
    const todayKey = toIstDateKey(now);
    const yesterdayKey = toIstDateKey(new Date(now.getTime() - 86400000));
    return { now, todayKey, yesterdayKey };
  }

  function parseDate(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function formatUpdatedTime(iso) {
    const d = parseDate(iso);
    if (!d) return "Updated recently";
    const formatted = new Intl.DateTimeFormat("en-IN", {
      timeZone: TZ,
      day: "numeric",
      month: "short",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    }).format(d);
    return `Updated ${formatted} IST`;
  }

  function formatItemDate(item) {
    const raw = item.published_at || item.effective_date || item.first_seen_at;
    const d = parseDate(raw);
    if (!d) return "";

    const { todayKey, yesterdayKey } = getIstDayKeys();
    const itemKey = toIstDateKey(d);

    const istTimeParts = new Intl.DateTimeFormat("en-IN", {
      timeZone: TZ,
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    }).format(d);

    // Date-only scrapes default to midnight (12:00 am); hide dummy midnight times
    const isMidnight = /^12:00\s*am$/i.test(istTimeParts.trim());

    if (itemKey === todayKey) {
      return isMidnight ? "Today" : `Today · ${istTimeParts}`;
    }
    if (itemKey === yesterdayKey) {
      return isMidnight ? "Yesterday" : `Yesterday · ${istTimeParts}`;
    }

    return new Intl.DateTimeFormat("en-IN", {
      timeZone: TZ,
      day: "numeric",
      month: "short",
      year: "numeric",
    }).format(d);
  }

  function getFreshnessBadge(item) {
    const { todayKey } = getIstDayKeys();
    const eff = parseDate(item.published_at || item.effective_date);
    if (eff && toIstDateKey(eff) === todayKey) {
      return "Today";
    }
    const seen = parseDate(item.first_seen_at);
    if (seen && toIstDateKey(seen) === todayKey) {
      return "New";
    }
    return "";
  }

  function matchesDateRange(item, range) {
    if (range === "all") return true;
    const d = parseDate(item.effective_date || item.published_at || item.first_seen_at);
    if (!d) return false;

    const { now, todayKey } = getIstDayKeys();
    if (range === "today") {
      return toIstDateKey(d) === todayKey;
    }
    if (range === "7d") {
      return now.getTime() - d.getTime() <= 7 * 86400000;
    }
    return true;
  }

  function matchesSearch(item, query) {
    if (!query) return true;
    const haystack = `${item.title || ""} ${item.summary || ""} ${item.source_name || ""} ${item.badge || ""}`.toLowerCase();
    return haystack.includes(query);
  }

  function getSourcesMap() {
    return (state.status && state.status.sources) || {};
  }

  function getSourceList(groupType) {
    const sources = Object.values(getSourcesMap());
    if (groupType === "institutional") {
      return sources.filter((s) => s.group === "institutional" && s.status !== "paused");
    }
    return sources.filter((s) => s.group !== "institutional" && s.status !== "paused");
  }

  /* ---------- Rendering: Header & Source Health ---------- */

  function renderHeaderAndHealth() {
    const updatedAt =
      (state.status && state.status.updated_at) ||
      (state.notices[0] && state.notices[0].first_seen_at) ||
      null;
    els.lastUpdated.textContent = formatUpdatedTime(updatedAt);

    const sources = Object.values(getSourcesMap());
    const activeSources = sources.filter((s) => s.status !== "paused");
    const degraded = activeSources.filter((s) => s.status === "degraded");

    els.healthToggle.classList.remove("all-ok", "has-warning");
    if (degraded.length > 0) {
      els.healthToggle.classList.add("has-warning");
      els.healthToggle.textContent = `${degraded.length} source${degraded.length > 1 ? "s" : ""} degraded`;
    } else {
      els.healthToggle.classList.add("all-ok");
      els.healthToggle.textContent = `All ${activeSources.length} sources live`;
    }

    if (!sources.length) {
      els.healthGrid.innerHTML = `<p class="empty-state">No source status data found.</p>`;
      return;
    }

    els.healthGrid.innerHTML = sources
      .map((s) => {
        const dotClass = escapeHtml(s.status || "empty");
        const countText =
          s.status === "paused"
            ? "Paused"
            : `${s.item_count ?? 0} item${s.item_count === 1 ? "" : "s"} · ${s.status}`;
        const errHtml = s.error
          ? `<div class="health-error">${escapeHtml(s.error)}</div>`
          : "";
        return `
          <div class="health-card">
            <div class="health-card-top">
              <a class="health-name" href="${safeUrl(s.url)}" target="_blank" rel="noopener noreferrer">
                ${escapeHtml(s.name)}
              </a>
              <span class="health-dot ${dotClass}" title="${dotClass}"></span>
            </div>
            <div class="health-meta">${escapeHtml(countText)}</div>
            ${errHtml}
          </div>
        `;
      })
      .join("");
  }

  /* ---------- Rendering: Direct Portals Strip ---------- */

  function renderDirectPortals() {
    if (!els.portalsBar || !els.portalLinks) return;
    const portals = state.directPortals.filter(
      (p) => p && typeof p.url === "string" && /^https?:\/\//i.test(p.url.trim())
    );
    if (!portals.length) {
      els.portalsBar.hidden = true;
      return;
    }

    els.portalLinks.innerHTML = portals
      .map((p) => {
        const label = escapeHtml(p.label || p.id || "Portal");
        const group = p.group ? `${escapeHtml(p.group)} · ` : "";
        return `
          <a
            class="portal-pill"
            href="${safeUrl(p.url)}"
            target="_blank"
            rel="noopener noreferrer"
            title="${group}Open official portal in new tab"
          >${label}<span class="portal-arrow" aria-hidden="true">↗</span></a>
        `;
      })
      .join("");

    els.portalsBar.hidden = false;
  }

  /* ---------- Rendering: Source Dropdown ---------- */

  function populateSourceFilter() {
    const instSources = getSourceList("institutional");
    const newsSources = getSourceList("news");

    let html = `<option value="all">All sources</option>`;
    if (instSources.length) {
      html += `<optgroup label="Official Institutions">`;
      html += instSources
        .map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`)
        .join("");
      html += `</optgroup>`;
    }
    if (newsSources.length) {
      html += `<optgroup label="News Outlets">`;
      html += newsSources
        .map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`)
        .join("");
      html += `</optgroup>`;
    }

    els.sourceFilter.innerHTML = html;
    els.sourceFilter.value = state.source;
  }

  /* ---------- Rendering: Feed Cards ---------- */

  function renderItemCard(item, isNotice) {
    const badge = escapeHtml(item.badge || item.source_name || "");
    const freshness = getFreshnessBadge(item);
    const dateLabel = formatItemDate(item);
    const title = escapeHtml(item.title || "Untitled");
    const summary = !isNotice && item.summary ? `<p class="item-summary">${escapeHtml(item.summary)}</p>` : "";

    return `
      <a class="feed-item" href="${safeUrl(item.url)}" target="_blank" rel="noopener noreferrer">
        <div class="feed-item-top">
          <span class="source-badge ${isNotice ? "is-notice" : ""}">${badge}</span>
          ${freshness ? `<span class="new-badge">${freshness}</span>` : ""}
          ${dateLabel ? `<span class="item-date">${escapeHtml(dateLabel)}</span>` : ""}
        </div>
        <h3 class="item-title">${title}</h3>
        ${summary}
      </a>
    `;
  }

  /* ---------- Rendering: Notices Panel ---------- */

  function renderNoticeChips() {
    const instSources = getSourceList("institutional");
    const activeKey = state.source !== "all" ? state.source : state.noticeChip;

    const chips = [
      `<button type="button" class="chip ${activeKey === "all" ? "active" : ""}" data-inst="all">All</button>`,
      ...instSources.map((s) => {
        const isActive = activeKey === s.id;
        const warnDot = s.status === "degraded" ? `<span class="chip-dot" title="Temporarily degraded"></span>` : "";
        return `
          <button type="button" class="chip ${isActive ? "active" : ""}" data-inst="${escapeHtml(s.id)}">
            ${escapeHtml(s.badge || s.name)}${warnDot}
          </button>
        `;
      }),
    ];

    els.noticesChips.innerHTML = chips.join("");
  }

  function renderNotices() {
    renderNoticeChips();

    const query = state.search.trim().toLowerCase();
    const filtered = state.notices.filter((item) => {
      if (state.source !== "all" && item.source_id !== state.source) return false;
      if (state.source === "all" && state.noticeChip !== "all" && item.source_id !== state.noticeChip) {
        return false;
      }
      if (!matchesDateRange(item, state.dateRange)) return false;
      if (!matchesSearch(item, query)) return false;
      return true;
    });

    els.noticesCount.textContent = String(filtered.length);

    if (!filtered.length) {
      els.noticesList.innerHTML = `<p class="empty-state">No official notices match your current filters.</p>`;
      return;
    }

    els.noticesList.innerHTML = filtered.map((item) => renderItemCard(item, true)).join("");
  }

  /* ---------- Rendering: News Panel ---------- */

  function renderNews() {
    const query = state.search.trim().toLowerCase();

    const baseNews = state.news.filter((item) => {
      if (state.source !== "all" && item.source_id !== state.source) return false;
      if (!matchesDateRange(item, state.dateRange)) return false;
      if (!matchesSearch(item, query)) return false;
      return true;
    });

    const tabDefs = [{ id: "all", label: "All" }, ...state.categories];
    els.newsTabs.innerHTML = tabDefs
      .map((cat) => {
        const count =
          cat.id === "all"
            ? baseNews.length
            : baseNews.filter((item) => item.category === cat.id).length;
        const isActive = state.newsTab === cat.id;
        return `
          <button
            type="button"
            role="tab"
            aria-selected="${isActive}"
            class="tab-btn ${isActive ? "active" : ""}"
            data-cat="${escapeHtml(cat.id)}"
          >
            ${escapeHtml(cat.label)} <span class="tab-count">${count}</span>
          </button>
        `;
      })
      .join("");

    const visibleNews =
      state.newsTab === "all"
        ? baseNews
        : baseNews.filter((item) => item.category === state.newsTab);

    els.newsCount.textContent = String(visibleNews.length);

    if (!visibleNews.length) {
      els.newsList.innerHTML = `<p class="empty-state">No news updates match your current filters.</p>`;
      return;
    }

    els.newsList.innerHTML = visibleNews.map((item) => renderItemCard(item, false)).join("");
  }

  /* ---------- Sync Controls & Re-render ---------- */

  function updateResetButton() {
    const isFiltered =
      state.search.trim() !== "" ||
      state.source !== "all" ||
      state.noticeChip !== "all" ||
      state.newsTab !== "all" ||
      state.dateRange !== "all";
    els.resetBtn.hidden = !isFiltered;
  }

  function renderAll() {
    renderNotices();
    renderNews();
    updateResetButton();
  }

  /* ---------- Event Listeners ---------- */

  function bindEvents() {
    els.healthToggle.addEventListener("click", () => {
      const willOpen = els.healthPanel.hidden;
      els.healthPanel.hidden = !willOpen;
      els.healthToggle.setAttribute("aria-expanded", String(willOpen));
    });

    els.healthClose.addEventListener("click", () => {
      els.healthPanel.hidden = true;
      els.healthToggle.setAttribute("aria-expanded", "false");
    });

    els.searchInput.addEventListener("input", (e) => {
      state.search = e.target.value;
      renderAll();
    });

    els.sourceFilter.addEventListener("change", (e) => {
      state.source = e.target.value;
      if (state.source === "all") {
        state.noticeChip = "all";
      } else {
        const srcMeta = getSourcesMap()[state.source];
        if (srcMeta && srcMeta.group !== "institutional") {
          state.newsTab = "all";
        }
      }
      renderAll();
    });

    els.dateButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        state.dateRange = btn.dataset.range || "all";
        els.dateButtons.forEach((b) => b.classList.toggle("active", b === btn));
        renderAll();
      });
    });

    els.noticesChips.addEventListener("click", (e) => {
      const btn = e.target.closest(".chip");
      if (!btn) return;
      state.noticeChip = btn.dataset.inst || "all";
      if (state.source !== "all") {
        state.source = "all";
        els.sourceFilter.value = "all";
      }
      renderAll();
    });

    els.newsTabs.addEventListener("click", (e) => {
      const btn = e.target.closest(".tab-btn");
      if (!btn) return;
      state.newsTab = btn.dataset.cat || "all";
      renderAll();
    });

    els.resetBtn.addEventListener("click", () => {
      state.search = "";
      state.source = "all";
      state.noticeChip = "all";
      state.newsTab = "all";
      state.dateRange = "all";

      els.searchInput.value = "";
      els.sourceFilter.value = "all";
      els.dateButtons.forEach((b) => b.classList.toggle("active", b.dataset.range === "all"));
      renderAll();
    });
  }

  /* ---------- Load Data & Boot ---------- */

  async function fetchJson(path) {
    const res = await fetch(path, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status} loading ${path}`);
    return res.json();
  }

  async function init() {
    bindEvents();
    try {
      const [noticesData, newsData, statusData, configData] = await Promise.all([
        fetchJson("data/notices.json"),
        fetchJson("data/news.json"),
        fetchJson("data/status.json"),
        fetchJson("config/sources.json").catch(() => ({})),
      ]);

      state.notices = Array.isArray(noticesData.items) ? noticesData.items : [];
      state.news = Array.isArray(newsData.items) ? newsData.items : [];
      state.categories = Array.isArray(newsData.categories) ? newsData.categories : [];
      state.status = statusData || {};
      state.directPortals =
        configData && Array.isArray(configData.direct_portals)
          ? configData.direct_portals
          : [];

      renderHeaderAndHealth();
      renderDirectPortals();
      populateSourceFilter();
      renderAll();
    } catch (err) {
      console.error("Dashboard load error:", err);
      els.lastUpdated.textContent = "Unable to load data";
      els.healthToggle.textContent = "Load error";
      els.healthToggle.classList.add("has-warning");
      const msg = `<p class="empty-state">Could not load feed data. Open this dashboard via Cloudflare Pages (or a local web server).</p>`;
      els.noticesList.innerHTML = msg;
      els.newsList.innerHTML = msg;
    }
  }

  init();
})();
