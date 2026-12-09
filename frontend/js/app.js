/* Core application shell, auth session guard, CSRF Fetch client, DOM helpers, and Settings */
(function () {
  "use strict";

  const SETTINGS_KEY = "libracore_settings_v3";
  const DEFAULT_SETTINGS = {
    loanDays: 14,
    lowStockThreshold: 2,
    theme: "light",
    apiBaseUrl: "",
  };

  const VIEW_META = {
    "admin-dashboard": {
      title: "Admin Dashboard",
      subtitle: "Full overview of catalog, users, circulation, reservations, and fines",
    },
    "cashier-dashboard": {
      title: "Cashier Dashboard",
      subtitle: "Circulation desk overview, daily transactions, and student support",
    },
    "student-dashboard": {
      title: "Student Home",
      subtitle: "Your personal loans, due dates, reservations, and fines",
    },
    books: {
      title: "All Books",
      subtitle: "Browse, search, and manage the library catalog",
    },
    "add-book": {
      title: "Add Book",
      subtitle: "Register a new book title with automatic ID generation",
    },
    "issue-book": {
      title: "Issue Book",
      subtitle: "Check out available copies with automatic 14-day due dates",
    },
    "return-book": {
      title: "Return Book",
      subtitle: "Process returns, calculate overdue fines, and restore stock",
    },
    "cashier-overdue": {
      title: "Overdue Records",
      subtitle: "Active loans past their due date requiring follow-up",
    },
    "lost-books": {
      title: "Lost & Found Books",
      subtitle: "Track lost books and restore stock when copies are recovered",
    },
    inventory: {
      title: "Inventory",
      subtitle: "Live stock synchronization across total, issued, and available copies",
    },
    "most-issued": {
      title: "Most-Issued Books",
      subtitle: "Circulation analytics calculated from transaction records",
    },
    transactions: {
      title: "Transaction History",
      subtitle: "Complete audit log of book issues, returns, and daily activity",
    },
    reports: {
      title: "Reports & Exports",
      subtitle: "Preview, print, and download CSV reports",
    },
    "cashier-students": {
      title: "Search Students",
      subtitle: "Look up active student members for book circulation",
    },
    "cashier-activity": {
      title: "My Activity History",
      subtitle: "Personal desk operations performed by your account",
    },
    "student-catalog": {
      title: "Browse Catalogue",
      subtitle: "Search library books, inspect availability, and place reservations",
    },
    "student-loans": {
      title: "My Loans & History",
      subtitle: "Track your active loans, due dates, and past returns",
    },
    "student-reading": {
      title: "My Reading",
      subtitle: "Read issued digital books, save your place, and track your learning streak",
    },
    "student-reading-history": {
      title: "Reading History",
      subtitle: "Synchronized reading progress across all your devices",
    },
    "student-bookmarks": {
      title: "Bookmarks",
      subtitle: "Saved pages across your digital library",
    },
    "student-highlights": {
      title: "Highlights",
      subtitle: "Passages highlighted while reading",
    },
    "student-notes": {
      title: "Notes",
      subtitle: "Personal reading notes linked to book pages",
    },
    "student-streak": {
      title: "Reading Streak",
      subtitle: "Daily reading consistency and completed sessions",
    },
    "student-revision-tests": {
      title: "Revision Tests",
      subtitle: "Completion quizzes generated from your finished books",
    },
    "admin-digital-books": {
      title: "Digital Book Content",
      subtitle: "Manage authorized digital editions for student reading",
    },
    "student-reservations": {
      title: "My Reservations",
      subtitle: "Manage your active book holds and reservation history",
    },
    "student-fines": {
      title: "My Fines",
      subtitle: "Review overdue fines and recorded administrative payments",
    },
    "student-profile": {
      title: "My Profile",
      subtitle: "View your verified student record and update display name",
    },
    "admin-reservations": {
      title: "Reservations Management",
      subtitle: "Review, fulfill, or close student book reservations",
    },
    "admin-fines": {
      title: "Fines & Payments",
      subtitle: "Track overdue fines and record payments or waivers",
    },
    "admin-users": {
      title: "Users & Cashiers",
      subtitle: "Manage cashier staff accounts and student memberships",
    },
    "admin-logs": {
      title: "Activity Logs",
      subtitle: "System-wide audit trail of authentication and circulation events",
    },
    "change-password": {
      title: "Change Password",
      subtitle: "Update your account password securely",
    },
    settings: {
      title: "Settings",
      subtitle: "Configure circulation defaults, appearance, and API diagnostics",
    },
  };

  class ApiError extends Error {
    constructor(message, status, errors, code) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.errors = errors || {};
      this.code = code || "";
    }
  }

  function loadSettings() {
    try {
      const raw = localStorage.getItem(SETTINGS_KEY);
      if (!raw) return { ...DEFAULT_SETTINGS };
      return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
    } catch (_err) {
      return { ...DEFAULT_SETTINGS };
    }
  }

  function saveSettings(nextSettings) {
    LMS.settings = { ...DEFAULT_SETTINGS, ...nextSettings };
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(LMS.settings));
    applyTheme(LMS.settings.theme);
  }

  function applyTheme(theme) {
    if (theme === "editorial" || theme === "dark" || theme === "matcha") {
      document.documentElement.setAttribute("data-theme", theme);
    } else {
      document.documentElement.removeAttribute("data-theme");
    }

    const isDark = theme === "dark";
    const lightBtn = document.getElementById("mode-light-btn");
    const darkBtn = document.getElementById("mode-dark-btn");
    if (lightBtn) {
      lightBtn.classList.toggle("active", !isDark);
      lightBtn.setAttribute("aria-pressed", String(!isDark));
    }
    if (darkBtn) {
      darkBtn.classList.toggle("active", isDark);
      darkBtn.setAttribute("aria-pressed", String(isDark));
    }
  }

  const THEME_LABELS = {
    light: "White Mode (Vibrant Color)",
    dark: "Dark Mode (Midnight Neon)",
    editorial: "Editorial Cinema (Cool Paper)",
    matcha: "Matcha Minimal (Soft Sage)",
  };

  function setTheme(nextTheme, announce = true) {
    saveSettings({ ...LMS.settings, theme: nextTheme });
    const themeSelect = document.getElementById("setting-theme");
    if (themeSelect) themeSelect.value = nextTheme;
    if (announce) {
      showToast(`Switched to ${THEME_LABELS[nextTheme] || nextTheme}`, "info");
    }
  }

  function cycleTheme() {
    const order = ["light", "dark", "editorial", "matcha"];
    const idx = order.indexOf(LMS.settings.theme);
    const nextTheme = order[(idx + 1) % order.length];
    setTheme(nextTheme, true);
  }

  function initFilmGrain() {
    const layer = document.getElementById("film-grain-layer");
    if (!layer) return;
    const size = 128;
    const strength = 8;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(size, size);
    const data = img.data;
    for (let i = 0; i < size * size; i += 1) {
      const val = Math.random() < 0.5 ? 0 : 255;
      const offset = i * 4;
      data[offset] = val;
      data[offset + 1] = val;
      data[offset + 2] = val;
      data[offset + 3] = Math.random() * strength;
    }
    ctx.putImageData(img, 0, 0);
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    layer.style.backgroundImage = `url(${canvas.toDataURL("image/png")})`;
    layer.style.backgroundSize = `${size / dpr}px ${size / dpr}px`;
  }

  function getApiBase() {
    const configured = (LMS.settings.apiBaseUrl || "").trim().replace(/\/+$/, "");
    if (configured) return configured;
    if (window.location.protocol.startsWith("http")) {
      return "";
    }
    return "http://127.0.0.1:5000";
  }

  function clearNode(node) {
    while (node && node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([key, val]) => {
        if (val === undefined || val === null) return;
        if (key === "className") {
          node.className = val;
        } else if (key === "textContent") {
          node.textContent = val;
        } else if (key.startsWith("on") && typeof val === "function") {
          node.addEventListener(key.slice(2).toLowerCase(), val);
        } else if (key === "dataset" && typeof val === "object") {
          Object.entries(val).forEach(([dKey, dVal]) => {
            node.dataset[dKey] = String(dVal);
          });
        } else {
          node.setAttribute(key, String(val));
        }
      });
    }
    if (children !== undefined && children !== null) {
      const list = Array.isArray(children) ? children : [children];
      list.forEach((child) => {
        if (child === null || child === undefined) return;
        if (child instanceof Node) {
          node.appendChild(child);
        } else {
          node.appendChild(document.createTextNode(String(child)));
        }
      });
    }
    return node;
  }

  function setConnectionStatus(online, message) {
    const pill = document.getElementById("api-status-pill");
    const statusText = document.getElementById("api-status-text");
    const banner = document.getElementById("connection-banner");
    const bannerMsg = document.getElementById("connection-banner-msg");

    pill.classList.remove("status-checking", "status-online", "status-offline");
    if (online) {
      pill.classList.add("status-online");
      statusText.textContent = "API Connected";
      banner.classList.add("hidden");
    } else {
      pill.classList.add("status-offline");
      statusText.textContent = "API Offline";
      if (message) bannerMsg.textContent = message;
      banner.classList.remove("hidden");
    }
  }

  async function apiRequest(path, options = {}) {
    const base = getApiBase();
    const url = `${base}${path}`;
    const method = (options.method || "GET").toUpperCase();
    if (navigator.onLine === false && method !== "GET" && method !== "HEAD") {
      setConnectionStatus(false, "Your device is offline. Reconnect before submitting changes.");
      throw new ApiError("You are offline. Changes cannot be saved until you reconnect.", 0);
    }
    const headers = { ...(options.headers || {}) };

    if (options.body && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    if (method !== "GET" && method !== "HEAD" && LMS.csrfToken) {
      headers["X-CSRF-Token"] = LMS.csrfToken;
    }

    let response;
    try {
      response = await fetch(url, {
        ...options,
        method,
        headers,
        credentials: "same-origin",
      });
    } catch (_networkErr) {
      setConnectionStatus(
        false,
        `Cannot connect to ${base || window.location.origin}. Ensure the Flask server is running.`
      );
      throw new ApiError("Unable to reach the backend server. Check that Flask is running.", 0);
    }

    setConnectionStatus(true);

    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await response.json();
    } else {
      const text = await response.text();
      data = text ? { message: text } : {};
    }

    if (response.status === 401) {
      window.location.replace("/login");
      throw new ApiError("Session expired. Redirecting to Sign In.", 401);
    }

    if (response.status === 403 && data && data.code === "PASSWORD_CHANGE_REQUIRED") {
      if (LMS.currentUser) LMS.currentUser.must_change_password = true;
      navigateTo("change-password");
    }

    if (!response.ok) {
      const msg = (data && (data.error || data.message)) || `Request failed (${response.status})`;
      throw new ApiError(msg, response.status, data && data.errors, data && data.code);
    }

    return data;
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    const toast = el("div", { className: `toast toast-${type}`, role: "status" }, [
      el("span", { textContent: message }),
      el(
        "button",
        {
          type: "button",
          className: "toast-close",
          "aria-label": "Dismiss notification",
          onClick: () => toast.remove(),
        },
        "×"
      ),
    ]);
    container.appendChild(toast);
    setTimeout(() => {
      if (toast.parentNode) toast.remove();
    }, 4200);
  }

  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.remove("hidden");
    const firstInput = modal.querySelector("input:not([type='hidden']), select, button:not(.modal-close)");
    if (firstInput) firstInput.focus();
  }

  function closeModal(id) {
    const modal = document.getElementById(id);
    if (modal) modal.classList.add("hidden");
  }

  let confirmCallback = null;

  function confirmDialog({ title, message, confirmLabel = "Confirm", onConfirm }) {
    document.getElementById("confirm-modal-title").textContent = title || "Confirm Action";
    document.getElementById("confirm-modal-message").textContent = message || "Are you sure?";
    const acceptBtn = document.getElementById("confirm-modal-accept");
    acceptBtn.textContent = confirmLabel;
    confirmCallback = onConfirm;
    openModal("confirm-modal");
  }

  function clearFormErrors(form) {
    form.querySelectorAll(".field-error").forEach((span) => {
      span.textContent = "";
    });
    form.querySelectorAll(".form-control.invalid").forEach((input) => {
      input.classList.remove("invalid");
    });
  }

  function applyFormErrors(form, errors) {
    clearFormErrors(form);
    if (!errors) return;
    Object.entries(errors).forEach(([field, msg]) => {
      const span = form.querySelector(`[data-error-for="${field}"]`);
      const input = form.querySelector(`[name="${field}"]`);
      if (span) span.textContent = msg;
      if (input) input.classList.add("invalid");
    });
  }

  function todayISO() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function addDaysISO(isoDate, days) {
    const [y, m, d] = isoDate.split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    dt.setDate(dt.getDate() + days);
    const yy = dt.getFullYear();
    const mm = String(dt.getMonth() + 1).padStart(2, "0");
    const dd = String(dt.getDate()).padStart(2, "0");
    return `${yy}-${mm}-${dd}`;
  }

  function createStatusBadge(status, overdueDays) {
    if (status === "lost") {
      return el("span", { className: "badge badge-rose" }, "Lost");
    }
    if (status === "overdue") {
      return el("span", { className: "badge badge-rose" }, `Overdue (${overdueDays}d)`);
    }
    if (status === "issued" || status === "partial") {
      return el("span", { className: "badge badge-amber" }, status === "partial" ? "Partial" : "Issued");
    }
    if (status === "returned" || status === "paid" || status === "fulfilled" || status === "active") {
      const cls = status === "active" ? "badge-sky" : "badge-emerald";
      return el("span", { className: `badge ${cls}` }, status.charAt(0).toUpperCase() + status.slice(1));
    }
    if (status === "unpaid" || status === "expired") {
      return el("span", { className: "badge badge-rose" }, status.charAt(0).toUpperCase() + status.slice(1));
    }
    if (status === "cancelled" || status === "waived") {
      return el("span", { className: "badge badge-neutral" }, status.charAt(0).toUpperCase() + status.slice(1));
    }
    return el("span", { className: "badge badge-neutral" }, status);
  }

  function defaultHomeForRole(role) {
    if (role === "cashier") return "cashier-dashboard";
    if (role === "student") return "student-dashboard";
    return "admin-dashboard";
  }

  function renderBottomNav(role) {
    const nav = document.getElementById("mobile-bottom-nav");
    if (!nav) return;
    clearNode(nav);

    const itemsByRole = {
      admin: [
        { view: "admin-dashboard", label: "Home", icon: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>' },
        { view: "books", label: "Books", icon: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>' },
        { view: "issue-book", label: "Issue", icon: '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/>' },
        { view: "transactions", label: "History", icon: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>' },
      ],
      cashier: [
        { view: "cashier-dashboard", label: "Desk", icon: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>' },
        { view: "issue-book", label: "Issue", icon: '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/>' },
        { view: "return-book", label: "Return", icon: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>' },
        { view: "cashier-students", label: "Students", icon: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>' },
      ],
      student: [
        { view: "student-dashboard", label: "Home", icon: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>' },
        { view: "student-reading", label: "Reading", icon: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 0 4 22z"/><path d="M4 5.5v16.5M8 7h8"/>' },
        { view: "student-loans", label: "My Books", icon: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>' },
        { view: "student-catalog", label: "Catalog", icon: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>' },
      ],
    };

    const list = itemsByRole[role] || itemsByRole.student;
    list.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "bottom-nav-btn";
      btn.dataset.bottomView = item.view;
      btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${item.icon}</svg><span>${item.label}</span>`;
      btn.addEventListener("click", () => navigateTo(item.view));
      nav.appendChild(btn);
    });

    const moreBtn = document.createElement("button");
    moreBtn.type = "button";
    moreBtn.className = "bottom-nav-btn";
    moreBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/></svg><span>Menu</span>';
    moreBtn.addEventListener("click", () => {
      document.getElementById("sidebar").classList.add("mobile-open");
      document.getElementById("sidebar-backdrop").classList.add("active");
    });
    nav.appendChild(moreBtn);
  }

  function applyRoleUI(user) {
    const role = user.role;
    document.getElementById("sidebar-user-name").textContent = user.full_name;
    document.getElementById("sidebar-user-role").textContent =
      role === "student" && user.student_id ? `STUDENT · ${user.student_id}` : `${role.toUpperCase()} · ${user.user_code}`;
    document.getElementById("sidebar-portal-label").textContent = `3.0 · ${role.charAt(0).toUpperCase() + role.slice(1)} Portal`;
    document.getElementById("brand-home-link").setAttribute("href", `#${defaultHomeForRole(role)}`);
    document.getElementById("brand-home-link").dataset.nav = defaultHomeForRole(role);

    document.querySelectorAll("[data-roles]").forEach((node) => {
      const allowed = node.dataset.roles.split(",").map((r) => r.trim());
      node.classList.toggle("hidden", !allowed.includes(role));
    });

    document.getElementById("topbar-add-book-btn").classList.toggle("hidden", role !== "admin");
    document.getElementById("topbar-issue-book-btn").classList.toggle("hidden", role === "student");
    const migBox = document.getElementById("admin-migration-box");
    if (migBox) migBox.classList.toggle("hidden", role !== "admin");

    const forceBanner = document.getElementById("force-pw-banner");
    if (forceBanner) forceBanner.classList.toggle("hidden", !user.must_change_password);
    renderBottomNav(role);
  }

  async function checkHealth() {
    try {
      const data = await apiRequest("/api/health");
      const summary = `${data.books_count} books · ${data.transactions_count} loans`;
      document.getElementById("sidebar-record-summary").textContent = summary;

      document.getElementById("diag-status").textContent = "Connected (OK)";
      document.getElementById("diag-storage").textContent = "SQLite (libracore.db)";
      document.getElementById("diag-books").textContent = String(data.books_count);
      document.getElementById("diag-transactions").textContent = String(data.transactions_count);
      document.getElementById("diag-timestamp").textContent = new Date(data.timestamp).toLocaleTimeString();
      return true;
    } catch (_err) {
      document.getElementById("sidebar-record-summary").textContent = "Offline";
      document.getElementById("diag-status").textContent = "Disconnected";
      return false;
    }
  }

  function isViewAllowedForRole(viewName, role) {
    if (viewName === "change-password" || viewName === "settings") return true;
    const navBtn = document.querySelector(`.nav-item[data-view="${viewName}"]`);
    if (!navBtn || !navBtn.dataset.roles) return role === "admin";
    return navBtn.dataset.roles.split(",").includes(role);
  }

  function navigateTo(viewName) {
    const user = LMS.currentUser;
    if (!user) return;

    if (user.must_change_password && viewName !== "change-password") {
      viewName = "change-password";
      showToast("Please update your temporary password before continuing.", "warning");
    }

    if (viewName === "dashboard") viewName = defaultHomeForRole(user.role);
    if (!VIEW_META[viewName] || !isViewAllowedForRole(viewName, user.role)) {
      viewName = defaultHomeForRole(user.role);
    }

    LMS.activeView = viewName;

    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".bottom-nav-btn[data-bottom-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.bottomView === viewName);
    });

    const meta = VIEW_META[viewName];
    document.getElementById("page-title").textContent = meta.title;
    document.getElementById("page-subtitle").textContent = meta.subtitle;

    document.getElementById("sidebar").classList.remove("mobile-open");
    document.getElementById("sidebar-backdrop").classList.remove("active");

    if (window.location.hash !== `#${viewName}`) {
      history.replaceState(null, "", `#${viewName}`);
    }

    if (viewName === "admin-dashboard" && window.DashboardModule) window.DashboardModule.load();
    if (viewName === "books" && window.BooksModule) window.BooksModule.load();
    if (viewName === "issue-book" && window.TransactionsModule) window.TransactionsModule.loadIssueView();
    if (viewName === "return-book" && window.TransactionsModule) window.TransactionsModule.loadReturnView();
    if (viewName === "cashier-overdue" && window.TransactionsModule) window.TransactionsModule.loadOverdueView();
    if (viewName === "lost-books" && window.TransactionsModule) window.TransactionsModule.loadLostView();
    if (viewName === "inventory" && window.DashboardModule) window.DashboardModule.loadInventory();
    if (viewName === "most-issued" && window.DashboardModule) window.DashboardModule.loadMostIssued();
    if (viewName === "transactions" && window.TransactionsModule) window.TransactionsModule.loadHistoryView();
    if (viewName === "settings") {
      populateSettingsForm();
      checkHealth();
    }
    if (window.PortalsModule) {
      window.PortalsModule.onNavigate(viewName);
    }
    if (window.ReaderModule) {
      window.ReaderModule.onNavigate(viewName);
    }
  }

  function populateSettingsForm() {
    document.getElementById("setting-loan-days").value = LMS.settings.loanDays;
    document.getElementById("setting-low-stock").value = LMS.settings.lowStockThreshold;
    document.getElementById("setting-theme").value = LMS.settings.theme;
    document.getElementById("setting-api-url").value = LMS.settings.apiBaseUrl;
  }

  function initShellEvents() {
    document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.dataset.view));
    });

    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        navigateTo(btn.dataset.nav);
      });
    });

    document.querySelectorAll(".kpi-card[data-jump]").forEach((card) => {
      card.addEventListener("click", () => navigateTo(card.dataset.jump));
    });

    document.getElementById("sidebar-collapse-btn").addEventListener("click", () => {
      document.getElementById("sidebar").classList.toggle("collapsed");
      document.body.classList.toggle("sidebar-collapsed");
    });

    const mobileBtn = document.getElementById("mobile-menu-btn");
    const backdrop = document.getElementById("sidebar-backdrop");
    mobileBtn.addEventListener("click", () => {
      document.getElementById("sidebar").classList.add("mobile-open");
      backdrop.classList.add("active");
    });
    backdrop.addEventListener("click", () => {
      document.getElementById("sidebar").classList.remove("mobile-open");
      backdrop.classList.remove("active");
    });

    document.getElementById("sidebar-logout-btn").addEventListener("click", async () => {
      try {
        await apiRequest("/api/auth/logout", { method: "POST" });
      } catch (_err) {
        // redirect regardless
      }
      window.location.replace("/login");
    });

    document.querySelectorAll("[data-set-theme]").forEach((btn) => {
      btn.addEventListener("click", () => setTheme(btn.dataset.setTheme, true));
    });
    document.getElementById("theme-cycle-btn").addEventListener("click", cycleTheme);
    document.getElementById("setting-theme").addEventListener("change", (e) => {
      setTheme(e.target.value, false);
    });
    document.getElementById("topbar-add-book-btn").addEventListener("click", () => {
      if (window.BooksModule) window.BooksModule.openAddModal();
    });
    document.getElementById("topbar-issue-book-btn").addEventListener("click", () => {
      navigateTo("issue-book");
    });

    const globalSearch = document.getElementById("global-search-input");
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        globalSearch.focus();
        globalSearch.select();
      }
    });
    let globalTimer = null;
    const handleGlobalSearch = () => {
      const val = globalSearch.value.trim();
      const isStudent = LMS.currentUser && LMS.currentUser.role === "student";
      const targetView = isStudent ? "student-catalog" : "books";
      const targetInput = document.getElementById(isStudent ? "stu-cat-search" : "books-search-input");
      if (targetInput) targetInput.value = val;
      if (val) {
        navigateTo(targetView);
      } else if (LMS.activeView === "books" && window.BooksModule) {
        window.BooksModule.load();
      } else if (LMS.activeView === "student-catalog" && window.PortalsModule) {
        window.PortalsModule.loadStudentCatalog();
      }
    };
    globalSearch.addEventListener("input", () => {
      clearTimeout(globalTimer);
      globalTimer = setTimeout(handleGlobalSearch, 280);
    });
    const mobileSearchToggle = document.getElementById("mobile-search-toggle-btn");
    const mobileSearchBar = document.getElementById("mobile-search-bar");
    const mobileSearchInput = document.getElementById("mobile-global-search-input");
    if (mobileSearchToggle && mobileSearchBar) {
      mobileSearchToggle.addEventListener("click", () => {
        const opening = mobileSearchBar.classList.toggle("hidden");
        if (!opening && mobileSearchInput) mobileSearchInput.focus();
      });
    }
    if (mobileSearchInput) {
      let mTimer = null;
      mobileSearchInput.addEventListener("input", () => {
        globalSearch.value = mobileSearchInput.value;
        clearTimeout(mTimer);
        mTimer = setTimeout(handleGlobalSearch, 280);
      });
      mobileSearchInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          globalSearch.value = mobileSearchInput.value;
          handleGlobalSearch();
        }
      });
    }
    document.getElementById("mobile-scan-quick-btn")?.addEventListener("click", () => {
      openScanner((code) => {
        globalSearch.value = code;
        if (mobileSearchInput) mobileSearchInput.value = code;
        handleGlobalSearch();
      });
    });

    document.getElementById("retry-connection-btn").addEventListener("click", async () => {
      const ok = await checkHealth();
      if (ok) {
        showToast("Reconnected to Flask backend.", "success");
        navigateTo(LMS.activeView);
      } else {
        showToast("Backend server is still unreachable.", "error");
      }
    });

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.closeModal === "barcode-scanner-modal") stopScannerStream();
        closeModal(btn.dataset.closeModal);
      });
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdropEl) => {
      backdropEl.addEventListener("click", (e) => {
        if (e.target === backdropEl) {
          if (backdropEl.id === "barcode-scanner-modal") stopScannerStream();
          backdropEl.classList.add("hidden");
        }
      });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        stopScannerStream();
        document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((m) => {
          m.classList.add("hidden");
        });
      }
    });

    document.getElementById("scanner-manual-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const val = document.getElementById("scanner-manual-input").value.trim();
      if (!val) {
        showToast("Enter or scan a barcode/ISBN first.", "warning");
        return;
      }
      const cb = scannerCallback;
      scannerCallback = null;
      stopScannerStream();
      closeModal("barcode-scanner-modal");
      if (typeof cb === "function") cb(val);
    });

    document.getElementById("receipt-copy-btn")?.addEventListener("click", async () => {
      if (!lastReceiptText) return;
      try {
        await navigator.clipboard.writeText(lastReceiptText);
        showToast("Receipt copied to clipboard.", "success");
      } catch {
        showToast("Copy unavailable on this browser.", "warning");
      }
    });

    document.getElementById("confirm-modal-accept").addEventListener("click", async () => {
      closeModal("confirm-modal");
      if (typeof confirmCallback === "function") {
        const fn = confirmCallback;
        confirmCallback = null;
        await fn();
      }
    });

    document.getElementById("settings-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const loanDays = parseInt(document.getElementById("setting-loan-days").value, 10);
      const lowStock = parseInt(document.getElementById("setting-low-stock").value, 10);
      const theme = document.getElementById("setting-theme").value;
      const apiBaseUrl = document.getElementById("setting-api-url").value.trim();

      if (isNaN(loanDays) || loanDays < 1 || loanDays > 365) {
        showToast("Default loan period must be between 1 and 365 days.", "error");
        return;
      }
      if (isNaN(lowStock) || lowStock < 1 || lowStock > 50) {
        showToast("Low stock threshold must be between 1 and 50.", "error");
        return;
      }

      saveSettings({ loanDays, lowStockThreshold: lowStock, theme, apiBaseUrl });
      showToast("Preferences saved.", "success");
      checkHealth();
    });

    document.getElementById("settings-reset-btn").addEventListener("click", () => {
      saveSettings(DEFAULT_SETTINGS);
      populateSettingsForm();
      showToast("Settings restored to defaults.", "info");
    });

    document.getElementById("settings-ping-btn").addEventListener("click", async () => {
      const ok = await checkHealth();
      showToast(ok ? "Backend API responded healthy." : "Backend ping failed.", ok ? "success" : "error");
    });
  }

  async function bootstrapSession() {
    try {
      const res = await fetch(`${getApiBase()}/api/auth/me`, { credentials: "same-origin" });
      if (!res.ok) {
        window.location.replace("/login");
        return false;
      }
      const data = await res.json();
      if (!data.authenticated || !data.user) {
        window.location.replace("/login");
        return false;
      }
      LMS.currentUser = data.user;
      LMS.csrfToken = data.csrf_token || "";
      applyRoleUI(data.user);
      return true;
    } catch (_err) {
      setConnectionStatus(false, "Unable to reach LibraCore authentication service.");
      return false;
    }
  }

  let scannerStream = null;
  let scannerTimer = null;
  let scannerCallback = null;
  let lastReceiptText = "";

  function stopScannerStream() {
    if (scannerTimer) {
      clearInterval(scannerTimer);
      scannerTimer = null;
    }
    if (scannerStream) {
      scannerStream.getTracks().forEach((t) => t.stop());
      scannerStream = null;
    }
    const video = document.getElementById("scanner-video");
    if (video) video.srcObject = null;
  }

  async function openScanner(onDetected) {
    scannerCallback = onDetected;
    const manualInput = document.getElementById("scanner-manual-input");
    const statusEl = document.getElementById("scanner-status");
    const video = document.getElementById("scanner-video");
    if (manualInput) manualInput.value = "";
    openModal("barcode-scanner-modal");

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (statusEl) statusEl.textContent = "Camera unavailable in this context. Enter barcode, ISBN, or Book ID below.";
      return;
    }
    try {
      scannerStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      if (video) {
        video.srcObject = scannerStream;
        await video.play().catch(() => {});
      }
      if ("BarcodeDetector" in window) {
        const detector = new window.BarcodeDetector({
          formats: ["ean_13", "ean_8", "code_128", "code_39", "qr_code", "upc_a", "upc_e"],
        });
        if (statusEl) statusEl.textContent = "Camera active — point at barcode or enter code manually below.";
        scannerTimer = setInterval(async () => {
          if (!video || video.readyState < 2) return;
          try {
            const codes = await detector.detect(video);
            if (codes && codes.length && codes[0].rawValue) {
              const code = String(codes[0].rawValue).trim();
              const cb = scannerCallback;
              scannerCallback = null;
              stopScannerStream();
              closeModal("barcode-scanner-modal");
              if (typeof cb === "function") cb(code);
            }
          } catch {
            // keep scanning
          }
        }, 350);
      } else if (statusEl) {
        statusEl.textContent = "Camera preview ready. This browser lacks native BarcodeDetector; type or paste code below.";
      }
    } catch {
      if (statusEl) statusEl.textContent = "Camera permission declined or unavailable. Use manual barcode/ISBN entry below.";
    }
  }

  function showReceipt({ title = "Transaction Receipt", rows = [] }) {
    const titleEl = document.getElementById("receipt-modal-title");
    const bodyEl = document.getElementById("receipt-modal-body");
    if (titleEl) titleEl.textContent = title;
    if (!bodyEl) return;
    clearNode(bodyEl);
    const lines = [title];
    rows.forEach(([label, value]) => {
      lines.push(`${label}: ${value}`);
      bodyEl.appendChild(
        el("div", { className: "receipt-row" }, [
          el("span", { className: "cell-sub" }, label),
          el("strong", { className: "mono" }, String(value ?? "—")),
        ])
      );
    });
    lastReceiptText = lines.join("\n");
    openModal("receipt-modal");
  }

  window.LMS = {
    settings: loadSettings(),
    currentUser: null,
    csrfToken: "",
    activeView: "admin-dashboard",
    ApiError,
    apiRequest,
    getApiBase,
    el,
    clearNode,
    showToast,
    openModal,
    closeModal,
    confirmDialog,
    openScanner,
    showReceipt,
    clearFormErrors,
    applyFormErrors,
    todayISO,
    addDaysISO,
    createStatusBadge,
    checkHealth,
    navigateTo,
    applyRoleUI,
    defaultHomeForRole,
  };

  document.addEventListener("DOMContentLoaded", async () => {
    applyTheme(LMS.settings.theme);
    initFilmGrain();
    initShellEvents();

    const ok = await bootstrapSession();
    if (!ok) return;

    const generatedStudentId = window.sessionStorage.getItem("libracore_new_student_id");
    if (generatedStudentId) {
      window.sessionStorage.removeItem("libracore_new_student_id");
      showToast(`Registration successful. Your permanent Student ID is ${generatedStudentId}.`, "success");
    }
    const initialHash = window.location.hash.replace("#", "").trim();
    const startView = LMS.currentUser.must_change_password
      ? "change-password"
      : VIEW_META[initialHash] && isViewAllowedForRole(initialHash, LMS.currentUser.role)
        ? initialHash
        : defaultHomeForRole(LMS.currentUser.role);

    checkHealth();
    navigateTo(startView);
  });
})();
