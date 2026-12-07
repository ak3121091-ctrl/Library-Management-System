/* LibraCore digital reading workspace: reader, notes, bookmarks, streaks and revision tests. */
(() => {
  const { apiRequest, el, clearNode, showToast } = window.LMS;
  const state = { book: null, page: 1, totalPages: 1, fontSize: 17, quiz: null, leftText: "", rightText: "" };

  function setText(id, value) {
    const node = document.getElementById(id);
    if (node) node.textContent = value == null ? "" : String(value);
  }

  async function loadStudentReading() {
    const grid = document.getElementById("reading-book-grid");
    const empty = document.getElementById("reading-books-empty");
    if (!grid || !empty) return;
    clearNode(grid);
    try {
      const data = await apiRequest("/api/student/reading/books");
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
            el("span", { className: "badge badge-neutral mono" }, book.book_id),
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

  async function openReader(book) {
    state.book = book;
    state.page = Math.max(1, Number(book.last_page || 1));
    state.totalPages = Math.max(1, Number(book.total_pages || book.page_count || 1));
    state.quiz = null;
    document.getElementById("reading-book-grid").classList.add("hidden");
    document.getElementById("reading-books-empty").classList.add("hidden");
    document.getElementById("reader-workspace").classList.remove("hidden");
    setText("reader-title", book.title);
    setText("reader-author", `by ${book.author || "Unknown author"} · Issue ${book.issue_id}`);
    document.getElementById("reader-quiz-panel").classList.add("hidden");
    await renderSpread();
  }

  function closeReader() {
    document.getElementById("reader-workspace").classList.add("hidden");
    document.getElementById("reading-book-grid").classList.remove("hidden");
    loadStudentReading();
  }

  async function getPage(page) {
    if (page < 1 || page > state.totalPages) return null;
    return apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/page?page=${page}`);
  }

  function visiblePageCount() {
    return window.innerWidth <= 760 ? 1 : 2;
  }

  async function savePosition() {
    if (!state.book) return;
    const lastVisible = Math.min(state.totalPages, state.page + visiblePageCount() - 1);
    const data = await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/progress`, {
      method: "POST",
      body: JSON.stringify({ page: lastVisible, total_pages: state.totalPages }),
    });
    const pct = Number(data.progress.progress_pct || 0);
    setText("reader-progress-label", `${pct}% complete`);
    document.getElementById("reader-progress-fill").style.width = `${pct}%`;
    const quizBtn = document.getElementById("reader-quiz-btn");
    quizBtn.disabled = pct < 100;
    quizBtn.textContent = pct >= 100 ? "Take revision test" : "Revision test (finish book first)";
  }

  async function renderSpread() {
    if (!state.book) return;
    try {
      const left = await getPage(state.page);
      state.totalPages = left.total_pages;
      const right = visiblePageCount() > 1 && state.page < state.totalPages ? await getPage(state.page + 1) : null;
      setText("reader-title", left.title);
      setText("reader-left-number", String(left.page));
      state.leftText = left.text;
      state.rightText = right ? right.text : "End of book";
      setText("reader-left-content", left.text);
      const leftContent = document.getElementById("reader-left-content");
      leftContent.style.fontSize = `${state.fontSize}px`;
      if (right) {
        setText("reader-right-number", String(right.page));
        setText("reader-right-content", right.text);
      } else {
        setText("reader-right-number", "");
        setText("reader-right-content", "End of book");
      }
      document.getElementById("reader-right-content").style.fontSize = `${state.fontSize}px`;
      const lastVisible = Math.min(state.totalPages, state.page + visiblePageCount() - 1);
      setText("reader-page-label", `Pages ${state.page}–${lastVisible} of ${state.totalPages}`);
      setText("reader-position-label", `${state.page}–${lastVisible} / ${state.totalPages}`);
      document.getElementById("reader-prev-btn").disabled = state.page <= 1;
      document.getElementById("reader-next-btn").disabled = state.page + visiblePageCount() > state.totalPages;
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
          el("span", { className: "badge badge-indigo" }, `${item.kind} · page ${item.page_number}`),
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

  async function addAnnotation(kind) {
    if (!state.book) return;
    const browserSelection = window.getSelection ? window.getSelection() : null;
    const selection = browserSelection ? String(browserSelection.toString()).trim() : "";
    const anchorNode = browserSelection?.anchorNode;
    const anchorEl = anchorNode ? (anchorNode.nodeType === 1 ? anchorNode : anchorNode.parentElement) : null;
    const anchorPage = anchorEl?.closest?.(".book-page-right") && state.page < state.totalPages ? state.page + 1 : state.page;
    let note = "";
    if (kind === "note") {
      note = window.prompt("Write your reading note:", "") || "";
      if (!note.trim()) return;
    }
    if (kind === "highlight" && !selection) {
      showToast("Select some text on the open pages first, then highlight it.", "warning");
      return;
    }
    try {
      await apiRequest(`/api/student/reading/${encodeURIComponent(state.book.book_id)}/annotations`, {
        method: "POST",
        body: JSON.stringify({ kind, page_number: anchorPage, selected_text: kind === "highlight" ? selection : "", note_text: note }),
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
      panel.classList.remove("hidden");
      panel.scrollIntoView({ behavior: "smooth", block: "start" });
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

  function initEvents() {
    document.getElementById("reader-back-btn")?.addEventListener("click", closeReader);
    document.getElementById("reader-prev-btn")?.addEventListener("click", async () => { state.page = Math.max(1, state.page - visiblePageCount()); await renderSpread(); });
    document.getElementById("reader-next-btn")?.addEventListener("click", async () => { state.page = Math.min(state.totalPages, state.page + visiblePageCount()); await renderSpread(); });
    document.getElementById("reader-font-down")?.addEventListener("click", () => { state.fontSize = Math.max(13, state.fontSize - 1); renderSpread(); });
    document.getElementById("reader-font-up")?.addEventListener("click", () => { state.fontSize = Math.min(25, state.fontSize + 1); renderSpread(); });
    document.getElementById("reader-highlight-btn")?.addEventListener("click", () => addAnnotation("highlight"));
    document.getElementById("reader-note-btn")?.addEventListener("click", () => addAnnotation("note"));
    document.getElementById("reader-bookmark-btn")?.addEventListener("click", () => addAnnotation("bookmark"));
    document.getElementById("reader-quiz-btn")?.addEventListener("click", startQuiz);
    document.addEventListener("keydown", async (event) => {
      if (!state.book || document.getElementById("reader-workspace")?.classList.contains("hidden")) return;
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      if (target && (target.isContentEditable || /INPUT|TEXTAREA|SELECT/.test(target.tagName))) return;
      if (event.key === "ArrowRight") {
        if (state.page + visiblePageCount() <= state.totalPages) {
          event.preventDefault();
          state.page = Math.min(state.totalPages, state.page + visiblePageCount());
          await renderSpread();
        }
      } else if (event.key === "ArrowLeft" && state.page > 1) {
        event.preventDefault();
        state.page = Math.max(1, state.page - visiblePageCount());
        await renderSpread();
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
      if (view === "admin-digital-books") loadAdminDigitalBooks();
    },
  };
})();
