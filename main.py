import html
import os
import signal
import subprocess
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from projects import PROJECTS


app = FastAPI(title="H50 Control Center")


# ------------------------------------------------------------
# Project configuration helpers
# ------------------------------------------------------------

def get_project(project_key: str) -> dict:
    project = PROJECTS.get(project_key)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown project: {project_key}",
        )

    return project


def project_directory(project_key: str) -> Path:
    return get_project(project_key)["directory"]


def pid_file(project_key: str) -> Path:
    return Path(f"/tmp/h50-{project_key}.pid")


def log_file(project_key: str) -> Path:
    return Path(f"/tmp/h50-{project_key}.log")


# ------------------------------------------------------------
# Process management
# ------------------------------------------------------------

def get_saved_pid(project_key: str) -> int | None:
    try:
        return int(pid_file(project_key).read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def process_is_running(pid: int | None) -> bool:
    if pid is None:
        return False

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def project_is_running(project_key: str) -> bool:
    return process_is_running(
        get_saved_pid(project_key)
    )


def start_project(project_key: str) -> str:
    project = get_project(project_key)

    if project_is_running(project_key):
        return f'{project["name"]} is already running.'

    directory = project["directory"]
    python = project["python"]
    command = project["start_command"]

    if not directory.exists():
        return (
            f'Cannot start {project["name"]}: '
            f'project directory does not exist.'
        )

    if not python.exists():
        return (
            f'Cannot start {project["name"]}: '
            f'Python environment was not found.'
        )

    logfile = log_file(project_key)
    logfile.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with logfile.open("a") as log:
        process = subprocess.Popen(
            [
                str(python),
                *command,
            ],
            cwd=directory,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    pid_file(project_key).write_text(
        str(process.pid)
    )

    return (
        f'{project["name"]} started. '
        f'Process ID: {process.pid}'
    )


def stop_project(project_key: str) -> str:
    project = get_project(project_key)

    pid = get_saved_pid(project_key)

    if not process_is_running(pid):
        pid_file(project_key).unlink(
            missing_ok=True
        )

        return (
            f'{project["name"]} was not running.'
        )

    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass

    pid_file(project_key).unlink(
        missing_ok=True
    )

    return (
        f'{project["name"]} was stopped.'
    )


# ------------------------------------------------------------
# Git helpers
# ------------------------------------------------------------

def run_git(
    project_key: str,
    arguments: list[str],
    timeout: int = 30,
) -> subprocess.CompletedProcess:

    return subprocess.run(
        ["git", *arguments],
        cwd=project_directory(project_key),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def get_git_status(project_key: str) -> str:
    result = run_git(
        project_key,
        [
            "status",
            "--short",
            "--branch",
        ],
        timeout=15,
    )

    output = (
        result.stdout.strip()
        or result.stderr.strip()
    )

    return output or "Working tree is clean."


def get_actual_git_remote(
    project_key: str,
) -> tuple[bool, str]:

    result = run_git(
        project_key,
        [
            "remote",
            "get-url",
            "origin",
        ],
        timeout=15,
    )

    if result.returncode != 0:
        return (
            False,
            result.stderr.strip()
            or "No origin remote configured.",
        )

    return (
        True,
        result.stdout.strip(),
    )


def verify_git_repository(
    project_key: str,
) -> tuple[bool, str]:

    project = get_project(project_key)

    # Confirm this directory is actually a Git repository.
    top_result = run_git(
        project_key,
        [
            "rev-parse",
            "--show-toplevel",
        ],
        timeout=15,
    )

    if top_result.returncode != 0:
        return (
            False,
            "Project directory is not a Git repository.",
        )

    actual_top = Path(
        top_result.stdout.strip()
    ).resolve()

    expected_top = (
        project["directory"]
        .resolve()
    )

    if actual_top != expected_top:
        return (
            False,
            (
                "Git repository directory mismatch. "
                f"Expected {expected_top}, "
                f"but Git reports {actual_top}."
            ),
        )

    # Confirm origin points to the configured repository.
    ok, actual_remote = (
        get_actual_git_remote(project_key)
    )

    if not ok:
        return (
            False,
            actual_remote,
        )

    expected_remote = project.get(
        "git_remote",
        "",
    ).strip()

    if expected_remote:
        if actual_remote != expected_remote:
            return (
                False,
                (
                    "Git remote mismatch. "
                    f"Configured: {expected_remote} "
                    f"Actual: {actual_remote}"
                ),
            )

    return (
        True,
        actual_remote,
    )


# ------------------------------------------------------------
# Checkpoint / Push
# ------------------------------------------------------------

def perform_checkpoint(
    project_key: str,
    commit_message: str,
) -> tuple[bool, str]:

    project = get_project(project_key)

    message = commit_message.strip()

    if not message:
        return (
            False,
            "Checkpoint cancelled: "
            "commit message cannot be empty.",
        )

    if len(message) > 200:
        return (
            False,
            "Checkpoint cancelled: "
            "commit message is too long.",
        )

    verified, remote_info = (
        verify_git_repository(project_key)
    )

    if not verified:
        return (
            False,
            (
                "Checkpoint blocked for safety. "
                + remote_info
            ),
        )

    status = run_git(
        project_key,
        [
            "status",
            "--porcelain",
        ],
        timeout=15,
    )

    if status.returncode != 0:
        return (
            False,
            (
                "Could not read Git status: "
                + status.stderr.strip()
            ),
        )

    if not status.stdout.strip():
        return (
            False,
            (
                f'Nothing to checkpoint for '
                f'{project["name"]}. '
                f'Working tree is clean.'
            ),
        )

    add_result = run_git(
        project_key,
        [
            "add",
            "--all",
        ],
        timeout=30,
    )

    if add_result.returncode != 0:
        return (
            False,
            (
                "Git add failed: "
                + add_result.stderr.strip()
            ),
        )

    commit_result = run_git(
        project_key,
        [
            "commit",
            "-m",
            message,
        ],
        timeout=60,
    )

    if commit_result.returncode != 0:
        error = (
            commit_result.stderr.strip()
            or commit_result.stdout.strip()
        )

        return (
            False,
            "Git commit failed: " + error,
        )

    push_result = run_git(
        project_key,
        [
            "push",
        ],
        timeout=120,
    )

    if push_result.returncode != 0:
        error = (
            push_result.stderr.strip()
            or push_result.stdout.strip()
        )

        return (
            False,
            (
                "Commit was created locally, "
                "but GitHub push failed. "
                "Details: "
                + error
            ),
        )

    commit_id_result = run_git(
        project_key,
        [
            "rev-parse",
            "--short",
            "HEAD",
        ],
        timeout=15,
    )

    commit_id = (
        commit_id_result.stdout.strip()
    )

    return (
        True,
        (
            f'{project["name"]} checkpoint successful. '
            f'GitHub updated. '
            f'Commit: {commit_id}'
        ),
    )


# ------------------------------------------------------------
# Main dashboard HTML
# ------------------------------------------------------------

def project_card_html(
    project_key: str,
    git_output: str = "",
) -> str:

    project = get_project(project_key)

    running = project_is_running(
        project_key
    )

    if running:
        status_text = "Running"
        status_class = "running"
    else:
        status_text = "Stopped"
        status_class = "stopped"

    safe_name = html.escape(
        project["name"]
    )

    safe_git_output = html.escape(
        git_output
    )

    git_box = ""

    if safe_git_output:
        git_box = f"""
        <div class="output">
            <h3>Git Status</h3>
            <pre>{safe_git_output}</pre>
        </div>
        """

    app_url = html.escape(
        project.get(
            "app_url",
            "",
        )
    )

    docs_url = html.escape(
        project.get(
            "docs_url",
            "",
        )
    )

    app_button = ""

    if app_url:
        app_button = f"""
        <a
            class="button-link"
            href="{app_url}"
            target="_blank"
        >
            Open App
        </a>
        """

    docs_button = ""

    if docs_url:
        docs_button = f"""
        <a
            class="button-link"
            href="{docs_url}"
            target="_blank"
        >
            API Docs
        </a>
        """

    return f"""
    <div class="project-card">

        <div class="project-header">

            <h2>{safe_name}</h2>

            <div class="status {status_class}">
                ● {status_text}
            </div>

        </div>

        <div class="project-details">
            Project key:
            <strong>{html.escape(project_key)}</strong>
        </div>

        <div class="buttons">

            <form
                action="/project/{project_key}/start"
                method="post"
            >
                <button
                    class="start"
                    type="submit"
                >
                    Start Server
                </button>
            </form>

            <form
                action="/project/{project_key}/stop"
                method="post"
            >
                <button
                    class="stop"
                    type="submit"
                >
                    Stop Server
                </button>
            </form>

            {app_button}

            {docs_button}

            <form
                action="/project/{project_key}/git-status"
                method="post"
            >
                <button type="submit">
                    Git Status
                </button>
            </form>

            <a
                class="button-link"
                href="/project/{project_key}/checkpoint"
            >
                Checkpoint / Push
            </a>

        </div>

        {git_box}

    </div>
    """


def page_html(
    message: str = "",
    git_project: str = "",
    git_output: str = "",
) -> str:

    safe_message = html.escape(
        message
    )

    message_box = ""

    if safe_message:
        message_box = f"""
        <div class="message">
            {safe_message}
        </div>
        """

    cards = []

    for project_key in PROJECTS:
        output = ""

        if project_key == git_project:
            output = git_output

        cards.append(
            project_card_html(
                project_key,
                output,
            )
        )

    project_cards = "\n".join(
        cards
    )

    return f"""
    <!DOCTYPE html>

    <html lang="en">

    <head>

        <meta charset="UTF-8">

        <meta
            name="viewport"
            content="width=device-width, initial-scale=1"
        >

        <title>
            H50 Control Center
        </title>

        <style>

            body {{
                font-family:
                    Arial,
                    sans-serif;

                background:
                    #f4f6f8;

                margin: 0;

                padding: 36px;

                color:
                    #17202a;
            }}

            .container {{
                max-width: 1000px;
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

                margin-bottom: 24px;

                box-shadow:
                    0 3px 12px
                    rgba(
                        0,
                        0,
                        0,
                        0.12
                    );
            }}

            .project-header {{
                display: flex;

                align-items: center;

                justify-content:
                    space-between;

                gap: 16px;

                flex-wrap: wrap;
            }}

            .project-details {{
                color: #68737d;
                margin-top: 4px;
            }}

            .status {{
                display: inline-block;

                padding:
                    7px 13px;

                border-radius:
                    20px;

                font-weight:
                    bold;
            }}

            .running {{
                background:
                    #dff3e4;

                color:
                    #176b2c;
            }}

            .stopped {{
                background:
                    #f7dddd;

                color:
                    #9b2222;
            }}

            .buttons {{
                display: flex;

                flex-wrap: wrap;

                gap: 10px;

                margin-top:
                    22px;
            }}

            button,
            .button-link {{

                border: none;

                border-radius:
                    7px;

                padding:
                    11px 16px;

                text-decoration:
                    none;

                font-size:
                    15px;

                cursor:
                    pointer;

                background:
                    #e7ebef;

                color:
                    #111;
            }}

            button:hover,
            .button-link:hover {{
                filter:
                    brightness(0.95);
            }}

            .start {{
                background:
                    #1976d2;

                color:
                    white;
            }}

            .stop {{
                background:
                    #b42318;

                color:
                    white;
            }}

            .message {{
                background:
                    #eaf2fb;

                border-left:
                    5px solid
                    #1976d2;

                padding:
                    13px;

                margin:
                    20px 0;

                border-radius:
                    5px;
            }}

            .output {{
                background:
                    #17202a;

                color:
                    #f4f6f8;

                margin-top:
                    22px;

                padding:
                    18px;

                border-radius:
                    8px;
            }}

            pre {{
                white-space:
                    pre-wrap;

                word-wrap:
                    break-word;

                margin-bottom:
                    0;
            }}

        </style>

    </head>

    <body>

        <div class="container">

            <h1>
                H50 Control Center
            </h1>

            <div class="subtitle">
                Project-driven local network management dashboard
            </div>

            {message_box}

            {project_cards}

        </div>

    </body>

    </html>
    """


# ------------------------------------------------------------
# Checkpoint page
# ------------------------------------------------------------

def checkpoint_page(
    project_key: str,
    message: str = "",
) -> str:

    project = get_project(project_key)

    status = get_git_status(
        project_key
    )

    verified, remote_info = (
        verify_git_repository(
            project_key
        )
    )

    if verified:
        remote_status = (
            "Verified Git repository: "
            + remote_info
        )
    else:
        remote_status = (
            "WARNING: "
            + remote_info
        )

    safe_status = html.escape(
        status
    )

    safe_remote_status = html.escape(
        remote_status
    )

    safe_message = html.escape(
        message
    )

    safe_name = html.escape(
        project["name"]
    )

    message_box = ""

    if safe_message:
        message_box = f"""
        <div class="message">
            {safe_message}
        </div>
        """

    return f"""
    <!DOCTYPE html>

    <html lang="en">

    <head>

        <meta charset="UTF-8">

        <meta
            name="viewport"
            content="width=device-width, initial-scale=1"
        >

        <title>
            {safe_name} Checkpoint
        </title>

        <style>

            body {{
                font-family:
                    Arial,
                    sans-serif;

                background:
                    #f4f6f8;

                margin: 0;

                padding: 36px;

                color:
                    #17202a;
            }}

            .container {{
                max-width:
                    850px;

                margin: auto;
            }}

            .card {{
                background:
                    white;

                border-radius:
                    12px;

                padding:
                    26px;

                box-shadow:
                    0 3px 12px
                    rgba(
                        0,
                        0,
                        0,
                        0.12
                    );
            }}

            .message {{
                background:
                    #eaf2fb;

                border-left:
                    5px solid
                    #1976d2;

                padding:
                    13px;

                margin-bottom:
                    20px;

                border-radius:
                    5px;
            }}

            .remote {{
                background:
                    #eef4ee;

                padding:
                    12px;

                border-radius:
                    6px;

                margin-bottom:
                    18px;
            }}

            .output {{
                background:
                    #17202a;

                color:
                    #f4f6f8;

                padding:
                    18px;

                border-radius:
                    8px;

                margin:
                    18px 0;
            }}

            pre {{
                white-space:
                    pre-wrap;

                word-wrap:
                    break-word;
            }}

            input[type="text"] {{
                width: 100%;

                box-sizing:
                    border-box;

                padding:
                    11px;

                font-size:
                    16px;

                margin:
                    8px 0 18px 0;
            }}

            button,
            .button-link {{
                border: none;

                border-radius:
                    7px;

                padding:
                    11px 16px;

                text-decoration:
                    none;

                font-size:
                    15px;

                cursor:
                    pointer;
            }}

            .push {{
                background:
                    #1976d2;

                color:
                    white;
            }}

            .button-link {{
                background:
                    #e7ebef;

                color:
                    #111;

                display:
                    inline-block;

                margin-left:
                    8px;
            }}

        </style>

    </head>

    <body>

        <div class="container">

            <h1>
                {safe_name}
                Checkpoint / Push
            </h1>

            <div class="card">

                {message_box}

                <div class="remote">
                    {safe_remote_status}
                </div>

                <h3>
                    Current Git Status
                </h3>

                <div class="output">
                    <pre>{safe_status}</pre>
                </div>

                <form
                    action="/project/{project_key}/checkpoint"
                    method="post"
                >

                    <label for="commit_message">
                        <strong>
                            Commit message
                        </strong>
                    </label>

                    <input
                        id="commit_message"
                        name="commit_message"
                        type="text"
                        maxlength="200"
                        required
                        placeholder="Describe this checkpoint"
                    >

                    <button
                        class="push"
                        type="submit"
                    >
                        Checkpoint and Push to GitHub
                    </button>

                    <a
                        class="button-link"
                        href="/"
                    >
                        Cancel
                    </a>

                </form>

            </div>

        </div>

    </body>

    </html>
    """


# ------------------------------------------------------------
# Generic routes
# ------------------------------------------------------------

@app.get(
    "/",
    response_class=HTMLResponse,
)
def home() -> str:

    return page_html()


@app.post(
    "/project/{project_key}/start"
)
def start_server(
    project_key: str,
) -> HTMLResponse:

    message = start_project(
        project_key
    )

    return HTMLResponse(
        page_html(
            message=message
        )
    )


@app.post(
    "/project/{project_key}/stop"
)
def stop_server(
    project_key: str,
) -> HTMLResponse:

    message = stop_project(
        project_key
    )

    return HTMLResponse(
        page_html(
            message=message
        )
    )


@app.post(
    "/project/{project_key}/git-status",
    response_class=HTMLResponse,
)
def git_status(
    project_key: str,
) -> str:

    output = get_git_status(
        project_key
    )

    return page_html(
        git_project=project_key,
        git_output=output,
    )


@app.get(
    "/project/{project_key}/checkpoint",
    response_class=HTMLResponse,
)
def checkpoint_form(
    project_key: str,
) -> str:

    return checkpoint_page(
        project_key
    )


@app.post(
    "/project/{project_key}/checkpoint",
    response_class=HTMLResponse,
)
def checkpoint_submit(
    project_key: str,
    commit_message: str = Form(...),
) -> str:

    success, message = perform_checkpoint(
        project_key,
        commit_message,
    )

    if success:
        return page_html(
            message=message
        )

    return checkpoint_page(
        project_key,
        message=message,
    )
