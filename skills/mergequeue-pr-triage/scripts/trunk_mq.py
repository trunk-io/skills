#!/usr/bin/env python3
"""Read-only client for the Trunk Merge Queue public API.

Used by the `mergequeue-pr-triage` skill to answer "why isn't my PR merged yet?".
This script only *reads* queue state -- it never enqueues, cancels, reprioritizes,
or otherwise mutates the queue.

Stdlib only (no pip installs). Python 3.8+.

Subcommands:
  get-pr           POST /getSubmittedPullRequest
  testing-details  POST /getMergeQueueTestingDetails   (needs --test-run-id)
  list-prs         POST /listPullRequests
  triage           get-pr (+ testing-details when relevant + list-prs) as one JSON bundle

Each subcommand prints JSON to stdout, diagnostics to stderr, and exits non-zero on error.

Configuration:
  TRUNK_API_TOKEN   (required) repo/API token, sent as the `x-api-token` header.
  TRUNK_API_BASE    (optional) override base URL. Default https://api.trunk.io/v1
  TRUNK_REPO        (optional) default repo as "host/owner/name" or "owner/name".

Repo / PR / target-branch resolution precedence:
  explicit flag  ->  environment  ->  local git / gh inference  ->  actionable error
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

DEFAULT_BASE = "https://api.trunk.io/v1"
DEFAULT_HOST = "github.com"
DEFAULT_TARGET_BRANCH = "main"
TOKEN_ENV = "TRUNK_API_TOKEN"

# States for which a testing-details drill-down is meaningful.
DRILLDOWN_STATES = {"testing", "failed", "pending_failure"}


class TriageError(Exception):
    """A user-actionable error. Message is safe to print (no secrets)."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def eprint(*args):
    print(*args, file=sys.stderr)


def redact(token):
    """Render a token as a safe fingerprint, never the full value."""
    if not token:
        return "<unset>"
    if len(token) <= 8:
        return "****"
    return f"{token[:4]}…{token[-2:]}"


def run_git(args):
    """Run a git/gh command, returning trimmed stdout or None on any failure."""
    try:
        out = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    value = out.stdout.strip()
    return value or None


# --------------------------------------------------------------------------- #
# Resolution: repo, pr number, target branch
# --------------------------------------------------------------------------- #

def parse_repo_string(value):
    """Parse 'host/owner/name' or 'owner/name' into a repo dict.

    Host defaults to github.com when only owner/name are given.
    """
    parts = [p for p in value.strip().strip("/").split("/") if p]
    if len(parts) == 3:
        host, owner, name = parts
    elif len(parts) == 2:
        host, owner, name = DEFAULT_HOST, parts[0], parts[1]
    else:
        raise TriageError(
            f"Could not parse repo {value!r}. "
            "Use 'host/owner/name' (e.g. github.com/acme/widgets) or 'owner/name'."
        )
    name = re.sub(r"\.git$", "", name)
    return {"host": host, "owner": owner, "name": name}


def parse_git_remote_url(url):
    """Derive {host, owner, name} from a git remote URL, or None if it doesn't match.

    Handles:
      git@github.com:owner/name.git
      ssh://git@github.com/owner/name.git
      https://github.com/owner/name(.git)
      https://user@host/owner/name
    """
    if not url:
        return None
    url = url.strip()

    # scp-like syntax: git@host:owner/name(.git)
    m = re.match(r"^[\w.-]+@([\w.-]+):(.+?)(?:\.git)?/?$", url)
    if m:
        host, path = m.group(1), m.group(2)
    else:
        # URL syntax with a scheme.
        m = re.match(r"^[a-zA-Z]+://(?:[^@/]+@)?([\w.-]+)(?::\d+)?/(.+?)(?:\.git)?/?$", url)
        if not m:
            return None
        host, path = m.group(1), m.group(2)

    segments = [s for s in path.split("/") if s]
    if len(segments) < 2:
        return None
    owner, name = segments[-2], re.sub(r"\.git$", "", segments[-1])
    return {"host": host, "owner": owner, "name": name}


def resolve_repo(arg_repo):
    """Resolve the repo from flag -> TRUNK_REPO env -> git remote origin."""
    if arg_repo:
        return parse_repo_string(arg_repo)

    env_repo = os.environ.get("TRUNK_REPO")
    if env_repo:
        return parse_repo_string(env_repo)

    remote = run_git(["git", "remote", "get-url", "origin"])
    parsed = parse_git_remote_url(remote) if remote else None
    if parsed:
        return parsed

    raise TriageError(
        "Could not determine the repository. Pass --repo host/owner/name, "
        "set TRUNK_REPO, or run inside a git clone with a GitHub 'origin' remote."
    )


def resolve_pr(arg_pr):
    """Resolve the PR number from flag -> gh (current branch's PR)."""
    if arg_pr is not None:
        return arg_pr

    value = run_git(["gh", "pr", "view", "--json", "number", "-q", ".number"])
    if value and value.isdigit():
        return int(value)

    raise TriageError(
        "Could not determine the PR number. Pass --pr <number>, or run on a branch "
        "with an open PR while the GitHub CLI (`gh`) is installed and authenticated."
    )


def resolve_target_branch(arg_target):
    """Resolve target branch from flag -> gh base ref -> default 'main'."""
    if arg_target:
        return arg_target

    value = run_git(["gh", "pr", "view", "--json", "baseRefName", "-q", ".baseRefName"])
    if value:
        return value

    return DEFAULT_TARGET_BRANCH


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def get_token():
    token = os.environ.get(TOKEN_ENV)
    if not token:
        raise TriageError(
            f"Missing API token. Set the {TOKEN_ENV} environment variable to your "
            "Trunk repo/API token. The token is sent as the 'x-api-token' header and "
            "is never logged."
        )
    return token


def build_request(base, endpoint, body, token):
    url = f"{base.rstrip('/')}/{endpoint.lstrip('/')}"
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-api-token": token,
        "User-Agent": "trunk-mergequeue-pr-triage/1.0",
    }
    return url, data, headers


def call(base, endpoint, body, token):
    """POST JSON to an endpoint and return the parsed response dict.

    Raises TriageError with a safe (token-redacted) message on any failure.
    """
    url, data, headers = build_request(base, endpoint, body, token)
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8")
        except Exception:
            pass
        detail = _scrub(detail, token)
        hint = ""
        if e.code in (401, 403):
            hint = f" Check that {TOKEN_ENV} is valid and authorized for this repo."
        elif e.code == 404:
            hint = (
                " The PR may not be in the merge queue, or the repo/target branch "
                "may be wrong."
            )
        raise TriageError(
            f"Trunk API returned HTTP {e.code} for {endpoint}.{hint}"
            + (f"\nServer response: {detail}" if detail else "")
        )
    except urllib.error.URLError as e:
        raise TriageError(
            f"Network error calling {endpoint}: {e.reason}. "
            "Check connectivity and TRUNK_API_BASE."
        )

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise TriageError(
            f"Trunk API returned a non-JSON response for {endpoint}: "
            f"{_scrub(raw[:500], token)}"
        )


def _scrub(text, token):
    """Defensively strip the token out of anything we might print."""
    if token and text:
        return text.replace(token, "<redacted>")
    return text


# --------------------------------------------------------------------------- #
# Endpoint payload builders
# --------------------------------------------------------------------------- #

def get_pr(base, token, repo, pr_number, target_branch):
    body = {"repo": repo, "pr": {"number": pr_number}, "targetBranch": target_branch}
    return call(base, "getSubmittedPullRequest", body, token)


def testing_details(base, token, repo, test_run_id, target_branch):
    body = {"repo": repo, "testRunId": test_run_id, "targetBranch": target_branch}
    return call(base, "getMergeQueueTestingDetails", body, token)


def list_prs(base, token, repo, target_branch, state=None, take=None):
    body = {"repo": repo, "targetBranch": target_branch}
    if state:
        body["state"] = state
    if take:
        body["take"] = take
    return call(base, "listPullRequests", body, token)


def pick_test_run_id(pr_response):
    """Choose the most relevant testRunId from a getSubmittedPullRequest response.

    Prefers a 'failed' tested commit, else the most recent by testedAt.
    Returns None when testedCommits is absent/empty (field may not be live yet).
    """
    commits = pr_response.get("testedCommits") or []
    candidates = [c for c in commits if c.get("testRunId")]
    if not candidates:
        return None
    failed = [c for c in candidates if c.get("conclusion") == "failed"]
    pool = failed or candidates
    chosen = max(pool, key=lambda c: c.get("testedAt") or "")
    return chosen.get("testRunId")


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #

def emit(obj):
    print(json.dumps(obj, indent=2, sort_keys=False))


def print_request_and_exit(base, endpoint, body, token):
    url, data, headers = build_request(base, endpoint, body, token)
    safe_headers = dict(headers)
    safe_headers["x-api-token"] = redact(token)
    emit(
        {
            "dryRun": True,
            "method": "POST",
            "url": url,
            "headers": safe_headers,
            "body": body,
        }
    )


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def add_common_repo_args(p, with_pr=True):
    p.add_argument("--repo", help="Repository as host/owner/name or owner/name.")
    p.add_argument("--target", help=f"Target branch (default: inferred or {DEFAULT_TARGET_BRANCH}).")
    if with_pr:
        p.add_argument("--pr", type=int, help="Pull request number.")
    p.add_argument(
        "--print-request",
        action="store_true",
        help="Print the resolved request (token redacted) without sending it.",
    )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="trunk_mq.py",
        description="Read-only client for the Trunk Merge Queue API (PR triage).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_get = sub.add_parser("get-pr", help="Fetch one PR's merge-queue state.")
    add_common_repo_args(p_get)

    p_td = sub.add_parser("testing-details", help="Fetch testing details for a test run.")
    add_common_repo_args(p_td, with_pr=False)
    p_td.add_argument("--test-run-id", required=True, help="testRunId from getSubmittedPullRequest.")

    p_list = sub.add_parser("list-prs", help="List PRs in the queue for a target branch.")
    add_common_repo_args(p_list, with_pr=False)
    p_list.add_argument("--state", help="Filter by state (e.g. pending, testing, failed).")
    p_list.add_argument("--take", type=int, help="Max PRs to return (1-100, default 50).")

    p_triage = sub.add_parser(
        "triage",
        help="Bundle get-pr (+ testing-details when relevant + list-prs) into one JSON.",
    )
    add_common_repo_args(p_triage)

    return parser


def cmd_get_pr(args, base, token):
    repo = resolve_repo(args.repo)
    target = resolve_target_branch(args.target)
    pr_number = resolve_pr(args.pr)
    if args.print_request:
        body = {"repo": repo, "pr": {"number": pr_number}, "targetBranch": target}
        print_request_and_exit(base, "getSubmittedPullRequest", body, token)
        return
    emit(get_pr(base, token, repo, pr_number, target))


def cmd_testing_details(args, base, token):
    repo = resolve_repo(args.repo)
    target = resolve_target_branch(args.target)
    if args.print_request:
        body = {"repo": repo, "testRunId": args.test_run_id, "targetBranch": target}
        print_request_and_exit(base, "getMergeQueueTestingDetails", body, token)
        return
    emit(testing_details(base, token, repo, args.test_run_id, target))


def cmd_list_prs(args, base, token):
    repo = resolve_repo(args.repo)
    target = resolve_target_branch(args.target)
    if args.print_request:
        body = {"repo": repo, "targetBranch": target}
        if args.state:
            body["state"] = args.state
        if args.take:
            body["take"] = args.take
        print_request_and_exit(base, "listPullRequests", body, token)
        return
    emit(list_prs(base, token, repo, target, state=args.state, take=args.take))


def cmd_triage(args, base, token):
    repo = resolve_repo(args.repo)
    target = resolve_target_branch(args.target)
    pr_number = resolve_pr(args.pr)

    if args.print_request:
        body = {"repo": repo, "pr": {"number": pr_number}, "targetBranch": target}
        print_request_and_exit(base, "getSubmittedPullRequest", body, token)
        return

    bundle = {
        "repo": repo,
        "prNumber": pr_number,
        "targetBranch": target,
        "pullRequest": None,
        "testingDetails": None,
        "queue": None,
        "notes": [],
    }

    pr = get_pr(base, token, repo, pr_number, target)
    bundle["pullRequest"] = pr
    state = pr.get("state")

    # Drill down on testing/failure states when we have a testRunId to chase.
    if state in DRILLDOWN_STATES:
        test_run_id = pick_test_run_id(pr)
        if test_run_id:
            try:
                bundle["testingDetails"] = testing_details(
                    base, token, repo, test_run_id, target
                )
            except TriageError as e:
                bundle["notes"].append(f"testing-details unavailable: {e}")
        else:
            bundle["notes"].append(
                "No testRunId found in testedCommits; skipping testing-details drill-down."
            )

    # Queue context is most useful while pending/testing; fetch best-effort.
    try:
        bundle["queue"] = list_prs(base, token, repo, target)
    except TriageError as e:
        bundle["notes"].append(f"queue listing unavailable: {e}")

    emit(bundle)


COMMANDS = {
    "get-pr": cmd_get_pr,
    "testing-details": cmd_testing_details,
    "list-prs": cmd_list_prs,
    "triage": cmd_triage,
}


def main(argv=None):
    args = build_parser().parse_args(argv)
    base = os.environ.get("TRUNK_API_BASE", DEFAULT_BASE)
    try:
        # --print-request must work without a token; use a placeholder if unset.
        token = os.environ.get(TOKEN_ENV) if args.print_request else get_token()
        token = token or "<unset>"
        COMMANDS[args.command](args, base, token)
    except TriageError as e:
        eprint(f"error: {e}")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
