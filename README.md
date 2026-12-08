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
   If requirements.txt doesn't install correctly:

   ```
   pip install fpdf
   ```

6.  Start the server. It stores every user's account and storyboards, and also serves the web app:

   ```
   python -m server.app
   ```

5. Open http://127.0.0.1:5000/ in a browser.
   Create an account or log in.

## How to run the desktop application
There are two ways to do this:

1. On Windows, download **StoryStrings.exe** from the [latest release](https://github.com/Avenix17/Story_Strings/releases/latest) and double-click it (no Python needed). The server from step 4 still has to be running. If Windows shows "Windows protected your PC", click **More info → Run anyway**.

## OR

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
   If requirements.txt doesn't install correctly:

   ```
   pip install fpdf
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
<img width="955" height="464" alt="image" src="https://github.com/user-attachments/assets/22660efb-d242-4125-8a19-85efd633ad06" />
<img width="956" height="473" alt="image" src="https://github.com/user-attachments/assets/a50fd7bd-c550-41e2-b4ba-ea81e1a2f2cd" />
<img width="959" height="470" alt="image" src="https://github.com/user-attachments/assets/ee5f5b56-d136-4935-b075-5857a994f7c5" />
<img width="959" height="457" alt="image" src="https://github.com/user-attachments/assets/f3b3d95d-8b97-4848-b612-47a0e1010250" />
<img width="958" height="475" alt="image" src="https://github.com/user-attachments/assets/5f494866-2fc6-49da-b5a1-35c783a2b336" />


# Contributions
Avyrie Fellows\
Lydia Winder
