"""ASGI entrypoint for the review UI.

Start the app with:

    uv run --env-file .env uvicorn review.asgi:app --host 127.0.0.1 --port 8000
"""

from review.app import create_app_from_env

app = create_app_from_env()
