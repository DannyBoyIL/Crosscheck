from llama_index.core.schema import NodeWithScore, TextNode

from crosscheck import config, docs


def sections():
    return docs.load_all_sections()


def test_headers_and_footers_are_removed():
    text = " ".join(section.text for section in sections())

    assert "All rights reserved" not in text
    assert "CONFIDENTIAL" not in text
    assert "Nimbus Analytics Ltd. |" not in text


def test_headings_become_section_titles_not_text():
    titles = [section.metadata["section"] for section in sections()]

    assert "Refunds > Annual plans" in titles
    assert not any(docs.HEADING.match(section.text.split(". ")[0]) for section in sections())


def test_every_section_knows_its_document_type():
    types = {section.metadata["file_name"]: section.metadata.get("doc_type") for section in sections()}

    assert set(types.values()) == {"policy", "sla", "handbook"}
    assert len(types) == len(list(config.DOCS_DIR.glob("*.txt")))


def node(file_name, section, score):
    return NodeWithScore(
        node=TextNode(text=section, metadata={"file_name": file_name, "section": section}), score=score
    )


def test_best_per_section_keeps_one_window_per_section_and_the_top_three():
    nodes = [
        node("a", "x", 0.9),
        node("a", "x", 0.8),
        node("a", "y", 0.7),
        node("b", "x", 0.6),
        node("b", "z", 0.5),
    ]

    kept = docs.best_per_section(nodes)

    assert [(n.node.metadata["file_name"], n.node.metadata["section"], n.score) for n in kept] == [
        ("a", "x", 0.9),
        ("a", "y", 0.7),
        ("b", "x", 0.6),
    ]


def test_the_sentence_splitter_can_read_its_nltk_data():
    """The index's sentence splitter loads NLTK data shipped inside LlamaIndex. NLTK refuses a file
    with more than one hard link, which is how uv installs on Linux unless UV_LINK_MODE=copy: this
    test fails in CI the way the live eval would, but for free."""
    from llama_index.core.utils import globals_helper

    assert "the" in globals_helper.stopwords
