/* LibraCore 2.0 — Sign In, Student Sign Up, and Password Recovery Client */
(function () {
  "use strict";

  function initGrain() {
    const el = document.getElementById("auth-grain");
    if (!el) return;
    const size = 128;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(size, size);
    const d = img.data;
    for (let i = 0; i < size * size; i += 1) {
      const v = Math.random() < 0.5 ? 0 : 255;
      const p = i * 4;
      d[p] = d[p + 1] = d[p + 2] = v;
      d[p + 3] = Math.random() * 10;
    }
    ctx.putImageData(img, 0, 0);
    el.style.backgroundImage = `url(${canvas.toDataURL("image/png")})`;
    el.style.backgroundSize = "128px 128px";
  }

  function showAlert(msg, type = "error") {
    const box = document.getElementById("auth-alert");
    box.textContent = msg;
    box.className = `auth-alert ${type}`;
  }

  function clearAlert() {
    const box = document.getElementById("auth-alert");
    box.textContent = "";
    box.className = "auth-alert hidden";
  }

  function clearErrors(form) {
    form.querySelectorAll(".field-err").forEach((el) => {
      el.textContent = "";
    });
  }

  function applyErrors(form, errors) {
    clearErrors(form);
    if (!errors) return;
    Object.entries(errors).forEach(([field, msg]) => {
      const span = form.querySelector(`[data-err="${field}"]`);
      if (span) span.textContent = msg;
    });
  }

  function setBusy(btn, busy) {
    btn.disabled = busy;
    const spinner = btn.querySelector(".btn-spinner");
    if (spinner) spinner.classList.toggle("hidden", !busy);
  }

  function switchPanel(panelName) {
    clearAlert();
    document.querySelectorAll(".auth-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `panel-${panelName}`);
    });
    document.querySelectorAll(".auth-tab").forEach((tab) => {
      const match = tab.dataset.authPanel === panelName;
      tab.classList.toggle("active", match);
      tab.setAttribute("aria-selected", String(match));
    });

    const titleMap = {
      signin: "LibraCore — Sign In",
      signup: "LibraCore — Create Account",
      forgot: "LibraCore — Reset Password",
    };
    document.title = titleMap[panelName] || "LibraCore — Sign In";
  }

  function evaluateStrength(password) {
    let score = 0;
    if (password.length >= 8) score += 1;
    if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 1;
    if (/\d/.test(password)) score += 1;
    if (/[^A-Za-z0-9]/.test(password)) score += 1;

    const bars = document.querySelectorAll("#signup-strength-meter .s-bar");
    const label = document.getElementById("signup-strength-text");
    const colors = ["#f43f5e", "#f59e0b", "#38bdf8", "#10b981"];
    const labels = ["Too weak", "Fair", "Good", "Strong"];

    bars.forEach((bar, idx) => {
      bar.style.background = idx < score ? colors[score - 1] : "rgba(255,255,255,0.12)";
    });
    label.textContent = password ? labels[Math.max(0, score - 1)] : "Password strength";
    label.style.color = password && score > 0 ? colors[score - 1] : "var(--auth-text-soft)";
    return score;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `Request failed (${res.status})`);
      err.errors = data.errors;
      throw err;
    }
    return data;
  }

  async function checkExistingSession() {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      if (data.authenticated && data.redirect_to) {
        window.location.replace(data.redirect_to);
      }
    } catch (_err) {
      // ignore offline check
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    initGrain();
    checkExistingSession();

    const path = window.location.pathname;
    if (path === "/signup") switchPanel("signup");
    else if (path === "/forgot-password" || path === "/reset-password") switchPanel("forgot");
    else switchPanel("signin");

    document.querySelectorAll("[data-auth-panel]").forEach((btn) => {
      btn.addEventListener("click", () => switchPanel(btn.dataset.authPanel));
    });

    document.querySelectorAll("[data-toggle-pw]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = document.getElementById(btn.dataset.togglePw);
        if (!input) return;
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        btn.textContent = show ? "Hide" : "Show";
      });
    });

    const signupPw = document.getElementById("signup-password");
    signupPw.addEventListener("input", () => evaluateStrength(signupPw.value));

    // Sign In
    const signinForm = document.getElementById("signin-form");
    signinForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearAlert();
      clearErrors(signinForm);

      const identifier = document.getElementById("signin-identifier").value.trim();
      const password = document.getElementById("signin-password").value;
      const remember_me = document.getElementById("signin-remember").checked;

      const clientErr = {};
      if (!identifier) clientErr.identifier = "Email or username is required.";
      if (!password) clientErr.password = "Password is required.";
      if (Object.keys(clientErr).length > 0) {
        applyErrors(signinForm, clientErr);
        return;
      }

      const btn = document.getElementById("signin-submit");
      setBusy(btn, true);
      try {
        const data = await apiPost("/api/auth/login", { identifier, password, remember_me });
        window.location.assign(data.redirect_to || "/app");
      } catch (err) {
        if (err.errors) applyErrors(signinForm, err.errors);
        showAlert(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    // Student Sign Up
    const signupForm = document.getElementById("signup-form");
    signupForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearAlert();
      clearErrors(signupForm);

      const payload = {
        full_name: document.getElementById("signup-name").value.trim(),
        email: document.getElementById("signup-email").value.trim(),
        student_id: document.getElementById("signup-student-id").value.trim(),
        password: document.getElementById("signup-password").value,
        confirm_password: document.getElementById("signup-confirm").value,
        terms_accepted: document.getElementById("signup-terms").checked,
      };

      const clientErr = {};
      if (!payload.full_name || payload.full_name.length < 2) clientErr.full_name = "Enter your full name.";
      if (!payload.email || !payload.email.includes("@")) clientErr.email = "Enter a valid email address.";
      if (!payload.student_id || payload.student_id.length < 3) clientErr.student_id = "Enter a valid Student ID.";
      if (evaluateStrength(payload.password) < 4) {
        clientErr.password = "Use 8+ chars with uppercase, lowercase, number, and symbol.";
      }
      if (payload.password !== payload.confirm_password) {
        clientErr.confirm_password = "Passwords do not match.";
      }
      if (!payload.terms_accepted) {
        clientErr.terms_accepted = "Please accept the Terms and Conditions.";
      }
      if (Object.keys(clientErr).length > 0) {
        applyErrors(signupForm, clientErr);
        return;
      }

      const btn = document.getElementById("signup-submit");
      setBusy(btn, true);
      try {
        const data = await apiPost("/api/auth/register", payload);
        window.location.assign(data.redirect_to || "/app#student-dashboard");
      } catch (err) {
        if (err.errors) applyErrors(signupForm, err.errors);
        showAlert(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    // Forgot Password
    const forgotForm = document.getElementById("forgot-form");
    forgotForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearAlert();
      const identifier = document.getElementById("forgot-identifier").value.trim();
      if (!identifier) {
        showAlert("Enter your account email or username.", "error");
        return;
      }
      const btn = document.getElementById("forgot-submit");
      setBusy(btn, true);
      try {
        const data = await apiPost("/api/auth/forgot-password", { identifier });
        showAlert(data.message, "success");
      } catch (err) {
        showAlert(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    // Reset Password
    const resetForm = document.getElementById("reset-form");
    resetForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearAlert();
      const token = document.getElementById("reset-token").value.trim();
      const new_password = document.getElementById("reset-new-password").value;
      const confirm_password = document.getElementById("reset-confirm").value;

      if (!token || !new_password || new_password !== confirm_password) {
        showAlert("Provide a valid token and matching new password.", "error");
        return;
      }
      const btn = document.getElementById("reset-submit");
      setBusy(btn, true);
      try {
        const data = await apiPost("/api/auth/reset-password", { token, new_password, confirm_password });
        resetForm.reset();
        switchPanel("signin");
        showAlert(data.message, "success");
      } catch (err) {
        showAlert(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });
  });
})();
