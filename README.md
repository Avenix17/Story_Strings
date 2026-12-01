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

## Desktop app
Requires Python 3.10+ (tkinter is included with the standard Windows installer).

```
python main.py
```

Accounts and storyboards are stored in `~/.storystrings/storystrings.db` (set `STORYSTRINGS_HOME` to change the folder).

## Server
Install the dependencies, then start the API server (http://127.0.0.1:5000):

```
pip install -r requirements.txt
python -m server.app
```

Server accounts and sessions are stored in `~/.storystrings/server.db` (set `STORYSTRINGS_SERVER_DB` to use another file). The endpoints are listed at the top of `server/app.py`.

## Tests

```
python -m unittest discover -s tests -t .
```

# Preview
# Contributions
Avyrie Fellows
Lydia Winder
