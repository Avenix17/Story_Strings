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

## One-time setup

1. Install [Python 3.10 or newer](https://www.python.org/downloads/) (keep the default options).
2. Open PowerShell and run:
   ```
   git clone https://github.com/Avenix17/Story_Strings.git
   cd Story_Strings
   pip install -r requirements.txt
   ```

If `python` is not recognized, use `py` instead.

## Open the web app

1. In the project folder, run:
   ```
   python -m server.app
   ```
2. Open http://127.0.0.1:5000/ in your browser.
3. Click **Need an account? Register**, enter an email and password (8 or more characters), and click **Create account**.

## Open the desktop app

1. Start the server (step 1 of **Open the web app**) and leave it running.
2. Open a second PowerShell window in the project folder and run:
   ```
   python main.py
   ```
3. Log in with the same email and password.

## Open on a different computer

### Host computer (the one running the server)

1. Run `ipconfig` and note the **IPv4 Address**, for example `192.168.1.20`.
2. In the project folder, run:
   ```
   $env:STORYSTRINGS_HOST = "0.0.0.0"
   python -m server.app
   ```
3. If Windows asks about the firewall, choose **Private networks** and click **Allow access**.

### Web app on the other computer

1. Open `http://192.168.1.20:5000/` in a browser (use the host's address).
2. Log in.

### Desktop app on the other computer

1. Do the **One-time setup**.
2. In the project folder, run (use the host's address):
   ```
   $env:STORYSTRINGS_SERVER = "http://192.168.1.20:5000"
   python main.py
   ```
3. Log in.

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
