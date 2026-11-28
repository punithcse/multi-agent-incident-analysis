"""Runbook search: one chunk per runbook section, embedded locally and stored in LanceDB."""

import logging
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from threading import Lock

import lancedb

from app.schemas.models import Incident, RunbookSection

logger = logging.getLogger(__name__)

RUNBOOK_DIR = Path(__file__).resolve().parents[2] / "runbooks"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
TOP_K = 2
# Searches per analysis, most severe incidents first.
MAX_SEARCHES = 50
# Cosine distance above which a section is not a match. It was chosen using the cases in
# evals/retrieval_cases.json. Check it again after changing the runbooks or the model.
MAX_DISTANCE = 0.35

Embedder = Callable[[list[str]], list[list[float]]]
Search = Callable[[str], list[RunbookSection]]
_STEP = re.compile(r"^\d+\.\s+(.*)$")


def load_sections(folder: Path = RUNBOOK_DIR) -> list[RunbookSection]:
    """Split each runbook at its '## ' headings."""
    sections = []
    for path in sorted(folder.glob("*.md")):
        for block in path.read_text(encoding="utf-8").split("\n## ")[1:]:
            title, *lines = block.strip().splitlines()
            symptoms = " ".join(line for line in lines if line and not _STEP.match(line))
            sections.append(
                RunbookSection(
                    ref=f"{path.name} > {title}",
                    title=title,
                    symptoms=symptoms.removeprefix("Symptoms:").strip(),
                    steps=[match[1] for line in lines if (match := _STEP.match(line))],
                )
            )
    return sections


def local_embedder() -> Embedder:
    """Embed on this computer. The model is downloaded the first time it is used."""
    from fastembed import TextEmbedding

    model = TextEmbedding(EMBEDDING_MODEL)
    return lambda texts: [vector.tolist() for vector in model.embed(texts)]


class RunbookIndex:
    """Searches the runbooks. The index is built on the first search."""

    def __init__(
        self,
        embedder_factory: Callable[[], Embedder] = local_embedder,
        folder: Path = RUNBOOK_DIR,
        max_distance: float = MAX_DISTANCE,
    ):
        self._embedder_factory = embedder_factory
        self._folder = folder
        self._max_distance = max_distance
        self._lock = Lock()
        self._table = None

    def _build(self) -> None:
        self._embed = self._embedder_factory()
        self._sections = {s.ref: s for s in load_sections(self._folder)}
        texts = [f"{s.title}. {s.symptoms}" for s in self._sections.values()]
        rows = [
            {"ref": ref, "vector": vector}
            for ref, vector in zip(self._sections, self._embed(texts), strict=True)
        ]
        # Rebuilt on every start, so the index always matches the runbook files.
        self._directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._table = lancedb.connect(self._directory.name).create_table("runbooks", rows)

    def nearest(self, query: str) -> list[tuple[RunbookSection, float]]:
        """Return the closest sections with their distances, without applying the limit."""
        with self._lock:
            if self._table is None:
                self._build()
        [vector] = self._embed([query])
        hits = self._table.search(vector).distance_type("cosine").limit(TOP_K).to_list()
        return [(self._sections[hit["ref"]], hit["_distance"]) for hit in hits]

    def search(self, query: str) -> list[RunbookSection]:
        """Return matching sections, closest first. An empty list means no match."""
        return [s for s, distance in self.nearest(query) if distance <= self._max_distance]


def load_search() -> Search | None:
    """Return the runbook search, or None when RUNBOOK_SEARCH=off."""
    if os.getenv("RUNBOOK_SEARCH", "on").lower() == "off":
        return None
    return RunbookIndex().search


def find_matches(
    incidents: list[Incident], search: Search | None
) -> tuple[dict[str, list[RunbookSection]], list[str]]:
    """Return matching sections by incident id, and any warnings."""
    if search is None:
        return {}, ["Runbook search is off, so no sources are available."]
    ranked = sorted(incidents, key=lambda i: i.severity.rank, reverse=True)
    try:
        matches = {i.id: search(i.title) for i in ranked[:MAX_SEARCHES]}
    except Exception as error:  # for example, the embedding model cannot be downloaded
        logger.warning("Runbook search failed", exc_info=error)
        return {}, [f"Runbook search failed ({type(error).__name__}), so no sources are shown."]
    skipped = len(ranked) - len(matches)
    warnings = [f"Runbook search skipped {skipped} lower-severity incident(s)."] if skipped else []
    return matches, warnings
