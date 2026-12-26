"""Private per-venv or per-app credentials. Never import the store into task workspaces."""
from pathlib import Path
import json
import os
import re
import stat
import sys
import tempfile

STORE_DIRECTORY = ".swe-assistant"
STORE_FILENAME = "credentials.json"


def macos_data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "SWEAssistant"


def credential_path() -> Path | None:
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return macos_data_dir() / STORE_DIRECTORY / STORE_FILENAME
    prefix = Path(sys.prefix)
    if sys.prefix == sys.base_prefix or not (prefix / "pyvenv.cfg").is_file():
        return None
    return prefix / STORE_DIRECTORY / STORE_FILENAME


def _validate_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("凭证环境变量名无效")


def _validate_key(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or any(c.isspace() for c in value):
        raise ValueError("Key 必须为不含空白字符的非空文本")


def _check_directory(directory):
    if directory.is_symlink():
        raise ValueError("密钥目录不能是符号链接")
    if directory.exists():
        info = directory.stat()
        if not stat.S_ISDIR(info.st_mode) or (hasattr(os, "getuid") and info.st_uid != os.getuid()):
            raise ValueError("密钥目录必须由当前用户拥有")
        if info.st_mode & 0o077:
            raise ValueError("密钥目录权限必须为 700，请先修正权限")


def _read_store(path):
    _check_directory(path.parent)
    if path.is_symlink():
        raise ValueError("密钥文件不能是符号链接")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
            raise ValueError("密钥存储必须为小型普通文件")
        if (hasattr(os, "getuid") and info.st_uid != os.getuid()) or info.st_mode & 0o077:
            raise ValueError("密钥文件须由当前用户拥有且权限为 600")
        try:
            data = json.load(stream)
        except (ValueError, UnicodeError):
            raise ValueError("密钥存储格式无效，请重新配置") from None
    if not isinstance(data, dict):
        raise ValueError("密钥存储格式无效，请重新配置")
    for name, key in data.items():
        _validate_name(name)
        _validate_key(key)
    return data


def load_credential(name: str) -> str:
    _validate_name(name)
    existing = os.environ.get(name, "").strip()
    if existing:
        return existing  # Explicit environment variables take precedence.
    path = credential_path()
    if path is None:
        return ""
    key = _read_store(path).get(name, "")
    if key:
        # Recorder already redacts secret-valued environment variables.
        os.environ[name] = key
    return key


def has_saved_credential(name: str) -> bool:
    """Report the presence of a stored entry without caching or disclosing its value."""
    _validate_name(name)
    path = credential_path()
    return path is not None and name in _read_store(path)


def _write_store(path, data):
    fd, temporary = tempfile.mkstemp(prefix=".credentials-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(data, stream)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_credential(name: str, key: str) -> Path:
    _validate_name(name)
    _validate_key(key)
    path = credential_path()
    if path is None:
        raise ValueError("请使用虚拟环境中的 Python 配置密钥，例如 .venv/bin/python")
    _check_directory(path.parent)
    path.parent.mkdir(mode=0o700, parents=False, exist_ok=True)
    data = _read_store(path)
    data[name] = key
    _write_store(path, data)
    return path


def delete_credential(name: str) -> bool:
    _validate_name(name)
    path = credential_path()
    if path is None:
        raise ValueError("当前解释器不属于虚拟环境")
    data = _read_store(path)
    if name not in data:
        return False
    del data[name]
    if not data:
        path.unlink()
    else:
        _write_store(path, data)
    return True
