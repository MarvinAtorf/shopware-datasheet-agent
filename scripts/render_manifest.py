"""Render the Shopware app manifest from .env.

The template stays in the repository. The rendered file contains APP_SECRET
and is written under build/, which is git-ignored.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "shopware-app" / "DatasheetAgent" / "manifest.xml"
OUTPUT = ROOT / "build" / "shopware-app" / "DatasheetAgent" / "manifest.xml"
_SECRET = re.compile(r"^[0-9a-fA-F]{32,}$")
_URL = re.compile(r"https?://[^\s<>&\"']+$")


def main() -> int:
    """Render the manifest. Exit 1 and name the problem on failure."""
    try:
        render(ROOT / ".env", TEMPLATE, OUTPUT)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(OUTPUT)
    return 0


def render(env_path: Path, template_path: Path, output_path: Path) -> None:
    """Replace the template placeholders with values from env_path."""
    if not env_path.is_file():
        raise ValueError(f"Missing {env_path}.")
    if not template_path.is_file():
        raise ValueError(f"Missing {template_path}.")
    values = _parse_env(env_path)
    secret = values.get("APP_SECRET", "").strip()
    internal = values.get("APP_URL_INTERNAL", "").strip().rstrip("/")
    if not secret:
        raise ValueError("APP_SECRET is missing in .env.")
    if _SECRET.fullmatch(secret) is None:
        raise ValueError("APP_SECRET must be XML-safe hex, at least 32 characters.")
    if not internal:
        raise ValueError("APP_URL_INTERNAL is missing in .env.")
    if _URL.fullmatch(internal) is None:
        raise ValueError("APP_URL_INTERNAL must be an http(s) URL without XML metacharacters.")
    template = template_path.read_text(encoding="utf-8")
    if "__APP_SECRET__" not in template or "__APP_URL_INTERNAL__" not in template:
        raise ValueError(f"{template_path} is missing a placeholder.")
    rendered = template.replace("__APP_SECRET__", secret).replace("__APP_URL_INTERNAL__", internal)
    if "__APP_SECRET__" in rendered or "__APP_URL_INTERNAL__" in rendered:
        raise ValueError("The rendered manifest still contains a placeholder.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")
    output_path.chmod(0o644)


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :]
        if "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


if __name__ == "__main__":
    raise SystemExit(main())
