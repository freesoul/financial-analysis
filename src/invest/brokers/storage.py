"""Descriptor-anchored, private broker evidence and state storage."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import uuid
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

SECURE_DIR_MODE = 0o700
SECURE_FILE_MODE = 0o600
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_STATUSES = frozenset({"ok", "success", "failed", "error", "connected", "disconnected", "verified", "not_tested", "unavailable", "unknown"})


def utc_now_iso() -> str:
    """Return the current UTC time."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def resolve_private_data_dir(override: str | Path | None = None) -> Path:
    """Return a lexical absolute path; descriptor traversal validates it before use."""
    value = override or os.environ.get("INVEST_PRIVATE_DATA_DIR") or Path.home() / ".local/share/invest/private"
    return Path(os.path.abspath(Path(value).expanduser()))  # noqa: PTH100


def _component(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("invalid broker storage identifier")
    return value


def _private_dir(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != SECURE_DIR_MODE:
        raise PermissionError("broker storage directory must be owned by the user and mode 0700")


def _trusted_parent(fd: int) -> None:
    info = os.fstat(fd)
    mode = stat.S_IMODE(info.st_mode)
    if info.st_uid not in {0, os.geteuid()} or (mode & 0o022 and not (info.st_uid == 0 and mode & stat.S_ISVTX)):
        raise PermissionError("broker storage ancestors must not be writable by other users")


def _entry_exists(fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _reject_git(fd: int) -> None:
    if _entry_exists(fd, ".git") or all(_entry_exists(fd, part) for part in ("HEAD", "objects", "refs")):
        raise ValueError("broker private storage must be outside Git worktrees")


def _open_directory(parent: int, name: str, *, create: bool) -> int:
    if create:
        with suppress(FileExistsError):
            os.mkdir(name, SECURE_DIR_MODE, dir_fd=parent)
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise PermissionError("broker storage directory was replaced or is a symlink") from None
        raise


def _safe_state(payload: dict) -> dict:
    """Expose only known status enums and validated timestamps, never arbitrary keys."""
    if not isinstance(payload, dict):
        return {}
    result = {}
    for key in ("status", "result", "verification_status"):
        value = payload.get(key)
        if isinstance(value, str) and value in _STATUSES:
            result[key] = value
    for key in ("checked_at", "verified_at"):
        value = payload.get(key)
        if not isinstance(value, str):
            continue
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                result[key] = parsed.isoformat()
        except ValueError:
            continue
    return result


class PrivateBrokerStore:
    """Private data store; only descriptor-relative operations touch evidence."""

    def __init__(self, root: str | Path | None = None, *, read_only: bool = False) -> None:
        self.root = resolve_private_data_dir(root)
        self.read_only = read_only
        self._identity: tuple[int, int] | None = None
        self.raw_root = self.root / "raw"
        self.state_root = self.root / "state"
        self.report_root = self.root / "reports"
        self.checkpoint_root = self.root / "checkpoints"
        try:
            fd = self._open_root(create=not read_only)
        except FileNotFoundError:
            if not read_only:
                raise
        else:
            os.close(fd)
        if not read_only:
            for name in ("raw", "state", "reports", "checkpoints"):
                with self._directory((name,), create=True):
                    pass

    def _open_root(self, *, create: bool = False) -> int:
        """Traverse from / without following symlinks; pin the original root inode."""
        fd = os.open("/", _DIR_FLAGS)
        try:
            _reject_git(fd)
            parts = self.root.parts[1:]
            for part in parts:
                _trusted_parent(fd)
                child = _open_directory(fd, part, create=create)
                os.close(fd)
                fd = child
                _reject_git(fd)
            _private_dir(fd)
            info = os.fstat(fd)
            identity = (info.st_dev, info.st_ino)
            if self._identity is not None and identity != self._identity:
                raise PermissionError("broker storage root was replaced")
            self._identity = identity
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _verify_root(self) -> None:
        try:
            fd = self._open_root()
        except FileNotFoundError:
            raise PermissionError("broker storage root was removed") from None
        os.close(fd)

    @contextmanager
    def _directory(self, components: tuple[str, ...], *, create: bool = False):
        if create and self.read_only:
            raise PermissionError("broker store is read-only")
        try:
            fd = self._open_root()
        except FileNotFoundError:
            if self._identity is not None:
                raise PermissionError("broker storage root was removed") from None
            raise
        try:
            for part in components:
                child = _open_directory(fd, part, create=create)
                os.close(fd)
                fd = child
                _private_dir(fd)
                _reject_git(fd)
            yield fd
        finally:
            os.close(fd)

    def _verify_directory(self, components: tuple[str, ...], directory: int) -> None:
        try:
            with self._directory(components) as current:
                original_info = os.fstat(directory)
                current_info = os.fstat(current)
                if (original_info.st_dev, original_info.st_ino) != (current_info.st_dev, current_info.st_ino):
                    raise PermissionError("broker storage directory was replaced")
        except FileNotFoundError:
            raise PermissionError("broker storage directory was removed") from None

    def _write(self, components: tuple[str, ...], name: str, content: bytes) -> None:
        with self._directory(components, create=True) as directory:
            self._verify_directory(components, directory)
            temp = f".broker-{uuid.uuid4().hex}"
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, SECURE_FILE_MODE, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    info = os.fstat(stream.fileno())
                    if stat.S_IMODE(info.st_mode) != SECURE_FILE_MODE or not stat.S_ISREG(info.st_mode):
                        raise PermissionError("broker temporary file must be mode 0600")
                    self._verify_directory(components, directory)
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._verify_directory(components, directory)
                os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(temp, dir_fd=directory)

    def _read_json(self, components: tuple[str, ...], name: str) -> dict:
        try:
            with self._directory(components) as directory:
                self._verify_directory(components, directory)
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=directory)
                with os.fdopen(fd, encoding="utf-8") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != SECURE_FILE_MODE:
                        raise PermissionError("broker storage file is not private")
                    return json.load(stream)
        except FileNotFoundError:
            return {}

    def _write_json(self, components: tuple[str, ...], name: str, payload: dict) -> None:
        self._write(components, name, (json.dumps(payload, sort_keys=True) + "\n").encode())

    def profile_dir(self, broker: str, environment: str = "real", profile: str = "default") -> Path:
        """Create and return an isolated raw evidence directory."""
        parts = ("raw", _component(broker), _component(environment), _component(profile))
        with self._directory(parts, create=True):
            self._verify_root()
        return self.root.joinpath(*parts)

    def save_raw_evidence(
        self,
        *,
        broker: str,
        environment: str,
        profile: str,
        account_ref: str,
        name: str,
        content: bytes | str,
        content_type: str = "application/octet-stream",
        fetched_at: str | None = None,
        retention_days: int = 365,
        redacted: bool = False,
    ) -> dict:
        """Write explicitly supplied sensitive raw evidence; callers control its content."""
        raw = content.encode() if isinstance(content, str) else content
        fetched = datetime.fromisoformat(fetched_at or utc_now_iso())
        if fetched.tzinfo is None or retention_days < 0:
            raise ValueError("evidence requires a timezone and nonnegative retention")
        digest = hashlib.sha256(raw).hexdigest()
        account_hash = hashlib.sha256(account_ref.encode()).hexdigest()
        parts = ("raw", _component(broker), _component(environment), _component(profile), account_hash)
        filename = f"{_component(name)}-{digest}.bin"
        self._write(parts, filename, raw)
        path = Path(*parts) / filename
        return {
            "relative_path": str(path),
            "sha256": digest,
            "size_bytes": len(raw),
            "content_type": content_type,
            "fetched_at": fetched.isoformat(),
            "retention_until": (fetched + timedelta(days=retention_days)).date().isoformat(),
            "redacted": redacted,
        }

    @staticmethod
    def _checkpoint_parts(broker: str, environment: str, profile: str, account_id: str) -> tuple[tuple[str, ...], str]:
        parts = ("checkpoints", _component(broker), _component(environment), _component(profile))
        return parts, hashlib.sha256(account_id.encode()).hexdigest() + ".json"

    def checkpoint_path(self, broker: str, environment: str, profile: str, account_id: str = "default") -> Path:
        """Return a checkpoint path without exposing the account identifier."""
        parts, name = self._checkpoint_parts(broker, environment, profile, account_id)
        return self.root.joinpath(*parts, name)

    def read_checkpoint(self, broker: str, environment: str, profile: str, account_id: str = "default") -> dict:
        """Read private checkpoint data, including its cursor; never log this value."""
        parts, name = self._checkpoint_parts(broker, environment, profile, account_id)
        return self._read_json(parts, name)

    def write_checkpoint(self, broker: str, environment: str, profile: str, account_id: str, payload: dict) -> dict:
        """Persist private checkpoint data intact; it is not diagnostic output."""
        parts, name = self._checkpoint_parts(broker, environment, profile, account_id)
        self._write_json(parts, name, payload)
        return payload

    def state_path(self, name: str, *, profile: str = "default", environment: str = "real") -> Path:
        """Return a profile- and environment-specific diagnostic path."""
        return self.state_root / _component(profile) / _component(environment) / f"{_component(name)}.json"

    def read_state(self, name: str, *, profile: str = "default", environment: str = "real") -> dict:
        """Read schema-filtered diagnostic state."""
        return _safe_state(self._read_json(("state", _component(profile), _component(environment)), f"{_component(name)}.json"))

    def write_state(self, name: str, payload: dict, *, profile: str = "default", environment: str = "real") -> dict:
        """Persist only safe, validated diagnostic fields."""
        clean = _safe_state(payload)
        self._write_json(("state", _component(profile), _component(environment)), f"{_component(name)}.json", clean)
        return clean

    def write_private_report(self, name: str, content: str | bytes, *, extension: str = ".json") -> Path:
        """Write explicitly supplied sensitive report content."""
        if extension not in {".json", ".txt", ".csv"}:
            raise ValueError("unsupported report extension")
        data = content.encode() if isinstance(content, str) else content
        filename = f"{_component(name)}{extension}"
        self._write(("reports",), filename, data)
        return self.report_root / filename

    def describe(self) -> dict:
        """Describe storage without exposing account paths."""
        return {"private_root": "<private>", "isolated_from_public_http_cache": True, "directory_mode": "0700", "file_mode": "0600", "raw_evidence_may_contain_sensitive_data": True}
