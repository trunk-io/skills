# Resolve a Trunk Merge Queue conflict

Install with `hermes skills install trunk-io/skills/mergequeue-resolve-conflict`
or copy this directory into your agent's skills directory.

The agent needs read access to Trunk queue history, queue order, PR reviews and
checks, plus the PR checkout. Use your existing authenticated Trunk and forge
tools. Recovery also needs permission to dequeue and submit the PR and push
to its branch. The skill has no scripts or additional dependencies.

For a workspace automation, select **Pull request → Trunk Merge Queue → Merge
conflict** and the relevant repositories. Leave instructions empty for an
informational notification. Install the skill in the workspace that owns the PR.

Example requests

- “PR #42 conflicts with #37. Assess whether #37 will land and tell me whether to wait.”
- “If #37 is likely to merge, dequeue my PR #42, resolve the conflict, test,
  push and resubmit #42. Otherwise leave it queued and explain why.”
