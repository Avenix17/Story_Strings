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

## How to run the web application
1. Clone the repository in a VS Code terminal and go into the folder:
   
   ```
   git clone https://github.com/Avenix17/Story_Strings.git
   cd Story_Strings
   ```
   
2. Create and activate a virtual environment (in the VS Code terminal):
   
   ```
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

4. Install the dependencies and wait for it to finish:

   ```
   python -m pip install -r requirements.txt
   ```

5.  Start the server. It stores every user's account and storyboards, and also serves the web app:

   ```
   python -m server.app
   ```

5. Open http://127.0.0.1:5000/ in a browser.
   Create an account or log in.

## How to run the desktop application
There are two ways to do this:

1. On Windows, download **StoryStrings.exe** from the [latest release](https://github.com/Avenix17/Story_Strings/releases/latest) and double-click it (no Python needed). The server from step 4 still has to be running. If Windows shows "Windows protected your PC", click **More info → Run anyway**.

##OR

1. Clone the repository in a VS Code terminal and go into the folder:
   
   ```
   git clone https://github.com/Avenix17/Story_Strings.git
   cd Story_Strings
   ```
   
2. Create and activate a virtual environment (in the VS Code terminal):
   
   ```
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

3. Install the dependencies and wait for it to finish:

   ```
   pip install -r requirements.txt
   ```

4.  Start the server and leave this terminal running. It stores every user's account and storyboards.
   
   ```
   python -m server.app
   ```

Register once, on either app, then sign in with the same email and password on the other. The two applications will sync, and your work will be saved.


## Tests

   ```
   python -m unittest discover -s tests -t .
   ```

# Preview
# Contributions
Avyrie Fellows\
Lydia Winder
