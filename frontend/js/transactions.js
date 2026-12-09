/* Issue Books, Return Books, Overdue Calculation, and Transaction History */
(function () {
  "use strict";

  const {
    apiRequest,
    el,
    clearNode,
    showToast,
    openModal,
    closeModal,
    clearFormErrors,
    applyFormErrors,
    todayISO,
    addDaysISO,
    createStatusBadge,
    checkHealth,
  } = window.LMS;

  let issueCatalog = [];
  let activeReturnTx = null;

  function renderSelectedBookPreview(book) {
    const preview = document.getElementById("issue-book-preview");
    clearNode(preview);

    if (!book) {
      preview.className = "empty-state compact";
      preview.appendChild(el("p", { textContent: "Select a book to inspect availability before issuing." }));
      return;
    }

    preview.className = "book-preview-box";
    const statusBadge =
      book.available_copies > 0
        ? el("span", { className: "badge badge-emerald" }, `${book.available_copies} Available`)
        : el("span", { className: "badge badge-rose" }, "Out of Stock");

    preview.appendChild(
      el("div", null, [
        el("div", { className: "preview-badge-row" }, [
          el("span", { className: "badge badge-indigo mono" }, book.book_id),
          statusBadge,
        ]),
        el("h3", { className: "preview-title" }, book.title),
        el("p", { className: "preview-author" }, `by ${book.author}`),
        el("dl", { className: "preview-meta" }, [
          el("div", null, [el("dt", null, "ISBN"), el("dd", { className: "mono" }, book.isbn)]),
          el("div", null, [el("dt", null, "Category"), el("dd", null, book.category)]),
          el("div", null, [el("dt", null, "Publisher"), el("dd", null, book.publisher)]),
          el("div", null, [
            el("dt", null, "Inventory"),
            el("dd", { className: "mono" }, `${book.available_copies} / ${book.total_copies} copies`),
          ]),
        ]),
      ])
    );
  }

  function resetIssueDates() {
    const today = todayISO();
    const loanDays = window.LMS.settings.loanDays || 14;
    document.getElementById("issue-date").value = today;
    document.getElementById("issue-due-date").value = addDaysISO(today, loanDays);
  }

  let studentDirectory = [];

  async function loadStudentLookup() {
    const lookup = document.getElementById("issue-student-lookup");
    if (!lookup) return;
    try {
      const res = await apiRequest("/api/cashier/students");
      studentDirectory = res.students || [];
      const currentVal = lookup.value;
      clearNode(lookup);
      lookup.appendChild(el("option", { value: "" }, "Manual entry or choose registered student..."));
      studentDirectory.forEach((s) => {
        const label = `${s.student_id || "NO-ID"} — ${s.full_name} (${s.active_loans_count || 0} active)`;
        lookup.appendChild(el("option", { value: String(s.id) }, label));
      });
      if (currentVal && studentDirectory.some((s) => String(s.id) === currentVal)) {
        lookup.value = currentVal;
      }
    } catch {
      // Student directory optional if unauthorized
    }
  }

  async function loadIssueView(preselectBookId) {
    resetIssueDates();
    try {
      const [data] = await Promise.all([apiRequest("/api/books"), loadStudentLookup()]);
      issueCatalog = data.books || [];
      const select = document.getElementById("issue-book-select");
      const targetVal = preselectBookId || select.value;
      clearNode(select);
      select.appendChild(el("option", { value: "" }, "-- Choose a book from catalog --"));

      issueCatalog.forEach((book) => {
        const disabledAttr = book.available_copies <= 0 ? "disabled" : null;
        const label = `[${book.book_id}] ${book.title} — ${book.author} (${book.available_copies}/${book.total_copies} avail)`;
        select.appendChild(el("option", { value: book.book_id, disabled: disabledAttr }, label));
      });

      if (targetVal && issueCatalog.some((b) => b.book_id === targetVal && b.available_copies > 0)) {
        select.value = targetVal;
      }

      const selected = issueCatalog.find((b) => b.book_id === select.value) || null;
      renderSelectedBookPreview(selected);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function computeDayDiff(startISO, endISO) {
    if (!startISO || !endISO) return 0;
    const [sy, sm, sd] = startISO.split("-").map(Number);
    const [ey, em, ed] = endISO.split("-").map(Number);
    const startMs = Date.UTC(sy, sm - 1, sd);
    const endMs = Date.UTC(ey, em - 1, ed);
    return Math.round((endMs - startMs) / (1000 * 60 * 60 * 24));
  }

  function updateReturnModalOverdueBanner() {
    if (!activeReturnTx) return;
    const returnDate = document.getElementById("return-modal-date").value;
    const overdueDays = Math.max(0, computeDayDiff(activeReturnTx.due_date, returnDate));
    const box = document.getElementById("return-modal-overdue-box");
    if (overdueDays > 0) {
      box.className = "overdue-banner late span-2";
      box.textContent = `Overdue Notice: ${overdueDays} day${overdueDays === 1 ? "" : "s"} past due date (${activeReturnTx.due_date}).`;
    } else {
      box.className = "overdue-banner ok span-2";
      box.textContent = `Returned on time (due ${activeReturnTx.due_date}, 0 overdue days).`;
    }
  }

  function openReturnModal(tx) {
    activeReturnTx = tx;
    document.getElementById("return-modal-issue-id").value = tx.issue_id;
    document.getElementById("return-modal-date").value = todayISO();

    const details = document.getElementById("return-modal-details");
    clearNode(details);
    details.appendChild(
      el("div", null, [
        el("div", { className: "cell-main" }, `${tx.book_title} (${tx.book_id})`),
        el("div", { className: "cell-sub" }, `Issue ID: ${tx.issue_id}`),
        el("div", { className: "cell-sub" }, `Borrower: ${tx.borrower_name} (${tx.borrower_id})`),
        el("div", { className: "cell-sub mono" }, `Issued: ${tx.issue_date} · Due: ${tx.due_date}`),
      ])
    );

    updateReturnModalOverdueBanner();
    openModal("return-modal");
  }

  async function loadReturnView() {
    const query = document.getElementById("return-search-input").value.trim();
    const tbody = document.getElementById("return-table-body");
    const emptyEl = document.getElementById("return-empty-state");
    const countLabel = document.getElementById("return-count-label");

    try {
      const url = query
        ? `/api/transactions/active?q=${encodeURIComponent(query)}`
        : "/api/transactions/active";
      const data = await apiRequest(url);
      const list = data.transactions || [];

      clearNode(tbody);
      countLabel.textContent = `${list.length} active issue${list.length === 1 ? "" : "s"}`;
      emptyEl.classList.toggle("hidden", list.length > 0);

      list.forEach((tx) => {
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
            el("td", { className: "mono" }, tx.issue_date),
            el("td", { className: "mono" }, tx.due_date),
            el("td", null, createStatusBadge(tx.effective_status, tx.overdue_days)),
            el(
              "td",
              { className: "text-right" },
              el(
                "button",
                {
                  type: "button",
                  className: "btn btn-xs btn-primary",
                  onClick: () => openReturnModal(tx),
                },
                "Return Book"
              )
            ),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function markTransactionLost(tx) {
    window.LMS.confirmDialog({
      title: `Mark ${tx.book_id} as Lost?`,
      message: `Mark "${tx.book_title}" (${tx.book_id}) as LOST? This keeps the issue linked to ${tx.borrower_name} (${tx.borrower_id}) and reduces catalogue stock by one.`,
      confirmLabel: "Mark Lost",
      onConfirm: async () => {
        try {
          const res = await apiRequest(`/api/transactions/${encodeURIComponent(tx.issue_id)}/lost`, {
            method: "POST",
            body: JSON.stringify({}),
          });
          showToast(`Marked as lost. Borrower: ${tx.borrower_name} (${tx.borrower_id}).`, "warning");
          if (window.LMS.activeView === "lost-books") await loadLostView();
          else if (window.LMS.activeView === "return-book") await loadReturnView();
          else await loadHistoryView();
          await checkHealth();
          const lostTx = res.transaction || tx;
          window.LMS.showReceipt({
            title: "Lost Book Report",
            rows: [
              ["Issue ID", lostTx.issue_id],
              ["Book", `${lostTx.book_title} (${lostTx.book_id})`],
              ["Borrower", `${lostTx.borrower_name} (${lostTx.borrower_id})`],
              ["Recorded By", `${lostTx.lost_by_name || "Staff"} (${lostTx.lost_by_code || "—"})`],
              ["Status", "LOST"],
            ],
          });
        } catch (err) {
          showToast(err.message, "error");
        }
      },
    });
  }

  async function loadOverdueView() {
    const query = (document.getElementById("overdue-search-input")?.value || "").trim();
    const tbody = document.getElementById("overdue-table-body");
    const emptyEl = document.getElementById("overdue-empty-state");
    const countEl = document.getElementById("overdue-count-label");
    if (!tbody) return;
    try {
      const params = new URLSearchParams({ status: "overdue" });
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/transactions?${params.toString()}`);
      const list = data.transactions || [];
      clearNode(tbody);
      if (countEl) countEl.textContent = `${list.length} overdue loan${list.length === 1 ? "" : "s"}`;
      if (emptyEl) emptyEl.classList.toggle("hidden", list.length > 0);
      list.forEach((tx) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono" }, tx.issue_id),
            el("td", null, [el("div", { className: "cell-main" }, tx.book_title), el("div", { className: "cell-sub mono" }, tx.book_id)]),
            el("td", null, [el("div", { className: "cell-main" }, tx.borrower_name), el("div", { className: "cell-sub mono" }, tx.borrower_id)]),
            el("td", { className: "mono" }, tx.due_date),
            el("td", null, createStatusBadge("overdue", tx.overdue_days)),
            el("td", null, [el("div", { className: "cell-main" }, tx.issued_by_name || "—"), el("div", { className: "cell-sub mono" }, tx.issued_by_code || "")]),
            el("td", { className: "text-right" }, el("div", { className: "row-actions" }, [
              el("button", { type: "button", className: "btn btn-xs btn-primary", onClick: () => openReturnModal(tx) }, "Return"),
              el("button", { type: "button", className: "btn btn-xs btn-danger", onClick: () => markTransactionLost(tx) }, "Mark Lost"),
            ])),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadLostView() {
    const query = (document.getElementById("lost-search-input")?.value || "").trim();
    const tbody = document.getElementById("lost-table-body");
    const emptyEl = document.getElementById("lost-empty-state");
    const countEl = document.getElementById("lost-count-label");
    if (!tbody) return;
    try {
      const params = new URLSearchParams({ status: "lost" });
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/transactions?${params.toString()}`);
      const list = data.transactions || [];
      clearNode(tbody);
      if (countEl) countEl.textContent = `${list.length} lost case${list.length === 1 ? "" : "s"}`;
      if (emptyEl) emptyEl.classList.toggle("hidden", list.length > 0);
      list.forEach((tx) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono" }, tx.issue_id),
            el("td", null, [el("div", { className: "cell-main" }, tx.book_title), el("div", { className: "cell-sub mono" }, tx.book_id)]),
            el("td", null, [el("div", { className: "cell-main" }, tx.borrower_name), el("div", { className: "cell-sub mono" }, tx.borrower_id)]),
            el("td", { className: "mono" }, tx.due_date),
            el("td", null, [el("div", { className: "cell-main" }, tx.lost_by_name || "—"), el("div", { className: "cell-sub mono" }, tx.lost_by_code || "")]),
            el("td", { className: "text-right" }, el("button", {
              type: "button",
              className: "btn btn-xs btn-primary",
              onClick: () => openReturnModal(tx),
            }, "Return / Found")),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadHistoryView() {
    const query = document.getElementById("tx-search-input").value.trim();
    const status = document.getElementById("tx-status-filter").value;
    const tbody = document.getElementById("tx-table-body");
    const emptyEl = document.getElementById("tx-empty-state");
    const countLabel = document.getElementById("tx-count-label");

    try {
      const params = new URLSearchParams({
        status: status === "daily" ? "all" : status,
        q: query,
      });
      if (status === "daily") params.set("scope", "daily");
      const data = await apiRequest(`/api/transactions?${params.toString()}`);
      const list = data.transactions || [];

      clearNode(tbody);
      countLabel.textContent = `${list.length} transaction${list.length === 1 ? "" : "s"}`;
      emptyEl.classList.toggle("hidden", list.length > 0);

      list.forEach((tx) => {
        const actionNode = tx.status === "issued"
          ? el("div", { className: "row-actions" }, [
              el("button", { type: "button", className: "btn btn-xs btn-secondary", onClick: () => openReturnModal(tx) }, "Return / Found"),
              ...(tx.is_lost ? [] : [el("button", { type: "button", className: "btn btn-xs btn-danger", onClick: () => markTransactionLost(tx) }, "Mark Lost")]),
            ])
          : el("span", { className: "cell-sub" }, "Closed");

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
            el("td", null, [
              el("div", { className: "cell-main" }, tx.issued_by_name || "—"),
              el("div", { className: "cell-sub mono" }, tx.issued_by_code || ""),
            ]),
            el("td", null, [
              el("div", { className: "cell-main" }, tx.returned_to_name || "—"),
              el("div", { className: "cell-sub mono" }, tx.returned_to_code || ""),
            ]),
            el("td", { className: "mono" }, tx.issue_date),
            el("td", { className: "mono" }, tx.due_date),
            el("td", { className: "mono" }, tx.return_date || "—"),
            el("td", { className: "mono" }, tx.overdue_days > 0 ? `${tx.overdue_days}d` : "0d"),
            el("td", null, [
              createStatusBadge(tx.effective_status, tx.overdue_days),
              ...(tx.is_lost ? [el("div", { className: "cell-sub" }, `Marked lost by ${tx.lost_by_name || "staff"} (${tx.lost_by_code || "—"})`)] : []),
            ]),
            el("td", { className: "text-right" }, actionNode),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function initEvents() {
    const studentLookup = document.getElementById("issue-student-lookup");
    if (studentLookup) {
      studentLookup.addEventListener("change", () => {
        const stu = studentDirectory.find((s) => String(s.id) === studentLookup.value);
        if (stu) {
          document.getElementById("issue-borrower-id").value = stu.student_id || "";
          document.getElementById("issue-borrower-name").value = stu.full_name || "";
        }
      });
    }

    const issueSelect = document.getElementById("issue-book-select");
    issueSelect.addEventListener("change", () => {
      const selected = issueCatalog.find((b) => b.book_id === issueSelect.value) || null;
      renderSelectedBookPreview(selected);
    });

    const issueDateInput = document.getElementById("issue-date");
    issueDateInput.addEventListener("change", () => {
      if (issueDateInput.value) {
        const loanDays = window.LMS.settings.loanDays || 14;
        document.getElementById("issue-due-date").value = addDaysISO(issueDateInput.value, loanDays);
      }
    });

    const issueForm = document.getElementById("issue-book-form");
    document.getElementById("issue-reset-btn").addEventListener("click", () => {
      clearFormErrors(issueForm);
      setTimeout(() => {
        resetIssueDates();
        renderSelectedBookPreview(null);
      }, 0);
    });

    issueForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors(issueForm);

      const payload = {
        book_id: document.getElementById("issue-book-select").value.trim(),
        borrower_id: document.getElementById("issue-borrower-id").value.trim(),
        borrower_name: document.getElementById("issue-borrower-name").value.trim(),
        issue_date: document.getElementById("issue-date").value,
        due_date: document.getElementById("issue-due-date").value,
      };

      const errors = {};
      if (!payload.book_id) errors.book_id = "Please select an available book.";
      if (!payload.borrower_id) errors.borrower_id = "Borrower ID is required.";
      if (!payload.borrower_name) errors.borrower_name = "Borrower name is required.";
      if (!payload.issue_date) errors.issue_date = "Issue date is required.";
      if (!payload.due_date) errors.due_date = "Due date is required.";
      if (payload.issue_date && payload.due_date && payload.due_date < payload.issue_date) {
        errors.due_date = "Due date cannot be earlier than issue date.";
      }

      if (Object.keys(errors).length > 0) {
        applyFormErrors(issueForm, errors);
        showToast(Object.values(errors)[0], "error");
        return;
      }

      const submitBtn = document.getElementById("issue-submit-btn");
      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/issue", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        const tx = res.transaction;
        showToast(
          `Issued "${tx.book_title}" (${tx.issue_id}). Due ${tx.due_date}.`,
          "success"
        );
        issueForm.reset();
        await checkHealth();
        await loadIssueView();
        if (window.LMS.activeView === "admin-dashboard" && window.DashboardModule) await window.DashboardModule.load();
        if (window.LMS.activeView === "cashier-dashboard" && window.PortalsModule) await window.PortalsModule.onNavigate("cashier-dashboard");
        window.LMS.showReceipt({
          title: "Book Issue Receipt",
          rows: [
            ["Issue ID", tx.issue_id],
            ["Book", `${tx.book_title} (${tx.book_id})`],
            ["Borrower", `${tx.borrower_name} (${tx.borrower_id})`],
            ["Issue Date", tx.issue_date],
            ["Due Date", tx.due_date],
            ["Issued By", `${tx.issued_by_name || "Staff"} (${tx.issued_by_code || "—"})`],
          ],
        });
      } catch (err) {
        if (err.errors) applyFormErrors(issueForm, err.errors);
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Return search & refresh
    const returnSearch = document.getElementById("return-search-input");
    let returnTimer = null;
    returnSearch.addEventListener("input", () => {
      clearTimeout(returnTimer);
      returnTimer = setTimeout(loadReturnView, 220);
    });
    document.getElementById("return-refresh-btn").addEventListener("click", loadReturnView);
    document.getElementById("return-scan-btn")?.addEventListener("click", () => {
      window.LMS.openScanner((code) => {
        returnSearch.value = code;
        loadReturnView();
      });
    });

    document.getElementById("issue-scan-book-btn")?.addEventListener("click", () => {
      window.LMS.openScanner((code) => {
        const clean = code.replace(/[\s-]+/g, "").toLowerCase();
        const match = issueCatalog.find(
          (b) =>
            b.book_id.toLowerCase() === code.toLowerCase() ||
            String(b.isbn || "").replace(/[\s-]+/g, "").toLowerCase() === clean
        );
        if (!match) {
          showToast(`No catalog book matched "${code}".`, "warning");
          return;
        }
        if (match.available_copies <= 0) {
          showToast(`"${match.title}" has 0 available copies.`, "warning");
          return;
        }
        issueSelect.value = match.book_id;
        renderSelectedBookPreview(match);
        showToast(`Selected "${match.title}" (${match.book_id}).`, "success");
      });
    });

    const overdueSearch = document.getElementById("overdue-search-input");
    if (overdueSearch) {
      let odTimer = null;
      overdueSearch.addEventListener("input", () => {
        clearTimeout(odTimer);
        odTimer = setTimeout(loadOverdueView, 220);
      });
    }
    document.getElementById("overdue-refresh-btn")?.addEventListener("click", loadOverdueView);

    const lostSearch = document.getElementById("lost-search-input");
    if (lostSearch) {
      let lostTimer = null;
      lostSearch.addEventListener("input", () => {
        clearTimeout(lostTimer);
        lostTimer = setTimeout(loadLostView, 220);
      });
    }
    document.getElementById("lost-refresh-btn")?.addEventListener("click", loadLostView);

    // Return confirmation modal
    document.getElementById("return-modal-date").addEventListener("change", updateReturnModalOverdueBanner);

    document.getElementById("return-confirm-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const issueId = document.getElementById("return-modal-issue-id").value.trim();
      const returnDate = document.getElementById("return-modal-date").value;
      const submitBtn = document.getElementById("return-modal-submit");

      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/return", {
          method: "POST",
          body: JSON.stringify({ issue_id: issueId, return_date: returnDate }),
        });
        closeModal("return-modal");
        const overdue = res.transaction.overdue_days || 0;
        const msg =
          overdue > 0
            ? `Returned ${res.transaction.issue_id} (${overdue} day${overdue === 1 ? "" : "s"} overdue).`
            : `Returned ${res.transaction.issue_id} on time. Stock restored.`;
        showToast(msg, overdue > 0 ? "warning" : "success");

        await checkHealth();
        if (window.LMS.activeView === "return-book") await loadReturnView();
        if (window.LMS.activeView === "cashier-overdue") await loadOverdueView();
        if (window.LMS.activeView === "lost-books") await loadLostView();
        if (window.LMS.activeView === "transactions") await loadHistoryView();
        if (window.LMS.activeView === "admin-dashboard" && window.DashboardModule) await window.DashboardModule.load();
        if (window.LMS.activeView === "cashier-dashboard" && window.PortalsModule) await window.PortalsModule.onNavigate("cashier-dashboard");
        const rtx = res.transaction;
        window.LMS.showReceipt({
          title: "Book Return Receipt",
          rows: [
            ["Issue ID", rtx.issue_id],
            ["Book", `${rtx.book_title} (${rtx.book_id})`],
            ["Borrower", `${rtx.borrower_name} (${rtx.borrower_id})`],
            ["Return Date", rtx.return_date],
            ["Overdue Days", `${rtx.overdue_days || 0}d`],
            ["Fine Assessed", rtx.fine ? `$${Number(rtx.fine.amount || 0).toFixed(2)}` : "$0.00"],
            ["Returned By", `${rtx.returned_to_name || "Staff"} (${rtx.returned_to_code || "—"})`],
          ],
        });
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Transaction history search & filter
    const txSearch = document.getElementById("tx-search-input");
    let txTimer = null;
    txSearch.addEventListener("input", () => {
      clearTimeout(txTimer);
      txTimer = setTimeout(loadHistoryView, 220);
    });
    document.getElementById("tx-status-filter").addEventListener("change", loadHistoryView);
  }

  document.addEventListener("DOMContentLoaded", initEvents);

  window.TransactionsModule = {
    loadIssueView,
    loadReturnView,
    loadOverdueView,
    loadLostView,
    loadHistoryView,
    openReturnModal,
  };
})();
