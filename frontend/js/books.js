/* Book Catalog CRUD, Search, Validation, and Modals */
(function () {
  "use strict";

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
    checkHealth,
    navigateTo,
  } = window.LMS;

  const ISBN_REGEX = /^(\d{9}[\dX]|\d{13})$/;
  let catalogBooks = [];

  function normalizeIsbn(raw) {
    return String(raw || "").replace(/[\s-]+/g, "").toUpperCase();
  }

  function validateBookPayload(data, isUpdate = false) {
    const errors = {};
    const currentYear = new Date().getFullYear();

    if (!data.title || !data.title.trim()) {
      errors.title = "Title is required.";
    } else if (data.title.trim().length > 200) {
      errors.title = "Title must be 200 characters or fewer.";
    }

    if (!data.author || !data.author.trim()) {
      errors.author = "Author is required.";
    } else if (data.author.trim().length > 150) {
      errors.author = "Author must be 150 characters or fewer.";
    }

    const normIsbn = normalizeIsbn(data.isbn);
    if (!data.isbn || !data.isbn.trim()) {
      errors.isbn = "ISBN is required.";
    } else if (!ISBN_REGEX.test(normIsbn)) {
      errors.isbn = "Enter a valid 10 or 13 digit ISBN (hyphens allowed).";
    }

    if (!data.category || !data.category.trim()) {
      errors.category = "Category is required.";
    }

    if (!data.publisher || !data.publisher.trim()) {
      errors.publisher = "Publisher is required.";
    }

    const rawYear = String(data.publication_year ?? "").trim();
    const year = Number(rawYear);
    if (!rawYear || !Number.isInteger(year) || year < 1450 || year > currentYear + 1) {
      errors.publication_year = `Enter a valid year between 1450 and ${currentYear + 1}.`;
    }

    const rawCopies = String(data.total_copies ?? "").trim();
    const copies = Number(rawCopies);
    if (!rawCopies || !Number.isInteger(copies) || copies < (isUpdate ? 0 : 1)) {
      errors.total_copies = isUpdate
        ? "Total copies must be 0 or greater."
        : "Total copies must be at least 1.";
    }

    return errors;
  }

  function readFormValues(form) {
    const fd = new FormData(form);
    return {
      title: String(fd.get("title") || "").trim(),
      author: String(fd.get("author") || "").trim(),
      isbn: String(fd.get("isbn") || "").trim(),
      category: String(fd.get("category") || "").trim(),
      publisher: String(fd.get("publisher") || "").trim(),
      publication_year: fd.get("publication_year"),
      total_copies: fd.get("total_copies"),
    };
  }

  function populateCategoryFilter(books) {
    const select = document.getElementById("books-category-filter");
    const prev = select.value || "all";
    const categories = Array.from(new Set(books.map((b) => b.category).filter(Boolean))).sort();

    clearNode(select);
    select.appendChild(el("option", { value: "all" }, "All Categories"));
    categories.forEach((cat) => {
      select.appendChild(el("option", { value: cat }, cat));
    });

    if (categories.includes(prev) || prev === "all") {
      select.value = prev;
    }
  }

  function renderBooksTable(books) {
    const tbody = document.getElementById("books-table-body");
    const emptyEl = document.getElementById("books-empty-state");
    const countLabel = document.getElementById("books-count-label");

    clearNode(tbody);
    countLabel.textContent = `Showing ${books.length} book${books.length === 1 ? "" : "s"}`;
    emptyEl.classList.toggle("hidden", books.length > 0);

    books.forEach((book) => {
      const pct = book.total_copies > 0 ? Math.round((book.available_copies / book.total_copies) * 100) : 0;
      const fillClass = book.available_copies === 0 ? "rose" : book.available_copies <= 2 ? "amber" : "emerald";

      const issueBtn = el(
        "button",
        {
          type: "button",
          className: "btn btn-xs btn-secondary",
          disabled: book.available_copies === 0 ? "disabled" : null,
          title: book.available_copies === 0 ? "Out of stock" : "Issue this book",
          onClick: () => {
            navigateTo("issue-book");
            if (window.TransactionsModule) {
              window.TransactionsModule.loadIssueView(book.book_id);
            }
          },
        },
        "Issue"
      );

      const isAdmin = window.LMS.currentUser?.role === "admin";
      const actionNodes = [issueBtn];

      if (isAdmin) {
        const editBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-xs btn-secondary",
            onClick: () => openEditModal(book),
          },
          "Edit"
        );

        const deleteBtn = el(
          "button",
          {
            type: "button",
            className: "btn btn-xs btn-danger",
            onClick: () => requestDeleteBook(book),
          },
          "Delete"
        );
        actionNodes.push(editBtn, deleteBtn);
      }

      tbody.appendChild(
        el("tr", null, [
          el("td", null, el("span", { className: "badge badge-indigo mono" }, book.book_id)),
          el("td", null, [
            el("div", { className: "cell-main" }, book.title),
            el("div", { className: "cell-sub" }, book.author),
          ]),
          el("td", { className: "mono" }, book.isbn),
          el("td", null, el("span", { className: "badge badge-neutral" }, book.category)),
          el("td", null, [
            el("div", { className: "cell-main" }, book.publisher),
            el("div", { className: "cell-sub mono" }, String(book.publication_year)),
          ]),
          el("td", null, [
            el("div", { className: "stock-meter" }, [
              el("span", { className: "mono" }, `${book.available_copies} / ${book.total_copies} avail`),
              el(
                "div",
                { className: "progress-track" },
                el("div", { className: `progress-fill ${fillClass}`, style: `width: ${pct}%` })
              ),
            ]),
          ]),
          el("td", { className: "text-right" }, el("div", { className: "row-actions" }, actionNodes)),
        ])
      );
    });
  }

  async function load() {
    const isAdmin = window.LMS.currentUser?.role === "admin";
    const addModalBtn = document.getElementById("books-modal-add-btn");
    const emptyAddBtn = document.getElementById("books-empty-add-btn");
    if (addModalBtn) addModalBtn.classList.toggle("hidden", !isAdmin);
    if (emptyAddBtn) emptyAddBtn.classList.toggle("hidden", !isAdmin);

    const loadingBar = document.getElementById("books-loading");
    loadingBar.classList.remove("hidden");

    const query = document.getElementById("books-search-input").value.trim();
    const field = document.getElementById("books-search-field").value;
    const category = document.getElementById("books-category-filter").value;
    const availability = document.getElementById("books-availability-filter").value;
    const sort = document.getElementById("books-sort-select").value;

    try {
      let data;
      if (query) {
        const params = new URLSearchParams({
          q: query,
          field,
          category,
          availability,
        });
        data = await apiRequest(`/api/books/search?${params.toString()}`);
      } else {
        const params = new URLSearchParams({ category, availability, sort });
        data = await apiRequest(`/api/books?${params.toString()}`);
      }

      const books = data.books || [];
      if (!query && category === "all" && availability === "all") {
        catalogBooks = books;
        populateCategoryFilter(catalogBooks);
      } else if (catalogBooks.length === 0) {
        const allRes = await apiRequest("/api/books");
        catalogBooks = allRes.books || [];
        populateCategoryFilter(catalogBooks);
      }

      // Apply client sort when using search endpoint
      if (query) {
        books.sort((a, b) => {
          if (sort === "title") return a.title.localeCompare(b.title);
          if (sort === "author") return a.author.localeCompare(b.author);
          if (sort === "year_desc") return b.publication_year - a.publication_year;
          if (sort === "available_desc") return b.available_copies - a.available_copies;
          return a.book_id.localeCompare(b.book_id);
        });
      }

      renderBooksTable(books);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      loadingBar.classList.add("hidden");
    }
  }

  function openAddModal() {
    const form = document.getElementById("modal-book-form");
    form.reset();
    clearFormErrors(form);
    document.getElementById("modal-book-id").value = "";
    document.getElementById("book-modal-title").textContent = "Add New Book";
    document.getElementById("modal-book-submit").textContent = "Add Book";
    document.getElementById("modal-copies").min = "1";
    document.getElementById("modal-copies").value = "1";
    openModal("book-modal");
  }

  function openEditModal(book) {
    const form = document.getElementById("modal-book-form");
    clearFormErrors(form);
    document.getElementById("modal-book-id").value = book.book_id;
    document.getElementById("book-modal-title").textContent = `Edit Book (${book.book_id})`;
    document.getElementById("modal-book-submit").textContent = "Save Changes";

    document.getElementById("modal-title").value = book.title;
    document.getElementById("modal-author").value = book.author;
    document.getElementById("modal-isbn").value = book.isbn;
    document.getElementById("modal-category").value = book.category;
    document.getElementById("modal-publisher").value = book.publisher;
    document.getElementById("modal-year").value = book.publication_year;
    document.getElementById("modal-copies").min = "0";
    document.getElementById("modal-copies").value = book.total_copies;
    openModal("book-modal");
  }

  function requestDeleteBook(book) {
    confirmDialog({
      title: `Delete ${book.book_id}?`,
      message: `Are you sure you want to delete "${book.title}" by ${book.author}? Books with active issued copies cannot be deleted.`,
      confirmLabel: "Delete Book",
      onConfirm: async () => {
        try {
          await apiRequest(`/api/books/${encodeURIComponent(book.book_id)}`, { method: "DELETE" });
          showToast(`Deleted "${book.title}" (${book.book_id}).`, "success");
          await checkHealth();
          await load();
        } catch (err) {
          showToast(err.message, "error");
        }
      },
    });
  }

  function updateAddBookPreview() {
    const title = document.getElementById("add-title").value.trim() || "Untitled Book";
    const author = document.getElementById("add-author").value.trim() || "Author Name";
    const isbn = document.getElementById("add-isbn").value.trim() || "—";
    const category = document.getElementById("add-category").value.trim() || "Category";
    const publisher = document.getElementById("add-publisher").value.trim() || "—";
    const year = document.getElementById("add-year").value.trim() || "—";
    const copies = parseInt(document.getElementById("add-copies").value || "1", 10);
    const validCopies = Number.isInteger(copies) && copies > 0 ? copies : 0;

    document.getElementById("preview-title").textContent = title;
    document.getElementById("preview-author").textContent = `by ${author}`;
    document.getElementById("preview-isbn").textContent = isbn;
    document.getElementById("preview-category").textContent = category;
    document.getElementById("preview-publisher").textContent = publisher;
    document.getElementById("preview-year").textContent = year;
    document.getElementById("preview-copies").textContent = `${validCopies} available / ${validCopies} total`;
  }

  function initEvents() {
    const maxYear = String(new Date().getFullYear() + 1);
    document.getElementById("add-year").max = maxYear;
    document.getElementById("modal-year").max = maxYear;

    const searchInput = document.getElementById("books-search-input");
    let searchTimer = null;
    searchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(load, 220);
    });

    ["books-search-field", "books-category-filter", "books-availability-filter", "books-sort-select"].forEach((id) => {
      document.getElementById(id).addEventListener("change", load);
    });

    document.getElementById("books-clear-filters-btn").addEventListener("click", () => {
      document.getElementById("books-search-input").value = "";
      document.getElementById("global-search-input").value = "";
      document.getElementById("books-search-field").value = "all";
      document.getElementById("books-category-filter").value = "all";
      document.getElementById("books-availability-filter").value = "all";
      document.getElementById("books-sort-select").value = "book_id";
      load();
    });

    document.getElementById("books-modal-add-btn").addEventListener("click", openAddModal);
    document.getElementById("books-empty-add-btn").addEventListener("click", openAddModal);
    document.getElementById("books-scan-btn")?.addEventListener("click", () => {
      window.LMS.openScanner((code) => {
        searchInput.value = code;
        document.getElementById("books-search-field").value = "all";
        load();
      });
    });

    // Dedicated Add Book page form
    const addForm = document.getElementById("add-book-form");
    addForm.addEventListener("input", updateAddBookPreview);
    addForm.addEventListener("reset", () => {
      clearFormErrors(addForm);
      setTimeout(updateAddBookPreview, 0);
    });

    addForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors(addForm);
      const payload = readFormValues(addForm);
      const clientErrors = validateBookPayload(payload, false);
      if (Object.keys(clientErrors).length > 0) {
        applyFormErrors(addForm, clientErrors);
        showToast(Object.values(clientErrors)[0], "error");
        return;
      }

      const submitBtn = document.getElementById("add-book-submit-btn");
      submitBtn.disabled = true;
      try {
        const res = await apiRequest("/api/books", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showToast(`Book added (${res.book.book_id}: ${res.book.title}).`, "success");
        addForm.reset();
        updateAddBookPreview();
        await checkHealth();
      } catch (err) {
        if (err.errors) applyFormErrors(addForm, err.errors);
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Modal Add/Edit Book form
    const modalForm = document.getElementById("modal-book-form");
    modalForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFormErrors(modalForm);

      const bookId = document.getElementById("modal-book-id").value.trim();
      const isUpdate = Boolean(bookId);
      const payload = readFormValues(modalForm);
      const clientErrors = validateBookPayload(payload, isUpdate);

      if (Object.keys(clientErrors).length > 0) {
        applyFormErrors(modalForm, clientErrors);
        showToast(Object.values(clientErrors)[0], "error");
        return;
      }

      const submitBtn = document.getElementById("modal-book-submit");
      submitBtn.disabled = true;
      try {
        const endpoint = isUpdate ? `/api/books/${encodeURIComponent(bookId)}` : "/api/books";
        const method = isUpdate ? "PUT" : "POST";
        const res = await apiRequest(endpoint, {
          method,
          body: JSON.stringify(payload),
        });
        closeModal("book-modal");
        showToast(
          isUpdate
            ? `Updated ${res.book.book_id}: ${res.book.title}.`
            : `Book added (${res.book.book_id}: ${res.book.title}).`,
          "success"
        );
        await checkHealth();
        if (window.LMS.activeView === "books") await load();
        if (window.LMS.activeView === "admin-dashboard" && window.DashboardModule) await window.DashboardModule.load();
        if (window.LMS.activeView === "cashier-dashboard" && window.PortalsModule) await window.PortalsModule.onNavigate("cashier-dashboard");
      } catch (err) {
        if (err.errors) applyFormErrors(modalForm, err.errors);
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  document.addEventListener("DOMContentLoaded", initEvents);

  window.BooksModule = {
    load,
    openAddModal,
    openEditModal,
  };
})();
