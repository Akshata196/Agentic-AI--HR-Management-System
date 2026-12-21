"""HR policy documents (Markdown files in ``POLICIES_DIR``) and their search index.

Everybody logged in may read and search policies. Only HR may upload a document or rebuild the index.
The text is *data*: it is shown to users and retrieved by the policy agent but never interpreted
as instructions.
"""
import logging
from pathlib import Path

from hrms.audit import log_event
from hrms.config import get_settings
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded
from hrms.policy_rag import MAX_BYTES, NAME_RE, PolicyIndex, chunk_markdown, read_policy_files, store_kind

logger = logging.getLogger("atliq.policy")
_NAME_RE = NAME_RE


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

    # ------------------------------------------------------------------ search and index (Phase 7)
    def search(self, query: str, k: int | None = None) -> list[dict]:
        """Best-matching policy passages for ``query`` (read only). Each hit has policy, title, section, text, score."""
        query = (query or "").strip()
        if not query:
            raise ValidationFailed("Please give a question or keywords to search for.")
        with guarded(Action.POLICY_SEARCH, "policy", "search") as g:
            g.check()
            return [h.as_dict() for h in PolicyIndex().search(query[:500], k)]

    def index_status(self) -> dict:
        """What is indexed: documents, passages, embedder, store, and whether the index is up to date."""
        with guarded(Action.POLICY_MANAGE, "policy", "index") as g:
            g.check()
            index = PolicyIndex()
            files = read_policy_files(self._folder())
            return {
                "documents": len(files),
                "passages_expected": sum(len(chunk_markdown(n, t)) for n, t in files.items()),
                "passages_indexed": index.store.count(),
                "up_to_date": index.is_current(),
                "embedder": index.embedder.name,
                "store": store_kind(),
            }

    def reindex(self) -> dict:
        """Rebuild the search index from the files (HR only)."""
        with guarded(Action.POLICY_MANAGE, "policy", "reindex") as g:
            g.check()
            passages = PolicyIndex().reindex()
            log_event(action="policy.reindexed", actor_id=g.actor.emp_id, entity_type="policy", entity_id="index",
                      outcome="success", details={"passages": passages})
            return {"passages": passages}

    def save_policy(self, name: str, content: str) -> dict:
        """Create or replace a policy document, then re-index (HR only). ``name``: lower-case letters, digits, - _."""
        with guarded(Action.POLICY_MANAGE, "policy", name[:50]) as g:
            g.check()
            if not _NAME_RE.match(name or ""):
                raise ValidationFailed("Name: lower-case letters, digits, '-' or '_' (max 64), e.g. 'travel-policy'.")
            data = (content or "").replace("\r\n", "\n")
            if len(data.strip()) < 30:
                raise ValidationFailed("The document is too short to be a policy.")
            if len(data.encode("utf-8")) > MAX_BYTES:
                raise ValidationFailed(f"The document is too large (limit {MAX_BYTES // 1000} KB).")
            if "\x00" in data:
                raise ValidationFailed("The document must be plain text or Markdown.")
            folder = self._folder()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{name}.md"
            replaced = path.exists()
            path.write_text(data, encoding="utf-8", newline="\n")
            try:
                passages = PolicyIndex().reindex()
            except Exception:
                logger.exception("re-indexing after upload failed")
                passages = None  # the file is saved; the next search re-indexes automatically
            log_event(action="policy.saved", actor_id=g.actor.emp_id, entity_type="policy", entity_id=name,
                      outcome="success", details={"replaced": replaced, "bytes": len(data)})
            return {"name": name, "title": _title(data, name), "replaced": replaced, "passages": passages}
