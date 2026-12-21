"""Retrieval for the policy agent: chunk policy documents, embed them, search a vector store.

Pipeline: Markdown file -> chunks (one per ``##`` section, long sections split by paragraph)
-> embeddings (fastembed ``bge-small``, or a tiny offline hash embedder) -> vector store
(Chroma on local disk; pgvector when ``DATABASE_URL`` is Postgres; an in-memory store for tests).

The index is rebuilt automatically whenever the policy files change (a content fingerprint is stored
with the index), and on demand from the admin page. Policy text is *data*: it is only ever returned
as passages, never executed or treated as instructions.
"""
import hashlib
import logging
import math
import re
import threading
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from hrms.config import get_settings

logger = logging.getLogger("atliq.policy_rag")

CHUNK_VERSION = "1"  # bump when the chunking changes so old indexes are rebuilt
MAX_CHUNK_CHARS = 1200
FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_BYTES = 200_000  # largest policy file that is read or accepted


# ------------------------------------------------------------------ chunking
@dataclass(frozen=True)
class Chunk:
    """One searchable passage of a policy document."""

    id: str
    policy: str  # file name without .md
    title: str  # document title
    section: str  # the "##" heading
    text: str

    def embed_text(self) -> str:
        return f"{self.title} - {self.section}\n{self.text}"


def _split_long(text: str) -> list[str]:
    """Split a long section on blank lines into pieces of at most ``MAX_CHUNK_CHARS``."""
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]
    pieces, current = [], ""
    for para in re.split(r"\n\s*\n", text):
        if current and len(current) + len(para) + 2 > MAX_CHUNK_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current}\n\n{para}".strip()
    if current:
        pieces.append(current)
    return pieces


def chunk_markdown(name: str, text: str) -> list[Chunk]:
    """Chunk one document by section. The ``# `` line is the title; each ``## `` heading starts a chunk."""
    title = name.replace("-", " ").replace("_", " ").title()
    sections: list[tuple[str, list[str]]] = [("Overview", [])]
    for line in text.splitlines():
        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:].strip()[:150] or title
        elif line.startswith("## "):
            sections.append((line[3:].strip()[:150] or "Section", []))
        else:
            sections[-1][1].append(line)
    chunks: list[Chunk] = []
    for section, lines in sections:
        body = "\n".join(lines).strip()
        if len(body) < 20:
            continue
        for part in _split_long(body):
            chunks.append(Chunk(f"{name}#{len(chunks) + 1}", name, title, section, part))
    return chunks


def read_policy_files(folder: Path) -> dict[str, str]:
    """``{name: text}`` of every valid policy file in ``folder`` (bad names and oversized files are skipped)."""
    found: dict[str, str] = {}
    if folder.is_dir():
        for path in sorted(folder.glob("*.md")):
            if NAME_RE.match(path.stem) and path.stat().st_size <= MAX_BYTES:
                found[path.stem] = path.read_text(encoding="utf-8", errors="replace")
    return found


def build_chunks(folder: Path) -> list[Chunk]:
    return [c for name, text in read_policy_files(folder).items() for c in chunk_markdown(name, text)]


# ------------------------------------------------------------------ embedders
class Embedder(Protocol):
    name: str
    default_min_score: float

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


_STOP = frozenset(
    "the and for are you your with that this from have has not can may must will any all what how when who why does "
    "our out per get use used into than then them they their there about which would should could been being".split()
)


class HashEmbedder:
    """Dependency-free bag-of-words embedder (hashing trick). Deterministic; used offline and in tests."""

    name = "hash1024"
    default_min_score = 0.12
    dim = 1024

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if len(word) < 3 or word in _STOP:
                continue
            stem = word[:-1] if word.endswith("s") and len(word) > 3 else word
            vec[zlib.crc32(stem.encode()) % self.dim] += 1.0
        return _normalise([math.log1p(x) for x in vec])

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class FastEmbedder:
    """Local ``bge-small`` embeddings through fastembed (ONNX; no API key, no cost)."""

    name = "bge-small-en-v1.5"
    default_min_score = 0.45

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                cache = get_settings().rag_data_dir / "models"
                cache.mkdir(parents=True, exist_ok=True)
                self._model = TextEmbedding(model_name=FASTEMBED_MODEL, cache_dir=str(cache))
        return self._model

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [_normalise([float(x) for x in v]) for v in self._load().passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return _normalise([float(x) for x in next(iter(self._load().query_embed([text])))])


_fast: FastEmbedder | None = None


def get_embedder() -> Embedder:
    """The configured embedder (the fastembed model is loaded once per process)."""
    global _fast
    if get_settings().policy_embedder == "hash":
        return HashEmbedder()
    if _fast is None:
        _fast = FastEmbedder()
    return _fast


# ------------------------------------------------------------------ vector stores
class VectorStore(Protocol):
    def fingerprint(self) -> str | None: ...
    def replace_all(self, chunks: list[Chunk], vectors: list[list[float]], fingerprint: str) -> None: ...
    def query(self, vector: list[float], k: int) -> list[tuple[Chunk, float]]: ...
    def count(self) -> int: ...


class MemoryStore:
    """Plain Python store (tests, tiny demos). Vectors are normalised, so score = dot product."""

    def __init__(self) -> None:
        self._fp: str | None = None
        self._rows: list[tuple[Chunk, list[float]]] = []

    def fingerprint(self) -> str | None:
        return self._fp

    def replace_all(self, chunks, vectors, fingerprint) -> None:
        self._rows, self._fp = list(zip(chunks, vectors, strict=True)), fingerprint

    def query(self, vector, k):
        scored = [(c, sum(a * b for a, b in zip(vector, v, strict=True))) for c, v in self._rows]
        return sorted(scored, key=lambda x: x[1], reverse=True)[:k]

    def count(self) -> int:
        return len(self._rows)


_MEMORY_STORES: dict[str, MemoryStore] = {}


class ChromaStore:
    """Chroma persisted under ``RAG_DATA_DIR/chroma`` (one collection per embedder)."""

    def __init__(self, path: Path, embedder_name: str) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        self._name = "policies_" + re.sub(r"[^a-zA-Z0-9_-]", "_", embedder_name)

    def _collection(self):
        return self._client.get_or_create_collection(self._name, metadata={"hnsw:space": "cosine"})

    def fingerprint(self) -> str | None:
        return (self._collection().metadata or {}).get("fingerprint")

    def replace_all(self, chunks, vectors, fingerprint) -> None:
        try:
            self._client.delete_collection(self._name)
        except Exception:  # the collection may not exist yet
            logger.debug("no previous collection to delete")
        collection = self._client.create_collection(
            self._name, metadata={"hnsw:space": "cosine", "fingerprint": fingerprint}
        )
        if chunks:
            collection.add(
                ids=[c.id for c in chunks], embeddings=vectors, documents=[c.text for c in chunks],
                metadatas=[{"policy": c.policy, "title": c.title, "section": c.section} for c in chunks],
            )

    def query(self, vector, k):
        collection = self._collection()
        n = collection.count()
        if n == 0:
            return []
        res = collection.query(query_embeddings=[vector], n_results=min(k, n))
        out = []
        for cid, doc, meta, dist in zip(
            res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0], strict=True
        ):
            out.append((Chunk(cid, meta["policy"], meta["title"], meta["section"], doc), 1.0 - float(dist)))
        return out

    def count(self) -> int:
        return self._collection().count()


class PgVectorStore:
    """pgvector table in the application's Postgres database (used when ``DATABASE_URL`` is Postgres).

    Needs the ``vector`` extension (Neon and most hosted Postgres have it). Not exercised by the automated
    tests, which run on SQLite; see docs/PROGRESS.md.
    """

    def __init__(self, embedder_name: str) -> None:
        self._embedder = re.sub(r"[^a-zA-Z0-9_]", "_", embedder_name)

    @staticmethod
    def _literal(vector: list[float]) -> str:
        return "[" + ",".join(f"{x:.7f}" for x in vector) + "]"

    def _ensure(self, conn, dim: int) -> None:
        from sqlalchemy import text

        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text(
            f"CREATE TABLE IF NOT EXISTS policy_chunks (id text PRIMARY KEY, embedder text NOT NULL, policy text, "
            f"title text, section text, body text, embedding vector({dim}))"
        ))
        conn.execute(text("CREATE TABLE IF NOT EXISTS policy_index_meta (embedder text PRIMARY KEY, fingerprint text)"))

    def fingerprint(self) -> str | None:
        from sqlalchemy import text

        from hrms import database

        try:
            with database.engine.begin() as conn:
                row = conn.execute(
                    text("SELECT fingerprint FROM policy_index_meta WHERE embedder = :e"), {"e": self._embedder}
                ).first()
            return row[0] if row else None
        except Exception:  # table does not exist yet
            return None

    def replace_all(self, chunks, vectors, fingerprint) -> None:
        from sqlalchemy import text

        from hrms import database

        with database.engine.begin() as conn:
            self._ensure(conn, len(vectors[0]) if vectors else 384)
            conn.execute(text("DELETE FROM policy_chunks WHERE embedder = :e"), {"e": self._embedder})
            for c, v in zip(chunks, vectors, strict=True):
                conn.execute(
                    text("INSERT INTO policy_chunks VALUES (:id, :e, :p, :t, :s, :b, CAST(:v AS vector))"),
                    {"id": f"{self._embedder}:{c.id}", "e": self._embedder, "p": c.policy, "t": c.title,
                     "s": c.section, "b": c.text, "v": self._literal(v)},
                )
            conn.execute(text("DELETE FROM policy_index_meta WHERE embedder = :e"), {"e": self._embedder})
            conn.execute(text("INSERT INTO policy_index_meta VALUES (:e, :f)"), {"e": self._embedder, "f": fingerprint})

    def query(self, vector, k):
        from sqlalchemy import text

        from hrms import database

        with database.engine.begin() as conn:
            rows = conn.execute(
                text("SELECT id, policy, title, section, body, 1 - (embedding <=> CAST(:v AS vector)) "
                     "FROM policy_chunks WHERE embedder = :e ORDER BY embedding <=> CAST(:v AS vector) LIMIT :k"),
                {"v": self._literal(vector), "e": self._embedder, "k": k},
            ).all()
        return [(Chunk(r[0].split(":", 1)[1], r[1], r[2], r[3], r[4]), float(r[5])) for r in rows]

    def count(self) -> int:
        from sqlalchemy import text

        from hrms import database

        try:
            with database.engine.begin() as conn:
                return int(conn.execute(
                    text("SELECT count(*) FROM policy_chunks WHERE embedder = :e"), {"e": self._embedder}
                ).scalar_one())
        except Exception:
            return 0


def store_kind() -> str:
    """Which store is in use: ``chroma``, ``pgvector`` or ``memory``."""
    configured = get_settings().policy_vector_store
    if configured != "auto":
        return configured
    return "pgvector" if get_settings().database_url.startswith("postgres") else "chroma"


def make_store(embedder: Embedder) -> VectorStore:
    kind = store_kind()
    if kind == "memory":
        return _MEMORY_STORES.setdefault(embedder.name, MemoryStore())
    if kind == "pgvector":
        return PgVectorStore(embedder.name)
    return ChromaStore(get_settings().rag_data_dir / "chroma", embedder.name)


# ------------------------------------------------------------------ the index
@dataclass(frozen=True)
class Hit:
    """One retrieved passage with its similarity score (0-1)."""

    chunk: Chunk
    score: float

    def as_dict(self) -> dict:
        return {**asdict(self.chunk), "score": round(self.score, 3)}


def fingerprint_of(files: dict[str, str], embedder_name: str) -> str:
    digest = hashlib.sha256(f"{CHUNK_VERSION}|{embedder_name}".encode())
    for name in sorted(files):
        digest.update(f"|{name}|".encode())
        digest.update(hashlib.sha256(files[name].encode()).digest())
    return digest.hexdigest()


_index_lock = threading.Lock()


class PolicyIndex:
    """Builds the index when policy files change and answers similarity searches."""

    def __init__(self) -> None:
        self.embedder = get_embedder()
        self.store = make_store(self.embedder)

    @property
    def min_score(self) -> float:
        configured = get_settings().policy_min_score
        return self.embedder.default_min_score if configured is None else configured

    def reindex(self) -> int:
        """Rebuild the whole index from the policy folder. Returns the number of chunks."""
        files = read_policy_files(get_settings().policies_dir)
        chunks = [c for name, text in files.items() for c in chunk_markdown(name, text)]
        vectors = self.embedder.embed_passages([c.embed_text() for c in chunks]) if chunks else []
        self.store.replace_all(chunks, vectors, fingerprint_of(files, self.embedder.name))
        logger.info("policy index rebuilt: %d documents, %d chunks", len(files), len(chunks))
        return len(chunks)

    def is_current(self) -> bool:
        files = read_policy_files(get_settings().policies_dir)
        return self.store.fingerprint() == fingerprint_of(files, self.embedder.name)

    def ensure_current(self) -> None:
        with _index_lock:
            if not self.is_current():
                self.reindex()

    def search(self, query: str, k: int | None = None) -> list[Hit]:
        """Best passages for ``query`` above the similarity threshold (best first)."""
        self.ensure_current()
        top = k or get_settings().policy_top_k
        hits = self.store.query(self.embedder.embed_query(query), top)
        return [Hit(c, s) for c, s in hits if s >= self.min_score]
