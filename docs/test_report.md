# StoryStrings Test Report

Results from December 16, 2026, on Windows 11 with Python 3.15.

## Test plan

We ran automated unit and integration tests (`unittest`, 163 tests, all passing), acceptance tests for user stories US-1 to US-3 (8 automated, 5 run by hand in the web app), and a timed check of NFR-2. We did not test NFR-1 (it needs first-time users) or NFR-3 (the local database is not AES-256 encrypted and the local server uses plain HTTP, so it is not met yet), and the web app's JavaScript has no automated tests.

## Acceptance tests

AT-01 to AT-08 are in `tests/test_acceptance.py`. AT-09 to AT-13 were run by hand in the web app against a local server.

| Test ID | Requirement | Steps / Input | Expected Result | Actual Result | Pass/Fail |
|---|---|---|---|---|---|
| AT-01 | US-1, FR-1 | Link a character to a plot point, labelled "drives" | The link is saved with its label | One link saved, label "drives" | Pass |
| AT-02 | US-1 | Add one element of each type, then export | Each element is under its own section | All four sections held their element | Pass |
| AT-03 | US-1, FR-1 (error) | Link an element to itself (desktop code) | Refused, nothing saved | Refused; no links saved | Pass |
| AT-04 | US-2, FR-2 (error) | Log out, log in with a wrong password | Login refused, no data shown | Login refused; listing storyboards also refused | Pass |
| AT-05 | US-2 | Edit a description, open the app again without saving | The edit is still there | 4 elements and the new description loaded | Pass |
| AT-06 | US-2, FR-4 | Create a backup, delete the storyboard, restore | Storyboard comes back | Restored with all 4 elements | Pass |
| AT-07 | US-3, FR-3 | Save on one desktop device, sync, log in on another | The same storyboard appears | All 4 elements appeared | Pass |
| AT-08 | US-3 (edge: empty list) | Register a second account and sync | Its storyboard list is empty | List was empty | Pass |
| AT-09 | US-3, FR-1 | Web: register, create a storyboard, add "Mara" and "The flood", connect them, reload | Saved, linked and still there | Link "survives" shown; 2 elements after reload | Pass |
| AT-10 | FR-1 (error) | Web: connect "Mara" to itself | Error message, no link | "An element cannot be linked to itself." | Pass |
| AT-11 | FR-2 (error) | Web: log in with a wrong password | Error message | "Incorrect email or password." | Pass |
| AT-12 | US-2, FR-2 | Web: log out | Account details are removed from the screen | Email, "Sync now" and "Log out" stayed on the login page | **Fail** |
| AT-13 | US-2, FR-4 | Web: look for a way to back up data | A backup option exists | No backup or export in the web app (desktop only) | **Fail** |

## Unit tests

| Test file | Test | What it checks |
|---|---|---|
| `tests/test_models.py` | `test_cannot_link_element_to_itself` | A link needs two different elements. |
| `tests/test_storyboard.py` | `test_elements_and_links_are_saved` | Elements and their links are stored and load unchanged. |
| `tests/test_storyboard.py` | `test_remove_element_removes_its_links` | Deleting an element also deletes its links. |
| `tests/test_auth.py` | `test_password_is_not_stored_in_plaintext` | Only a password hash is stored. |
| `tests/test_auth.py` | `test_wrong_password_and_unknown_user_same_error` | A failed login does not reveal whether the account exists. |
| `tests/test_sync.py` | `test_offline_edits_are_kept_and_sent_when_the_connection_returns` | Offline edits reach the server later. |
| `tests/test_export.py` | `test_backup_file_round_trip_restores_deleted_storyboard` | A backup file can restore a deleted storyboard. |
| `tests/test_export.py` | `test_pdf_with_builtin_font_contains_the_story` | The PDF export contains the story's text. |

Run all tests from the project folder:

```
python -m unittest discover -v -s tests -t .
```

Screenshot of the test run: _add here_

## NFR check (NFR-2: sync speed)

Method (SRS section 5, part 4): go offline, make 5 element edits, reconnect, and time until the desktop app reports "synced". Run with `python -m tests.nfr_sync_check`.

**Required:** 95% of runs under 10 s. **Measured:** 100% of 20 runs under 10 s (median 2.89 s, slowest 5.89 s). **Pass.**

Limits: the server ran on the same computer and the outage was simulated inside the app, so real network delay is not included. The web app was not timed.

## Defects found

Not fixed in this change.

1. Web: the account bar stays visible after logging out. `#userbar { display: flex }` in `web/style.css` overrides its `hidden` attribute.
2. Web: a board note with no description shows the word "null" (`noteCard` in `web/app.js`).
3. The list view headings read "Plots" and "Mythologys" (`web/app.js` and `ui/ui.py`).

## Traceability table

Use case for all four: Accessibility from anywhere.

| Functional Requirement | Class(es) | Component(s) | Diagram(s) | Code (file) | Test(s) |
|---|---|---|---|---|---|
| FR-1: Link connections between elements | StoryElement, ElementLink | StoryboardEditor | Class, Activity | `models/story_element.py`, `models/element_link.py`, `models/storyboard.py`, `storyboard/storyboard.py`, `web/app.js` | `tests/test_models.py`, `tests/test_storyboard.py`, `tests/test_positions.py`; AT-01, 03, 09, 10 |
| FR-2: Login required for personal data | User | AuthService | Class, Sequence | `models/user.py`, `auth/auth.py`, `auth/sessions.py`, `server/app.py` | `tests/test_auth.py`, `tests/test_sessions.py`, `tests/test_server.py`; AT-04, 11, 12 |
| FR-3: Cloud save, access from any device | SyncManager | SyncService | Sequence, Activity | `sync/sync_manager.py`, `sync/cloud_client.py`, `sync/account.py`, `data/cloud_store.py`, `data/sync_queue.py`, `server/app.py` | `tests/test_sync.py`, `tests/test_cloud_store.py`, `tests/test_server_storyboards.py`, `tests/test_account.py`; AT-07, 08; `tests/nfr_sync_check.py` |
| FR-4: Full backup and export (e.g. PDF) | Storyboard | ExportService | Class | `export/export.py`, `models/storyboard.py`, `ui/ui.py` | `tests/test_export.py`, `tests/test_ui.py`; AT-06, 13 |
