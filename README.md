# Story_Strings
# Description
A storyboarding application for users to maintain characters, plot points, etc.
# User Story
As an author, I want an application that can easily organize, so I can storyboard my ideas.
# Table of Contents
Installation  
Preview\
Contributions
# Installation

## Running everything

1. Download the files of this repository.
2. Install the dependencies (once):

```
pip install -r requirements.txt
```

3. Start the server. It stores every user's account and storyboards, and also serves the web app:

```
python -m server.app
```

4. Use either (or both) apps with the same account:
   - **Web app:** open http://127.0.0.1:5000/ in a browser.
   - **Desktop app** (Python 3.10+; tkinter comes with the standard Windows installer):

```
python main.py
```

   Or, on Windows, download **StoryStrings.exe** from the [latest release](https://github.com/Avenix17/Story_Strings/releases/latest) and double-click it (no Python needed). The server from step 3 still has to be running. If Windows shows "Windows protected your PC", click **More info → Run anyway**.

Register once, on either app, then sign in with the same email and password on the other.

## Tests

```
python -m unittest discover -s tests -t .
```

# Preview
# Contributions
Avyrie Fellows\
Lydia Winder
