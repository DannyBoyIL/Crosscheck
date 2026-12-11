"""The demo company's database: Nimbus Analytics, a made-up BI SaaS (ported from the capstone).

    plans          4 rows    price, seat limit, uptime SLA - the same numbers as the pricing doc
    customers     60 rows    company, country, region (EU/US), industry, signup date
    subscriptions            one per customer: plan, monthly/annual, seats, active/cancelled
    invoices                 monthly or annual invoices: paid / overdue / refunded
    tickets                  support tickets: priority P1-P4, category, first response minutes, CSAT
    clock          1 row     the frozen "today" (config.TODAY) that every date rule reads

The docs and the DB overlap on purpose: "how many P1 tickets from Business customers missed
the first response target?" needs the target from the SLA doc and the counts from the DB.

The views hold the docs' business rules as columns (plan_features, subscription_dates,
invoice_aging, ticket_sla). In the capstone they were the biggest single gain: the LLM could
not reliably derive these rules at question time (20/30 right without them, 27/30 with).

Seeded, so every build gives the same database:  uv run python -m crosscheck.database
"""

import random
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from crosscheck.config import DB_PATH, TODAY

PLANS = [  # plan_id, name, monthly_price_usd, seat_limit, uptime_sla_pct
    (1, "Starter", 29, 3, None),
    (2, "Team", 99, 10, None),
    (3, "Business", 399, 50, 99.9),
    (4, "Enterprise", 1500, None, 99.95),
]
COUNTRIES = {"EU": ["Germany", "France", "Netherlands", "Spain", "Israel"], "US": ["United States", "Canada"]}
INDUSTRIES = ["Retail", "Fintech", "Healthcare", "Logistics", "Media", "Education"]
WORDS = [
    "North",
    "Blue",
    "Peak",
    "River",
    "Bright",
    "Iron",
    "Cedar",
    "Nova",
    "Delta",
    "Atlas",
    "Lumen",
    "Harbor",
]
SUFFIXES = ["Labs", "Group", "Systems", "Health", "Logistics", "Retail", "Pay", "Media", "Works", "Analytics"]
MANAGERS = ["Dana Levi", "Omar Haddad", "Julia Weber", "Sam Carter"]
CATEGORIES = ["billing", "connector", "dashboard", "sso", "api", "how-to"]
# Typical first response (minutes) per priority; plans and luck move it around
BASE_RESPONSE = {"P1": 40, "P2": 150, "P3": 600, "P4": 1500}
PLAN_SPEED = {1: 2.0, 2: 1.4, 3: 0.8, 4: 0.5}
DATA_UNTIL = date(2026, 10, 1)  # records are generated up to this day

SCHEMA = """
CREATE TABLE plans (
    plan_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,            -- 'Starter', 'Team', 'Business' or 'Enterprise'
    monthly_price_usd REAL NOT NULL,
    seat_limit INTEGER,            -- NULL = unlimited
    uptime_sla_pct REAL            -- NULL = no uptime commitment
);
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY, company TEXT NOT NULL, country TEXT, region TEXT,  -- 'EU' or 'US'
    industry TEXT, signup_date TEXT, account_manager TEXT
);
CREATE TABLE subscriptions (
    subscription_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers,
    plan_id INTEGER REFERENCES plans, billing_cycle TEXT,  -- 'monthly' or 'annual'
    seats INTEGER, start_date TEXT, end_date TEXT,          -- end_date NULL = still running
    status TEXT                                             -- 'active' or 'cancelled'
);
CREATE TABLE invoices (
    invoice_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers,
    issue_date TEXT, due_date TEXT, amount_usd REAL,
    status TEXT                                             -- 'paid', 'overdue' or 'refunded'
);
CREATE TABLE clock (
    today TEXT NOT NULL            -- the demo's frozen "today": use it instead of date('now')
);
CREATE TABLE tickets (
    ticket_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers,
    opened_at TEXT, priority TEXT,                          -- 'P1' (outage) .. 'P4' (question)
    category TEXT, status TEXT,                             -- 'open' or 'closed'
    first_response_minutes INTEGER, resolved_at TEXT,
    csat INTEGER                                            -- 1-5 survey score, NULL = no answer
);
"""

# Business rules from the docs, as views (part 8). The docs stay the source of truth: these
# are copies, so a change to a doc means a change here. Each column names its doc section.
# Rebuilt on every run (DROP + CREATE), so they also land on an existing database.
VIEWS = """
DROP VIEW IF EXISTS plan_features;
CREATE VIEW plan_features AS  -- one row per plan: features, limits and response targets from the docs
SELECT plan_id, name,
    name IN ('Team', 'Business', 'Enterprise') AS live_chat,      -- 1/0. support_sla 1
    name = 'Enterprise' AS phone_support,                         -- support_sla 1
    name IN ('Business', 'Enterprise') AS p1_target_24x7,         -- support_sla 3.2; other targets: business hours
    CASE name WHEN 'Enterprise' THEN 15 WHEN 'Business' THEN 30 WHEN 'Team' THEN 240 ELSE 480 END AS p1_target_minutes,
    CASE name WHEN 'Enterprise' THEN 60 WHEN 'Business' THEN 120 WHEN 'Team' THEN 480 ELSE 1440 END AS p2_target_minutes,
    CASE name WHEN 'Enterprise' THEN 240 WHEN 'Business' THEN 480 WHEN 'Team' THEN 1440 ELSE 2880 END AS p3_target_minutes,
    2880 AS p4_target_minutes,                                    -- "2 business days", taken as 2880 minutes
    name IN ('Business', 'Enterprise') AS sso,                    -- handbook 4.1
    name = 'Enterprise' AS scim_provisioning,                     -- handbook 4.1
    name = 'Enterprise' AS audit_log,                             -- handbook 4.2
    name <> 'Starter' AS scheduled_reports,                       -- handbook 3.2
    CASE name WHEN 'Team' THEN 2000 WHEN 'Business' THEN 10000 WHEN 'Enterprise' THEN 50000 ELSE 0 END AS monthly_report_credits,
    name IN ('Business', 'Enterprise') AS metric_alerts,          -- handbook 3.3
    name <> 'Starter' AS public_dashboard_links,                  -- handbook 3.1
    CASE name WHEN 'Starter' THEN 2 WHEN 'Team' THEN 5 END AS connector_limit,  -- NULL = unlimited. handbook 2.1
    CASE name WHEN 'Starter' THEN 1440 WHEN 'Team' THEN 60 ELSE 15 END AS sync_every_minutes,  -- handbook 2.2
    CASE name WHEN 'Starter' THEN 60 WHEN 'Team' THEN 300 WHEN 'Business' THEN 1000 ELSE 5000 END AS api_requests_per_minute,  -- handbook 6.1
    CASE name WHEN 'Starter' THEN 90 WHEN 'Team' THEN 365 WHEN 'Business' THEN 1095 END AS retention_days  -- NULL = per contract. handbook 5
FROM plans;

DROP VIEW IF EXISTS subscription_dates;
CREATE VIEW subscription_dates AS  -- billing periods, renewals and the date rules of pricing_and_refund_policy
WITH today AS (SELECT today AS d FROM clock),
periods AS (
    SELECT s.*, today.d AS today,
        CASE billing_cycle
            WHEN 'annual' THEN CAST(strftime('%Y', today.d) AS INT) - CAST(strftime('%Y', start_date) AS INT)
                               - (strftime('%m-%d', today.d) < strftime('%m-%d', start_date))
            ELSE (CAST(strftime('%Y', today.d) AS INT) - CAST(strftime('%Y', start_date) AS INT)) * 12
                 + CAST(strftime('%m', today.d) AS INT) - CAST(strftime('%m', start_date) AS INT)
                 - (strftime('%d', today.d) < strftime('%d', start_date))
        END AS periods_done
    FROM subscriptions s, today
),
dated AS (
    SELECT *,
        date(start_date, '+' || periods_done || CASE billing_cycle WHEN 'annual' THEN ' years' ELSE ' months' END)
            AS current_period_start,
        date(start_date, '+' || (periods_done + 1) || CASE billing_cycle WHEN 'annual' THEN ' years' ELSE ' months' END)
            AS next_period_start
    FROM periods
)
SELECT subscription_id, customer_id, plan_id, billing_cycle, status, start_date, end_date,
    CASE WHEN status = 'active' THEN current_period_start END AS current_period_start,  -- latest start or renewal date
    CASE WHEN status = 'active' THEN next_period_start END AS next_renewal_date,  -- NULL when cancelled
    status = 'active' AND billing_cycle = 'annual'
        AND julianday(today) - julianday(current_period_start) <= 30 AS in_annual_refund_window,  -- policy 4.2
    status = 'active' AND billing_cycle = 'monthly'
        AND julianday(today) - julianday(start_date) <= 14 AS in_new_customer_refund_window,      -- policy 4.1
    date(end_date, '+30 days') AS data_deletion_date,             -- policy 5.3, end_date = end of paid period
    status = 'cancelled' AND date(end_date, '+30 days') < today AS data_deleted
FROM dated;

DROP VIEW IF EXISTS invoice_aging;
CREATE VIEW invoice_aging AS  -- pricing_and_refund_policy 3.2, counted in days past the due date
SELECT invoice_id, customer_id, issue_date, due_date, amount_usd, status,
    CASE WHEN status = 'overdue' THEN CAST(julianday((SELECT today FROM clock)) - julianday(due_date) AS INT)
    END AS days_past_due,
    CASE WHEN status <> 'overdue' THEN 'none'
         WHEN julianday((SELECT today FROM clock)) - julianday(due_date) > 45 THEN 'suspended'
         WHEN julianday((SELECT today FROM clock)) - julianday(due_date) > 14 THEN 'read-only'
         ELSE 'reminders'
    END AS account_effect                                         -- 'none', 'reminders', 'read-only' or 'suspended'
FROM invoices;

DROP VIEW IF EXISTS ticket_sla;
CREATE VIEW ticket_sla AS  -- each ticket against its plan's first response target (support_sla 3, 4, 6)
SELECT t.ticket_id, t.customer_id, p.name AS plan_name, t.priority, t.status, t.opened_at,
    t.first_response_minutes,
    CASE t.priority WHEN 'P1' THEN f.p1_target_minutes WHEN 'P2' THEN f.p2_target_minutes
                    WHEN 'P3' THEN f.p3_target_minutes ELSE f.p4_target_minutes END AS target_minutes,
    -- first_response_minutes is wall-clock time; only 24/7 targets are, the rest count business
    -- hours, so this overstates misses outside business hours
    t.first_response_minutes > CASE t.priority WHEN 'P1' THEN f.p1_target_minutes WHEN 'P2' THEN f.p2_target_minutes
                    WHEN 'P3' THEN f.p3_target_minutes ELSE f.p4_target_minutes END AS missed_target,  -- = escalated (support_sla 4)
    t.csat,
    t.csat IN (1, 2) AS needs_team_lead_review                    -- support_sla 6
FROM tickets t
JOIN subscriptions s USING (customer_id)                          -- one subscription per customer here
JOIN plans p USING (plan_id)
JOIN plan_features f USING (plan_id);
"""


def random_day(start, end):
    return start + timedelta(days=random.randrange((end - start).days))


def build(conn, today):
    random.seed(7)  # every build gives the same database
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO clock VALUES (?)", (today,))
    conn.executemany("INSERT INTO plans VALUES (?,?,?,?,?)", PLANS)
    names = random.sample([f"{w} {s}" for w in WORDS for s in SUFFIXES], 60)
    invoice_id = ticket_id = 0
    for customer_id, company in enumerate(names, 1):
        region = random.choices(["EU", "US"], weights=[3, 2])[0]
        signup = random_day(date(2024, 1, 1), date(2026, 6, 1))
        conn.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?,?)",
            (
                customer_id,
                company,
                random.choice(COUNTRIES[region]),
                region,
                random.choice(INDUSTRIES),
                signup.isoformat(),
                random.choice(MANAGERS),
            ),
        )

        plan_id, _, price, seat_limit, _ = random.choices(PLANS, weights=[20, 20, 12, 6])[0]
        cycle = "annual" if plan_id == 4 else random.choice(["monthly", "annual"])
        seats = random.randint(1, seat_limit) if seat_limit else random.randint(60, 400)
        cancelled = random.random() < 0.15
        end = random_day(signup + timedelta(days=60), DATA_UNTIL) if cancelled else None
        conn.execute(
            "INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?)",
            (
                customer_id,
                customer_id,
                plan_id,
                cycle,
                seats,
                signup.isoformat(),
                end and end.isoformat(),
                "cancelled" if cancelled else "active",
            ),
        )

        # Invoices: every month (or year) from signup until cancellation / today
        step, amount = (30, price) if cycle == "monthly" else (365, price * (12 if plan_id == 4 else 10))
        day = signup
        while day < (end or DATA_UNTIL):
            invoice_id += 1
            due = day + timedelta(days=30 if cycle == "annual" else 0)
            recent = (DATA_UNTIL - due).days < 60
            status = random.choices(["paid", "overdue", "refunded"], weights=[90, 8 if recent else 0, 2])[0]
            conn.execute(
                "INSERT INTO invoices VALUES (?,?,?,?,?,?)",
                (invoice_id, customer_id, day.isoformat(), due.isoformat(), amount, status),
            )
            day += timedelta(days=step)

        # Tickets: bigger plans file more tickets
        for _ in range(random.randint(1, 4) * plan_id):
            ticket_id += 1
            opened = datetime.combine(random_day(signup, end or DATA_UNTIL), datetime.min.time()) + timedelta(
                minutes=random.randrange(24 * 60)
            )
            priority = random.choices(["P1", "P2", "P3", "P4"], weights=[1, 3, 6, 6])[0]
            response = int(BASE_RESPONSE[priority] * PLAN_SPEED[plan_id] * random.lognormvariate(0, 0.6))
            closed = random.random() < 0.9
            resolved = opened + timedelta(minutes=response * random.uniform(2, 20)) if closed else None
            csat = (
                random.choices([1, 2, 3, 4, 5], weights=[1, 1, 2, 5, 7])[0]
                if closed and random.random() < 0.7
                else None
            )
            conn.execute(
                "INSERT INTO tickets VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    ticket_id,
                    customer_id,
                    opened.isoformat(sep=" ", timespec="minutes"),
                    priority,
                    random.choice(CATEGORIES),
                    "closed" if closed else "open",
                    response,
                    resolved and resolved.isoformat(sep=" ", timespec="minutes"),
                    csat,
                ),
            )
    conn.executescript(VIEWS)
    conn.commit()


def create(path: Path = DB_PATH, today: str = TODAY) -> Path:
    """Build the database from scratch at path (an existing file is replaced)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with sqlite3.connect(path) as conn:
        build(conn, today)
    conn.close()
    return path


def ensure(path: Path = DB_PATH) -> Path:
    return path if path.exists() else create(path)


if __name__ == "__main__":
    create()
    with sqlite3.connect(DB_PATH) as conn:
        for name, kind in conn.execute(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view')"
        ):
            count = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            print(f"  {kind:5} {name:18} {count:5} rows")
