from dataclasses import dataclass
import os
from pathlib import Path
import shlex

ROOT = Path(__file__).resolve().parents[1]


def environment(root=ROOT):
    result = {}
    path = root / ".env"
    if path.is_file():
        for line in path.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
                continue
            name, raw = line.removeprefix("export ").split("=", 1)
            values = shlex.split(raw, comments=True)
            if len(values) <= 1:
                result[name.strip()] = values[0] if values else ""
    result.update(os.environ)
    return result


@dataclass(frozen=True)
class Settings:
    database_url: str
    artifacts: Path
    model_cache: Path
    openrouter_key: str = ""
    openrouter_model: str = ""
    openrouter_url: str = "https://openrouter.ai/api/v1"
    openrouter_reasoning: str = "low"
    language_enabled: bool = True

    @classmethod
    def load(cls, root=ROOT):
        env = environment(root)
        data = Path(env.get("MELOS_DATA_DIR", str(root / "data/engine"))).resolve()
        data.mkdir(parents=True, exist_ok=True)
        return cls(env.get("MELOS_DATABASE_URL", "sqlite:///" + str(data / "catalog.sqlite3")),
                   data, data / "models", env.get("OPENROUTER_API_KEY", ""),
                   env.get("OPENROUTER_MODEL", ""), env.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1",
                   env.get("OPENROUTER_REASONING_EFFORT", "low"),
                   env.get("MELOS_LANGUAGE_ENABLED", "true").strip().lower() not in {"0","false","no","off"})
