/* LibraCore 3.0 Universal Digital Reading Workspace, Multi-Device Sync, & Student Reading Hub */
(() => {
  const { apiRequest, el, clearNode, showToast, openModal, closeModal, navigateTo } = window.LMS;
  const state = {
    book: null,
    page: 1,
    totalPages: 1,
    fontSize: 17,
    lineHeight: 1.8,
    readerTheme: "paper",
    spreadMode: "auto",
    quiz: null,
    leftText: "",
    rightText: "",
    isFullscreen: false,
    touchStartX: 0,
    touchStartY: 0,
  };

  function setText(id, value) {
    const node = document.getElementById(id);
    if (node) node.textContent = value == null ? "" : String(value);
  }

  function detectDeviceLabel() {
    const ua = navigator.userAgent || "";
    if (/iPhone/i.test(ua)) return "iPhone";
    if (/iPad/i.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)) return "iPad";
    if (/Android/i.test(ua)) return /Mobile/i.test(ua) ? "Android Phone" : "Android Tablet";
    if (/Mac/i.test(ua)) return "Mac";
    if (/Windows/i.test(ua)) return "Windows PC";
    return "Web Browser";
  }

  function applyPreferencesToUi(prefs) {
    if (!prefs) return;
    state.fontSize = Math.min(28, Math.max(13, Number(prefs.font_size || 17)));
    state.lineHeight = Math.min(2.4, Math.max(1.3, Number(prefs.line_height || 1.8)));
    state.readerTheme = prefs.reader_theme || "paper";
    state.spreadMode = prefs.spread_mode || "auto";

    const ws = document.getElementById("reader-workspace");
    if (ws) ws.setAttribute("data-reader-theme", state.readerTheme);
    setText("reader-font-label", `${state.fontSize}px`);
    const lhEl = document.getElementById("reader-line-height");
    if (lhEl) lhEl.value = String(state.lineHeight);
    const themeEl = document.getElementById("reader-theme-select");
    if (themeEl) themeEl.value = state.readerTheme;
    const layoutEl = document.getElementById("reader-layout-select");
    if (layoutEl) layoutEl.value = state.spreadMode;
  }

  async function persistPreferences() {
    try {
      await apiRequest("/api/student/reading/preferences", {
        method: "PUT",
        body: JSON.stringify({
          font_size: state.fontSize,
          line_height: state.lineHeight,
          reader_theme: state.readerTheme,
          spread_mode: state.spreadMode,
        }),
      });
    } catch {
      // ignore non-fatal preference sync errors
    }
  }

  function visiblePageCount() {
    if (window.innerWidth <= 760) return 1;
    if (state.spreadMode === "single") return 1;
    if (state.spreadMode === "double") return 2;
    return window.innerWidth < 900 ? 1 : 2;
  }

  async function loadStudentReading() {
    const grid = document.getElementById("reading-book-grid");
    const empty = document.getElementById("reading-books-empty");
    if (!grid || !empty) return;
    clearNode(grid);
    try {
      const data = await apiRequest("/api/student/reading/books");
      if (data.preferences) applyPreferencesToUi(data.preferences);
      setText("reading-streak-count", `${data.reading_streak || 0} day streak`);
      setText("reading-days-count", `${data.reading_days || 0} reading days`);
      const books = data.books || [];
      if (!books.length) {
        empty.classList.remove("hidden");
        return;
      }
      empty.classList.add("hidden");
      books.forEach((book) => {
        const progress = Number(book.progress_pct || 0);
        const openBtn = el("button", {
          type: "button",
          className: "btn btn-primary btn-sm",
          onClick: () => openReader(book),
        }, book.has_digital ? (progress ? "Continue reading" : "Open book") : "Waiting for digital edition");
        openBtn.disabled = !book.has_digital;
        const card = el("article", { className: "reading-book-card" }, [
          el("div", { className: "reading-book-cover" }, [
            el("span", { className: "cover-kicker" }, "LIBRACORE READER"),
            el("strong", { className: "cover-title" }, book.title),
            el("span", { className: "cover-author" }, book.author || "Unknown author"),
          ]),
          el("div", { className: "reading-book-info" }, [
            el("div", { className: "row-actions" }, [
              el("span", { className: "badge badge-neutral mono" }, book.book_id),
              book.device_label ? el("span", { className: "badge badge-indigo" }, book.device_label) : null,
            ]),
            el("p", { className: "cell-sub" }, book.has_digital ? `${String(book.file_format).toUpperCase()} digital edition` : "Digital edition not uploaded"),
            el("div", { className: "reading-card-progress" }, [
              el("div", { className: "reader-progress-track" }, el("span", { style: `width:${progress}%` })),
              el("small", null, book.has_digital ? `${progress}% · Page ${book.last_page || 1} of ${book.total_pages || book.page_count || "—"}` : `Issued ${book.issue_date}`),
            ]),
            openBtn,
          ]),
        ]);
        grid.appendChild(card);
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function openReader(book, targetPage = null, autoQuiz = false) {
    state.book = book;
    state.page = Math.max(1, Number(targetPage || book.last_page || 1));
    state.totalPages = Math.max(1, Number(book.total_pages || book.page_count || 1));
    state.quiz = null;
    document.getElementById("reading-book-grid").classList.add("hidden");
    document.getElementById("reading-books-empty").classList.add("hidden");
    document.getElementById("reader-workspace").classList.remove("hidden");
    setText("reader-title", book.title);
    setText("reader-author", `by ${book.author || "Unknown author"} · Issue ${book.issue_id}`);
    setText("reader-sync-status", book.device_label ? `Synced · ${book.device_label}` : "Synced");
    document.getElementById("reader-quiz-panel").classList.add("hidden");
    await renderSpread();
    if (autoQuiz) {
      await startQuiz();
    }
  }

  async function openBookById(bookId, targetPage = null, autoQuiz = false) {
    navigateTo("student-reading");
    try {
      const data = await apiRequest("/api/student/reading/books");
      if (data.preferences) applyPreferencesToUi(data.preferences);
      const match = (data.books || []).find((b) => String(b.book_id).toUpperCase() === String(bookId).toUpperCase() && b.has_digital);
      if (!match) {
        showToast("This book is not currently active with a digital edition.", "warning");
        return;
      }
      await openReader(match, targetPage, autoQuiz);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function closeReader() {
    state.isFullscreen = false;
    document.getElementById("reader-workspace").classList.remove("reader-fullscreen");
    document.getElementById("reader-workspace").classList.add("hidden");
    document.getElementById("reading-book-grid").classList.remove("hidden");
    setText("reader-fullscreen-btn", "Full Screen");
    loadStudentReading();
  }

  async function getPage(page) {
    if (page < 1 || page > state.totalPages) return null;
    return apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/page?page=${page}`);
  }

  async function savePosition() {
    if (!state.book) return;
    const count = visiblePageCount();
    const lastVisible = Math.min(state.totalPages, state.page + count - 1);
    const deviceLabel = detectDeviceLabel();
    try {
      const data = await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/progress`, {
        method: "POST",
        body: JSON.stringify({
          page: lastVisible,
          total_pages: state.totalPages,
          device_label: deviceLabel,
          client_updated_at: new Date().toISOString(),
          force: true,
        }),
      });
      const pct = Number(data.progress.progress_pct || 0);
      setText("reader-progress-label", `${pct}% complete`);
      document.getElementById("reader-progress-fill").style.width = `${pct}%`;
      setText("reader-sync-status", `Synced · ${deviceLabel}`);
      const quizBtn = document.getElementById("reader-quiz-btn");
      quizBtn.disabled = pct < 100;
      quizBtn.textContent = pct >= 100 ? "Take revision test" : "Revision test (finish book first)";
    } catch {
      setText("reader-sync-status", "Sync pending");
    }
  }

  async function renderSpread() {
    if (!state.book) return;
    const count = visiblePageCount();
    const openBook = document.getElementById("open-book");
    if (openBook) openBook.classList.toggle("single-page", count === 1);

    try {
      const left = await getPage(state.page);
      state.totalPages = left.total_pages;
      const right = count > 1 && state.page < state.totalPages ? await getPage(state.page + 1) : null;
      setText("reader-title", left.title);
      setText("reader-left-number", String(left.page));
      state.leftText = left.text;
      state.rightText = right ? right.text : "End of book";
      setText("reader-left-content", left.text);
      const leftContent = document.getElementById("reader-left-content");
      leftContent.style.fontSize = `${state.fontSize}px`;
      leftContent.style.lineHeight = String(state.lineHeight);
      if (right) {
        setText("reader-right-number", String(right.page));
        setText("reader-right-content", right.text);
      } else {
        setText("reader-right-number", "");
        setText("reader-right-content", "End of book");
      }
      const rightContent = document.getElementById("reader-right-content");
      rightContent.style.fontSize = `${state.fontSize}px`;
      rightContent.style.lineHeight = String(state.lineHeight);
      const lastVisible = Math.min(state.totalPages, state.page + count - 1);
      setText("reader-page-label", count === 1 ? `Page ${state.page} of ${state.totalPages}` : `Pages ${state.page}–${lastVisible} of ${state.totalPages}`);
      setText("reader-position-label", count === 1 ? `${state.page} / ${state.totalPages}` : `${state.page}–${lastVisible} / ${state.totalPages}`);
      document.getElementById("reader-prev-btn").disabled = state.page <= 1;
      document.getElementById("reader-next-btn").disabled = state.page + count > state.totalPages;
      await savePosition();
      await loadAnnotations();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadAnnotations() {
    if (!state.book) return;
    const target = document.getElementById("reader-annotations-list");
    clearNode(target);
    try {
      const data = await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/annotations`);
      const items = data.annotations || [];
      applyPageHighlights(items);
      if (!items.length) {
        target.appendChild(el("p", { className: "cell-sub" }, "No highlights, notes or bookmarks saved yet."));
        return;
      }
      items.forEach((item) => {
        target.appendChild(el("div", { className: "annotation-item" }, [
          el("div", { className: "annotation-header-row" }, [
            el("span", { className: "badge badge-indigo" }, `${item.kind} · page ${item.page_number}`),
            el("div", { className: "row-actions" }, [
              el("button", {
                type: "button",
                className: "btn btn-xs btn-secondary",
                onClick: async () => {
                  state.page = Math.min(state.totalPages, Math.max(1, Number(item.page_number || 1)));
                  await renderSpread();
                },
              }, "Go to page"),
              el("button", {
                type: "button",
                className: "btn btn-xs btn-danger",
                onClick: async () => {
                  try {
                    await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/annotations/${item.id}`, {
                      method: "DELETE",
                    });
                    showToast("Removed.", "info");
                    await loadAnnotations();
                  } catch (err) {
                    showToast(err.message, "error");
                  }
                },
              }, "Delete"),
            ]),
          ]),
          item.selected_text ? el("blockquote", null, item.selected_text) : null,
          item.note_text ? el("p", null, item.note_text) : null,
        ]));
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[char]));
  }

  function highlightedMarkup(text, pageNumber, annotations) {
    const source = String(text || "");
    const highlights = annotations.filter((item) => item.kind === "highlight" && Number(item.page_number) === pageNumber && item.selected_text);
    const ranges = [];
    highlights.forEach((item) => {
      const target = String(item.selected_text);
      const start = target ? source.indexOf(target) : -1;
      if (start !== -1) {
        ranges.push([start, start + target.length]);
      }
    });
    if (!ranges.length) return escapeHtml(source);
    ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
    const merged = [];
    for (const [start, end] of ranges) {
      if (!merged.length || start >= merged[merged.length - 1][1]) {
        merged.push([start, end]);
      } else {
        merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], end);
      }
    }
    let out = "";
    let cursor = 0;
    for (const [start, end] of merged) {
      if (start > cursor) out += escapeHtml(source.slice(cursor, start));
      out += `<mark class="reader-highlight">${escapeHtml(source.slice(start, end))}</mark>`;
      cursor = end;
    }
    if (cursor < source.length) out += escapeHtml(source.slice(cursor));
    return out;
  }

  function applyPageHighlights(annotations) {
    if (!state.book) return;
    document.getElementById("reader-left-content").innerHTML = highlightedMarkup(state.leftText, state.page, annotations);
    if (visiblePageCount() > 1 && state.page < state.totalPages) {
      document.getElementById("reader-right-content").innerHTML = highlightedMarkup(state.rightText, state.page + 1, annotations);
    }
  }

  function resolveAnchorPage() {
    const browserSelection = window.getSelection ? window.getSelection() : null;
    const anchorNode = browserSelection?.anchorNode;
    const anchorEl = anchorNode ? (anchorNode.nodeType === 1 ? anchorNode : anchorNode.parentElement) : null;
    return anchorEl?.closest?.(".book-page-right") && visiblePageCount() > 1 && state.page < state.totalPages
      ? state.page + 1
      : state.page;
  }

  async function addAnnotation(kind) {
    if (!state.book) return;
    if (kind === "note") {
      document.getElementById("reader-note-page").value = String(resolveAnchorPage());
      document.getElementById("reader-note-input").value = "";
      openModal("reader-note-modal");
      return;
    }
    const browserSelection = window.getSelection ? window.getSelection() : null;
    const selection = browserSelection ? String(browserSelection.toString()).trim() : "";
    const anchorPage = resolveAnchorPage();
    if (kind === "highlight" && !selection) {
      showToast("Select some text on the open pages first, then highlight it.", "warning");
      return;
    }
    try {
      await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/annotations`, {
        method: "POST",
        body: JSON.stringify({ kind, page_number: anchorPage, selected_text: kind === "highlight" ? selection : "", note_text: "" }),
      });
      if (window.getSelection) window.getSelection().removeAllRanges();
      showToast(`${kind[0].toUpperCase()}${kind.slice(1)} saved.`, "success");
      await loadAnnotations();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function startQuiz() {
    if (!state.book) return;
    const panel = document.getElementById("reader-quiz-panel");
    const body = document.getElementById("reader-quiz-body");
    try {
      const data = await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/quiz`);
      state.quiz = data.quiz;
      clearNode(body);
      const form = el("form", { id: "reader-quiz-form", className: "reader-quiz-form" });
      state.quiz.questions.forEach((question, index) => {
        const options = question.options.map((option) => el("label", { className: "quiz-option" }, [
          el("input", { type: "radio", name: `q-${index}`, value: option, required: true }),
          el("span", null, option),
        ]));
        form.appendChild(el("fieldset", { className: "quiz-question" }, [
          el("legend", null, `${index + 1}. ${question.prompt}`),
          el("div", { className: "quiz-options" }, options),
        ]));
      });
      form.appendChild(el("button", { type: "submit", className: "btn btn-primary" }, "Submit answers"));
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const answers = state.quiz.questions.map((_, index) => form.querySelector(`input[name="q-${index}"]:checked`)?.value || "");
        if (answers.some((answer) => !answer)) {
          showToast("Answer every question before submitting.", "warning");
          return;
        }
        try {
          const resultData = await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/quiz/${state.quiz.quiz_id}/submit`, {
            method: "POST", body: JSON.stringify({ answers }),
          });
          const result = resultData.result;
          clearNode(body);
          body.appendChild(el("div", { className: "quiz-result" }, [
            el("h3", null, `${result.score} / ${result.total_questions} correct`),
            el("p", null, `Your score: ${result.percentage}%`),
            ...result.results.map((item, i) => el("div", { className: item.is_correct ? "quiz-review correct" : "quiz-review incorrect" }, [
              el("strong", null, `${i + 1}. ${item.is_correct ? "Correct" : "Review this answer"}`),
              el("p", null, item.question),
              el("small", null, `Correct answer: ${item.correct_answer} · Book page ${item.page}`),
            ])),
          ]));
        } catch (err) { showToast(err.message, "error"); }
      });
      body.appendChild(form);
      panel.classList.remove("hidden");
      panel.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  /* ================================================================
     STUDENT READING HUB VIEWS (History, Bookmarks, Highlights, Notes, Streak, Tests)
     ================================================================ */

  async function loadReadingHistoryView() {
    const listEl = document.getElementById("stu-reading-history-list");
    const emptyEl = document.getElementById("stu-reading-history-empty");
    if (!listEl || !emptyEl) return;
    clearNode(listEl);
    try {
      const data = await apiRequest("/api/student/reading/history");
      const items = data.history || [];
      emptyEl.classList.toggle("hidden", items.length > 0);
      items.forEach((item) => {
        const pct = Number(item.progress_pct || 0);
        listEl.appendChild(
          el("article", { className: "hub-card" }, [
            el("div", { className: "hub-card-top" }, [
              el("h3", null, item.book_title),
              el("span", { className: "badge badge-indigo mono" }, item.book_id),
            ]),
            el("p", { className: "cell-sub" }, `by ${item.author || "Unknown"} · ${item.device_label || "Web"}`),
            el("div", { className: "reading-card-progress" }, [
              el("div", { className: "reader-progress-track" }, el("span", { style: `width:${pct}%` })),
              el("small", null, `${pct}% · Page ${item.last_page} of ${item.total_pages}`),
            ]),
            item.can_open
              ? el("button", {
                  type: "button",
                  className: "btn btn-sm btn-primary",
                  onClick: () => openBookById(item.book_id, item.last_page),
                }, "Resume Reading")
              : el("span", { className: "badge badge-neutral" }, "Loan returned"),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadHubAnnotationsView(kind, listId, emptyId) {
    const listEl = document.getElementById(listId);
    const emptyEl = document.getElementById(emptyId);
    if (!listEl || !emptyEl) return;
    clearNode(listEl);
    try {
      const data = await apiRequest(`/api/student/reading/annotations?kind=${encodeURIComponent(kind)}`);
      const items = data.annotations || [];
      emptyEl.classList.toggle("hidden", items.length > 0);
      items.forEach((item) => {
        listEl.appendChild(
          el("div", { className: "annotation-item" }, [
            el("div", { className: "annotation-header-row" }, [
              el("div", null, [
                el("strong", null, item.book_title),
                el("span", { className: "cell-sub mono", style: "margin-left: 8px;" }, `Page ${item.page_number} · ${item.book_id}`),
              ]),
              el("div", { className: "row-actions" }, [
                item.can_open
                  ? el("button", {
                      type: "button",
                      className: "btn btn-xs btn-primary",
                      onClick: () => openBookById(item.book_id, item.page_number),
                    }, "Open Page")
                  : el("span", { className: "badge badge-neutral" }, "Loan closed"),
                item.can_open
                  ? el("button", {
                      type: "button",
                      className: "btn btn-xs btn-danger",
                      onClick: async () => {
                        try {
                          await apiRequest(`/api/student/reading/${encodeURIComponent(item.book_id)}/annotations/${item.id}`, {
                            method: "DELETE",
                          });
                          showToast("Deleted.", "info");
                          loadHubAnnotationsView(kind, listId, emptyId);
                        } catch (err) {
                          showToast(err.message, "error");
                        }
                      },
                    }, "Delete")
                  : null,
              ]),
            ]),
            item.selected_text ? el("blockquote", null, item.selected_text) : null,
            item.note_text ? el("p", null, item.note_text) : null,
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadStreakView() {
    const tbody = document.getElementById("stu-streak-sessions-body");
    const emptyEl = document.getElementById("stu-streak-sessions-empty");
    if (!tbody || !emptyEl) return;
    clearNode(tbody);
    try {
      const data = await apiRequest("/api/student/reading/history");
      setText("streak-kpi-days", `${data.reading_streak || 0}d`);
      setText("streak-kpi-total-days", String(data.reading_days || 0));
      setText("streak-kpi-completed", String(data.completed_books || 0));
      const sessions = data.sessions || [];
      setText("streak-kpi-sessions", String(sessions.length));
      emptyEl.classList.toggle("hidden", sessions.length > 0);
      sessions.forEach((s) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono" }, s.session_date),
            el("td", { className: "mono" }, String(s.books_touched || 1)),
            el("td", { className: "mono" }, `Page ${s.max_page || 1}`),
            el("td", { className: "mono" }, String(s.total_minutes || 1)),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadRevisionTestsView() {
    const eligEl = document.getElementById("stu-quiz-eligible-list");
    const eligEmpty = document.getElementById("stu-quiz-eligible-empty");
    const tbody = document.getElementById("stu-quiz-attempts-body");
    const attEmpty = document.getElementById("stu-quiz-attempts-empty");
    if (!eligEl || !tbody) return;
    clearNode(eligEl);
    clearNode(tbody);
    try {
      const data = await apiRequest("/api/student/reading/quizzes");
      const eligible = data.eligible_books || [];
      const attempts = data.attempts || [];
      eligEmpty.classList.toggle("hidden", eligible.length > 0);
      attEmpty.classList.toggle("hidden", attempts.length > 0);

      eligible.forEach((b) => {
        eligEl.appendChild(
          el("article", { className: "hub-card" }, [
            el("div", { className: "hub-card-top" }, [
              el("h3", null, b.book_title),
              el("span", { className: "badge badge-emerald" }, "100% Read"),
            ]),
            el("p", { className: "cell-sub" }, `by ${b.book_author || "Unknown"} · ${b.book_id}`),
            el("button", {
              type: "button",
              className: "btn btn-sm btn-primary",
              onClick: () => openBookById(b.book_id, 1, true),
            }, "Take Revision Test"),
          ])
        );
      });

      attempts.forEach((a) => {
        tbody.appendChild(
          el("tr", null, [
            el("td", { className: "mono" }, a.attempt_id),
            el("td", null, [el("div", { className: "cell-main" }, a.book_title), el("div", { className: "cell-sub mono" }, a.book_id)]),
            el("td", { className: "mono" }, `${a.score} / ${a.total_questions}`),
            el("td", null, el("span", { className: a.percentage >= 60 ? "badge badge-emerald" : "badge badge-amber" }, `${a.percentage}%`)),
            el("td", { className: "mono cell-sub" }, String(a.completed_at || "").slice(0, 10)),
          ])
        );
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadAdminDigitalBooks() {
    try {
      const data = await apiRequest("/api/admin/digital-books");
      const select = document.getElementById("digital-book-select");
      const body = document.getElementById("digital-book-list-body");
      const current = select.value;
      clearNode(select);
      select.appendChild(el("option", { value: "" }, "Select a book…"));
      clearNode(body);
      (data.books || []).forEach((book) => {
        select.appendChild(el("option", { value: book.book_id }, `${book.title} — ${book.book_id}`));
        body.appendChild(el("tr", null, [
          el("td", null, [el("strong", null, book.title), el("div", { className: "cell-sub mono" }, book.book_id)]),
          el("td", null, book.author),
          el("td", null, book.original_filename || "Not uploaded"),
          el("td", null, book.file_format ? book.file_format.toUpperCase() : "—"),
          el("td", null, book.uploaded_at || "—"),
        ]));
      });
      if (current) select.value = current;
    } catch (err) { showToast(err.message, "error"); }
  }

  async function turnPage(delta) {
    if (!state.book) return;
    const step = visiblePageCount();
    const next = delta > 0
      ? Math.min(state.totalPages, state.page + step)
      : Math.max(1, state.page - step);
    if (next === state.page) return;
    state.page = next;
    await renderSpread();
  }

  function initEvents() {
    document.getElementById("reader-back-btn")?.addEventListener("click", closeReader);
    document.getElementById("reader-prev-btn")?.addEventListener("click", () => turnPage(-1));
    document.getElementById("reader-next-btn")?.addEventListener("click", () => turnPage(1));
    document.getElementById("reader-font-down")?.addEventListener("click", () => {
      state.fontSize = Math.max(13, state.fontSize - 1);
      setText("reader-font-label", `${state.fontSize}px`);
      renderSpread();
      persistPreferences();
    });
    document.getElementById("reader-font-up")?.addEventListener("click", () => {
      state.fontSize = Math.min(28, state.fontSize + 1);
      setText("reader-font-label", `${state.fontSize}px`);
      renderSpread();
      persistPreferences();
    });
    document.getElementById("reader-line-height")?.addEventListener("change", (e) => {
      state.lineHeight = Number(e.target.value || 1.8);
      renderSpread();
      persistPreferences();
    });
    document.getElementById("reader-theme-select")?.addEventListener("change", (e) => {
      state.readerTheme = e.target.value || "paper";
      document.getElementById("reader-workspace")?.setAttribute("data-reader-theme", state.readerTheme);
      persistPreferences();
    });
    document.getElementById("reader-layout-select")?.addEventListener("change", (e) => {
      state.spreadMode = e.target.value || "auto";
      renderSpread();
      persistPreferences();
    });
    document.getElementById("reader-fullscreen-btn")?.addEventListener("click", () => {
      state.isFullscreen = !state.isFullscreen;
      const ws = document.getElementById("reader-workspace");
      if (ws) ws.classList.toggle("reader-fullscreen", state.isFullscreen);
      setText("reader-fullscreen-btn", state.isFullscreen ? "Exit Full Screen" : "Full Screen");
    });

    document.getElementById("reader-highlight-btn")?.addEventListener("click", () => addAnnotation("highlight"));
    document.getElementById("reader-note-btn")?.addEventListener("click", () => addAnnotation("note"));
    document.getElementById("reader-bookmark-btn")?.addEventListener("click", () => addAnnotation("bookmark"));
    document.getElementById("reader-quiz-btn")?.addEventListener("click", startQuiz);

    document.getElementById("reader-note-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.book) return;
      const pageNum = Math.max(1, Number(document.getElementById("reader-note-page").value || state.page));
      const noteText = document.getElementById("reader-note-input").value.trim();
      if (!noteText) {
        showToast("Write a note before saving.", "warning");
        return;
      }
      const btn = document.getElementById("reader-note-save-btn");
      btn.disabled = true;
      try {
        await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/annotations`, {
          method: "POST",
          body: JSON.stringify({ kind: "note", page_number: pageNum, selected_text: "", note_text: noteText }),
        });
        closeModal("reader-note-modal");
        showToast("Note saved.", "success");
        await loadAnnotations();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    const openBookEl = document.getElementById("open-book");
    if (openBookEl) {
      openBookEl.addEventListener("touchstart", (e) => {
        if (e.touches && e.touches.length === 1) {
          state.touchStartX = e.touches[0].clientX;
          state.touchStartY = e.touches[0].clientY;
        }
      }, { passive: true });
      openBookEl.addEventListener("touchend", (e) => {
        if (!e.changedTouches || e.changedTouches.length !== 1) return;
        const selected = window.getSelection ? String(window.getSelection().toString()).trim() : "";
        if (selected) return;
        const dx = e.changedTouches[0].clientX - state.touchStartX;
        const dy = e.changedTouches[0].clientY - state.touchStartY;
        if (Math.abs(dx) > 58 && Math.abs(dx) > Math.abs(dy) * 1.5) {
          if (dx < 0 && state.page + visiblePageCount() <= state.totalPages) turnPage(1);
          else if (dx > 0 && state.page > 1) turnPage(-1);
        }
      }, { passive: true });
    }

    document.addEventListener("keydown", async (event) => {
      if (!state.book || document.getElementById("reader-workspace")?.classList.contains("hidden")) return;
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      if (target && (target.isContentEditable || /INPUT|TEXTAREA|SELECT/.test(target.tagName))) return;
      if (event.key === "ArrowRight" && state.page + visiblePageCount() <= state.totalPages) {
        event.preventDefault();
        await turnPage(1);
      } else if (event.key === "ArrowLeft" && state.page > 1) {
        event.preventDefault();
        await turnPage(-1);
      }
    });

    window.addEventListener("resize", () => {
      if (state.book && !document.getElementById("reader-workspace")?.classList.contains("hidden")) renderSpread();
    });

    document.getElementById("digital-book-upload-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const bookId = document.getElementById("digital-book-select").value;
      const file = document.getElementById("digital-book-file").files[0];
      if (!bookId || !file) { showToast("Select a catalogue book and a digital file.", "warning"); return; }
      const form = new FormData();
      form.append("file", file);
      const button = document.getElementById("digital-book-upload-btn");
      button.disabled = true;
      try {
        const result = await apiRequest(`/api/admin/digital-books/${encodeURIComponent(bookId)}`, { method: "POST", body: form });
        showToast(`Uploaded ${result.digital_book.filename} · ${result.digital_book.pages} reading pages.`, "success");
        event.target.reset();
        await loadAdminDigitalBooks();
      } catch (err) { showToast(err.message, "error"); }
      finally { button.disabled = false; }
    });
  }

  document.addEventListener("DOMContentLoaded", initEvents);
  window.ReaderModule = {
    onNavigate(view) {
      if (view === "student-reading") loadStudentReading();
      if (view === "student-reading-history") loadReadingHistoryView();
      if (view === "student-bookmarks") loadHubAnnotationsView("bookmark", "stu-bookmarks-list", "stu-bookmarks-empty");
      if (view === "student-highlights") loadHubAnnotationsView("highlight", "stu-highlights-list", "stu-highlights-empty");
      if (view === "student-notes") loadHubAnnotationsView("note", "stu-notes-list", "stu-notes-empty");
      if (view === "student-streak") loadStreakView();
      if (view === "student-revision-tests") loadRevisionTestsView();
      if (view === "admin-digital-books") loadAdminDigitalBooks();
    },
  };
})();
