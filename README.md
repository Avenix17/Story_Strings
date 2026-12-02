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

## Before you start (one time)

1. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, keep the default options when installing (this includes tkinter, which the desktop app needs).
2. Download the project and open a terminal in its folder:
   ```
   git clone https://github.com/Avenix17/Story_Strings.git
   cd Story_Strings
   ```
3. Install the libraries the project uses:
   ```
   pip install -r requirements.txt
   ```

## Open the web app

1. In the project folder, start the server and leave that terminal open:
   ```
   python -m server.app
   ```
2. Open http://127.0.0.1:5000/ in your browser.
3. Click **Need an account? Register**, enter an email and a password of at least 8 characters, then click **Create account**.
4. Type a name under **New storyboard** and click **Create**.

To stop the server, press `Ctrl + C` in its terminal.

## Open the desktop app

1. Start the server first (step 1 above) and leave it running. The desktop app also works without it, but then your storyboards are only saved on this computer and will not sync.
2. Open a **second** terminal in the project folder and run:
   ```
   python main.py
   ```
3. Register or log in. Use the same email and password as on the web app to see the same storyboards in both.

Changes you make in either app sync to the other within a few seconds. The top bar shows the sync status (for example "Synced 4:59 PM"), and **Sync now** forces a sync straight away.

If the commands above do not work, try `py` instead of `python` (for example `py main.py`).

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
