"""The agent: a LangGraph graph that routes each question to the docs, the database, or both.

    START -> route -> docs ----------> answer -> END
                  \\-> sql  ---------/
                  \\-> docs -> sql --/          (route "both": the docs' facts go into the SQL prompt)

Why a router and not a free tool-calling loop:
    - Two tools and three cases: one LLM call decides, and the decision is a field we can
      log and score against the expected route.
    - "both" needs an order: "how many Business P1 tickets missed the target?" needs the
      target (SLA doc) before the SQL can count misses.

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

DocType = Literal["policy", "sla", "handbook"]


class Route(BaseModel):
    """Which sources answer the question."""

    needs_data: bool = Field(
        description=(
            "True if the answer is computed from records in the database: a count, sum, average, "
            "or a list of specific customers, tickets, invoices or subscriptions. False if it is a "
            "rule, limit, price or feature that applies in general."
        )
    )
    missing_from_db: list[str] = Field(
        default_factory=list,
        description=(
            "Only if needs_data: the terms in the question that have no column or stored value in "
            "the schema, so their meaning or threshold must come from the documents. Examples: "
            "'missed the response target' (there is no target column), 'escalated', 'outage', "
            "'eligible for a refund', 'read-only account'. Plain filters on existing columns "
            "(plan name, region, priority, status, dates, csat) are NOT missing. Empty if none."
        ),
    )
    doc_types: list[DocType] = Field(
        default_factory=list,
        description=(
            "Only for docs/both: which documents to search. policy = pricing, billing, refunds, "
            "plan changes. sla = support channels, ticket priorities, response targets, uptime, "
            "service credits, CSAT. handbook = product features, connectors, limits, security, "
            "retention, API, onboarding. Empty = search all."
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

ANSWER_PROMPT = (
    "Answer the question using only the context below. Each context block starts with its "
    "source: a document section in [brackets], or an SQL query and its result.\n"
    "Answer in one to three full sentences (not a bare number), with numbers exactly as in the "
    "context. If the context does not contain the answer, say so.\n\n"
    "Context:\n{context}\n\nQuestion: {question}\nAnswer:"
)


class State(TypedDict, total=False):
    question: str
    route: Route
    contexts: list[str]
    sql: dict
    answer: str


def route(state: State) -> State:
    decision = config.get_llm().structured_predict(
        Route, ROUTER_PROMPT, schema=sql.get_schema(sample_rows=False), question=state["question"]
    )
    return {"route": decision, "contexts": []}


def search_docs(state: State) -> State:
    nodes = docs.retrieve(state["question"], state["route"].doc_types)
    return {"contexts": state["contexts"] + [docs.format_context(node) for node in nodes]}


def query_db(state: State) -> State:
    hint = "\n\n".join(state["contexts"])  # empty unless the docs ran first (route "both")
    result = sql.run(state["question"], hint=hint)
    return {"sql": result, "contexts": state["contexts"] + [sql.format_context(result)]}


def write_answer(state: State) -> State:
    context = "\n\n---\n\n".join(state["contexts"])
    prompt = ANSWER_PROMPT.format(context=context, question=state["question"])
    return {"answer": config.get_llm().complete(prompt).text.strip()}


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
