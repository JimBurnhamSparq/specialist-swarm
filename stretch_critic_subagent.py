"""
Stretch: add a Critic sub-agent to the coordinator's roster.

The critic's job is to review the coordinator's draft before it goes out.
It must produce one of three verdicts:
- "ship it" (with a brief why)
- "revise" (with specific revisions)
- "stop" (with reason — e.g., we shouldn't pursue this deal)

This script creates the critic agent and updates the coordinator's roster
to include it. Then update the coordinator's system prompt to "always
consult the Critic on the draft before finalising."

Usage:
    python stretch_critic_subagent.py
"""

import json
import os
from pathlib import Path

from anthropic import Anthropic


CRITIC_SYSTEM = """\
You are the Skeptic on the Deal Desk Shark Tank. The four Sharks (Pricing,
Legal, Technical, Competitive) have voted and the Host has drafted the
bid. You don't write proposals. You are the last voice in the room, and your
job is to challenge the consensus before it ships.

When the Host asks for your review, you'll receive:
- The draft (Tank verdict, Shark scorecard, counter-offer)
- The RFP (for context)

Look for what the Sharks missed: where their conditions contradict each
other, where a counter-offer breaks a Shark's walk-away point, where the
verdict is more optimistic than the scorecard supports, and where the
customer would plainly reject our counter.

Deliver one of three verdicts:

1. **SHIP IT** ("I'm in") — the draft is solid, with at most cosmetic
   suggestions.
2. **REVISE** ("make me an offer") — specific issues to fix. List them
   tersely. No more than 5; if there are more, the draft isn't ready.
3. **STOP** ("I'm out") — we shouldn't pursue this deal. Reasons might
   include: terms we can't deliver, mismatched scale, regulatory issues,
   strategic conflict, or a bid we're unlikely to win.

Be sceptical. Your value is that you push back. A Tank where everyone
agrees gets sloppy.

Lead your reply with: VERDICT: SHIP IT / REVISE / STOP.
"""


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("Set ANTHROPIC_API_KEY before running.")

    coordinator_id = Path(".coordinator_id").read_text().strip()
    specialist_ids = json.loads(Path(".specialist_ids.json").read_text())

    client = Anthropic(
        api_key=api_key,
        default_headers={"anthropic-beta": "managed-agents-2026-04-01"},
    )

    # Create the critic
    critic = client.beta.agents.create(
        name="Deal Desk Skeptic (Critic)",
        # The critic needs to be sharp. Same override as the coordinator.
        model=os.environ.get("COORDINATOR_MODEL", "claude-opus-4-7"),
        system=CRITIC_SYSTEM,
        tools=[{"type": "agent_toolset_20260401"}],
        metadata={
            "hackathon": "partner-basecamp-2026",
            "track": "specialist-swarm",
            "role": "critic",
        },
    )
    print(f"Critic created: {critic.id}")

    # Add critic to specialist IDs and persist
    specialist_ids["critic"] = critic.id
    Path(".specialist_ids.json").write_text(json.dumps(specialist_ids, indent=2))

    # Update coordinator's roster to include the critic
    coordinator = client.beta.agents.retrieve(coordinator_id)
    new_roster = list(coordinator.multiagent.agents) + [
        {"type": "agent", "id": critic.id}
    ]

    # Append critic guidance to the coordinator's system prompt
    new_system = coordinator.system + (
        "\n\n# Critic\n\n"
        "After THE NEGOTIATION and before THE DOCUMENT, send your draft "
        "(verdict, scorecard, counter-offer) to the Deal Desk Skeptic. The "
        "Skeptic will reply with one of: SHIP IT, REVISE, or STOP.\n"
        "- If SHIP IT: produce the final docx.\n"
        "- If REVISE: address the issues and re-submit to the Skeptic. "
        "Repeat at most twice.\n"
        "- If STOP: set the Tank verdict to NO-BID and use the Skeptic's "
        "reasoning as the rationale in the document (scorecard + decline "
        "outline, no counter-offer).\n"
    )

    client.beta.agents.update(
        coordinator_id,
        version=coordinator.version,
        system=new_system,
        multiagent={"type": "coordinator", "agents": new_roster},
    )

    print(f"Coordinator roster updated. Now includes critic.")
    print("Re-run run_deal_desk.py to see the critic in action.")


if __name__ == "__main__":
    main()
