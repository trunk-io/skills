# mergequeue-pr-triage

A read-only [Agent Skill](https://docs.claude.com/en/docs/agents-and-tools/agent-skills) that
diagnoses **why a pull request hasn't merged yet** in the [Trunk Merge
Queue](https://docs.trunk.io/merge-queue). It calls Trunk's public REST API, translates the raw
queue state into a plain-English verdict, and suggests concrete next steps.

It **never mutates the queue** — no enqueue, cancel, re-prioritize, or restart. It only reads.

## Install

```bash
# whole tap
hermes skills tap add trunk-io/skills

# or just this skill
hermes skills install trunk-io/skills/mergequeue-pr-triage
```

## Configure

| Variable | Required | Purpose |
| --- | --- | --- |
| `TRUNK_API_TOKEN` | **yes** | Trunk repo/API token. Sent as the `x-api-token` header; never logged. |
| `TRUNK_REPO` | no | Default repo as `host/owner/name` or `owner/name` (host defaults to `github.com`). |
| `TRUNK_API_BASE` | no | Override the API base URL. Defaults to `https://api.trunk.io/v1`. |

```bash
export TRUNK_API_TOKEN="…"   # do not commit this
```

The token is read from the environment only. It is never hard-coded, written to disk, or printed
(error output redacts it).

## How it finds your PR

The repo, PR number, and target branch resolve in this order:

1. **Explicit flags** — `--repo`, `--pr`, `--target`.
2. **Environment** — `TRUNK_REPO`.
3. **Local git / GitHub CLI** — the `origin` remote gives the repo; `gh` gives the current
   branch's PR number and base branch (target branch otherwise defaults to `main`).

If nothing resolves, the script exits with a message naming the flag or variable to set — there
are no interactive prompts, so it is safe for deployed/headless agents.

## Requirements

- `python3` (3.8+, standard library only — no `pip install`).
- `gh` (GitHub CLI) — **optional**, only used to auto-detect the PR number and target branch.

## Usage

```bash
# Full diagnosis bundle (recommended): PR state + testing details + queue context
python3 scripts/trunk_mq.py triage

# Explicit, e.g. from a deployed agent with no git checkout
python3 scripts/trunk_mq.py triage --repo github.com/acme/widgets --pr 1234 --target main

# Individual endpoints (raw API responses)
python3 scripts/trunk_mq.py get-pr --pr 1234
python3 scripts/trunk_mq.py testing-details --test-run-id <id>
python3 scripts/trunk_mq.py list-prs --state pending --take 50

# Preview the request without sending it (works without a token)
python3 scripts/trunk_mq.py get-pr --repo github.com/acme/widgets --pr 1234 --print-request
```

Each command prints JSON to stdout and diagnostics to stderr, exiting non-zero on error. The skill
(`SKILL.md`) consumes the `triage` bundle and produces the human-readable verdict.

## Example output

The agent turns the JSON into something like:

> **Verdict:** PR #1234 isn't merging because it's waiting its turn — 3 higher-priority PRs are
> ahead.
>
> **Evidence:** State is `pending`; all `testedCommits` are `succeeded`; the queue lists 3 PRs
> ahead with higher `priorityValue`.
>
> **Next steps:** Nothing to do — tests are green and it will merge once the PRs ahead clear.

## License

MIT — see [`LICENSE`](../../LICENSE).
