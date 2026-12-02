# Story_Strings
# Description
A storyboarding application for users to maintain characters, plot points, etc.
# User Story
As an author, I want an application that can easily organize, so I can storyboard my ideas.
# Table of Contents
Installation
Preview
Contributions
# Installation

## Running everything

1. Install the dependencies (once):

```
pip install -r requirements.txt
```

2. Start the server. It stores every user's account and storyboards, and also serves the web app:

```
python -m server.app
```

3. Use either (or both) clients with the same account:
   - **Web app:** open http://127.0.0.1:5000/ in a browser.
   - **Desktop app** (Python 3.10+; tkinter comes with the standard Windows installer):

```
python main.py
```

Register once, on either client, then sign in with the same email and password on the other.

## How sync works

- Every edit is saved on the device first (the browser, or `~/.storystrings/storystrings.db` on the desktop), so both apps keep working with no connection.
- Each change is also added to a queue that survives restarts. In the background the app sends queued changes to the server and downloads changes made on other devices. The header shows the state ("Synced 4:59 PM", "Offline - 2 changes waiting").
- While changes are waiting or there is no connection, it retries every 5 seconds, so they go out soon after the connection returns (NFR-2). Otherwise it checks every 30 seconds.
- **Conflicts:** last write wins. If two devices edit the same storyboard, the copy with the later `last_modified` is kept.
- **Deletes:** the server remembers deletions, so a device that was offline removes the storyboard too when it reconnects. An edit made after the delete brings the storyboard back.
- **Sign in:** the desktop app signs in to the server first and falls back to this device when offline. An account made offline, or before the server existed, is created in the cloud at the next online sign-in and its storyboards move with it.
- If the desktop app's server is not at `http://127.0.0.1:5000`, set `STORYSTRINGS_SERVER` to its address.
- Backups and PDF/Markdown export are in the desktop app (Create backup... / Restore backup... on the storyboard list, Export on a storyboard).

Settings (environment variables): `STORYSTRINGS_HOME` (desktop data folder), `STORYSTRINGS_SERVER` (where the desktop app finds the server), `STORYSTRINGS_SERVER_DB` (the server's database file), `PORT` (server port, default 5000). The server's endpoints are listed at the top of `server/app.py`.

For anything beyond local use, run the server behind HTTPS (NFR-3); the built-in Flask server is for development.

## Tests

```
python -m unittest discover -s tests -t .
```

# Preview
# Contributions
Avyrie Fellows
Lydia Winder
