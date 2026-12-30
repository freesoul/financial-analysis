"""Linux memory-headroom probe for portfolio research admission control.

Stdlib-only and read-only. It samples ``MemAvailable`` from ``/proc/meminfo``
(the kernel's estimate of memory available for new allocations without
swapping) and, when present, finite cgroup limits walking from this process's
own cgroup up through every ancestor. Both cgroup v2 (``memory.max`` /
``memory.current``) and hybrid mounts are discovered: pure v2 at the cgroup
root, v2 at ``<root>/unified`` (WSL/hybrid hosts), and v1 at ``<root>/memory``
(``memory.limit_in_bytes`` / ``memory.usage_in_bytes``), plus any cgroup or
cgroup2 mount under the root reported by ``/proc/self/mountinfo``.

Cgroup ``memory.current`` includes reclaimable file cache, so headroom credits
inactive file cache from ``memory.stat`` conservatively: only ``inactive_file``
pages (never ``inactive_anon`` or active file) count as reclaimable, capped at
the bytes actually charged. The effective headroom is the minimum of the
sources available, and ``reference_total_bytes`` is the capacity belonging to
the binding (minimum-headroom) source — the cgroup limit when the cgroup
binds, host ``MemTotal`` when the host binds. Swap is never counted as RAM.
Every read failure is a graceful "unsupported" result — this probe never
raises, because memory telemetry must never break research execution on a
non-Linux host or a restricted ``/proc``/``/sys`` mount.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_PROC_MEMINFO = Path("/proc/meminfo")
_PROC_SELF_CGROUP = Path("/proc/self/cgroup")
_PROC_SELF_MOUNTINFO = Path("/proc/self/mountinfo")
_CGROUP_ROOT = Path("/sys/fs/cgroup")
_KIB = 1024
_V1_UNLIMITED_MIN = 1 << 62  # v1 limit_in_bytes uses a near-max sentinel for "no limit"

_FILENAMES = {
    "v2": ("memory.max", "memory.current", "memory.stat"),
    "v1": ("memory.limit_in_bytes", "memory.usage_in_bytes", "memory.stat"),
}


@dataclass(frozen=True)
class MemorySample:
    """One memory-headroom observation; ``None`` fields mean "unavailable"."""

    mem_total_bytes: int | None = None
    mem_available_bytes: int | None = None
    cgroup_limit_bytes: int | None = None
    cgroup_current_bytes: int | None = None
    cgroup_headroom_bytes: int | None = None
    effective_available_bytes: int | None = None
    reference_total_bytes: int | None = None
    source: str = "unavailable"
    cgroup_kind: str | None = None
    cgroup_inactive_file_bytes: int | None = None
    cgroup_adjusted_current_bytes: int | None = None

    @property
    def supported(self) -> bool:
        """True when at least one real headroom source produced a value."""
        return self.effective_available_bytes is not None

    def to_dict(self) -> dict:
        return {
            "supported": self.supported,
            "source": self.source,
            "mem_total_bytes": self.mem_total_bytes,
            "mem_available_bytes": self.mem_available_bytes,
            "cgroup_limit_bytes": self.cgroup_limit_bytes,
            "cgroup_current_bytes": self.cgroup_current_bytes,
            "cgroup_headroom_bytes": self.cgroup_headroom_bytes,
            "cgroup_kind": self.cgroup_kind,
            "cgroup_inactive_file_bytes": self.cgroup_inactive_file_bytes,
            "cgroup_adjusted_current_bytes": self.cgroup_adjusted_current_bytes,
            "effective_available_bytes": self.effective_available_bytes,
            "reference_total_bytes": self.reference_total_bytes,
        }


def parse_meminfo(text: str) -> dict[str, int]:
    """Parse ``/proc/meminfo`` text into a ``{key: bytes}`` mapping (kB == KiB)."""
    values: dict[str, int] = {}
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].endswith(":"):
            continue
        try:
            values[parts[0][:-1]] = int(parts[1]) * _KIB
        except ValueError:
            continue
    return values


def parse_memory_stat(text: str) -> dict[str, int]:
    """Parse cgroup ``memory.stat`` text into a ``{key: bytes}`` mapping."""
    values: dict[str, int] = {}
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            values[parts[0]] = int(parts[1])
        except ValueError:
            continue
    return values


def parse_proc_cgroup(text: str) -> dict[str, str]:
    """Parse ``/proc/self/cgroup`` into ``{controller: relative_path}`` (``""`` is v2)."""
    paths: dict[str, str] = {}
    for line in str(text or "").splitlines():
        parts = line.split(":")
        if len(parts) >= 3:
            paths.setdefault(parts[1], parts[2].strip())
    return paths


def _read_text(path: Path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore")
    except (OSError, ValueError):
        return None


def _read_int(path: Path) -> int | None:
    text = _read_text(path)
    if text is None:
        return None
    try:
        return int(text.strip())
    except ValueError:
        return None


def _ancestors(cgroup_root: Path, relative: str) -> list[Path]:
    """Ancestor directories of ``relative`` under ``cgroup_root``, deepest first, root last."""
    root = Path(cgroup_root)
    current = root / relative.lstrip("/") if relative else root
    ancestors: list[Path] = []
    while True:
        ancestors.append(current)
        if current == root or (root not in current.parents and current != root):
            if current != root:
                ancestors.append(root)
            break
        current = current.parent
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in ancestors:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def _discover_candidates(cgroup_root: Path, mountinfo_path: Path) -> list[tuple[str, Path]]:
    """Discovered ``(kind, mount_root)`` cgroup candidates under ``cgroup_root``."""
    root = Path(cgroup_root)
    candidates: list[tuple[str, Path]] = []

    def _add(kind: str, mount: Path) -> None:
        entry = (kind, Path(mount))
        if entry not in candidates:
            candidates.append(entry)

    _add("v2", root)
    _add("v2", root / "unified")
    _add("v1", root / "memory")
    mountinfo_text = _read_text(Path(mountinfo_path))
    for line in str(mountinfo_text or "").splitlines():
        parts = line.split()
        if len(parts) < 7 or "-" not in parts:
            continue
        separator = parts.index("-")
        if separator + 1 >= len(parts) or parts[4] == "":
            continue
        fstype = parts[separator + 1]
        if fstype not in {"cgroup", "cgroup2"}:
            continue
        mountpoint = Path(parts[4].replace("\\040", " "))
        if mountpoint != root and root not in mountpoint.parents:
            continue  # only mounts at/under the configured root are relevant (keeps fakes hermetic)
        _add("v2" if fstype == "cgroup2" else "v1", mountpoint)
    return candidates


@dataclass(frozen=True)
class _CgroupBinding:
    limit: int
    current: int
    adjusted_current: int
    inactive_file: int
    headroom: int
    kind: str


def _candidate_binding(kind: str, mount_root: Path, relative: str) -> _CgroupBinding | None:
    limit_name, current_name, stat_name = _FILENAMES[kind]
    best: _CgroupBinding | None = None
    for directory in _ancestors(Path(mount_root), relative):
        raw_limit = _read_text(directory / limit_name)
        if raw_limit is None:
            continue
        raw_limit = raw_limit.strip()
        if kind == "v2" and raw_limit == "max":
            continue  # infinite limit at this level; an ancestor may still be finite
        try:
            limit = int(raw_limit)
        except ValueError:
            continue
        if limit <= 0 or (kind == "v1" and limit >= _V1_UNLIMITED_MIN):
            continue  # v1 near-max sentinel means unlimited
        current = _read_int(directory / current_name)
        if current is None or current < 0:
            continue  # cannot compute headroom here; fall back to other sources
        stat_text = _read_text(directory / stat_name)
        inactive_file = parse_memory_stat(stat_text).get("inactive_file", 0) if stat_text else 0
        # Conservative reclaim credit: only inactive file cache, never anon/active,
        # and never more than what is actually charged at this level.
        reclaimable = min(max(0, inactive_file), current)
        adjusted = current - reclaimable
        headroom = max(0, limit - adjusted)
        if best is None or headroom < best.headroom:
            best = _CgroupBinding(
                limit=limit, current=current, adjusted_current=adjusted,
                inactive_file=reclaimable, headroom=headroom, kind=kind,
            )
    return best


def _binding_reference(mem_available: int | None, mem_total: int | None, binding: _CgroupBinding | None) -> int | None:
    """Capacity of the binding source (cgroup limit or host total), conservative on ties."""
    candidates: list[tuple[int, int | None]] = []
    if mem_available is not None:
        candidates.append((mem_available, mem_total))
    if binding is not None:
        candidates.append((binding.headroom, binding.limit))
    if not candidates:
        return None
    minimum = min(available for available, _ref in candidates)
    refs = [ref for available, ref in candidates if available == minimum and ref]
    if refs:
        return max(refs)  # tie: larger capacity gives the smaller (more conservative) fraction
    others = [ref for _available, ref in candidates if ref]
    return max(others) if others else None


def sample_memory(
    *,
    meminfo_path: Path = _PROC_MEMINFO,
    cgroup_root: Path = _CGROUP_ROOT,
    proc_cgroup_path: Path = _PROC_SELF_CGROUP,
    mountinfo_path: Path = _PROC_SELF_MOUNTINFO,
) -> MemorySample:
    """Sample effective Linux memory headroom. Never raises."""
    mem_values: dict[str, int] = {}
    meminfo_text = _read_text(Path(meminfo_path))
    if meminfo_text:
        mem_values = parse_meminfo(meminfo_text)
    mem_total = mem_values.get("MemTotal")
    mem_available = mem_values.get("MemAvailable")

    binding: _CgroupBinding | None = None
    try:
        proc_paths = parse_proc_cgroup(_read_text(Path(proc_cgroup_path)))
        for kind, mount_root in _discover_candidates(Path(cgroup_root), Path(mountinfo_path)):
            relative = proc_paths.get("" if kind == "v2" else "memory", "")
            candidate = _candidate_binding(kind, mount_root, relative)
            if candidate is not None and (binding is None or candidate.headroom < binding.headroom):
                binding = candidate
    except Exception:  # pylint: disable=broad-except
        binding = None

    cg_headroom = binding.headroom if binding else None
    candidates = [value for value in (mem_available, cg_headroom) if value is not None]
    effective = min(candidates) if candidates else None
    source_parts: list[str] = []
    if mem_available is not None:
        source_parts.append("meminfo")
    if binding is not None:
        source_parts.append(f"cgroup_{binding.kind}")
    source = "+".join(source_parts) if source_parts else "unavailable"
    return MemorySample(
        mem_total_bytes=mem_total,
        mem_available_bytes=mem_available,
        cgroup_limit_bytes=binding.limit if binding else None,
        cgroup_current_bytes=binding.current if binding else None,
        cgroup_headroom_bytes=cg_headroom,
        effective_available_bytes=effective,
        reference_total_bytes=_binding_reference(mem_available, mem_total, binding),
        source=source,
        cgroup_kind=binding.kind if binding else None,
        cgroup_inactive_file_bytes=binding.inactive_file if binding else None,
        cgroup_adjusted_current_bytes=binding.adjusted_current if binding else None,
    )


__all__ = ["MemorySample", "parse_meminfo", "parse_memory_stat", "parse_proc_cgroup", "sample_memory"]
