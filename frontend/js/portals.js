/**
 * LibraCore 2.0 Role Portals Module
 * Handles Cashier Desk, Student Self-Service Portal, Admin Management Views,
 * Legacy CSV Migration, and Password Management using safe DOM helpers.
 */
(() => {
  const {
    apiRequest,
    el,
    clearNode,
    showToast,
    openModal,
    closeModal,
    confirmDialog,
    clearFormErrors,
    applyFormErrors,
    createStatusBadge,
    checkHealth,
    navigateTo,
    applyRoleUI,
    defaultHomeForRole,
  } = window.LMS;

  const state = {
    studentLoanFilter: "all",
    logsPage: 1,
    logsPages: 1,
    activeDetailBook: null,
    activeFineItem: null,
  };

  function money(val) {
    const num = Number(val || 0);
    return `$${num.toFixed(2)}`;
  }

  function formatTimestamp(iso) {
    if (!iso) return "—";
    const s = String(iso).replace("T", " ").replace(/\+\d{2}:\d{2}$/, "");
    return s.slice(0, 19);
  }

  function badgeForStatus(status) {
    const normalized = String(status || "").toLowerCase();
    let cls = "badge badge-neutral";
    if (["active", "paid", "fulfilled", "returned", "available"].includes(normalized)) {
      cls = "badge badge-emerald";
    } else if (["partial", "low_stock", "issued"].includes(normalized)) {
      cls = "badge badge-amber";
    } else if (["unpaid", "overdue", "expired", "cancelled", "inactive"].includes(normalized)) {
      cls = "badge badge-rose";
    } else if (["waived", "admin"].includes(normalized)) {
      cls = "badge badge-indigo";
    } else if (normalized === "cashier") {
      cls = "badge badge-sky";
    }
    return el("span", { className: cls }, normalized.replace(/_/g, " ").toUpperCase());
  }

  /* ================================================================
     CASHIER PORTAL
     ================================================================ */

  async function loadCashierDashboard() {
    try {
      const data = await apiRequest("/api/cashier/dashboard");
      document.getElementById("cashier-stat-books").textContent = data.total_books ?? 0;
      document.getElementById("cashier-stat-avail").textContent = data.available_copies ?? 0;
      document.getElementById("cashier-stat-issued").textContent = data.issued_books ?? 0;
      document.getElementById("cashier-stat-overdue").textContent = data.overdue_books ?? 0;
      const lostEl = document.getElementById("cashier-stat-lost");
      if (lostEl) lostEl.textContent = data.lost_books ?? 0;
      document.getElementById("cashier-stat-daily").textContent = data.daily_transactions_count ?? 0;
      document.getElementById("cashier-stat-actions").textContent = data.my_actions_count ?? 0;

      document.getElementById("cashier-pulse-copy").textContent =
        `${data.daily_transactions_count ?? 0} transactions today · ` +
        `${data.overdue_books ?? 0} overdue loans needing attention · ` +
        `${data.available_copies ?? 0} copies ready to issue.`;

      const tbody = document.getElementById("cashier-daily-body");
      const emptyEl = document.getElementById("cashier-daily-empty");
      clearNode(tbody);

      const items = data.daily_transactions || [];
      if (items.length === 0) {
        emptyEl.classList.remove("hidden");
      } else {
        emptyEl.classList.add("hidden");
        items.forEach((tx) => {
          tbody.appendChild(
            el("tr", null, [
              el("td", { className: "mono font-medium" }, tx.issue_id),
              el("td", null, [
                el("div", { className: "cell-primary" }, tx.book_title || tx.book_id),
                el("div", { className: "cell-sub mono" }, tx.book_id),
              ]),
              el("td", null, [
                el("div", { className: "cell-primary" }, tx.borrower_name),
                el("div", { className: "cell-sub mono" }, tx.borrower_id),
              ]),
              el("td", { className: "mono" }, tx.issue_date),
              el("td", { className: "mono" }, tx.due_date),
              el("td", null, createStatusBadge(tx.effective_status, tx.overdue_days)),
            ])
          );
        });
      }
      if (window.DashboardModule && window.DashboardModule.renderNotifications) {
        await window.DashboardModule.renderNotifications("cashier-notifications-list");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadCashierStudents() {
    const query = (document.getElementById("cashier-student-search")?.value || "").trim();
    const tbody = document.getElementById("cashier-students-body");
    const emptyEl = document.getElementById("cashier-students-empty");
    const countEl = document.getElementById("cashier-student-count");
    clearNode(tbody);

    try {
      const params = new URLSearchParams();
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/cashier/students?${params.toString()}`);
      const students = data.students || [];
      countEl.textContent = `${students.length} ${students.length === 1 ? "student" : "students"}`;

      if (students.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      students.forEach((stu) => {
        const issueBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-xs btn-primary",
            onClick: () => {
              navigateTo("issue-book");
              setTimeout(() => {
                const lookup = document.getElementById("issue-student-lookup");
                if (lookup) lookup.value = String(stu.id);
                const idEl = document.getElementById("issue-borrower-id");
                const nameEl = document.getElementById("issue-borrower-name");
                if (idEl) idEl.value = stu.student_id || "";
                if (nameEl) nameEl.value = stu.full_name || "";
              }, 80);
            },
          },
          "Issue Book"
        );

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, stu.user_code || "—"),
            el("td", { className: "cell-primary" }, stu.full_name),
            el("td", { className: "mono" }, stu.student_id || "—"),
            el("td", { className: "cell-sub" }, stu.email),
            el("td", { className: "mono" }, String(stu.active_loans_count ?? 0)),
            el("td", { className: "mono" }, money(stu.unpaid_fines_total)),
            el("td", { className: "text-right" }, issueBtn),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadCashierActivity() {
    const tbody = document.getElementById("cashier-activity-body");
    const emptyEl = document.getElementById("cashier-activity-empty");
    clearNode(tbody);

    try {
      const data = await apiRequest("/api/cashier/activity");
      const logs = data.logs || [];
      if (logs.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      logs.forEach((log) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono cell-sub" }, formatTimestamp(log.created_at)),
            el("td", null, el("span", { className: "badge badge-indigo mono" }, log.action)),
            el("td", { className: "mono" }, `${log.target_type || ""} ${log.target_id || ""}`.trim() || "—"),
            el("td", null, log.details || "—"),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  /* ================================================================
     STUDENT PORTAL
     ================================================================ */

  async function loadStudentDashboard() {
    try {
      const data = await apiRequest("/api/student/dashboard");
      const stu = data.student || {};

      document.getElementById("student-id-pill").textContent = stu.student_id || stu.user_code || "STUDENT";
      document.getElementById("student-welcome-name").textContent = (stu.full_name || "Reader").split(" ")[0];
      document.getElementById("student-pulse-copy").textContent =
        `${data.my_issued_count ?? 0} books currently borrowed · ` +
        `${data.my_active_reservations_count ?? 0} active holds · ` +
        `${data.available_titles ?? 0} titles available in catalogue.`;

      document.getElementById("stu-stat-issued").textContent = data.my_issued_count ?? 0;
      document.getElementById("stu-stat-history").textContent = data.my_history_count ?? 0;
      document.getElementById("stu-stat-overdue").textContent = data.my_overdue_count ?? 0;
      const streakEl = document.getElementById("stu-stat-streak");
      if (streakEl) streakEl.textContent = `${data.reading_streak ?? 0}d`;
      const digEl = document.getElementById("stu-stat-digital-ready");
      if (digEl) digEl.textContent = String(data.digital_ready_count ?? 0);
      document.getElementById("stu-stat-reservations").textContent = data.my_active_reservations_count ?? 0;
      document.getElementById("stu-stat-fines").textContent = money(data.my_unpaid_fines_total);
      document.getElementById("stu-stat-catalog-avail").textContent = data.available_titles ?? 0;

      const loansBody = document.getElementById("stu-dash-loans-body");
      const loansEmpty = document.getElementById("stu-dash-loans-empty");
      clearNode(loansBody);
      const loans = data.my_active_loans || [];
      if (loans.length === 0) {
        loansEmpty.classList.remove("hidden");
      } else {
        loansEmpty.classList.add("hidden");
        loans.slice(0, 6).forEach((tx) => {
          loansBody.appendChild(
            el("tr", null, [
              el("td", { className: "mono font-medium" }, tx.issue_id),
              el("td", null, [
                el("div", { className: "cell-primary" }, tx.book_title || tx.book_id),
                el("div", { className: "cell-sub mono" }, tx.book_id),
              ]),
              el("td", { className: "mono" }, tx.due_date),
              el("td", null, createStatusBadge(tx.effective_status, tx.overdue_days)),
            ])
          );
        });
      }

      const resBody = document.getElementById("stu-dash-res-body");
      const resEmpty = document.getElementById("stu-dash-res-empty");
      clearNode(resBody);
      const resList = data.my_reservations || [];
      if (resList.length === 0) {
        resEmpty.classList.remove("hidden");
      } else {
        resEmpty.classList.add("hidden");
        resList.forEach((r) => {
          resBody.appendChild(
            el("tr", null, [
              el("td", { className: "mono font-medium" }, r.reservation_id),
              el("td", null, r.book_title || r.book_id),
              el("td", { className: "mono" }, r.expires_at),
              el("td", null, badgeForStatus(r.status)),
            ])
          );
        });
      }
      if (window.DashboardModule && window.DashboardModule.renderNotifications) {
        await window.DashboardModule.renderNotifications("student-notifications-list");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function openBookDetailModal(book) {
    state.activeDetailBook = book;
    const body = document.getElementById("book-detail-body");
    clearNode(body);

    body.appendChild(
      el("div", { className: "book-preview-box" }, [
        el("div", { className: "preview-badge-row" }, [
          el("span", { className: "badge badge-indigo mono" }, book.book_id),
          el("span", { className: "badge badge-neutral" }, book.category || "General"),
        ]),
        el("h3", { className: "preview-title" }, book.title),
        el("p", { className: "preview-author" }, `by ${book.author}`),
        el("dl", { className: "preview-meta" }, [
          el("div", null, [el("dt", null, "ISBN"), el("dd", { className: "mono" }, book.isbn)]),
          el("div", null, [el("dt", null, "Publisher"), el("dd", null, book.publisher)]),
          el("div", null, [el("dt", null, "Year"), el("dd", { className: "mono" }, String(book.publication_year))]),
          el("div", null, [
            el("dt", null, "Availability"),
            el("dd", { className: "mono" }, `${book.available_copies} available / ${book.total_copies} total`),
          ]),
        ]),
      ])
    );

    const reserveBtn = document.getElementById("book-detail-reserve-btn");
    if (window.LMS.currentUser?.role === "student") {
      reserveBtn.classList.remove("hidden");
    } else {
      reserveBtn.classList.add("hidden");
    }
    openModal("book-detail-modal");
  }

  async function reserveBook(bookId, buttonEl) {
    if (buttonEl) buttonEl.disabled = true;
    try {
      const res = await apiRequest("/api/student/reservations", {
        method: "POST",
        body: JSON.stringify({ book_id: bookId }),
      });
      showToast(`Reserved successfully (${res.reservation.reservation_id}).`, "success");
      closeModal("book-detail-modal");
      if (window.LMS.activeView === "student-catalog") await loadStudentCatalog();
      if (window.LMS.activeView === "student-dashboard") await loadStudentDashboard();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      if (buttonEl) buttonEl.disabled = false;
    }
  }

  async function loadStudentCatalog() {
    const query = (document.getElementById("stu-cat-search")?.value || "").trim();
    const availability = document.getElementById("stu-cat-availability")?.value || "all";
    const tbody = document.getElementById("stu-cat-body");
    const emptyEl = document.getElementById("stu-cat-empty");
    const countEl = document.getElementById("stu-cat-count");
    clearNode(tbody);

    try {
      const data = query
        ? await apiRequest(`/api/books/search?${new URLSearchParams({ q: query, field: "all", availability }).toString()}`)
        : await apiRequest(`/api/books?${new URLSearchParams({ availability }).toString()}`);

      const books = data.books || [];
      countEl.textContent = `${books.length} ${books.length === 1 ? "book" : "books"}`;
      if (books.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      books.forEach((book) => {
        const availBadge =
          book.available_copies > 0
            ? el("span", { className: "badge badge-emerald" }, `${book.available_copies}/${book.total_copies} Available`)
            : el("span", { className: "badge badge-rose" }, "Issued Out");

        const detailsBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-xs btn-secondary",
            onClick: () => openBookDetailModal(book),
          },
          "Details"
        );

        const reserveBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-xs btn-primary",
            onClick: () => reserveBook(book.book_id, reserveBtn),
          },
          "Reserve"
        );

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, book.book_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, book.title),
              el("div", { className: "cell-sub" }, book.author),
            ]),
            el("td", null, el("span", { className: "badge badge-neutral" }, book.category)),
            el("td", { className: "mono cell-sub" }, book.isbn),
            el("td", null, availBadge),
            el("td", { className: "text-right" }, el("div", { className: "row-actions" }, [detailsBtn, reserveBtn])),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadStudentLoans() {
    const tbody = document.getElementById("stu-loans-body");
    const emptyEl = document.getElementById("stu-loans-empty");
    clearNode(tbody);

    try {
      const params = new URLSearchParams({ status: state.studentLoanFilter });
      const data = await apiRequest(`/api/student/loans?${params.toString()}`);
      const loans = data.loans || [];
      if (loans.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      loans.forEach((tx) => {
        const overdueText = tx.overdue_days > 0 ? `${tx.overdue_days}d` : "—";
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, tx.issue_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, tx.book_title || tx.book_id),
              el("div", { className: "cell-sub mono" }, tx.book_id),
            ]),
            el("td", { className: "mono" }, tx.issue_date),
            el("td", { className: "mono" }, tx.due_date),
            el("td", { className: "mono" }, tx.return_date || "—"),
            el("td", { className: "mono" }, overdueText),
            el("td", null, createStatusBadge(tx.effective_status, tx.overdue_days)),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadStudentReservations() {
    const tbody = document.getElementById("stu-res-body");
    const emptyEl = document.getElementById("stu-res-empty");
    clearNode(tbody);

    try {
      const data = await apiRequest("/api/student/reservations");
      const items = data.reservations || [];
      if (items.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      items.forEach((r) => {
        const actionNode =
          r.status === "active"
            ? el(
                "button",
                {
                  type: "button",
                  className: "btn btn-xs btn-danger",
                  onClick: async () => {
                    try {
                      await apiRequest(`/api/student/reservations/${encodeURIComponent(r.reservation_id)}/cancel`, {
                        method: "POST",
                      });
                      showToast(`Reservation ${r.reservation_id} cancelled.`, "info");
                      await loadStudentReservations();
                    } catch (err) {
                      showToast(err.message, "error");
                    }
                  },
                },
                "Cancel"
              )
            : el("span", { className: "cell-sub" }, "Closed");

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, r.reservation_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, r.book_title || r.book_id),
              el("div", { className: "cell-sub mono" }, r.book_id),
            ]),
            el("td", { className: "mono" }, r.reserved_at),
            el("td", { className: "mono" }, r.expires_at),
            el("td", null, badgeForStatus(r.status)),
            el("td", { className: "text-right" }, actionNode),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadStudentFines() {
    const tbody = document.getElementById("stu-fines-body");
    const emptyEl = document.getElementById("stu-fines-empty");
    clearNode(tbody);

    try {
      const data = await apiRequest("/api/student/fines");
      const summary = data.summary || {};
      document.getElementById("stu-fine-assessed").textContent = money(summary.total_assessed);
      document.getElementById("stu-fine-paid").textContent = money(summary.total_collected);
      document.getElementById("stu-fine-outstanding").textContent = money(summary.total_outstanding);
      document.getElementById("stu-fine-unpaid-count").textContent = summary.unpaid_count ?? 0;

      const fines = data.fines || [];
      if (fines.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      fines.forEach((f) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, f.fine_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, f.book_title || f.book_id),
              el("div", { className: "cell-sub mono" }, f.issue_id),
            ]),
            el("td", { className: "mono" }, `${f.overdue_days}d`),
            el("td", { className: "mono" }, money(f.amount)),
            el("td", { className: "mono" }, money(f.paid_amount)),
            el("td", { className: "mono font-medium" }, money(f.remaining_amount)),
            el("td", null, badgeForStatus(f.status)),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadStudentProfile() {
    try {
      const data = await apiRequest("/api/student/profile");
      const p = data.profile || {};
      document.getElementById("profile-full-name").value = p.full_name || "";
      document.getElementById("profile-student-id").value = p.student_id || "";
      document.getElementById("profile-email").value = p.email || "";
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  /* ================================================================
     ADMIN PORTAL EXTENSIONS
     ================================================================ */

  async function loadAdminReservations() {
    const query = (document.getElementById("admin-res-search")?.value || "").trim();
    const status = document.getElementById("admin-res-status")?.value || "all";
    const tbody = document.getElementById("admin-res-body");
    const emptyEl = document.getElementById("admin-res-empty");
    clearNode(tbody);

    try {
      const params = new URLSearchParams({ status });
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/admin/reservations?${params.toString()}`);
      const items = data.reservations || [];

      if (items.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      items.forEach((r) => {
        const updateRes = async (newStatus) => {
          try {
            await apiRequest(`/api/admin/reservations/${encodeURIComponent(r.reservation_id)}`, {
              method: "PATCH",
              body: JSON.stringify({ status: newStatus }),
            });
            showToast(`Reservation ${r.reservation_id} marked ${newStatus}.`, "success");
            await loadAdminReservations();
          } catch (err) {
            showToast(err.message, "error");
          }
        };

        const actions = [];
        if (r.status === "active") {
          actions.push(
            el("button", { type: "button", className: "btn btn-xs btn-primary", onClick: () => updateRes("fulfilled") }, "Fulfill"),
            el("button", { type: "button", className: "btn btn-xs btn-secondary", onClick: () => updateRes("expired") }, "Expire"),
            el("button", { type: "button", className: "btn btn-xs btn-danger", onClick: () => updateRes("cancelled") }, "Cancel")
          );
        } else {
          actions.push(el("span", { className: "cell-sub" }, "Completed"));
        }

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, r.reservation_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, r.book_title || r.book_id),
              el("div", { className: "cell-sub mono" }, `${r.book_id} · ${r.available_copies ?? 0} avail`),
            ]),
            el("td", null, [
              el("div", { className: "cell-primary" }, r.student_name || "—"),
              el("div", { className: "cell-sub mono" }, r.student_id || r.student_email || ""),
            ]),
            el("td", { className: "mono" }, r.reserved_at),
            el("td", { className: "mono" }, r.expires_at),
            el("td", null, badgeForStatus(r.status)),
            el("td", { className: "text-right" }, el("div", { className: "row-actions" }, actions)),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function openFinePayModal(fine) {
    state.activeFineItem = fine;
    document.getElementById("fine-pay-id").value = fine.fine_id;

    const summaryEl = document.getElementById("fine-pay-summary");
    clearNode(summaryEl);
    summaryEl.appendChild(
      el("div", null, [
        el("div", { className: "cell-primary" }, `${fine.fine_id} · ${fine.borrower_name} (${fine.borrower_id})`),
        el("div", { className: "cell-sub mono" }, `Book: ${fine.book_title || fine.book_id} | Remaining: ${money(fine.remaining_amount)}`),
      ])
    );

    const methodEl = document.getElementById("fine-pay-method");
    const amountEl = document.getElementById("fine-pay-amount");
    const noteEl = document.getElementById("fine-pay-note");
    methodEl.value = "cash";
    amountEl.value = Number(fine.remaining_amount || 0).toFixed(2);
    amountEl.disabled = false;
    noteEl.value = "";
    openModal("fine-pay-modal");
  }

  async function loadAdminFines() {
    const status = document.getElementById("admin-fines-status")?.value || "all";
    const tbody = document.getElementById("admin-fines-body");
    const emptyEl = document.getElementById("admin-fines-empty");
    clearNode(tbody);

    try {
      const data = await apiRequest(`/api/admin/fines?${new URLSearchParams({ status }).toString()}`);
      const summary = data.summary || {};
      document.getElementById("admin-fine-assessed").textContent = money(summary.total_assessed);
      document.getElementById("admin-fine-collected").textContent = money(summary.total_collected);
      document.getElementById("admin-fine-outstanding").textContent = money(summary.total_outstanding);
      document.getElementById("admin-fine-unpaid").textContent = summary.unpaid_count ?? 0;

      const fines = data.fines || [];
      if (fines.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      fines.forEach((f) => {
        const canPay = f.status === "unpaid" || f.status === "partial";
        const actionNode = canPay
          ? el(
              "button",
              {
                type: "button",
                className: "btn btn-xs btn-primary",
                onClick: () => openFinePayModal(f),
              },
              "Pay / Waive"
            )
          : el("span", { className: "cell-sub" }, "Settled");

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, f.fine_id),
            el("td", null, [
              el("div", { className: "cell-primary" }, f.book_title || f.book_id),
              el("div", { className: "cell-sub mono" }, f.issue_id),
            ]),
            el("td", null, [
              el("div", { className: "cell-primary" }, f.borrower_name),
              el("div", { className: "cell-sub mono" }, f.borrower_id),
            ]),
            el("td", { className: "mono" }, `${f.overdue_days}d`),
            el("td", { className: "mono" }, money(f.amount)),
            el("td", { className: "mono" }, money(f.paid_amount)),
            el("td", { className: "mono font-medium" }, money(f.remaining_amount)),
            el("td", null, badgeForStatus(f.status)),
            el("td", { className: "text-right" }, actionNode),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadAdminUsers() {
    const query = (document.getElementById("admin-users-search")?.value || "").trim();
    const role = document.getElementById("admin-users-role")?.value || "all";
    const tbody = document.getElementById("admin-users-body");
    const emptyEl = document.getElementById("admin-users-empty");
    clearNode(tbody);

    try {
      const params = new URLSearchParams({ role });
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/admin/users?${params.toString()}`);
      const users = data.users || [];

      if (users.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      const currentId = window.LMS.currentUser?.id;
      users.forEach((u) => {
        const isSelf = u.id === currentId;
        const toggleBtn = el(
          "button",
          {
            type: "button",
            className: u.is_active ? "btn btn-xs btn-danger" : "btn btn-xs btn-secondary",
            disabled: isSelf,
            title: isSelf ? "Cannot deactivate your own active admin account" : "",
            onClick: async () => {
              try {
                await apiRequest(`/api/admin/users/${u.id}/status`, {
                  method: "PATCH",
                  body: JSON.stringify({ is_active: !u.is_active }),
                });
                showToast(`${u.full_name} is now ${!u.is_active ? "active" : "inactive"}.`, "info");
                await loadAdminUsers();
              } catch (err) {
                showToast(err.message, "error");
              }
            },
          },
          isSelf ? "Current Admin" : u.is_active ? "Deactivate" : "Activate"
        );

        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono font-medium" }, u.user_code || String(u.id)),
            el("td", { className: "cell-primary" }, u.full_name),
            el("td", { className: "cell-sub" }, u.email),
            el("td", null, badgeForStatus(u.role)),
            el("td", { className: "mono" }, u.student_id || "—"),
            el("td", null, badgeForStatus(u.is_active ? "active" : "inactive")),
            el("td", { className: "text-right" }, toggleBtn),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadAdminLogs(page = state.logsPage) {
    const query = (document.getElementById("admin-logs-search")?.value || "").trim();
    const role = document.getElementById("admin-logs-role")?.value || "all";
    const tbody = document.getElementById("admin-logs-body");
    const emptyEl = document.getElementById("admin-logs-empty");
    const metaEl = document.getElementById("admin-logs-meta");
    clearNode(tbody);

    try {
      const params = new URLSearchParams({
        role,
        page: String(Math.max(1, page)),
        per_page: "25",
      });
      if (query) params.set("q", query);
      const data = await apiRequest(`/api/admin/activity-logs?${params.toString()}`);

      state.logsPage = data.page || 1;
      state.logsPages = data.pages || 1;
      metaEl.textContent = `Page ${state.logsPage} of ${state.logsPages} · ${data.total ?? 0} total events`;
      document.getElementById("admin-logs-prev").disabled = state.logsPage <= 1;
      document.getElementById("admin-logs-next").disabled = state.logsPage >= state.logsPages;

      const logs = data.logs || [];
      if (logs.length === 0) {
        emptyEl.classList.remove("hidden");
        return;
      }
      emptyEl.classList.add("hidden");

      logs.forEach((log) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono cell-sub" }, formatTimestamp(log.created_at)),
            el("td", { className: "cell-primary" }, log.actor_name || "System"),
            el("td", null, badgeForStatus(log.actor_role || "system")),
            el("td", null, el("span", { className: "badge badge-indigo mono" }, log.action)),
            el("td", { className: "mono" }, `${log.target_type || ""} ${log.target_id || ""}`.trim() || "—"),
            el("td", null, log.details || "—"),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  /* ================================================================
     CHANGE PASSWORD & EVENTS
     ================================================================ */

  function syncChangePasswordBanner() {
    const banner = document.getElementById("force-pw-banner");
    const sub = document.getElementById("change-pw-subtitle");
    const forced = Boolean(window.LMS.currentUser?.must_change_password);
    if (banner) banner.classList.toggle("hidden", !forced);
    if (sub) {
      sub.textContent = forced
        ? "A password update is required before accessing your library workspace."
        : "Update your account password securely.";
    }
  }

  function initEvents() {
    // Cashier student search
    const stuSearch = document.getElementById("cashier-student-search");
    if (stuSearch) {
      let timer = null;
      stuSearch.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadCashierStudents, 220);
      });
    }

    // Student catalog filters
    const catSearch = document.getElementById("stu-cat-search");
    if (catSearch) {
      let timer = null;
      catSearch.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadStudentCatalog, 220);
      });
    }
    document.getElementById("stu-cat-availability")?.addEventListener("change", loadStudentCatalog);
    document.getElementById("stu-cat-scan-btn")?.addEventListener("click", () => {
      window.LMS.openScanner((code) => {
        if (catSearch) {
          catSearch.value = code;
          loadStudentCatalog();
        }
      });
    });

    // Book detail modal reserve button
    document.getElementById("book-detail-reserve-btn")?.addEventListener("click", (e) => {
      if (state.activeDetailBook) {
        reserveBook(state.activeDetailBook.book_id, e.currentTarget);
      }
    });

    // Student loan tabs
    document.querySelectorAll("[data-stu-loan-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-stu-loan-filter]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.studentLoanFilter = btn.dataset.stuLoanFilter;
        loadStudentLoans();
      });
    });

    // Student profile form
    document.getElementById("student-profile-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fullName = document.getElementById("profile-full-name").value.trim();
      if (fullName.length < 2) {
        showToast("Full name must be at least 2 characters.", "error");
        return;
      }
      try {
        const res = await apiRequest("/api/student/profile", {
          method: "PUT",
          body: JSON.stringify({ full_name: fullName }),
        });
        window.LMS.currentUser = res.profile;
        applyRoleUI(res.profile);
        showToast("Profile updated successfully.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // Admin reservations filters
    const adminResSearch = document.getElementById("admin-res-search");
    if (adminResSearch) {
      let timer = null;
      adminResSearch.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadAdminReservations, 220);
      });
    }
    document.getElementById("admin-res-status")?.addEventListener("change", loadAdminReservations);

    // Admin fines filter & payment modal
    document.getElementById("admin-fines-status")?.addEventListener("change", loadAdminFines);
    document.getElementById("fine-pay-method")?.addEventListener("change", (e) => {
      const amountEl = document.getElementById("fine-pay-amount");
      if (e.target.value === "waiver" && state.activeFineItem) {
        amountEl.value = Number(state.activeFineItem.remaining_amount || 0).toFixed(2);
        amountEl.disabled = true;
      } else {
        amountEl.disabled = false;
      }
    });

    document.getElementById("fine-pay-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fineId = document.getElementById("fine-pay-id").value.trim();
      const method = document.getElementById("fine-pay-method").value;
      const amount = Number(document.getElementById("fine-pay-amount").value);
      const note = document.getElementById("fine-pay-note").value.trim();
      const submitBtn = document.getElementById("fine-pay-submit");
      submitBtn.disabled = true;

      try {
        const res = await apiRequest(`/api/admin/fines/${encodeURIComponent(fineId)}/pay`, {
          method: "POST",
          body: JSON.stringify({
            payment_method: method,
            amount,
            reference_note: note,
          }),
        });
        showToast(`Payment ${res.payment.payment_id} recorded (${res.fine.status}).`, "success");
        closeModal("fine-pay-modal");
        await loadAdminFines();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Admin users & Create Cashier modal
    const adminUsersSearch = document.getElementById("admin-users-search");
    if (adminUsersSearch) {
      let timer = null;
      adminUsersSearch.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(loadAdminUsers, 220);
      });
    }
    document.getElementById("admin-users-role")?.addEventListener("change", loadAdminUsers);

    document.getElementById("open-create-cashier-btn")?.addEventListener("click", () => {
      const form = document.getElementById("create-cashier-form");
      form.reset();
      clearFormErrors(form);
      openModal("cashier-modal");
    });

    document.getElementById("create-cashier-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.currentTarget;
      clearFormErrors(form);
      const payload = {
        full_name: document.getElementById("cashier-name").value.trim(),
        email: document.getElementById("cashier-email").value.trim(),
        password: document.getElementById("cashier-password").value,
      };
      const submitBtn = document.getElementById("cashier-submit-btn");
      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/admin/cashiers", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast(`Created Cashier account ${res.user.email}.`, "success");
        closeModal("cashier-modal");
        await loadAdminUsers();
      } catch (err) {
        if (err.errors) applyFormErrors(form, err.errors);
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Admin activity logs filters & pagination
    const logsSearch = document.getElementById("admin-logs-search");
    if (logsSearch) {
      let timer = null;
      logsSearch.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(() => loadAdminLogs(1), 220);
      });
    }
    document.getElementById("admin-logs-role")?.addEventListener("change", () => loadAdminLogs(1));
    document.getElementById("admin-logs-prev")?.addEventListener("click", () => {
      if (state.logsPage > 1) loadAdminLogs(state.logsPage - 1);
    });
    document.getElementById("admin-logs-next")?.addEventListener("click", () => {
      if (state.logsPage < state.logsPages) loadAdminLogs(state.logsPage + 1);
    });

    // Admin CSV migration trigger in Settings
    document.getElementById("admin-migrate-csv-btn")?.addEventListener("click", () => {
      confirmDialog({
        title: "Migrate Legacy CSVs",
        message: "Import books and transactions from CSV files into SQLite? Automatic timestamped CSV backups will be created first.",
        confirmLabel: "Run Migration",
        onConfirm: async () => {
          try {
            const res = await apiRequest("/api/admin/migrate-csv", { method: "POST" });
            const rep = res.report || {};
            showToast(
              `Migrated ${rep.books_migrated ?? 0} books and ${rep.transactions_migrated ?? 0} transactions.`,
              "success"
            );
            await checkHealth();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      });
    });

    // Change Password form
    document.getElementById("change-password-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.currentTarget;
      clearFormErrors(form);

      const current_password = document.getElementById("cp-current").value;
      const new_password = document.getElementById("cp-new").value;
      const confirm_password = document.getElementById("cp-confirm").value;

      const errors = {};
      if (!current_password) errors.current_password = "Current password is required.";
      if (!new_password) errors.new_password = "New password is required.";
      if (new_password !== confirm_password) errors.confirm_password = "Passwords do not match.";
      if (Object.keys(errors).length > 0) {
        applyFormErrors(form, errors);
        showToast(Object.values(errors)[0], "error");
        return;
      }

      const submitBtn = document.getElementById("cp-submit-btn");
      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/auth/change-password", {
          method: "POST",
          body: JSON.stringify({ current_password, new_password, confirm_password }),
        });
        window.LMS.currentUser = res.user;
        window.LMS.csrfToken = res.csrf_token || window.LMS.csrfToken;
        applyRoleUI(res.user);
        form.reset();
        syncChangePasswordBanner();
        showToast("Password updated! Welcome to your LibraCore workspace.", "success");
        navigateTo(defaultHomeForRole(res.user.role));
      } catch (err) {
        if (err.errors) applyFormErrors(form, err.errors);
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  function onNavigate(viewName) {
    if (viewName === "cashier-dashboard") loadCashierDashboard();
    if (viewName === "cashier-students") loadCashierStudents();
    if (viewName === "cashier-activity") loadCashierActivity();
    if (viewName === "student-dashboard") loadStudentDashboard();
    if (viewName === "student-catalog") loadStudentCatalog();
    if (viewName === "student-loans") loadStudentLoans();
    if (viewName === "student-reservations") loadStudentReservations();
    if (viewName === "student-fines") loadStudentFines();
    if (viewName === "student-profile") loadStudentProfile();
    if (viewName === "admin-reservations") loadAdminReservations();
    if (viewName === "admin-fines") loadAdminFines();
    if (viewName === "admin-users") loadAdminUsers();
    if (viewName === "admin-logs") loadAdminLogs(1);
    if (viewName === "change-password") syncChangePasswordBanner();
  }

  window.PortalsModule = {
    onNavigate,
    loadStudentCatalog,
  };

  document.addEventListener("DOMContentLoaded", initEvents);
})();
