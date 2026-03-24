"""Vault path guardrails."""

from __future__ import annotations

from pathlib import Path

from .errors import VaultSafetyError


class VaultPathGuard:
    """Ensure every write stays under explicitly allowed vault roots."""

    def __init__(self, vault_root: Path, allowed_dirs: tuple[str, ...], dry_run: bool = False) -> None:
        self.vault_root = vault_root.expanduser().resolve()
        self.allowed_roots = tuple(
            (self.vault_root / Path(relative_dir)).resolve()
            for relative_dir in allowed_dirs
        )
        self.dry_run = dry_run

    def resolve_target(self, path: str | Path) -> Path:
        raw_path = Path(path).expanduser()
        target = raw_path if raw_path.is_absolute() else self.vault_root / raw_path
        return target.resolve()

    def ensure_allowed(self, path: str | Path) -> Path:
        target = self.resolve_target(path)
        for allowed_root in self.allowed_roots:
            try:
                target.relative_to(allowed_root)
                return target
            except ValueError:
                continue
        allowed = ", ".join(str(path) for path in self.allowed_roots)
        raise VaultSafetyError(
            f"Refusing to access path outside allowed vault roots: {target}. "
            f"Allowed roots: {allowed}"
        )

    def ensure_allowed_directory(self, path: str | Path) -> Path:
        target = self.resolve_target(path)
        for allowed_root in self.allowed_roots:
            if target == allowed_root:
                return target
            try:
                target.relative_to(allowed_root)
                return target
            except ValueError:
                continue
        allowed = ", ".join(str(path) for path in self.allowed_roots)
        raise VaultSafetyError(
            f"Refusing to create directory outside allowed vault roots: {target}. "
            f"Allowed roots: {allowed}"
        )

    def mkdir(self, path: str | Path) -> Path:
        target = self.ensure_allowed_directory(path)
        if not self.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        return target

    def write_text(self, path: str | Path, content: str) -> Path:
        target = self.ensure_allowed(path)
        if not self.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return target

    def read_text(self, path: str | Path) -> str:
        target = self.ensure_allowed(path)
        return target.read_text(encoding="utf-8")
