"""Resolve native skill roots without following mutable aliases during writes."""
from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .common import SkillError, no_links


@dataclass(frozen=True)
class SkillRoot:
    logical: Path
    physical: Path
    boundary: Path
    links: tuple[tuple[str, int, int, str, str], ...]

    def verify(self) -> None:
        current = resolve_skill_root(self.logical, self.boundary)
        if current != self:
            raise SkillError(f"Skill directory link changed since preview: {self.logical}. Preview again.")


def resolve_skill_root(logical: Path, boundary: Path) -> SkillRoot:
    """Permit owned directory aliases within the selected home/project only.

    Only the root is resolved. Individual skill links remain read-only borrowed
    sources or conflicts. Low-level destination writes still reject all links.
    """
    if not logical.is_absolute() or not boundary.is_absolute():
        raise SkillError("Skill roots and their scope boundary must be absolute")
    links = {}
    directories = {}
    visited = set()
    uid = os.getuid()
    try:
        boundary = boundary.resolve(strict=True)

        def inspect(path: Path):
            if path in visited:
                return
            visited.add(path)
            if len(visited) > 128:
                raise SkillError("Too many directory aliases in skill root")
            for candidate in (*reversed(path.parents), path):
                try:
                    info = candidate.lstat()
                except FileNotFoundError:
                    break
                if stat.S_ISLNK(info.st_mode):
                    if info.st_uid != uid:
                        raise SkillError(f"Skill directory link is not owned by you: {candidate}")
                    raw = os.readlink(candidate)
                    target = candidate.resolve(strict=True)
                    if not target.is_dir():
                        raise SkillError(f"Skill directory link does not target a directory: {candidate}")
                    if not target.is_relative_to(boundary):
                        raise SkillError(f"Skill directory link escapes the selected scope {boundary}: {candidate}")
                    links[str(candidate)] = (str(candidate), info.st_dev, info.st_ino, raw, str(target))
                    if len(links) > 40:
                        raise SkillError("Too many directory symlinks in skill root")
                    # Relative link targets are relative to the real containing
                    # directory. Inspect intermediate target links as well.
                    unresolved = Path(raw) if Path(raw).is_absolute() else candidate.parent.resolve(strict=True) / raw
                    inspect(unresolved)
                elif stat.S_ISDIR(info.st_mode):
                    directories[candidate] = info
                else:
                    raise SkillError(f"Skill root ancestor is not a directory: {candidate}")

        inspect(logical)
        physical = logical.resolve(strict=False)
        no_links(physical)
        if physical.exists() and not physical.is_dir():
            raise SkillError(f"Skill root is not a directory: {physical}")
        if links:
            if not logical.is_relative_to(boundary) or not physical.is_relative_to(boundary):
                raise SkillError(f"Symlinked skill root must stay inside {boundary}")
            inspect(physical)
            for candidate, info in directories.items():
                real = candidate.resolve(strict=True)
                if real.is_relative_to(boundary):
                    if info.st_uid != uid or info.st_mode & 0o022:
                        raise SkillError(f"Symlinked skill root requires user-owned directories without group/other write access: {candidate}")
                elif not boundary.is_relative_to(real):
                    raise SkillError(f"Skill directory route leaves the selected scope: {candidate}")
        return SkillRoot(logical, physical, boundary, tuple(sorted(links.values())))
    except (OSError, RuntimeError) as exc:
        raise SkillError(f"Cannot safely resolve skill directory {logical}: {exc}") from exc
