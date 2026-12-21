"""Read-only access to the HR policy documents (Markdown files in ``POLICIES_DIR``).

The text is *data*: it is shown to users (and later retrieved by the policy agent) but never
interpreted as instructions.
"""
import re
from pathlib import Path

from hrms.config import get_settings
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_BYTES = 200_000


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()[:150]
    return fallback.replace("-", " ").replace("_", " ").title()


class PolicyManager:
    """List and read policy documents (any logged-in user)."""

    @staticmethod
    def _folder() -> Path:
        return get_settings().policies_dir

    def list_policies(self) -> list[dict]:
        """All policy documents: ``name`` (used in URLs), ``title`` and size."""
        with guarded(Action.POLICY_READ, "policy", "*"):
            folder = self._folder()
            if not folder.is_dir():
                return []
            result = []
            for path in sorted(folder.glob("*.md")):
                if not _NAME_RE.match(path.stem) or path.stat().st_size > MAX_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                result.append({"name": path.stem, "title": _title(text, path.stem), "size_bytes": path.stat().st_size})
            return result

    def get_policy(self, name: str) -> dict:
        """One document with its Markdown ``content``."""
        with guarded(Action.POLICY_READ, "policy", name[:50]):
            path = self._folder() / f"{name}.md"
            if not _NAME_RE.match(name) or not path.is_file() or path.stat().st_size > MAX_BYTES:
                raise ValidationFailed(f"Policy '{name[:50]}' not found.")
            text = path.read_text(encoding="utf-8", errors="replace")
            return {"name": name, "title": _title(text, name), "content": text}
