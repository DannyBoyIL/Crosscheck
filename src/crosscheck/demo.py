"""Demo mode: what a public visitor may do (CROSSCHECK_DEMO=true, as on the server).

The example questions replay answers recorded from the real pipeline (data/demo/examples.json): free,
instant, open to anyone. Any other question goes to OpenAI live, which needs a personal access code and
stays under a daily cap per code and in total. Codes are handed out on request, one per person, so every
live call is attributable and any code can be revoked. A public link must never be an open API bill.

Same rules as Tally's demo. Counts live in memory: a restart starts a fresh day.

Re-record the examples after a change that alters their answers (calls OpenAI, under a cent):
    uv run python -m crosscheck.demo record
"""

import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime

from crosscheck import config

RECORDED_FILE = config.DATA_DIR / "demo" / "examples.json"


class DemoError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class AccessCode:
    name: str  # who the code was given to: logged with every live question
    code: str


def parse_access_codes(value: str | None) -> list[AccessCode]:
    """`dana:Xk29fq,acme-recruiter:p0Lw7e` -> codes. A malformed entry stops the app at startup."""
    codes = []
    for entry in (part.strip() for part in (value or "").split(",")):
        if not entry:
            continue
        name, _, code = entry.partition(":")
        if not name.strip() or len(code.strip()) < 6:
            # The name only: a code never goes into the logs.
            raise ValueError(
                f'CROSSCHECK_DEMO_ACCESS_CODES: "{name.strip() or "(no name)"}" needs name:code, 6+ chars'
            )
        codes.append(AccessCode(name.strip(), code.strip()))
    return codes


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    codes: tuple[AccessCode, ...] = ()
    per_code_daily_cap: int = 20
    daily_cap: int = 100
    requests_per_minute: int = 20
    request_access_url: str | None = None
    trust_proxy: bool = False  # behind Caddy: the visitor's address is the last X-Forwarded-For entry

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            enabled=env.get("CROSSCHECK_DEMO", "").lower() == "true",
            codes=tuple(parse_access_codes(env.get("CROSSCHECK_DEMO_ACCESS_CODES"))),
            per_code_daily_cap=int(env.get("CROSSCHECK_DEMO_PER_CODE_DAILY_CAP", 20)),
            daily_cap=int(env.get("CROSSCHECK_DEMO_DAILY_CAP", 100)),
            request_access_url=env.get("CROSSCHECK_DEMO_REQUEST_ACCESS_URL") or None,
            trust_proxy=env.get("CROSSCHECK_TRUST_PROXY", "").lower() == "true",
        )


def _same_secret(a: str, b: str) -> bool:
    # Hashing first makes the comparison constant-time whatever the lengths.
    return hmac.compare_digest(hashlib.sha256(a.encode()).digest(), hashlib.sha256(b.encode()).digest())


def utc_day() -> str:
    return datetime.now(UTC).date().isoformat()


class Policy:
    def __init__(self, settings: Settings, live_enabled: bool, today=utc_day, clock=time.monotonic):
        self.settings = settings
        self.live_enabled = live_enabled  # an API key is configured; without one the demo is replay-only
        self._today = today
        self._clock = clock
        self._day = today()
        self._total = 0
        self._by_name: dict[str, int] = defaultdict(int)
        self._requests: dict[str, deque[float]] = defaultdict(deque)

    def check_rate(self, visitor: str) -> None:
        """At most requests_per_minute questions a minute from one address, recorded or live."""
        now = self._clock()
        recent = self._requests[visitor]
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= self.settings.requests_per_minute:
            raise DemoError("Too many questions in a minute. Wait a moment and try again.", 429)
        recent.append(now)

    def allow_live(self, code: str | None) -> str:
        """The name behind the code, counted against today's caps. Raises DemoError if not allowed."""
        if not self.live_enabled:
            raise DemoError("This demo only answers the example questions; live answers are turned off.", 403)
        holder = next((c for c in self.settings.codes if code and _same_secret(code, c.code)), None)
        if holder is None:
            message = (
                "Your own questions go to OpenAI live, which needs an access code. Try the examples instead."
            )
            raise DemoError(message if not code else "That access code isn't valid.", 403)
        if self._day != self._today():
            self._day, self._total, self._by_name = self._today(), 0, defaultdict(int)
        if (
            self._by_name[holder.name] >= self.settings.per_code_daily_cap
            or self._total >= self.settings.daily_cap
        ):
            raise DemoError(
                "Today's live questions are used up. Try the examples, or come back tomorrow.", 429
            )
        self._by_name[holder.name] += 1
        self._total += 1
        return holder.name


def load_recorded() -> dict[str, dict]:
    """Recorded answers by question text."""
    if not RECORDED_FILE.exists():
        return {}
    return {answer["question"]: answer for answer in json.loads(RECORDED_FILE.read_text())}


def record() -> None:
    """Ask every example live and save the answers the demo replays."""
    from fastapi.testclient import TestClient

    from crosscheck import api

    client = TestClient(api.app)
    answers = []
    for example in api.EXAMPLES:
        response = client.post("/api/ask", json={"question": example["question"]})
        response.raise_for_status()
        answer = response.json()
        print(f"{answer['route']:5} {answer['answerable']!s:5} {answer['answer'][:90]}")
        answers.append(answer)
    RECORDED_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECORDED_FILE.write_text(json.dumps(answers, indent=2) + "\n")
    print(f"saved {RECORDED_FILE.relative_to(config.ROOT)}")


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["record"]:
        raise SystemExit("usage: python -m crosscheck.demo record")
    record()
