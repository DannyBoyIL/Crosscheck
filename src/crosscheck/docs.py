"""The document tool: clean -> split into sections -> sentence-window index -> filtered retrieval.

    load_clean_sections  one Document per numbered section, boilerplate removed, with metadata
    get_index            sentence-window index (window 3) over the clean sections, saved to var/index
    retrieve             top 6 sentences -> swap in their windows -> one per section -> best 3
    format_context       a retrieved window as text the LLM can cite

Why sections and not whole files: a PDF export glues period-less headings into the next
sentence ("3.1 Targets by plan The first response target is..."). Here headings never reach
the sentence splitter: each becomes the section metadata of the text below it, and that
title is embedded with every sentence ("Refunds > Annual plans").

Changed from the capstone: OpenAI embeddings instead of the local bge-small model, and no
cross-encoder reranker yet (both pull in PyTorch, too heavy for the demo server). Whether
a reranker earns its weight is measured in phase 2, with retrieval hit@3 on labeled questions.
"""

import hashlib
import json
import re
from collections import Counter
from functools import cache
from pathlib import Path

from llama_index.core import Document, StorageContext, VectorStoreIndex, load_index_from_storage
from llama_index.core.node_parser import SentenceWindowNodeParser
from llama_index.core.postprocessor import MetadataReplacementPostProcessor
from llama_index.core.schema import NodeWithScore
from llama_index.core.vector_stores import FilterCondition, MetadataFilter, MetadataFilters

from crosscheck import config

WINDOW_SIZE = 3
SIMILARITY_TOP_K = 6
TOP_N = 3  # capstone lesson 4: 3 passages beat 6; 2 risks dropping half of a two-part answer
HEADING = re.compile(r"^(\d+(?:\.\d+)*)\s+([A-Z][^.]{0,80})$")  # "3.1 Targets by plan" - no full stop
META = re.compile(r"^(Document type|Effective date):\s*(.+)$")


def boilerplate_lines(pages: list[str]) -> set[str]:
    """Lines that repeat on most pages are headers/footers, whatever they say.

    Digits are masked first, so "Page 1 of 3" and "Page 2 of 3" count as the same line.
    """
    masked = Counter(re.sub(r"\d+", "#", line.strip()) for page in pages for line in set(page.splitlines()))
    return {line for line, count in masked.items() if line and count >= max(2, len(pages) // 2 + 1)}


def load_clean_sections(path: Path) -> list[Document]:
    pages = path.read_text().split("\f")
    junk = boilerplate_lines([page for page in pages if page.strip()])
    metadata = {"file_name": path.name}
    sections: list[Document] = []
    title: str | None = None
    parents: dict[str, str] = {}
    lines: list[str] = []

    def flush():
        if title and lines:  # PDF text is hard-wrapped: rejoin the lines into running text
            sections.append(Document(text=" ".join(lines), metadata={**metadata, "section": title}))

    for line in (raw.strip() for page in pages for raw in page.splitlines()):
        if not line or re.sub(r"\d+", "#", line) in junk:
            continue
        if match := META.match(line):
            metadata[{"Document type": "doc_type", "Effective date": "effective_date"}[match[1]]] = match[2]
        elif match := HEADING.match(line):
            flush()
            number, name = match.groups()
            parents[number] = name
            # "4.2 Annual plans" -> "Refunds > Annual plans": the parent says what "plans" means
            parent = parents.get(number.rsplit(".", 1)[0]) if "." in number else None
            title, lines = (f"{parent} > {name}" if parent else name), []
        elif not line.isupper():  # an all-caps line is the doc title, already in file_name
            lines.append(line)
    flush()
    return sections


def load_all_sections(docs_dir: Path = config.DOCS_DIR) -> list[Document]:
    return [section for path in sorted(docs_dir.glob("*.txt")) for section in load_clean_sections(path)]


def _fingerprint() -> str:
    """Changes when the docs, the window or the embedding model change: then the index is rebuilt."""
    digest = hashlib.sha256(f"{WINDOW_SIZE}|{config.EMBED_MODEL}".encode())
    for path in sorted(config.DOCS_DIR.glob("*.txt")):
        digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


@cache
def get_index() -> VectorStoreIndex:
    stamp = config.INDEX_DIR / "fingerprint.json"
    fingerprint = _fingerprint()
    if stamp.exists() and json.loads(stamp.read_text()) == fingerprint:
        storage = StorageContext.from_defaults(persist_dir=str(config.INDEX_DIR))
        return load_index_from_storage(storage, embed_model=config.get_embed_model())
    parser = SentenceWindowNodeParser.from_defaults(
        window_size=WINDOW_SIZE, window_metadata_key="window", original_text_metadata_key="original_text"
    )
    index = VectorStoreIndex.from_documents(
        load_all_sections(), embed_model=config.get_embed_model(), transformations=[parser]
    )
    index.storage_context.persist(persist_dir=str(config.INDEX_DIR))
    stamp.write_text(json.dumps(fingerprint))
    return index


def doc_type_filter(doc_types: list[str] | None) -> MetadataFilters | None:
    """Only search these document types, e.g. ["sla"]. None or [] = search everything."""
    if not doc_types:
        return None
    return MetadataFilters(
        filters=[MetadataFilter(key="doc_type", value=doc_type) for doc_type in doc_types],
        condition=FilterCondition.OR,
    )


def best_per_section(nodes: list[NodeWithScore], top_n: int = TOP_N) -> list[NodeWithScore]:
    """Two hits in one short section bring back two near-identical windows: keep the best per section."""
    unique: dict[tuple[str, str], NodeWithScore] = {}
    for node in sorted(nodes, key=lambda n: n.score or 0, reverse=True):
        unique.setdefault((node.node.metadata["file_name"], node.node.metadata["section"]), node)
    return list(unique.values())[:top_n]


def retrieve(question: str, doc_types: list[str] | None = None) -> list[NodeWithScore]:
    retriever = get_index().as_retriever(
        similarity_top_k=SIMILARITY_TOP_K, filters=doc_type_filter(doc_types)
    )
    window = MetadataReplacementPostProcessor(target_metadata_key="window")
    return best_per_section(window.postprocess_nodes(retriever.retrieve(question)))


def format_context(node: NodeWithScore) -> str:
    meta = node.node.metadata
    return f"[{meta['file_name']} | {meta['section']}]\n{node.node.get_content()}"
