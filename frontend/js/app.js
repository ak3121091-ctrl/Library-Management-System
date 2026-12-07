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
    const { protocol, hostname, port } = window.location;
    if (protocol.startsWith("http") && (port === "5000" || port === "")) {
      return "";
    }
    if (protocol.startsWith("http") && hostname) {
      return `${protocol}//${hostname}:5000`;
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

  function applyRoleUI(user) {
    const role = user.role;
    document.getElementById("sidebar-user-name").textContent = user.full_name;
    document.getElementById("sidebar-user-role").textContent =
      role === "student" && user.student_id ? `STUDENT · ${user.student_id}` : `${role.toUpperCase()} · ${user.user_code}`;
    document.getElementById("sidebar-portal-label").textContent = `${role.charAt(0).toUpperCase() + role.slice(1)} Portal`;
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
    globalSearch.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        handleGlobalSearch();
      }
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
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdropEl) => {
      backdropEl.addEventListener("click", (e) => {
        if (e.target === backdropEl) backdropEl.classList.add("hidden");
      });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((m) => {
          m.classList.add("hidden");
        });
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
