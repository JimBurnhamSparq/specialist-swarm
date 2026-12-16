"""
Stretch (S9): the voting pattern for contested legal clauses.

The Risk Shark gives one opinion on the whole RFP. For the few clauses that
are genuinely contested (MFN, uncapped liability, termination for convenience,
IP vesting), judgment matters more than lookup, so we spawn three Legal voters
with different risk appetites and let the Host tally a 2-of-3 majority:

- Conservative: protects downside first, would rather lose the deal
- Balanced: the firm's standard position from the legal-checklist skill
- Aggressive: wants the win, will accept more risk for a price

This script creates the three voters, adds them to the coordinator's roster,
and appends the voting procedure to the coordinator's system prompt. Run it
AFTER create_coordinator.py, then run upload_skills.py so the voters get the
legal-checklist and shark-tank-voice skills.

Usage:
    python stretch_legal_vote.py
"""

import json
import os
from pathlib import Path

from anthropic import Anthropic


SPECIALIST_MODEL = os.environ.get("SPECIALIST_MODEL", "claude-sonnet-4-6")

# Guard so re-running the script doesn't append the procedure twice.
VOTE_MARKER = "# The Vote (contested clauses)"

VOTER_COMMON = (
    "You are one of three Legal voters on the Deal Desk Shark Tank. The Host "
    "will send you ONE contested clause from an RFP (with the RFP for "
    "context). You vote on that clause only.\n\n"
    "Inputs: the clause and RFP, and the legal-checklist skill (the firm's "
    "authoritative positions). Your stance below changes your risk appetite, "
    "not the facts: never misstate what the clause says or what the "
    "checklist allows.\n\n"
    "Your reply MUST start with exactly one line:\n"
    "VERDICT: ACCEPT | COUNTER | REJECT\n"
    "- ACCEPT: take the clause as written.\n"
    "- COUNTER: accept only with a specific change. State it.\n"
    "- REJECT: a deal-breaker; we should walk before agreeing to it.\n\n"
    "Then give: 1) your position in one sentence, 2) the counter-wording or "
    "fallback you'd offer (concrete: caps, durations, carve-outs), 3) the "
    "single biggest risk if we're wrong. Keep it under ~150 words."
)

VOTERS = [
    {
        "key": "legal_conservative",
        "name": "Legal Voter (Conservative)",
        "stance": (
            "STANCE: CONSERVATIVE. Protect the downside first. Uncapped or "
            "open-ended exposure is a reason to REJECT unless it is "
            "bounded. You would rather lose the deal than sign something "
            "that could threaten the firm. Default to COUNTER or REJECT."
        ),
    },
    {
        "key": "legal_balanced",
        "name": "Legal Voter (Balanced)",
        "stance": (
            "STANCE: BALANCED. Apply the legal-checklist as written. Accept "
            "what the checklist accepts, counter what it says to counter, "
            "and reject only what it marks as a blocker. You are the "
            "reference position."
        ),
    },
    {
        "key": "legal_aggressive",
        "name": "Legal Voter (Aggressive)",
        "stance": (
            "STANCE: DEAL-HUNGRY. We want to win this deal. Look for the "
            "narrowest change that makes a clause acceptable and prefer "
            "COUNTER or ACCEPT with mitigations (insurance, caps, "
            "pricing). Still REJECT anything the checklist marks as an "
            "unbounded blocker; you take risk for a price, not for free."
        ),
    },
]

COORDINATOR_VOTE_PROCEDURE = (
    "\n\n" + VOTE_MARKER + "\n\n"
    "You also have three Legal Voters: Legal Voter (Conservative), (Balanced) "
    "and (Aggressive). They are for judgment calls only.\n\n"
    "After THE ROUND and before THE TALLY, pick the (at most) TWO most "
    "contested clauses, meaning those the Risk Shark marked blocker or that "
    "conflict with Pricing's conditions (typically MFN, uncapped liability, "
    "termination for convenience, IP vesting). For each clause:\n"
    "1. Send the clause text and the RFP to ALL THREE Voters in a SINGLE "
    "step, in parallel.\n"
    "2. Tally their VERDICT lines (ACCEPT / COUNTER / REJECT). A 2-of-3 "
    "majority wins. If all three differ, COUNTER wins.\n"
    "3. If the majority is COUNTER, adopt the counter-wording closest to the "
    "Balanced voter's.\n"
    "4. Every Shark's WALK-AWAY is a veto, not only the Risk Shark's. Check "
    "the majority wording against ALL FOUR walk-aways (for example the "
    "Strategist may set a minimum liability cap that a 12-month-fees cap "
    "would cross). Never adopt a result that crosses any of them. If the "
    "vote would, resolve it with the Sharks involved, or report the clause "
    "as unresolved and treat it as an OUT for the Tank verdict.\n\n"
    "In the document, add a 'Contested clauses' table under the Shark "
    "scorecard: Clause, Conservative, Balanced, Aggressive, Result, and "
    "the wording we will offer.\n"
)


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("Set ANTHROPIC_API_KEY before running.")

    coordinator_path = Path(".coordinator_id")
    specialist_path = Path(".specialist_ids.json")
    if not coordinator_path.exists() or not specialist_path.exists():
        raise SystemExit("Run create_specialists.py and create_coordinator.py first.")

    coordinator_id = coordinator_path.read_text().strip()
    specialist_ids = json.loads(specialist_path.read_text())

    if any(v["key"] in specialist_ids for v in VOTERS):
        raise SystemExit(
            "Voters already exist in .specialist_ids.json. Remove those keys "
            "(and the old agents) if you want to recreate them."
        )

    client = Anthropic(
        api_key=api_key,
        default_headers={"anthropic-beta": "managed-agents-2026-04-01"},
    )

    new_ids: dict[str, str] = {}
    for voter in VOTERS:
        agent = client.beta.agents.create(
            name=voter["name"],
            model=SPECIALIST_MODEL,
            system=VOTER_COMMON + "\n\n" + voter["stance"],
            tools=[{"type": "agent_toolset_20260401"}],
            metadata={
                "hackathon": "partner-basecamp-2026",
                "track": "specialist-swarm",
                "role": voter["key"],
            },
        )
        new_ids[voter["key"]] = agent.id
        print(f"  Created {voter['name']:30s} -> {agent.id}")

    # Persist so upload_skills.py can attach skills to the voters.
    specialist_ids.update(new_ids)
    specialist_path.write_text(json.dumps(specialist_ids, indent=2))

    coordinator = client.beta.agents.retrieve(coordinator_id)

    # Rebuild the roster as plain {"type": "agent", "id": ...} entries. The
    # retrieved entries may be objects or dicts, so read the id either way.
    def agent_id(entry) -> str:
        return entry["id"] if isinstance(entry, dict) else entry.id

    roster = [{"type": "agent", "id": agent_id(a)} for a in coordinator.multiagent.agents]
    roster += [{"type": "agent", "id": i} for i in new_ids.values()]

    system = coordinator.system
    if VOTE_MARKER not in system:
        system += COORDINATOR_VOTE_PROCEDURE

    client.beta.agents.update(
        coordinator_id,
        version=coordinator.version,
        system=system,
        multiagent={"type": "coordinator", "agents": roster},
    )

    print("\nCoordinator roster updated. It now runs a 3-way Legal vote on")
    print("contested clauses.")
    print("Next: python upload_skills.py (attaches skills to the voters), then")
    print("python run_deal_desk.py")


if __name__ == "__main__":
    main()
