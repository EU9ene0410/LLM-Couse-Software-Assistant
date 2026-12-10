from dataclasses import fields
from pathlib import Path
import tomllib

from .models import AgentConfig


def load_config(path: Path | None = None) -> AgentConfig:
    if path is None:
        return AgentConfig()
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    unknown = set(data) - {f.name for f in fields(AgentConfig)}
    if unknown:
        raise ValueError(f"未知配置字段: {', '.join(sorted(unknown))}")
    return AgentConfig(**data)

