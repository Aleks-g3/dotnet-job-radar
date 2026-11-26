"""Konfiguracja, profil kandydata i ścieżki projektu."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_PATHS = {
    "config": "config.yaml",
    "profile": "profile.yaml",
    "env": ".env",
    "db": "data/radar.sqlite3",
    "reports": "data/reports",
    "outbox": "data/outbox",
    "cv": "data/cv",
}


class ConfigError(RuntimeError):
    """Błąd konfiguracji, który należy pokazać użytkownikowi bez stack trace."""


@dataclass(slots=True)
class Paths:
    root: Path
    config: Path
    profile: Path
    db: Path
    reports: Path
    outbox: Path
    cv: Path


@dataclass(slots=True)
class AppContext:
    config: dict
    profile: dict
    env: dict[str, str]
    paths: Paths

    def source_cfg(self, name: str) -> dict:
        return (self.config.get("sources") or {}).get(name) or {}

    def section(self, name: str) -> dict:
        return self.config.get(name) or {}


def load_dotenv(path: Path) -> dict[str, str]:
    """Minimalny loader plików .env (bez nadpisywania zmiennych systemowych)."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(
            f"Brak pliku {path}. Skopiuj {path.name.replace('.yaml', '.example.yaml')} "
            f"i uzupełnij dane."
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Niepoprawny YAML w {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Plik {path} musi zawierać mapę YAML.")
    return data


def build_paths(root: Path = PROJECT_ROOT, config_file: str | Path | None = None) -> Paths:
    config_path = Path(config_file) if config_file else root / _DEFAULT_PATHS["config"]
    if not config_path.is_absolute():
        config_path = root / config_path
    raw = _read_yaml(config_path)
    configured = raw.get("paths") or {}

    def resolve(key: str) -> Path:
        value = Path(configured.get(key, _DEFAULT_PATHS[key]))
        return value if value.is_absolute() else root / value

    return Paths(
        root=root,
        config=config_path,
        profile=resolve("profile"),
        db=resolve("db"),
        reports=resolve("reports"),
        outbox=resolve("outbox"),
        cv=resolve("cv"),
    )


def load_context(root: Path = PROJECT_ROOT, config_file: str | Path | None = None) -> AppContext:
    paths = build_paths(root, config_file)
    config = _read_yaml(paths.config)
    profile = _read_yaml(paths.profile) if paths.profile.exists() else {}
    env_file = paths.root / _DEFAULT_PATHS["env"]
    env = {**load_dotenv(env_file), **{k: v for k, v in os.environ.items() if k.startswith(("SMTP_", "TELEGRAM_", "LLM_"))}}
    for directory in (paths.db.parent, paths.reports, paths.outbox):
        directory.mkdir(parents=True, exist_ok=True)
    return AppContext(config=config, profile=profile, env=env, paths=paths)


def validate_profile(profile: dict, cv_dir: Path) -> list[str]:
    """Zwraca listę brakujących/niepoprawnych pól profilu."""
    problems: list[str] = []
    for field_name in ("name", "email", "phone"):
        if not str(profile.get(field_name) or "").strip():
            problems.append(f"brak pola '{field_name}'")
    email = str(profile.get("email") or "")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", email):
        problems.append(f"niepoprawny e-mail: {email}")
    cv_path = str(profile.get("cv_path") or "").strip()
    if cv_path:
        candidate = Path(cv_path)
        if not candidate.is_absolute():
            candidate = cv_dir / candidate
        if not candidate.exists():
            problems.append(f"nie znaleziono CV: {candidate}")
    else:
        problems.append("brak pola 'cv_path'")
    skills = profile.get("skills") or []
    if not skills:
        problems.append("brak listy 'skills' (używana do dopasowania i listu motywacyjnego)")
    return problems


def user_agent(config: dict, profile: dict) -> str:
    configured = str(config.get("user_agent") or "").strip()
    if configured:
        return configured
    return "Mozilla/5.0 (compatible; DotNetJobRadar/1.0)"
