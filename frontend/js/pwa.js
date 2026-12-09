/* LibraCore 3.0 PWA Registration, Install Prompts (Android/Desktop/iOS), Update Banner & Offline State */
(function () {
  "use strict";

  let deferredPrompt = null;
  let waitingWorker = null;
  let reloading = false;

  function isIosSafari() {
    const ua = window.navigator.userAgent || "";
    const isIos = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isStandalone = window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
    return isIos && !isStandalone;
  }

  function isStandalone() {
    return window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  }

  function updateInstallUi() {
    const btn = document.getElementById("pwa-install-btn");
    const settingsCard = document.getElementById("pwa-settings-status");
    const iosHint = document.getElementById("pwa-ios-hint");
    if (isStandalone()) {
      if (btn) btn.classList.add("hidden");
      if (settingsCard) settingsCard.textContent = "Installed (Running in standalone app mode)";
      if (iosHint) iosHint.classList.add("hidden");
      return;
    }
    if (deferredPrompt) {
      if (btn) btn.classList.remove("hidden");
      if (settingsCard) settingsCard.textContent = "Ready to install on this device";
    } else if (isIosSafari()) {
      if (btn) btn.classList.remove("hidden");
      if (iosHint) iosHint.classList.remove("hidden");
      if (settingsCard) settingsCard.textContent = "iPhone/iPad Safari: tap Share -> Add to Home Screen";
    } else {
      if (settingsCard) settingsCard.textContent = "Install via browser menu or supported prompt";
    }
  }

  function showUpdateBanner(worker) {
    waitingWorker = worker;
    const banner = document.getElementById("pwa-update-banner");
    if (banner) {
      banner.classList.remove("hidden");
    } else if (window.LMS && window.LMS.showToast) {
      window.LMS.showToast("A new version of LibraCore is ready. Refresh to update.", "info");
    }
  }

  async function promptInstall() {
    if (deferredPrompt) {
      deferredPrompt.prompt();
      const choice = await deferredPrompt.userChoice.catch(() => null);
      deferredPrompt = null;
      updateInstallUi();
      return choice;
    }
    if (isIosSafari()) {
      if (window.LMS && window.LMS.openModal && document.getElementById("pwa-ios-modal")) {
        window.LMS.openModal("pwa-ios-modal");
      } else if (window.LMS && window.LMS.showToast) {
        window.LMS.showToast("On iPhone/iPad Safari: tap Share, then 'Add to Home Screen'.", "info");
      }
      return { outcome: "ios-instructions" };
    }
    if (window.LMS && window.LMS.showToast) {
      window.LMS.showToast("Use your browser's address bar install icon or menu -> Install LibraCore.", "info");
    }
    return null;
  }

  function syncOnlineUi() {
    const offline = navigator.onLine === false;
    document.documentElement.classList.toggle("is-offline", offline);
    const banner = document.getElementById("connection-banner");
    const msg = document.getElementById("connection-banner-msg");
    if (offline) {
      if (banner) banner.classList.remove("hidden");
      if (msg) msg.textContent = "Your device is offline. Live transactions, checkouts, and uploads require connectivity.";
      const pill = document.getElementById("api-status-pill");
      const text = document.getElementById("api-status-text");
      if (pill && text) {
        pill.classList.remove("status-checking", "status-online");
        pill.classList.add("status-offline");
        text.textContent = "Offline";
      }
    } else if (window.LMS && typeof window.LMS.checkHealth === "function") {
      window.LMS.checkHealth();
    }
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    const hadController = Boolean(navigator.serviceWorker.controller);
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then((reg) => {
        if (reg.waiting && hadController) showUpdateBanner(reg.waiting);
        reg.addEventListener("updatefound", () => {
          const installing = reg.installing;
          if (!installing) return;
          installing.addEventListener("statechange", () => {
            if (installing.state === "installed" && navigator.serviceWorker.controller) {
              showUpdateBanner(installing);
            }
          });
        });
      })
      .catch(() => {
        // Ignore registration errors in restricted contexts
      });

    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (!hadController || reloading) return;
      reloading = true;
      window.location.reload();
    });
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPrompt = e;
    updateInstallUi();
  });

  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    updateInstallUi();
    if (window.LMS && window.LMS.showToast) {
      window.LMS.showToast("LibraCore installed successfully.", "success");
    }
  });

  window.addEventListener("online", syncOnlineUi);
  window.addEventListener("offline", syncOnlineUi);

  document.addEventListener("DOMContentLoaded", () => {
    registerServiceWorker();
    updateInstallUi();
    syncOnlineUi();

    document.getElementById("pwa-install-btn")?.addEventListener("click", promptInstall);
    document.getElementById("pwa-settings-install-btn")?.addEventListener("click", promptInstall);
    document.getElementById("pwa-update-reload-btn")?.addEventListener("click", () => {
      if (waitingWorker) {
        waitingWorker.postMessage({ type: "SKIP_WAITING" });
      } else {
        window.location.reload();
      }
    });
    document.getElementById("pwa-update-dismiss-btn")?.addEventListener("click", () => {
      document.getElementById("pwa-update-banner")?.classList.add("hidden");
    });
  });

  window.LibraCorePWA = {
    promptInstall,
    isIosSafari,
    isStandalone,
  };
})();
