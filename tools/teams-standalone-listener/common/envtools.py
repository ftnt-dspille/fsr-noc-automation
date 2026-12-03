"""Tiny dotenv-style loader (KEY=VALUE, optional ``export `` prefix, quotes
stripped, ``#`` comments ignored) so the skeleton needs no python-dotenv.

Credentials always come from the environment or an env file you
point at -- never from anything tracked in this tree.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_FILE_ENV_VAR = "TEAMS_LISTENER_ENV_FILE"
DEFAULT_ENV_FILENAME = ".env"


def parse_env_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :]
        if "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_env_file(path: str | Path, *, override: bool = False) -> dict[str, str]:
    """Load KEY=VALUE pairs into os.environ; returns what was applied."""
    path = Path(path)
    if not path.is_file():
        return {}
    applied = {
        key: value
        for key, value in parse_env_text(path.read_text(encoding="utf-8")).items()
        if override or key not in os.environ
    }
    os.environ.update(applied)
    return applied


def load_default_env() -> dict[str, str]:
    """Preload env from the conventional locations, first hit wins.

    Order: $TEAMS_LISTENER_ENV_FILE, ./.env. Explicit environment always
    wins over file values.
    """
    candidates: list[Path] = []
    explicit = os.environ.get(ENV_FILE_ENV_VAR)
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(Path.cwd() / DEFAULT_ENV_FILENAME)
    for candidate in candidates:
        if candidate.is_file():
            return load_env_file(candidate)
    return {}
