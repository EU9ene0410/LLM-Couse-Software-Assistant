"""Per-venv desktop preferences. Keys stay in the existing private credential store."""
from dataclasses import replace
import json
import os
from pathlib import Path

from . import credentials
from .models import ModelError
from .providers import create_model
from .web import PROVIDERS


def _location():
    path = credentials.credential_path()
    return path.with_name("desktop-settings.json") if path else None


def _updated(config, values):
    if not isinstance(values, dict) or set(values) != {"budget_cny", "max_calls", "max_repairs"}:
        raise ValueError("请设置预算、最大模型调用次数和最大自动修复次数")
    try:
        updated = replace(config, **values)
    except (ValueError, OverflowError):
        raise ValueError("预算应为非负金额，调用次数至少为 1，修复次数至少为 0，次数必须是整数") from None
    if updated.budget_cny is None:
        raise ValueError("请设置单任务预算")
    return updated


class Preferences:
    def __init__(self, configs):
        self.configs = configs
        self.default = "deepseek"
        self.warning = ""
        self.overrides = {}
        # load_credential caches file values in os.environ for log redaction.
        # Only externally supplied keys should retain priority after edits.
        self.external = {name for name in PROVIDERS if os.environ.get(configs[name].api_key_env, "").strip()}
        path = _location()
        try:
            if path and (path.exists() or path.is_symlink()):
                credentials._check_directory(path.parent)
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
                    raise ValueError
                data = json.loads(path.read_text(encoding="utf-8"))
                chosen, saved = data["default"], data["providers"]
                if chosen not in PROVIDERS or not isinstance(saved, dict) or not set(saved) <= PROVIDERS.keys():
                    raise ValueError
                changes = {p: _updated(configs[p], v) for p, v in saved.items()}
                self.default, self.overrides = chosen, saved
                self.configs.update(changes)
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            self.warning = "本地偏好无法读取，已使用项目默认值。请检查虚拟环境的 desktop-settings.json。"

    def info(self, name):
        config = self.configs[name]
        saved = credentials.has_saved_credential(config.api_key_env)
        return {"provider": name, "model": config.model, "default": self.default, "warning": self.warning,
                "budget_cny": config.budget_cny, "max_calls": config.max_calls, "max_repairs": config.max_repairs,
                "saved": saved, "external": name in self.external,
                "key_env": config.api_key_env, "can_save": _location() is not None}

    def apply(self, name, values):
        config = _updated(self.configs[name], values)
        path = _location()
        updated = {**self.overrides, name: values}
        if path is not None:
            if self.warning or path.is_symlink():
                raise ValueError("偏好文件异常，未覆盖。请检查虚拟环境的 desktop-settings.json。")
            credentials._check_directory(path.parent)
            path.parent.mkdir(mode=0o700, exist_ok=True)
            credentials._write_store(path, {"default": name, "providers": updated})
        self.configs[name] = config
        self.overrides, self.default = updated, name
        return self.info(name)

    def edit_key(self, name, body):
        env = self.configs[name].api_key_env
        if body.get("confirm") is not True:
            raise ValueError("请确认密钥操作")
        if body.get("action") == "save":
            key = body.get("key")
            if not isinstance(key, str) or not key.strip().isascii() or not key.strip().isprintable():
                raise ValueError("请输入有效的 API Key")
            credentials.save_credential(env, key.strip())
        elif body.get("action") == "delete":
            credentials.delete_credential(env)
        else:
            raise ValueError("未知密钥操作")
        if name not in self.external:
            os.environ.pop(env, None)
        return self.info(name)

    def probe(self, name, confirm):
        if confirm is not True:
            raise ValueError("在线测试可能计费，请先确认")
        config = self.configs[name]
        if not credentials.load_credential(config.api_key_env):
            raise ValueError("请先配置 API Key")
        if config.budget_cny == 0:
            raise ValueError("当前预算为零，已禁用在线测试")
        try:
            result = create_model(config).complete(
                [{"role": "user", "content": "Reply with OK."}], [],
                max_tokens=min(config.max_output_tokens, 16), timeout=min(config.request_timeout, 15))
        except ModelError as exc:
            raise ValueError("在线测试失败。请检查密钥、网络和模型访问权限。") from exc
        if not result.content.strip():
            raise ValueError("已连接但没有收到有效回复")
        return {"ok": True}
