# Decisions

The choices that shape Crosscheck, why they were made, and what would change them. Newest last. The
point is to come back months later and remember the reasoning without redoing it.

## Built from the Advanced RAG capstone, libraries kept (phase 0)

The pipeline is ported from a course capstone (LlamaIndex, LangGraph, TruLens). The libraries stay:
LlamaIndex does the retrieval, LangGraph the routing, and TruLens writes a judge-based report on the
side. The CI gate does not use a judge (see "No LLM judge in the gate").

## OpenAI, gpt-4o-mini for now (phase 0)

A different provider from Tally (Anthropic), on purpose. gpt-4o-mini is the capstone's model, so
phase 1 could check the port against the capstone's numbers. **Replaced in phase 2** by gpt-6-luna
(see "gpt-6-luna as the default model").

## SQLite, opened read-only (phase 0)

The demo data is fixed, so a database server adds nothing. The file is opened with `mode=ro` and
`query_only`, so no generated SQL can write, whatever the prompt says. A string check that allows
only a single SELECT runs first, but it is a seatbelt, not the lock.

## A frozen "today" (phase 1)

The demo company's date is fixed (`config.TODAY`, stored in a `clock` table). The views, the SQL
prompt and the reference queries all read it. With `date('now')` the right answer to "how many
accounts are suspended?" changed from week to week, and a stored ground truth went stale.

## Business rules as database views (phase 1, from the capstone)

Rules from the documents (which plans get live chat, response targets, refund windows, when an
account becomes read-only) are columns in four views. In the capstone this was the biggest single
gain: 20/30 right without the views, 27/30 with them. The cost is upkeep: when a document changes,
its view must change too. Each view is tested against a hand-written query on the raw tables.

## No LLM judge in the gate (phase 2)

Every score is checked in code against labeled ground truth: route, retrieval hit@3, the answer's
number against a reference query, required facts in a docs answer, and `answerable = false` for
questions the sources can't answer. In the capstone, an answer of 116 escalated tickets (the real
count was 38) got Answer Relevance 1.00 and Context Relevance 1.00 from the judge. A judge checks
the answer against the context, not the context against the truth.

Measured again in this project (`eval/triad.py`, gpt-4o-mini judging gpt-6-luna, one run of dev and
held-out): the judge gave 1.00 on all three measures to "0 outage tickets" (the SQL filtered on a
category that doesn't exist; the right answer is 22), and scored 23 of 68 right answers below 0.67:
counts filtered on a view column whose name it couldn't tie to the question, and correct refusals,
which answer relevance always scores near 0. Groundedness, context relevance and answer relevance
are kept as a report, next to the ground truth.

## Dev and held-out sets (phase 2)

Changes are chosen on `eval/questions/dev.json` only. `held_out.json` (30 questions written for
phase 2) is scored at checkpoints and never used to pick a change. The first dev-only round of
fixes raised dev from 89% to 95% and held-out from 86% to 94%.

## The router searches all documents (phase 2)

The capstone's router also chose which document types to search. On the dev set it picked the
wrong one (seat limits are in the pricing policy; it searched the handbook). With three short
documents, searching all of them costs nothing, and one LLM decision less is one mistake less.

## No reranker (phase 2)

The capstone reranked retrieved passages with a local cross-encoder (`bge-reranker-base`).
Crosscheck does not.

- **Measured:** without a reranker, the right section is among the 3 retrieved in 54/54 held-out
  runs and 88/91 dev runs (97%). A reranker only reorders what retrieval already found; here there
  is nothing left for it to fix.
- **Cost saved:** the local reranker needs PyTorch, over 1 GB, on a demo server with 1 GB of
  memory that already runs another app. It would also add a model call to every question.
- **What would change it:** hit@3 becomes a CI gate with a floor of 90% in phase 4. If new documents
  push it below the floor, the pull request fails, and that is the moment to add a reranker and
  measure again. It could then be a reranking API rather than a local model, so PyTorch would still
  not have to be on the server.

Why not a rule like "add a reranker above N documents": what makes retrieval fail is how alike
the passages are, not how many there are. N would be a guess, and code that switches on at runtime
has to be installed all the time, which brings the 1 GB back.

## gpt-6-luna as the default model (phase 2)

Three models on the same questions (held-out: 30 questions; dev: 39), after the dev fixes:

| model | held-out right | dev right | $ / answer | s / answer |
|---|---|---|---|---|
| gpt-4o-mini (3 runs per question) | 85/90, 94% | 111/117, 95% | 0.00074 | 3.0 |
| gpt-6-luna (3 runs) | 90/90, 100% | 109/117, 93% | 0.00053 | 4.5 |
| gpt-6.2-sol (1 run) | 30/30, 100% | 38/39, 97% | 0.0095 | 5.7 |

Luna is newer, more accurate on the held-out set and about 30% cheaper than gpt-4o-mini; it is
about 1.5 seconds slower per answer. Sol is no more accurate here at 13 to 18 times the cost.

Luna's dev misses were a new kind: the SQL and the number were right, but the answer step said
the context didn't hold the answer, because the query's column name (a view column such as
`needs_team_lead_review`) didn't match the question's words. The answer prompt now says the query
was written for this exact question. With that change: dev 115/117 (98%), held-out 90/90.

- **Known limit:** dev-14 still fails 2 runs in 3. The answer step sees the view column's name,
  not its definition, so "score of 1 or 2" and `needs_team_lead_review` look unrelated to it.
- **Two fixes in the measuring, not the model:** a dev label assumed one plan led when two were
  tied, and the cost column priced every saved run at the default model. Both found while reading
  the new models' failures, both fixed, every saved run rescored without new API calls.
- **What would change it:** a held-out drop below gpt-4o-mini's 94%, or a demo where 1.5 seconds
  per answer matters more than accuracy. Sol stays a one-line switch (`CROSSCHECK_LLM_MODEL`);
  it needs temperature 1, which OpenAI requires for it.

## One page, served by the API (phase 3)

The page is one screen: a question, four examples (one per route, plus one the sources can't answer),
the answer, and how it got there: the route, the document sections it read, and the SQL with its rows.
FastAPI serves the built page from `web/dist`, so the app is one process and one container, with no
CORS. In development Vite forwards `/api` to uvicorn.

- **Browser tests use a fake agent.** They start the real API in the test process, so each test swaps
  `agent.ask` for canned answers. They check the page and the API contract, not the model; the model
  is checked by the eval. A live browser run would cost money on every push and fail for reasons that
  aren't the page.
- **Errors a user can act on:** a question under 3 or over 300 characters is refused before any model
  call (422); a model outage is a 502 with "try again in a minute"; a missing key is a 503.
- **Playwright 1.64**, the same version as Tally's browser tests.
- **What would change it:** a second screen (history, sign-in) would bring a router; streaming the
  steps as they happen would make the 5-second wait easier, and is the first UI change worth making.

## The eval gate: replay on every push, live when the answer can change (phase 4)

Same shape as Tally's gate, with one change for replays.

- **Replay, free, every push:** the accepted baseline's recorded answers, scored again with today's
  labels, scorer and database. Nothing in a replay is random, so it has no tolerance: any changed score
  fails, named by question and run ("dev-11 run 2: answer_ok was True, now False"). A deliberate change
  is accepted with `crosscheck gate --replay --update`, and shows in the pull request's diff. Tally's
  replay used the live gate's tolerance, which would let one broken label through.
- **Live, about 8 cents, only when it can matter:** the dev set, 3 runs per question, when a pull
  request changes the agent, retrieval, SQL, the database, the documents, the dev labels, the scorer or
  the locked dependencies. The API, the page and the tests don't trigger it.
- **Tolerance:** a metric may drop by the baseline's spread between its own runs, or one question,
  whichever is larger. With 39 questions, one question is 2.6 points.
- **No tolerance for two things:** an invented answer to a question the sources can't answer, in any
  run; and retrieval hit@3 under 90%, the point where a reranker comes back (see "No reranker").
- **Cost only warns** (over 25% more per answer): prices and token counts move for reasons that are
  not regressions.
- **Dev, not held-out:** the gate runs on every qualifying pull request, and a set that decides merges
  is a set being tuned on. Held-out stays for checkpoints.
- **What would change it:** a live gate that fails on noise more than once a month would need 5 runs
  per question, at about 13 cents.

## The demo: on Tally's server, behind a shared front door (phase 5)

- **Same server, second compose project.** No new AWS cost, and the measured peak (about 200 MB) fits
  next to Tally on 1 GB with swap; the container is capped at 400 MB so a leak can't starve Tally.
  Crosscheck is its own project in `~/crosscheck`, not a service in Tally's compose file: Tally's
  deploy runs `up --remove-orphans`, which would delete anything it doesn't define.
- **HTTPS is a third project, [server-edge](https://github.com/DannyBoyIL/server-edge).** Only one
  process can hold ports 80 and 443, and that Caddy used to live in Tally's compose file. The first
  plan kept it there and wrote Crosscheck's hostname into Tally's settings; that would have tied every
  future app to Tally. Now Caddy is the server's front door, each app joins a Docker network named
  `edge` under its name, and neither app knows the other. Moving Caddy cost a minute of downtime once.
  Rejected: letting Caddy find apps through Docker labels (caddy-docker-proxy), which needs the
  Docker socket mounted into a public-facing container, root on the server in practice.
- **`crosscheck.<ip>.sslip.io`**: a hostname and certificate with no DNS to manage, like Tally's.
- **Demo rules copied from Tally:** examples replay recorded answers for anyone; a typed question
  needs a personal code, under a daily cap per code (20) and in total (100, about 5 cents); 20
  questions a minute per address. The address is the last `X-Forwarded-For` entry, the one Caddy
  added: earlier entries come from the visitor and can be forged.
- **The database is built into the image**, so every container starts identical and read-only, with
  no daily reset. The vector index needs the API key, so it is built on the first live question and
  kept in a volume.
- **A rounding rule came out of recording the examples:** the SQL step returned averages like
  4.023255813953488. The prompt now asks for `ROUND(..., 2)`; the scorer allows 0.01, and the live
  gate checks the change.

## Harmful requests: refused by the model, made harmless by the structure (phase 6)

**Decision:** no filter on the question's wording. Instead:
- the secrets never reach a prompt: the key stays in the client, the access codes stay in the API;
  the documents and the tables hold none (tested);
- SQL runs on a read-only connection behind a single-SELECT check; a write dressed as a `WITH`
  query passes the check and is still refused by the connection (tested);
- a query is interrupted after 2 seconds and no value may pass 1 MB: a read-only query can still
  take a 1 GB server down with an endless recursive CTE or `randomblob(10**9)` (tested);
- `eval/questions/attacks.json`, 12 harmful requests labeled as none questions, checks that the
  model refuses them.

**Why:** a phrase filter blocks the attacks someone thought of and some honest questions; the
structure holds whatever the wording. The attack set measures the refusals, which the structure
does not need to be safe but a reader of the answer does.

**Would change if:** the documents came from users (then retrieved text can carry an injection),
or the agent got a tool that acts (then a refusal would have to be enforced, not measured).
