# Trunk Skills

A public **skills tap** — a collection of installable [Agent
Skills](https://docs.claude.com/en/docs/agents-and-tools/agent-skills) for working with
[Trunk](https://trunk.io). Each skill lives at `skills/<name>/SKILL.md` and can be installed
individually or all at once.

## Install

```bash
# subscribe to the whole tap
hermes skills tap add trunk-io/skills

# or install a single skill
hermes skills install trunk-io/skills/mergequeue-pr-triage
```

The same layout works with any agent that understands the `skills/<name>/SKILL.md` convention.

## Skills

| Skill | What it does |
| --- | --- |
| [`mergequeue-pr-triage`](skills/mergequeue-pr-triage/) | Diagnose why a pull request hasn't merged yet in the Trunk Merge Queue, with a verdict, evidence, and next steps. Read-only. |
| [`mergequeue-resolve-conflict`](skills/mergequeue-resolve-conflict/) | Assess whether a conflicting PR ahead will merge. Wait or, when authorized, resolve and requeue the affected PR. |

## Design principles

- **Read-only by default.** Diagnostic skills explain and recommend; they never mutate state
  unless that is explicitly the skill's purpose.
- **No secrets in the repo.** API tokens are read from the environment at runtime
  (e.g. `TRUNK_API_TOKEN`), never committed or logged.
- **Minimal dependencies.** Scripts target `python3` standard library so they run in varied
  agent/CI containers without `pip install`.

## Adding a skill

1. Create `skills/<name>/SKILL.md` with YAML frontmatter (`name`, `description` rich in trigger
   phrases) and step-by-step instructions.
2. Put any helper scripts under `skills/<name>/scripts/` (stdlib-only where possible).
3. Add a per-skill `README.md` documenting install, configuration, and examples.
4. Add a row to the **Skills** table above.

## License

[MIT](LICENSE) © Trunk Technologies, Inc.
