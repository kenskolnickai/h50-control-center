from pathlib import Path


PROJECTS = {
    "materials-matcher": {
        "name": "Materials Matcher",

        "directory": Path(
            "/home/kenny/projects/materials-matcher"
        ),

        "python": Path(
            "/home/kenny/projects/materials-matcher/.venv/bin/python"
        ),

        "git_remote": (
            "git@github.com:"
            "kenskolnickai/materials-matcher.git"
        ),

        "app_url": "http://192.168.11.142:8000",

        "docs_url": "http://192.168.11.142:8000/docs",

        "port": 8000,

        "start_command": [
            "-m",
            "uvicorn",
            "app.main:app",
            "--reload",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
        ],
    },
}
