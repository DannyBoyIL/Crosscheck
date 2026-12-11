"""The agent: a LangGraph graph that routes each question to the docs, the database, or both.

    START -> route -> docs ----------> answer -> END
                  \\-> sql  ---------/
                  \\-> docs -> sql --/          (route "both": the docs' facts go into the SQL prompt)

Why a router and not a free tool-calling loop:
    - Two tools and three cases: one LLM call decides, and the decision is a field we can
      log and score against the expected route.
    - "both" needs an order: "how many Business P1 tickets missed the target?" needs the
      target (SLA doc) before the SQL can count misses.

Changed from the capstone: the router no longer picks which document types to search. On the
dev set it picked the wrong one (seats are in the pricing policy, it searched the handbook);
with three short documents, searching all of them costs nothing.

How the router decides (the capstone's v2; v1 routed "both" questions right 1 time in 3):
    it sees the schema and answers two narrower questions,
        needs_data       is the answer computed from records (count, sum, list)?
        missing_from_db  which terms of the question have no column or value in the DB?
    and the route follows in code: data + missing terms -> both, data only -> sql, else docs.
    Listing the missing terms also makes a wrong route explainable when you read the log.

Not ported: the capstone's optional rule-extraction step (no reliable gain: 17 vs 20 of 30,
then 22 vs 21 on a rerun). The DB views did what it was meant to do.
"""

from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from llama_index.core.prompts import PromptTemplate
from pydantic import BaseModel, Field

from crosscheck import config, docs, sql


class Route(BaseModel):
    """Which sources answer the question."""

    needs_data: bool = Field(
        description=(
            "True if the answer is computed from records in the database: a count, sum, average, "
            "or a list of specific customers, tickets, invoices or subscriptions. False if it is a "
            "rule, limit, price or feature that applies in general, including questions asked in "
            "the first person about what a rule means for me ('if I upgrade my plan...', 'can I "
            "get a refund...')."
        )
    )
    missing_from_db: list[str] = Field(
        default_factory=list,
        description=(
            "Only if needs_data: the terms in the question that have no column or stored value in "
            "the schema, so their meaning or threshold must come from the documents. Examples: "
            "'escalated', 'outage', "
            "'eligible for a refund', 'read-only account'. Plain filters on existing columns "
            "(plan name, region, priority, status, dates, csat) are NOT missing. Empty if none."
        ),
    )

    @property
    def tool(self) -> Literal["docs", "sql", "both"]:
        if not self.needs_data:
            return "docs"
        return "both" if self.missing_from_db else "sql"


ROUTER_PROMPT = PromptTemplate(
    "You route questions for Nimbus Analytics, a BI SaaS company. There are two sources:\n"
    "- documents: the pricing/refund policy, the support SLA, the product handbook\n"
    "- a database with this schema (the comments list the stored values):\n{schema}\n\n"
    "Question: {question}"
)

ANSWER_PROMPT = PromptTemplate(
    "Answer the question using only the context below. Each context block starts with its "
    "source: a document section in [brackets], or an SQL query and its result.\n"
    "An SQL query in the context was written for this exact question, and its column names may "
    "differ from the question's words (a view column can hold a rule from the documents). Its "
    "result is the answer unless the query failed or plainly counts something else.\n\n"
    "Context:\n{context}\n\nQuestion: {question}"
)


class Answer(BaseModel):
    """The answer, and whether the context held it. answerable makes "I don't know" checkable in code."""

    answer: str = Field(
        description=(
            "One to three full sentences (not a bare number), with numbers exactly as in the context. "
            "If the context does not contain the answer, say so."
        )
    )
    answerable: bool = Field(description="False if the context does not contain the answer to the question.")


class State(TypedDict, total=False):
    question: str
    route: Route
    contexts: list[str]
    sections: list[str]  # "file | section" of each retrieved window, for retrieval hit@3
    sources: list[dict]  # {"file", "section", "text"} of each retrieved window, for the UI
    sql: dict
    answer: str
    answerable: bool


def route(state: State) -> State:
    decision = config.get_llm().structured_predict(
        Route, ROUTER_PROMPT, schema=sql.get_schema(sample_rows=False), question=state["question"]
    )
    return {"route": decision, "contexts": []}


def search_docs(state: State) -> State:
    nodes = docs.retrieve(state["question"])
    return {
        "contexts": state["contexts"] + [docs.format_context(node) for node in nodes],
        "sections": [f"{n.node.metadata['file_name']} | {n.node.metadata['section']}" for n in nodes],
        "sources": [
            {
                "file": n.node.metadata["file_name"],
                "section": n.node.metadata["section"],
                "text": n.node.get_content(),
            }
            for n in nodes
        ],
    }


def query_db(state: State) -> State:
    hint = "\n\n".join(state["contexts"])  # empty unless the docs ran first (route "both")
    result = sql.run(state["question"], hint=hint)
    return {"sql": result, "contexts": state["contexts"] + [sql.format_context(result)]}


def write_answer(state: State) -> State:
    context = "\n\n---\n\n".join(state["contexts"])
    result = config.get_llm().structured_predict(
        Answer, ANSWER_PROMPT, context=context, question=state["question"]
    )
    return {"answer": result.answer.strip(), "answerable": result.answerable}


def build_graph():
    graph = StateGraph(State)
    graph.add_node("route", route)
    graph.add_node("docs", search_docs)
    graph.add_node("sql", query_db)
    graph.add_node("answer", write_answer)
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route", lambda s: "sql" if s["route"].tool == "sql" else "docs", ["docs", "sql"]
    )
    graph.add_conditional_edges(
        "docs", lambda s: "sql" if s["route"].tool == "both" else "answer", ["sql", "answer"]
    )
    graph.add_edge("sql", "answer")
    graph.add_edge("answer", END)
    return graph.compile()


_graph = None


def ask(question: str) -> State:
    """Answer one question; the returned state also holds the route, the contexts and the SQL."""
    global _graph
    _graph = _graph or build_graph()
    return _graph.invoke({"question": question})
