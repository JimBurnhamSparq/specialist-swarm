"""
Upload each skill in skills/ via the Skills API and attach to the right
agent(s): domain skills go to their specialist, and shark-tank-voice goes to
the coordinator and every Shark. Run this AFTER create_coordinator.py (and
after stretch_critic_subagent.py if you use it); agents that don't exist yet
are skipped, and re-running is safe.

Uses `files_from_dir` (from anthropic.lib) to package the skill directory.
Each skill bundle must contain a SKILL.md at its root with proper YAML
frontmatter (`name` and `description`).

Usage:
    python upload_skills.py
"""

import json
import os
from pathlib import Path

from anthropic import Anthropic
from anthropic.lib import files_from_dir


# Map skill directory name → agent keys that should get it. A key is either a
# specialist key from .specialist_ids.json (the Skeptic is "critic", present
# only after stretch_critic_subagent.py) or "coordinator" (.coordinator_id).
# shark-tank-voice is shared so the whole panel speaks in one voice.
SKILL_TO_AGENTS = {
    "pricing-playbook": ["pricing"],
    # The legal_* voters exist only after stretch_legal_vote.py; skipped otherwise.
    "legal-checklist":  ["legal", "legal_conservative", "legal_balanced",
                         "legal_aggressive"],
    "competitive-intel": ["competitive"],
    "shark-tank-voice": ["coordinator", "pricing", "legal", "technical_fit",
                         "competitive", "critic"],
}


def skill_to_dict(skill) -> dict:
    """Convert a skill from agents.retrieve (dict or pydantic model) to a dict."""
    if isinstance(skill, dict):
        return skill
    return skill.model_dump(exclude_none=True)


def main() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("Set ANTHROPIC_API_KEY before running.")

    specialist_ids_path = Path(".specialist_ids.json")
    if not specialist_ids_path.exists():
        raise SystemExit("Run create_specialists.py first.")
    specialist_ids = json.loads(specialist_ids_path.read_text())

    # agents.retrieve/update below need the managed-agents beta header.
    client = Anthropic(
        default_headers={"anthropic-beta": "managed-agents-2026-04-01"},
    )

    # List existing custom skills so we can detect and reuse any prior uploads.
    # Skills API enforces unique display_title, so retrying with the same title
    # would otherwise fail. Idempotent retry is essential for hackathon dev loops.
    print("Checking for existing skills...")
    existing_by_title: dict[str, str] = {}
    for page in client.beta.skills.list(source="custom"):
        existing_by_title[page.display_title] = page.id

    uploaded: dict[str, str] = {}

    # Resolve agent keys to IDs. The coordinator and critic may not exist yet
    # depending on run order; those are skipped with a note, not an error.
    agent_ids = dict(specialist_ids)
    coordinator_path = Path(".coordinator_id")
    if coordinator_path.exists():
        agent_ids["coordinator"] = coordinator_path.read_text().strip()

    for skill_name, agent_keys in SKILL_TO_AGENTS.items():
        skill_dir = Path("skills") / skill_name
        if not (skill_dir / "SKILL.md").exists():
            print(f"  Skipping {skill_name} — no SKILL.md found")
            continue

        display_title = skill_name.replace("-", " ").title()

        # 1. Upload the skill (or reuse if one already exists with this title)
        if display_title in existing_by_title:
            skill_id = existing_by_title[display_title]
            print(f"Reusing existing skill: {skill_name} ({skill_id})")
            uploaded[skill_name] = skill_id
        else:
            print(f"Uploading skill: {skill_name}...")
            skill = client.beta.skills.create(
                display_title=display_title,
                files=files_from_dir(str(skill_dir)),
            )
            uploaded[skill_name] = skill.id
            print(f"  -> {skill.id}")

        # 2. Attach to each target agent by updating its skills array
        skill_id = uploaded[skill_name]
        for agent_key in agent_keys:
            agent_id = agent_ids.get(agent_key)
            if not agent_id:
                print(f"  skipping `{agent_key}` — not created yet "
                      f"(re-run upload_skills.py after creating it)")
                continue
            print(f"  attaching to `{agent_key}` ({agent_id})...")

            current = client.beta.agents.retrieve(agent_id)
            # Avoid duplicate attachment on re-run. `continue` here moves on
            # to the next agent, not the next skill. Existing entries (e.g. the
            # coordinator's docx skill) are preserved because we append.
            # agents.retrieve returns skills as typed objects, not dicts, so
            # normalise them first (this crashed on the coordinator, which
            # already carries the Anthropic docx skill).
            existing = [skill_to_dict(s) for s in (current.skills or [])]
            already_attached = any(s.get("skill_id") == skill_id for s in existing)
            if already_attached:
                print(f"  already attached ✓ (skipping)")
                continue

            new_skills = existing + [
                {"type": "custom", "skill_id": skill_id, "version": "latest"}
            ]
            client.beta.agents.update(
                agent_id,
                version=current.version,
                skills=new_skills,
            )
            print(f"  attached ✓")

    Path(".skill_ids.json").write_text(json.dumps(uploaded, indent=2))
    print(f"\nUploaded {len(uploaded)} skills and attached them to specialists.")
    print("Next: python run_deal_desk.py")


if __name__ == "__main__":
    main()
