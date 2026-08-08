import html
import os
import signal
import subprocess
from pathlib import Path

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse

from projects import PROJECTS

app = FastAPI(title="H50 Control Center")

PROJECT_KEY = "materials-matcher"
PROJECT = PROJECTS[PROJECT_KEY]

PROJECT_DIR = PROJECT["directory"]
PROJECT_PYTHON = PROJECT["python"]
PID_FILE = Path(f"/tmp/{PROJECT_KEY}.pid")
LOG_FILE = Path(f"/tmp/{PROJECT_KEY}.log")

APP_URL = PROJECT["app_url"]
DOCS_URL = PROJECT["docs_url"]


def get_saved_pid() -> int | None:
    """Return the saved Materials Matcher process ID, when valid."""
    try:
        return int(PID_FILE.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def process_is_running(pid: int | None) -> bool:
    """Check whether a process currently exists."""
    if pid is None:
        return False

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def materials_matcher_is_running() -> bool:
    return process_is_running(get_saved_pid())


def start_materials_matcher() -> str:
    if materials_matcher_is_running():
        return "Materials Matcher is already running."

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    with LOG_FILE.open("a") as log:
        process = subprocess.Popen(
            [
                str(PROJECT_PYTHON),
                *PROJECT["start_command"],
            ],
            cwd=PROJECT_DIR,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    PID_FILE.write_text(str(process.pid))
    return f"Materials Matcher started. Process ID: {process.pid}"


def stop_materials_matcher() -> str:
    pid = get_saved_pid()

    if not process_is_running(pid):
        PID_FILE.unlink(missing_ok=True)
        return "Materials Matcher was not running."

    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass

    PID_FILE.unlink(missing_ok=True)
    return "Materials Matcher was stopped."


def get_git_status() -> str:
    result = subprocess.run(
        ["git", "status", "--short", "--branch"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    output = result.stdout.strip() or result.stderr.strip()
    return output or "Working tree is clean."


def page_html(message: str = "", git_output: str = "") -> str:
    running = materials_matcher_is_running()

    if running:
        status_text = "Running"
        status_class = "running"
        status_symbol = "●"
    else:
        status_text = "Stopped"
        status_class = "stopped"
        status_symbol = "●"

    safe_message = html.escape(message)
    safe_git_output = html.escape(git_output)

    message_box = ""
    if safe_message:
        message_box = f'<div class="message">{safe_message}</div>'

    git_box = ""
    if safe_git_output:
        git_box = f"""
        <div class="output">
            <h3>Git Status</h3>
            <pre>{safe_git_output}</pre>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>H50 Control Center</title>

        <style>
            body {{
                font-family: Arial, sans-serif;
                background: #f4f6f8;
                margin: 0;
                padding: 36px;
                color: #17202a;
            }}

            .container {{
                max-width: 950px;
                margin: auto;
            }}

            h1 {{
                margin-bottom: 6px;
            }}

            .subtitle {{
                color: #5f6b76;
                margin-bottom: 28px;
            }}

            .project-card {{
                background: white;
                border-radius: 12px;
                padding: 26px;
                box-shadow: 0 3px 12px rgba(0, 0, 0, 0.12);
            }}

            .project-header {{
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 16px;
                flex-wrap: wrap;
            }}

            .status {{
                display: inline-block;
                padding: 7px 13px;
                border-radius: 20px;
                font-weight: bold;
            }}

            .running {{
                background: #dff3e4;
                color: #176b2c;
            }}

            .stopped {{
                background: #f7dddd;
                color: #9b2222;
            }}

            .buttons {{
                display: flex;
                flex-wrap: wrap;
                gap: 10px;
                margin-top: 22px;
            }}

            button, .button-link {{
                border: none;
                border-radius: 7px;
                padding: 11px 16px;
                text-decoration: none;
                font-size: 15px;
                cursor: pointer;
                background: #e7ebef;
                color: #111;
            }}

            button:hover, .button-link:hover {{
                filter: brightness(0.95);
            }}

            .start {{
                background: #1976d2;
                color: white;
            }}

            .stop {{
                background: #b42318;
                color: white;
            }}

            .message {{
                background: #eaf2fb;
                border-left: 5px solid #1976d2;
                padding: 13px;
                margin: 20px 0;
                border-radius: 5px;
            }}

            .output {{
                background: #17202a;
                color: #f4f6f8;
                margin-top: 22px;
                padding: 18px;
                border-radius: 8px;
            }}

            pre {{
                white-space: pre-wrap;
                word-wrap: break-word;
                margin-bottom: 0;
            }}
        </style>
    </head>

    <body>
        <div class="container">
            <h1>H50 Control Center</h1>
            <div class="subtitle">
                Local network management dashboard
            </div>

            {message_box}

            <div class="project-card">
                <div class="project-header">
                    <h2>Materials Matcher</h2>

                    <div class="status {status_class}">
                        {status_symbol} {status_text}
                    </div>
                </div>

                <div class="buttons">
                    <form action="/materials-matcher/start" method="post">
                        <button class="start" type="submit">
                            Start Server
                        </button>
                    </form>

                    <form action="/materials-matcher/stop" method="post">
                        <button class="stop" type="submit">
                            Stop Server
                        </button>
                    </form>

                    <a class="button-link" href="{APP_URL}" target="_blank">
                        Open App
                    </a>

                    <a class="button-link" href="{DOCS_URL}" target="_blank">
                        API Docs
                    </a>

                    <form action="/materials-matcher/git-status" method="post">
                        <button type="submit">
                            Git Status
                        </button>
                    </form>

                    <a class="button-link" href="/materials-matcher/checkpoint">
                        Checkpoint / Push
                    </a>
                </div>

                {git_box}
            </div>
        </div>
    </body>
    </html>
    """


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return page_html()


@app.post("/materials-matcher/start")
def start_server() -> RedirectResponse:
    start_materials_matcher()
    return RedirectResponse(url="/", status_code=303)


@app.post("/materials-matcher/stop")
def stop_server() -> RedirectResponse:
    stop_materials_matcher()
    return RedirectResponse(url="/", status_code=303)


@app.post("/materials-matcher/git-status", response_class=HTMLResponse)
def git_status() -> str:
    output = get_git_status()
    return page_html(git_output=output)



def checkpoint_page(message: str = "") -> str:
    status = get_git_status()

    safe_status = html.escape(status)
    safe_message = html.escape(message)

    message_box = ""
    if safe_message:
        message_box = f'<div class="message">{safe_message}</div>'

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Materials Matcher Checkpoint</title>

        <style>
            body {{
                font-family: Arial, sans-serif;
                background: #f4f6f8;
                margin: 0;
                padding: 36px;
                color: #17202a;
            }}

            .container {{
                max-width: 850px;
                margin: auto;
            }}

            .card {{
                background: white;
                border-radius: 12px;
                padding: 26px;
                box-shadow: 0 3px 12px rgba(0, 0, 0, 0.12);
            }}

            .message {{
                background: #eaf2fb;
                border-left: 5px solid #1976d2;
                padding: 13px;
                margin-bottom: 20px;
                border-radius: 5px;
            }}

            .output {{
                background: #17202a;
                color: #f4f6f8;
                padding: 18px;
                border-radius: 8px;
                margin: 18px 0;
            }}

            pre {{
                white-space: pre-wrap;
                word-wrap: break-word;
            }}

            input[type="text"] {{
                width: 100%;
                box-sizing: border-box;
                padding: 11px;
                font-size: 16px;
                margin: 8px 0 18px 0;
            }}

            button, .button-link {{
                border: none;
                border-radius: 7px;
                padding: 11px 16px;
                text-decoration: none;
                font-size: 15px;
                cursor: pointer;
            }}

            .push {{
                background: #1976d2;
                color: white;
            }}

            .button-link {{
                background: #e7ebef;
                color: #111;
                display: inline-block;
                margin-left: 8px;
            }}
        </style>
    </head>

    <body>
        <div class="container">
            <h1>Materials Matcher Checkpoint / Push</h1>

            <div class="card">
                {message_box}

                <h3>Current Git Status</h3>

                <div class="output">
                    <pre>{safe_status}</pre>
                </div>

                <form action="/materials-matcher/checkpoint" method="post">
                    <label for="commit_message"><strong>Commit message</strong></label>
                    <input
                        id="commit_message"
                        name="commit_message"
                        type="text"
                        maxlength="200"
                        required
                        placeholder="Example: Complete Materials Matcher search screen"
                    >

                    <button class="push" type="submit">
                        Checkpoint and Push to GitHub
                    </button>

                    <a class="button-link" href="/">
                        Cancel
                    </a>
                </form>
            </div>
        </div>
    </body>
    </html>
    """


def perform_checkpoint(commit_message: str) -> tuple[bool, str]:
    message = commit_message.strip()

    if not message:
        return False, "Checkpoint cancelled: commit message cannot be empty."

    if len(message) > 200:
        return False, "Checkpoint cancelled: commit message is too long."

    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    if status.returncode != 0:
        return False, f"Could not read Git status: {status.stderr.strip()}"

    if not status.stdout.strip():
        return False, "Nothing to checkpoint. Working tree is clean."

    add_result = subprocess.run(
        ["git", "add", "--all"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    if add_result.returncode != 0:
        return False, f"Git add failed: {add_result.stderr.strip()}"

    commit_result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    if commit_result.returncode != 0:
        error = commit_result.stderr.strip() or commit_result.stdout.strip()
        return False, f"Git commit failed: {error}"

    push_result = subprocess.run(
        ["git", "push"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    if push_result.returncode != 0:
        error = push_result.stderr.strip() or push_result.stdout.strip()
        return False, (
            "Commit was created locally, but GitHub push failed. "
            f"Details: {error}"
        )

    commit_id = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    ).stdout.strip()

    return True, f"Checkpoint successful. GitHub updated. Commit: {commit_id}"


@app.get("/materials-matcher/checkpoint", response_class=HTMLResponse)
def checkpoint_form() -> str:
    return checkpoint_page()


@app.post("/materials-matcher/checkpoint", response_class=HTMLResponse)
def checkpoint_submit(commit_message: str = Form(...)) -> str:
    success, message = perform_checkpoint(commit_message)

    if success:
        return page_html(message=message)

    return checkpoint_page(message=message)
