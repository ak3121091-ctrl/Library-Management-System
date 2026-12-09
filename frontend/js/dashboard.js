/* Dashboard, Inventory, Most-Issued Analytics (SVG Charts), and Reports */
(function () {
  "use strict";

  const { apiRequest, el, clearNode, showToast, createStatusBadge, getApiBase } = window.LMS;
  let activeInventoryFilter = "all";
  let cachedInventoryItems = [];

  function renderSvgBarChart(container, items) {
    clearNode(container);
    if (!items || items.length === 0) {
      container.appendChild(
        el("div", { className: "empty-state compact" }, el("p", { textContent: "No issue records yet to plot." }))
      );
      return;
    }

    const svgNS = "http://www.w3.org/2000/svg";
    const width = 560;
    const height = 225;
    const pad = { top: 24, right: 20, bottom: 44, left: 36 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "225");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Most-issued books bar chart");

    const maxCount = Math.max(1, ...items.map((item) => item.issue_count));
    const gridSteps = 4;

    for (let i = 0; i <= gridSteps; i += 1) {
      const y = pad.top + (plotH * i) / gridSteps;
      const val = Math.round(maxCount * (1 - i / gridSteps));

      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", String(pad.left));
      line.setAttribute("x2", String(width - pad.right));
      line.setAttribute("y1", String(y));
      line.setAttribute("y2", String(y));
      line.setAttribute("stroke", "var(--border-color)");
      line.setAttribute("stroke-dasharray", i === gridSteps ? "0" : "4 4");
      svg.appendChild(line);

      const label = document.createElementNS(svgNS, "text");
      label.setAttribute("x", String(pad.left - 8));
      label.setAttribute("y", String(y + 4));
      label.setAttribute("text-anchor", "end");
      label.setAttribute("fill", "var(--text-muted)");
      label.setAttribute("font-size", "11");
      label.textContent = String(val);
      svg.appendChild(label);
    }

    const slotW = plotW / items.length;
    const barW = Math.min(54, slotW * 0.56);
    const palette = [
      ["#6366f1", "#8b5cf6"],
      ["#0ea5e9", "#06b6d4"],
      ["#10b981", "#34d399"],
      ["#f59e0b", "#fbbf24"],
      ["#ec4899", "#f43f5e"],
      ["#8b5cf6", "#ec4899"],
    ];

    const defs = document.createElementNS(svgNS, "defs");
    items.forEach((_item, idx) => {
      const [c1, c2] = palette[idx % palette.length];
      const grad = document.createElementNS(svgNS, "linearGradient");
      grad.setAttribute("id", `bar-grad-${container.id}-${idx}`);
      grad.setAttribute("x1", "0");
      grad.setAttribute("y1", "0");
      grad.setAttribute("x2", "0");
      grad.setAttribute("y2", "1");
      const stop1 = document.createElementNS(svgNS, "stop");
      stop1.setAttribute("offset", "0%");
      stop1.setAttribute("stop-color", c1);
      const stop2 = document.createElementNS(svgNS, "stop");
      stop2.setAttribute("offset", "100%");
      stop2.setAttribute("stop-color", c2);
      grad.appendChild(stop1);
      grad.appendChild(stop2);
      defs.appendChild(grad);
    });
    svg.appendChild(defs);

    items.forEach((item, index) => {
      const barH = (item.issue_count / maxCount) * plotH;
      const x = pad.left + index * slotW + (slotW - barW) / 2;
      const y = pad.top + plotH - barH;

      const group = document.createElementNS(svgNS, "g");
      const titleTip = document.createElementNS(svgNS, "title");
      titleTip.textContent = `${item.title} (${item.author}) — ${item.issue_count} issues`;
      group.appendChild(titleTip);

      const rect = document.createElementNS(svgNS, "rect");
      rect.setAttribute("x", String(x));
      rect.setAttribute("y", String(y));
      rect.setAttribute("width", String(barW));
      rect.setAttribute("height", String(Math.max(4, barH)));
      rect.setAttribute("rx", "8");
      rect.setAttribute("fill", `url(#bar-grad-${container.id}-${index})`);
      group.appendChild(rect);

      const countText = document.createElementNS(svgNS, "text");
      countText.setAttribute("x", String(x + barW / 2));
      countText.setAttribute("y", String(y - 6));
      countText.setAttribute("text-anchor", "middle");
      countText.setAttribute("fill", "var(--text-primary)");
      countText.setAttribute("font-size", "11.5");
      countText.setAttribute("font-weight", "700");
      countText.textContent = String(item.issue_count);
      group.appendChild(countText);

      const shortTitle = item.title.length > 12 ? `${item.title.slice(0, 11)}…` : item.title;
      const xLabel = document.createElementNS(svgNS, "text");
      xLabel.setAttribute("x", String(x + barW / 2));
      xLabel.setAttribute("y", String(height - 16));
      xLabel.setAttribute("text-anchor", "middle");
      xLabel.setAttribute("fill", "var(--text-secondary)");
      xLabel.setAttribute("font-size", "11");
      xLabel.textContent = shortTitle;
      group.appendChild(xLabel);

      svg.appendChild(group);
    });

    container.appendChild(svg);
  }

  async function load() {
    try {
      const stats = await apiRequest("/api/dashboard/stats");

      document.getElementById("stat-total-books").textContent = String(stats.total_books ?? 0);
      document.getElementById("stat-total-copies").textContent = String(stats.total_copies ?? 0);
      document.getElementById("stat-available-copies").textContent = String(stats.available_copies ?? 0);
      document.getElementById("stat-issued-books").textContent = String(stats.issued_books ?? 0);
      document.getElementById("stat-overdue-books").textContent = String(stats.overdue_books ?? 0);
      const lostEl = document.getElementById("stat-lost-books");
      if (lostEl) lostEl.textContent = String(stats.lost_books ?? 0);

      const reading = stats.reading_activity || {};
      const digEl = document.getElementById("stat-digital-editions");
      if (digEl) digEl.textContent = String(reading.digital_books_count ?? 0);
      const readersEl = document.getElementById("stat-active-readers");
      if (readersEl) readersEl.textContent = String(reading.active_readers_count ?? 0);
      const sessEl = document.getElementById("stat-reading-sessions-today");
      if (sessEl) sessEl.textContent = String(reading.sessions_today_count ?? 0);
      const compEl = document.getElementById("stat-reading-completed");
      if (compEl) compEl.textContent = `${reading.completed_reads_count ?? 0} / ${reading.quiz_attempts_count ?? 0}`;

      const studentsEl = document.getElementById("stat-total-students");
      if (studentsEl) studentsEl.textContent = String(stats.total_students ?? 0);
      const cashiersEl = document.getElementById("stat-total-cashiers");
      if (cashiersEl) cashiersEl.textContent = String(stats.total_cashiers ?? 0);
      const resEl = document.getElementById("stat-total-reservations");
      if (resEl) resEl.textContent = String(stats.total_reservations ?? 0);
      const activeResEl = document.getElementById("stat-active-reservations");
      if (activeResEl) activeResEl.textContent = String(stats.active_reservations ?? 0);
      const fineSummary = stats.fine_summary || {};
      const fineColEl = document.getElementById("stat-fines-collected");
      if (fineColEl) fineColEl.textContent = `$${Number(fineSummary.total_collected || 0).toFixed(2)}`;
      const fineOutEl = document.getElementById("stat-fines-outstanding");
      if (fineOutEl) fineOutEl.textContent = `$${Number(fineSummary.total_outstanding || 0).toFixed(2)}`;

      const pulseCopy = document.getElementById("dashboard-pulse-copy");
      if (pulseCopy) {
        if ((stats.total_books ?? 0) === 0) {
          pulseCopy.textContent = "Catalog is empty — drop your first book to get circulation rolling.";
        } else if ((stats.overdue_books ?? 0) > 0) {
          pulseCopy.textContent = `${stats.available_copies} copies ready to checkout · ${stats.overdue_books} overdue return${stats.overdue_books === 1 ? "" : "s"} need a reminder.`;
        } else {
          pulseCopy.textContent = `${stats.available_copies} copies ready to checkout · ${stats.issued_books} active loan${stats.issued_books === 1 ? "" : "s"} · Zero overdue books.`;
        }
      }

      // Most-Issued chart & mini list
      const topBooks = stats.most_issued_books || [];
      renderSvgBarChart(document.getElementById("dashboard-most-issued-chart"), topBooks);

      const miniList = document.getElementById("dashboard-most-issued-list");
      clearNode(miniList);
      topBooks.forEach((book, idx) => {
        miniList.appendChild(
          el("div", { className: "ranked-mini-item" }, [
            el("div", { className: "ranked-mini-left" }, [
              el("span", { className: "rank-num" }, `#${idx + 1}`),
              el("div", null, [
                el("div", { className: "cell-main" }, book.title),
                el("div", { className: "cell-sub" }, book.author),
              ]),
            ]),
            el("span", { className: "badge badge-indigo mono" }, `${book.issue_count} issues`),
          ])
        );
      });

      // Recent transactions table
      const tbody = document.getElementById("dashboard-recent-tx-body");
      const emptyEl = document.getElementById("dashboard-recent-tx-empty");
      clearNode(tbody);

      const recent = stats.recent_transactions || [];
      emptyEl.classList.toggle("hidden", recent.length > 0);

      recent.forEach((tx) => {
        const actionCell =
          tx.status === "issued"
            ? el(
                "button",
                {
                  type: "button",
                  className: "btn btn-xs btn-secondary",
                  onClick: () => window.TransactionsModule.openReturnModal(tx),
                },
                "Return"
              )
            : el("span", { className: "cell-sub" }, tx.return_date || "Completed");

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono" }, tx.issue_id),
            el("td", null, [
              el("div", { className: "cell-main" }, tx.book_title),
              el("div", { className: "cell-sub mono" }, tx.book_id),
            ]),
            el("td", null, [
              el("div", { className: "cell-main" }, tx.borrower_name),
              el("div", { className: "cell-sub mono" }, tx.borrower_id),
            ]),
            el("td", { className: "mono" }, tx.due_date),
            el("td", null, createStatusBadge(tx.effective_status, tx.overdue_days)),
            el("td", { className: "text-right" }, actionCell),
          ])
        );
      });
      await renderNotifications("admin-notifications-list");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function renderNotifications(containerId) {
    const target = document.getElementById(containerId);
    if (!target) return;
    clearNode(target);
    try {
      const data = await apiRequest("/api/notifications");
      const items = data.notifications || [];
      if (!items.length) {
        target.appendChild(el("p", { className: "cell-sub" }, "All clear — no pending notifications."));
        return;
      }
      items.forEach((item) => {
        target.appendChild(
          el("div", { className: `notification-item sev-${item.severity || "info"}` }, [
            el("div", null, [
              el("strong", null, item.title),
              el("p", null, item.message),
            ]),
            item.view
              ? el("button", {
                  type: "button",
                  className: "btn btn-xs btn-secondary",
                  onClick: () => window.LMS.navigateTo(item.view),
                }, "Open")
              : null,
          ])
        );
      });
    } catch {
      target.appendChild(el("p", { className: "cell-sub" }, "Notifications unavailable."));
    }
  }

  function renderInventoryRows() {
    const tbody = document.getElementById("inventory-table-body");
    const emptyEl = document.getElementById("inventory-empty-state");
    clearNode(tbody);

    const filtered = cachedInventoryItems.filter((item) => {
      if (activeInventoryFilter === "all") return true;
      return item.stock_status === activeInventoryFilter;
    });

    emptyEl.classList.toggle("hidden", filtered.length > 0);

    filtered.forEach((item) => {
      let badge;
      let fillClass = "emerald";
      if (item.stock_status === "out_of_stock") {
        badge = el("span", { className: "badge badge-rose" }, "Out of Stock");
        fillClass = "rose";
      } else if (item.stock_status === "low_stock") {
        badge = el("span", { className: "badge badge-amber" }, "Low Stock");
        fillClass = "amber";
      } else {
        badge = el("span", { className: "badge badge-emerald" }, "Available");
      }

      tbody.appendChild(
        el("tr", null, [
          el("td", { className: "mono" }, item.book_id),
          el("td", null, [
            el("div", { className: "cell-main" }, item.title),
            el("div", { className: "cell-sub" }, item.author),
          ]),
          el("td", null, el("span", { className: "badge badge-neutral" }, item.category)),
          el("td", { className: "mono" }, String(item.total_copies)),
          el("td", { className: "mono" }, String(item.issued_copies)),
          el("td", { className: "mono" }, String(item.available_copies)),
          el("td", null, [
            el("div", { className: "stock-meter" }, [
              el("span", { className: "cell-sub mono" }, `${item.utilization_pct}% issued`),
              el(
                "div",
                { className: "progress-track" },
                el("div", {
                  className: `progress-fill ${fillClass}`,
                  style: `width: ${Math.min(100, item.utilization_pct)}%`,
                })
              ),
            ]),
          ]),
          el("td", null, badge),
        ])
      );
    });
  }

  async function loadInventory() {
    try {
      const threshold = window.LMS.settings.lowStockThreshold || 2;
      const data = await apiRequest(`/api/inventory?low_stock_threshold=${threshold}`);
      const summary = data.summary || {};
      cachedInventoryItems = data.items || [];

      document.getElementById("inv-total-copies").textContent = String(summary.total_copies ?? 0);
      document.getElementById("inv-available-copies").textContent = String(summary.available_copies ?? 0);
      document.getElementById("inv-issued-copies").textContent = String(summary.issued_copies ?? 0);
      document.getElementById("inv-out-of-stock").textContent = String(summary.out_of_stock_count ?? 0);

      renderInventoryRows();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadMostIssued() {
    const limit = document.getElementById("analytics-limit-select").value || "5";
    try {
      const data = await apiRequest(`/api/analytics/most-issued?limit=${limit}`);
      const topBooks = data.top_books || [];
      const categories = data.category_breakdown || [];

      renderSvgBarChart(document.getElementById("analytics-svg-chart"), topBooks);

      const catWrap = document.getElementById("analytics-category-bars");
      clearNode(catWrap);
      if (categories.length === 0) {
        catWrap.appendChild(
          el("div", { className: "empty-state compact" }, el("p", { textContent: "No category circulation data yet." }))
        );
      } else {
        const maxCat = Math.max(1, ...categories.map((c) => c.issue_count));
        categories.forEach((cat) => {
          const pct = Math.round((cat.issue_count / maxCat) * 100);
          catWrap.appendChild(
            el("div", { className: "cat-bar-row" }, [
              el("div", { className: "cat-bar-label" }, [
                el("span", null, cat.category),
                el("span", { className: "mono" }, `${cat.issue_count} issues`),
              ]),
              el(
                "div",
                { className: "progress-track" },
                el("div", { className: "progress-fill", style: `width: ${pct}%` })
              ),
            ])
          );
        });
      }

      const tbody = document.getElementById("most-issued-table-body");
      const emptyEl = document.getElementById("most-issued-empty-state");
      clearNode(tbody);
      emptyEl.classList.toggle("hidden", topBooks.length > 0);

      topBooks.forEach((book, idx) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", null, el("span", { className: "rank-num" }, `#${idx + 1}`)),
            el("td", { className: "mono" }, book.book_id),
            el("td", { className: "cell-main" }, book.title),
            el("td", null, book.author),
            el("td", null, el("span", { className: "badge badge-neutral" }, book.category)),
            el("td", null, el("span", { className: "badge badge-indigo mono" }, String(book.issue_count))),
            el("td", { className: "mono" }, String(book.currently_issued)),
            el("td", { className: "mono" }, `${book.available_copies} / ${book.total_copies}`),
          ])
        );
      });
      await renderNotifications("admin-notifications-list");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function renderNotifications(containerId) {
    const target = document.getElementById(containerId);
    if (!target) return;
    clearNode(target);
    try {
      const data = await apiRequest("/api/notifications");
      const items = data.notifications || [];
      if (!items.length) {
        target.appendChild(el("p", { className: "cell-sub" }, "All clear — no pending notifications."));
        return;
      }
      items.forEach((item) => {
        target.appendChild(
          el("div", { className: `notification-item sev-${item.severity || "info"}` }, [
            el("div", null, [
              el("strong", null, item.title),
              el("p", null, item.message),
            ]),
            item.view
              ? el("button", {
                  type: "button",
                  className: "btn btn-xs btn-secondary",
                  onClick: () => window.LMS.navigateTo(item.view),
                }, "Open")
              : null,
          ])
        );
      });
    } catch {
      target.appendChild(el("p", { className: "cell-sub" }, "Notifications unavailable."));
    }
  }

  async function previewReport(reportType) {
    try {
      const data = await apiRequest(`/api/reports/export?type=${encodeURIComponent(reportType)}&format=json`);
      const rows = data.records || [];
      const head = document.getElementById("report-preview-head");
      const body = document.getElementById("report-preview-body");
      const emptyEl = document.getElementById("report-preview-empty");

      document.getElementById("report-preview-title").textContent = `Report Preview: ${reportType.replace("_", " ").toUpperCase()}`;
      document.getElementById("report-preview-subtitle").textContent = `${rows.length} record(s) retrieved from CSV storage`;

      clearNode(head);
      clearNode(body);

      if (rows.length === 0) {
        emptyEl.classList.remove("hidden");
        emptyEl.querySelector("p").textContent = "This report currently has 0 records.";
        return;
      }

      emptyEl.classList.add("hidden");
      const columns = Object.keys(rows[0]);
      const headerRow = el("tr");
      columns.forEach((col) => {
        headerRow.appendChild(el("th", null, col.replace(/_/g, " ")));
      });
      head.appendChild(headerRow);

      rows.forEach((row) => {
        const tr = el("tr");
        columns.forEach((col) => {
          const val = row[col];
          tr.appendChild(el("td", null, val === null || val === undefined || val === "" ? "—" : String(val)));
        });
        body.appendChild(tr);
      });
      await renderNotifications("admin-notifications-list");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function renderNotifications(containerId) {
    const target = document.getElementById(containerId);
    if (!target) return;
    clearNode(target);
    try {
      const data = await apiRequest("/api/notifications");
      const items = data.notifications || [];
      if (!items.length) {
        target.appendChild(el("p", { className: "cell-sub" }, "All clear — no pending notifications."));
        return;
      }
      items.forEach((item) => {
        target.appendChild(
          el("div", { className: `notification-item sev-${item.severity || "info"}` }, [
            el("div", null, [
              el("strong", null, item.title),
              el("p", null, item.message),
            ]),
            item.view
              ? el("button", {
                  type: "button",
                  className: "btn btn-xs btn-secondary",
                  onClick: () => window.LMS.navigateTo(item.view),
                }, "Open")
              : null,
          ])
        );
      });
    } catch {
      target.appendChild(el("p", { className: "cell-sub" }, "Notifications unavailable."));
    }
  }

  function exportReport(reportType) {
    const base = getApiBase();
    const url = `${base}/api/reports/export?type=${encodeURIComponent(reportType)}&format=csv`;
    const link = document.createElement("a");
    link.href = url;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    link.remove();
    showToast(`Exporting ${reportType} CSV report...`, "success");
  }

  function initEvents() {
    document.querySelectorAll("[data-inv-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeInventoryFilter = btn.dataset.invFilter;
        document.querySelectorAll("[data-inv-filter]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderInventoryRows();
      });
    });

    document.getElementById("analytics-limit-select").addEventListener("change", loadMostIssued);

    document.querySelectorAll("[data-preview-report]").forEach((btn) => {
      btn.addEventListener("click", () => previewReport(btn.dataset.previewReport));
    });

    document.querySelectorAll("[data-export-report]").forEach((btn) => {
      btn.addEventListener("click", () => exportReport(btn.dataset.exportReport));
    });

    document.getElementById("print-report-btn").addEventListener("click", () => {
      window.print();
    });
  }

  document.addEventListener("DOMContentLoaded", initEvents);

  window.DashboardModule = {
    load,
    loadInventory,
    loadMostIssued,
    renderNotifications,
  };
})();
