#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]>=4.23,<5"]
# ///
"""Maintain a validated PR dependency graph; never mutate remote services."""

import argparse
import copy
import fcntl
import html
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone

from jsonschema import Draft202012Validator, FormatChecker


SCHEMA = json.loads((Path(__file__).resolve().parent.parent / "schemas/ticket-flow.schema.json").read_text())
VOLATILE = {"updatedAt", "observedAt", "lastCheckedAt", "revision"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON: {value}")))


def validate(document, kind):
    validator = Draft202012Validator(
        {"$ref": f"#/$defs/{kind}", "$defs": SCHEMA["$defs"]}, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(document), key=lambda error: str(list(error.absolute_path)))
    require(not errors, "; ".join(f"{list(e.absolute_path)}: {e.message}" for e in errors[:5]))


def index(items, key="id"):
    result = {item[key]: item for item in items}
    require(len(result) == len(items), f"Duplicate {key}")
    return result


def parse_pr(url):
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)/?", url)
    require(match is not None, f"Expected a GitHub PR URL: {url}")
    owner, repo, number = match.groups()
    return f"{owner}/{repo}#{number}", f"https://github.com/{owner}/{repo}/pull/{number}"


def graph_check(state):
    prs = index(state["pullRequests"])
    edges = set()
    children = {pr_id: set() for pr_id in prs}
    for edge in state["dependencies"]:
        upstream, downstream = edge["upstream"], edge["downstream"]
        require(upstream in prs and downstream in prs, "Dependency references a PR outside this flow")
        require(upstream != downstream, "A PR cannot depend on itself")
        pair = (upstream, downstream)
        require(pair not in edges, "Use a single dependency per pair; deploy already implies merge")
        edges.add(pair)
        children[upstream].add(downstream)
    visiting, visited = set(), set()

    def visit(pr_id):
        require(pr_id not in visiting, "Dependency graph contains a cycle")
        if pr_id in visited:
            return
        visiting.add(pr_id)
        for child in children[pr_id]:
            visit(child)
        visiting.remove(pr_id)
        visited.add(pr_id)

    for pr in prs.values():
        require(parse_pr(pr["url"])[0] == pr["id"], "PR identity does not match URL")
        targets = index(pr["deployment"]["targets"])
        mode = pr["deployment"]["mode"]
        require((mode == "required") == bool(targets), "Only required deployments have targets; at least one is required")
        require(not state["configured"] or mode != "unconfigured", "Configured flow has an unconfigured PR")
        require(not state["configured"] or pr["mergeBranch"], "Configured PR needs its intended merge branch")
        for target in targets.values():
            require(target["kind"] == "github_release" or target["releaseTag"] is None,
                    "releaseTag is only valid for github_release targets")
            if target["kind"] in ("github_release", "buildkite"):
                require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", target["locator"]),
                        "Release/build target locator must be owner/repo or organization/pipeline")
        visit(pr["id"])
    return prs


def correlated(pr, observation):
    github = pr["github"]
    if not github or github["lifecycle"] != "merged" or not github["mergeSha"]:
        return False
    correlation = observation["correlation"]
    if correlation["kind"] == "exact":
        return observation["commitSha"] == github["mergeSha"]
    return bool(correlation["kind"] == "verified_descendant" and observation["commitSha"]
                and correlation["evidenceUrls"])


def target_succeeded(pr, target):
    observation = target["observation"]
    if not observation or observation["status"] != "succeeded" or not correlated(pr, observation):
        return False
    if not observation["evidenceUrls"]:
        return False
    if target["kind"] == "spacelift":
        return observation["runType"] == "tracked" and bool(observation["runId"])
    if target["kind"] == "github_release":
        release = observation["release"]
        return bool(observation["runId"] and observation["runType"] == "other" and
                    release and not release["isDraft"] and release["publishedAt"] and
                    (target["releaseTag"] is None or release["tag"] == target["releaseTag"]))
    if target["kind"] == "buildkite":
        if observation["runType"] != "other":
            return False
        builds = index(observation["builds"])
        root = builds.get(observation["runId"])
        if not root or root["pipeline"] != target["locator"] or root["commitSha"] != observation["commitSha"]:
            return False
        reachable, visiting = set(), set()

        def visit(build_id):
            if build_id in visiting or build_id not in builds:
                return False
            if build_id in reachable:
                return True
            build = builds[build_id]
            if build["state"] != "passed" or build["blocked"] or not build["triggersResolved"]:
                return False
            visiting.add(build_id)
            if not all(visit(child) for child in build["triggeredBuildIds"]):
                return False
            visiting.remove(build_id)
            reachable.add(build_id)
            return True

        return visit(root["id"]) and reachable == set(builds)
    return True


def derive(state):
    prs = graph_check(state)
    for pr in prs.values():
        github = pr["github"]
        if not github:
            pr["state"] = "Drafted"
        elif github["lifecycle"] == "merged":
            mode = pr["deployment"]["mode"]
            targets = pr["deployment"]["targets"]
            correct_branch = github["baseBranch"] == pr["mergeBranch"]
            if correct_branch and (mode == "none" or (mode == "required" and all(target_succeeded(pr, t) for t in targets))):
                pr["state"] = "Deployed"
            elif any(t["observation"] and correlated(pr, t["observation"]) and
                     t["observation"]["status"] == "confirmation_required" for t in targets):
                pr["state"] = "ConfirmationRequired"
            else:
                pr["state"] = "Merged"
        else:
            ci = github["ci"]
            ci_status = ci["status"] if ci["headSha"] == github["headSha"] else "unknown"
            if ci_status == "failing":
                pr["state"] = "FailingCI"
            elif ci_status != "passing":
                pr["state"] = "RunningCI"
            elif github["isDraft"]:
                pr["state"] = "PassingCI"
            elif github["review"]["status"] == "approved" and github["review"]["headSha"] == github["headSha"]:
                pr["state"] = "Reviewed"
            else:
                pr["state"] = "ReadyForReview"
    for pr in prs.values():
        blockers = []
        for edge in state["dependencies"]:
            if edge["downstream"] != pr["id"]:
                continue
            upstream = prs[edge["upstream"]]
            merged = bool(upstream["github"] and upstream["github"]["lifecycle"] == "merged" and
                          upstream["github"]["baseBranch"] == upstream["mergeBranch"])
            satisfied = merged if edge["type"] == "merge" else upstream["state"] == "Deployed"
            if not satisfied:
                blockers.append({"upstream": edge["upstream"], "type": edge["type"]})
        pr["mergeGate"] = {"satisfied": state["configured"] and not blockers, "blockers": blockers}
        github = pr["github"]
        pr["mergeReady"] = bool(state["status"] in ("active", "complete") and not pr["observationError"] and
                                github and github["lifecycle"] == "open" and github["mergeability"] == "clean" and
                                github["baseBranch"] == pr["mergeBranch"] and pr["state"] == "Reviewed" and
                                pr["mergeGate"]["satisfied"])
    if state["status"] in ("active", "complete"):
        state["status"] = "complete" if state["configured"] and all(p["state"] == "Deployed" for p in prs.values()) else "active"


def validate_state(state):
    validate(state, "state")
    graph_check(state)
    derived = copy.deepcopy(state)
    derive(derived)
    require(derived == state, "Stored derived fields are inconsistent; do not edit state.json by hand")


def actions(state):
    result = []

    def add(key, kind, pr, message, target=None):
        result.append({"key": key, "kind": kind, "prId": pr["id"] if pr else None,
                       "targetId": target["id"] if target else None, "message": message})

    if state["status"] != "active":
        return result
    if not state["configured"]:
        add(f"configure:{state['flowId']}", "configure", None, "Confirm dependency edges and deployment targets")
    for pr in state["pullRequests"]:
        github = pr["github"]
        if pr["observationError"] or github is None:
            add(f"observe:{pr['id']}:{pr['observationError']}", "observe", pr,
                pr["observationError"] or "Fetch fresh GitHub evidence")
        if not github:
            continue
        head = github["headSha"]
        if state["configured"] and github["baseBranch"] != pr["mergeBranch"]:
            add(f"base-branch:{pr['id']}:{github['baseBranch']}", "dependency", pr,
                f"PR targets {github['baseBranch']}; expected {pr['mergeBranch']}")
        if github["lifecycle"] == "merged" and pr["mergeGate"]["blockers"]:
            add(f"gate-violation:{pr['id']}:{github['mergeSha']}", "dependency", pr,
                "PR merged while upstream dependencies remain unsatisfied; inspect the rollout")
        if github["lifecycle"] == "open" and github["mergeability"] == "conflicting":
            add(f"conflict:{pr['id']}:{head}", "dependency", pr, "Resolve merge conflicts before merging")
        if github["lifecycle"] == "closed":
            add(f"closed:{pr['id']}:{head}", "closed", pr, "PR closed unmerged; resolve its downstream dependencies")
            continue
        if pr["state"] == "FailingCI":
            add(f"ci:{pr['id']}:{head}", "ci", pr, "Current-head CI is failing")
        if github["lifecycle"] == "open" and github["review"]["headSha"] == head and github["review"]["status"] == "changes_requested":
            add(f"changes:{pr['id']}:{head}", "changes_requested", pr, "Review requests changes; inspect before expanding scope")
        elif pr["state"] == "ReadyForReview" and not pr["observationError"]:
            add(f"review:{pr['id']}:{head}", "review", pr, "Route only outstanding initial team review requests")
        if pr["mergeReady"]:
            add(f"merge-ready:{pr['id']}:{head}", "merge", pr, "Ready for the user to merge; all dependency gates are satisfied")
        for target in pr["deployment"]["targets"]:
            observation = target["observation"]
            if not observation:
                continue
            key = f"{pr['id']}:{target['id']}:{observation['runId']}:{observation['rawStatus']}"
            if correlated(pr, observation) and observation["status"] == "confirmation_required":
                add(f"manual:{key}", "confirm", pr, observation["confirmationAction"], target)
            elif correlated(pr, observation) and observation["status"] == "failed":
                add(f"deployment:{key}", "deployment", pr, observation["note"], target)
            elif target["missingRunSince"] and target["missingRunChecks"] >= 2 and state["lastCheckedAt"] and \
                    (instant(state["lastCheckedAt"]) - instant(target["missingRunSince"])).total_seconds() >= 900:
                add(f"missing-run:{pr['id']}:{target['id']}:{github['mergeSha']}", "missing_run", pr,
                    "No matching tracked run after two checks at least 15 minutes apart; investigate dispatch or mapping", target)
    return result


def diff(before, after, path=""):
    changes = []
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            if key not in VOLATILE:
                token = key.replace("~", "~0").replace("/", "~1")
                changes.extend(diff(before.get(key), after.get(key), f"{path}/{token}"))
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for i, (left, right) in enumerate(zip(before, after)):
            changes.extend(diff(left, right, f"{path}/{i}"))
    elif before != after:
        changes.append({"path": path, "before": before, "after": after})
    return changes


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("State is being updated; retry after rereading its revision") from None
        yield
    finally:
        os.close(fd)


def atomic_write(path, state):
    fd, name = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(state, output, indent=2, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def initialize(args):
    stamp = now()
    prs = []
    for url in args.pr:
        pr_id, canonical_url = parse_pr(url)
        prs.append({"id": pr_id, "url": canonical_url, "title": pr_id, "mergeBranch": None, "state": "Drafted",
                    "github": None, "observedAt": None, "observationError": None,
                    "deployment": {"mode": "unconfigured", "targets": []},
                    "mergeGate": {"satisfied": False, "blockers": []}, "mergeReady": False})
    return {"schemaVersion": 1, "flowId": args.flow_id, "chatId": args.chat_id, "ticketUrl": args.ticket_url,
            "createdAt": stamp, "updatedAt": stamp, "lastCheckedAt": None, "revision": 0,
            "configured": False, "status": "active", "cadenceSeconds": 900, "pullRequests": prs,
            "dependencies": [], "coordination": {"automationId": None, "monitorStatus": "inactive",
                                                   "reviewRoutes": [], "messages": []}}


def configure(state, config):
    validate(config, "configuration")
    current = index(state["pullRequests"])
    specified = index(config["pullRequests"])
    require(current.keys() == specified.keys(), "Configuration must cover exactly the existing input PR set")
    for pr_id, pr in current.items():
        spec = specified[pr_id]
        old = index(pr["deployment"]["targets"])
        pr["title"] = spec["title"]
        pr["mergeBranch"] = spec["mergeBranch"]
        targets = []
        for target in spec["deployment"]["targets"]:
            previous = old.get(target["id"])
            if previous and all(previous[key] == value for key, value in target.items()):
                targets.append(previous)
            else:
                targets.append({**target, "observation": None, "observedAt": None,
                                "missingRunSince": None, "missingRunChecks": 0})
        pr["deployment"] = {"mode": spec["deployment"]["mode"], "targets": targets}
    state["dependencies"] = config["dependencies"]
    state["configured"] = True


def refresh(state, snapshot):
    validate(snapshot, "observations")
    observed_at = snapshot["observedAt"]
    require(instant(observed_at) >= instant(state["createdAt"]), "Observation predates this flow")
    require(instant(observed_at) <= instant(now()), "Observation timestamp is in the future")
    require(not state["lastCheckedAt"] or instant(observed_at) > instant(state["lastCheckedAt"]),
            "Observations must be newer than the previous check")
    current = index(state["pullRequests"])
    observed = index(snapshot["pullRequests"])
    require(current.keys() == observed.keys(), "Observe every PR; use github:null and an error when lookup fails")
    for pr_id, pr in current.items():
        update = observed[pr_id]
        require(update["github"] is not None or update["error"], "Missing GitHub evidence requires an error")
        github = update["github"]
        if github:
            require((github["lifecycle"] == "merged") == bool(github["mergeSha"]),
                    "mergeSha must be present exactly when the PR is merged")
            if pr["github"] and pr["github"]["lifecycle"] == "merged":
                require(github["lifecycle"] == "merged" and github["mergeSha"] == pr["github"]["mergeSha"],
                        "Merged PR identity cannot be changed by a later observation")
            pr["github"] = github
            pr["observedAt"] = observed_at
        pr["observationError"] = update["error"]
        targets = index(pr["deployment"]["targets"])
        for target_id, observation in index(update["deployments"], "targetId").items():
            require(target_id in targets, f"Unknown deployment target {target_id}")
            target = targets[target_id]
            require(observation["status"] != "confirmation_required" or observation["confirmationAction"],
                    "Confirmation requires a concrete human action")
            require(not observation["builds"] or target["kind"] == "buildkite", "Build records require a Buildkite target")
            require(observation["release"] is None or target["kind"] == "github_release", "Release evidence requires a GitHub Release target")
            index(observation["builds"])
            target["observation"] = observation
            target["observedAt"] = observed_at
            if observation["status"] in ("succeeded", "confirmation_required"):
                require(correlated(pr, observation), f"Uncorrelated deployment evidence for {pr_id}/{target_id}")
                require(observation["evidenceUrls"], "Deployment evidence requires source URLs")
                if target["kind"] == "spacelift":
                    require(observation["runType"] == "tracked" and observation["runId"], "Spacelift evidence must be a tracked run")
            if observation["status"] == "succeeded":
                require(target_succeeded(pr, target), f"Incomplete success evidence for {pr_id}/{target_id}")
            if target["kind"] == "spacelift" and observation["rawStatus"] == "NO_MATCHING_RUN":
                target["missingRunSince"] = target["missingRunSince"] or observed_at
                target["missingRunChecks"] += 1
            else:
                target["missingRunSince"] = None
                target["missingRunChecks"] = 0
    state["lastCheckedAt"] = observed_at


def mermaid(state):
    print("flowchart LR")
    ids = {pr["id"]: f"pr{i}" for i, pr in enumerate(state["pullRequests"])}
    for pr in state["pullRequests"]:
        label = html.escape(f"{pr['id']}: {pr['title']} ({pr['state']})", quote=True)
        label = label.replace("\n", " ").replace("\r", " ")
        print(f'  {ids[pr["id"]]}["{label}"]')
        print(f'  click {ids[pr["id"]]} "{pr["url"]}"')
    for edge in state["dependencies"]:
        print(f'  {ids[edge["upstream"]]} -->|{edge["type"]}| {ids[edge["downstream"]]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "configure", "refresh", "coordination", "control", "validate", "mermaid"):
        sub = commands.add_parser(command)
        sub.add_argument("--state", required=True, type=Path)
        if command in ("configure", "refresh", "coordination"):
            sub.add_argument("--input", required=True, type=Path)
        if command in ("configure", "refresh", "coordination", "control"):
            sub.add_argument("--expected-revision", required=True, type=int)
        if command == "control":
            sub.add_argument("--status", required=True, choices=("active", "paused", "cancelled"))
        if command == "init":
            sub.add_argument("--flow-id", required=True)
            sub.add_argument("--chat-id", required=True)
            sub.add_argument("--ticket-url")
            sub.add_argument("--pr", required=True, action="append")
    args = parser.parse_args()
    path = args.state.expanduser().resolve()
    with locked(path):
        if args.command == "init":
            require(not path.exists(), "State already exists; resume it instead of reinitializing")
            before, state = None, initialize(args)
        else:
            state = read(path)
            validate_state(state)
            if args.command == "validate":
                print(json.dumps({"valid": True, "schemaVersion": 1, "revision": state["revision"]}))
                return
            if args.command == "mermaid":
                mermaid(state)
                return
            require(state["revision"] == args.expected_revision, "Revision conflict; reread state and collect fresh observations")
            before = copy.deepcopy(state)
            if args.command == "configure":
                configure(state, read(args.input))
            elif args.command == "refresh":
                refresh(state, read(args.input))
            elif args.command == "coordination":
                coordination = read(args.input)
                validate(coordination, "coordination")
                prs = index(state["pullRequests"])
                require(all(route["prId"] in prs for route in coordination["reviewRoutes"]), "Unknown routed PR")
                index(coordination["messages"], "key")
                state["coordination"] = coordination
            else:
                state["status"] = args.status
            state["revision"] += 1
            state["updatedAt"] = now()
        derive(state)
        validate_state(state)
        report = {"schemaVersion": 1, "flowId": state["flowId"], "revision": state["revision"],
                  "changes": diff(before, state), "actions": actions(state)}
        validate(report, "report")
        atomic_write(path, state)
        print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(2)
