(() => {
  "use strict";

  const TZ = "Asia/Kolkata";

  const state = {
    news: [],
    categories: [],
    directPortals: [],
    status: null,
    search: "",
    source: "all",
    portalGroup: "all",
    newsTab: "all",
    dateRange: "all",
  };

  const els = {
    lastUpdated: document.getElementById("last-updated"),
    healthToggle: document.getElementById("health-toggle"),
    healthPanel: document.getElementById("health-panel"),
    healthClose: document.getElementById("health-close"),
    healthGrid: document.getElementById("health-grid"),
    portalsCount: document.getElementById("portals-count"),
    portalsChips: document.getElementById("portals-chips"),
    portalsList: document.getElementById("portals-list"),
    searchInput: document.getElementById("search-input"),
    sourceFilter: document.getElementById("source-filter"),
    dateButtons: document.querySelectorAll(".date-btn"),
    resetBtn: document.getElementById("reset-filters"),
    newsCount: document.getElementById("news-count"),
    newsTabs: document.getElementById("news-tabs"),
    newsList: document.getElementById("news-list"),
  };

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
