# LibraCore 2.1 Reading & Accountability Upgrade

## What changed

- Student registration now generates a permanent `STU-YYYY-NNNN` ID when the signup form is used. Existing Student IDs are retained.
- Circulation transactions store the borrower name/Student ID and snapshot the issuing and returning staff member's name and staff code.
- The Admin/Cashier transaction ledger shows borrower, issuing staff, returning staff, and lost-book audit details. Search also matches staff names and codes.
- Admin/Cashier can mark an active issue as lost. The transaction remains linked to its borrower; the lost physical copy is removed from catalogue stock. If it is found later, use **Return / Found** to restore the stock count.
- Admin has a **Digital Book Content** page to upload authorized PDF, EPUB, TXT, or Markdown files (30 MB maximum).
- Students have a **My Reading** page for currently issued books with a two-page reader, last-page resume, font sizing, saved highlights, notes, bookmarks, daily streaks, and a revision test after completion.
- Digital reading endpoints enforce that the student has an active, non-lost issue for the requested title.

## Upgrade an existing local installation

1. Stop the running server with `Ctrl+C`.
2. Extract the upgrade ZIP over the existing project source folder and allow source files to be replaced.
3. **Do not delete** `backend/data/libracore.db`, `backend/data/.secret_key`, or `backend/data/ebooks/`. These contain your local users, history, session-signing secret, and uploaded digital editions. They are intentionally excluded from the distributable ZIP.
4. Activate your existing virtual environment and install the added dependency:

   ```powershell
   python -m pip install -r requirements.txt
   python -m backend.cli init-db
   python backend/app.py
   ```

`init-db` performs additive schema updates; it does not reset users, books, or transactions. Do not run CSV migration again unless you are intentionally importing legacy CSV data into an empty database.

## Digital book workflow

1. Admin opens **Digital Book Content**.
2. Select the matching catalogue record and upload its authorized digital edition.
3. A student must have an active physical issue for that title to open it in **My Reading**.
4. Reading position, annotations, and streak activity are saved per student and book.
5. The revision test unlocks after 100% reading progress.

The current quiz generator produces deterministic cloze/keyword questions from extracted text. It is a useful first revision check, not a semantic AI tutor. PDF text must be selectable; scanned image-only PDFs require OCR first. Full copyrighted book content is not bundled with LibraCore. Only upload files the library is licensed or authorized to store and distribute.
