# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]>=4.23,<5"]
# ///
"""Exercise lifecycle, dependency, and evidence contracts without remote writes."""

import copy
import fcntl
import importlib.util
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/flow.py"
spec = importlib.util.spec_from_file_location("flow", SCRIPT)
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)
A, B = "Gusto/terraform#1", "Gusto/web#2"
SHA, OTHER = "a" * 40, "b" * 40


def github(lifecycle="open", draft=False, ci="passing", review="approved", head=SHA):
    return {"lifecycle": lifecycle, "isDraft": draft, "baseBranch": "main", "mergeability": "clean",
            "headSha": head, "mergeSha": SHA if lifecycle == "merged" else None,
            "ci": {"status": ci, "headSha": head}, "review": {"status": review, "headSha": head},
            "evidenceUrls": ["https://github.com/Gusto/terraform/pull/1"]}


def target(kind="spacelift", target_id="production"):
    locator = {"buildkite": "gusto/app", "github_release": "Gusto/terraform"}.get(kind, "stack")
    return {"id": target_id, "kind": kind, "environment": "production", "locator": locator,
            "verification": "Verify the merged change", "releaseTag": None}


def deployment(status="succeeded", target_id="production", kind="spacelift"):
    return {"targetId": target_id, "status": status, "commitSha": SHA, "runId": "run-1",
            "runType": "tracked" if kind == "spacelift" else "other", "rawStatus": status.upper(),
            "evidenceUrls": ["https://example.com/run-1"],
            "correlation": {"kind": "exact", "evidenceUrls": []}, "release": None, "builds": [],
            "confirmationAction": "Confirm matching run" if status == "confirmation_required" else None,
            "note": "Observed provider result"}


def build(build_id="run-1", children=None):
    return {"id": build_id, "pipeline": "gusto/app", "url": f"https://buildkite.com/gusto/app/{build_id}",
            "commitSha": SHA, "state": "passed", "blocked": False,
            "triggeredBuildIds": children or [], "triggersResolved": True}


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state_path = Path(self.temp.name) / "private/state.json"
        self.cli("init", "--flow-id", "TEST-1", "--chat-id", "chat-1",
                 "--pr", "https://github.com/Gusto/terraform/pull/1",
                 "--pr", "https://github.com/Gusto/web/pull/2")

    def cli(self, command, *args, ok=True):
        result = subprocess.run([sys.executable, str(SCRIPT), command, "--state", str(self.state_path), *args],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr or result.stdout)
        return json.loads(result.stdout) if ok and command != "mermaid" else result

    def state(self):
        return json.loads(self.state_path.read_text())

    def mutate(self, command, document, ok=True, revision=None):
        source = Path(self.temp.name) / "input.json"
        source.write_text(json.dumps(document))
        revision = self.state()["revision"] if revision is None else revision
        before = self.state_path.read_bytes()
        result = self.cli(command, "--input", str(source), "--expected-revision", str(revision), ok=ok)
        if not ok:
            self.assertEqual(self.state_path.read_bytes(), before, "Rejected mutation changed durable state")
        return result

    def config(self, kind="spacelift", edge_type="deploy", targets=None):
        document = {"schemaVersion": 1, "pullRequests": [
            {"id": A, "title": "Prepare resource", "mergeBranch": "main", "deployment": {"mode": "required", "targets": targets or [target(kind)]}},
            {"id": B, "title": "Consume resource", "mergeBranch": "main", "deployment": {"mode": "none", "targets": []}}],
            "dependencies": [{"upstream": A, "downstream": B, "type": edge_type, "reason": "Resource must exist"}]}
        self.mutate("configure", document)
        return document

    def snapshot(self, a=None, b=None, deployments=None):
        return {"schemaVersion": 1, "observedAt": flow.now(), "pullRequests": [
            {"id": A, "github": a or github(), "error": None, "deployments": deployments or []},
            {"id": B, "github": b or github(), "error": None, "deployments": []}]}

    def test_schema_and_initial_private_state(self):
        Draft202012Validator.check_schema(flow.SCHEMA)
        state = self.state()
        self.assertFalse(state["configured"])
        self.assertTrue(all(p["state"] == "Drafted" and not p["mergeReady"] for p in state["pullRequests"]))
        self.assertEqual(self.state_path.stat().st_mode & 0o777, 0o600)
        self.cli("validate")

    def test_lifecycle_and_stale_head_regressions(self):
        self.config()
        for draft, ci, review, expected in [(True, "running", "pending", "RunningCI"),
                                            (True, "failing", "pending", "FailingCI"),
                                            (True, "passing", "pending", "PassingCI"),
                                            (False, "passing", "pending", "ReadyForReview"),
                                            (False, "passing", "approved", "Reviewed")]:
            self.mutate("refresh", self.snapshot(a=github(draft=draft, ci=ci, review=review)))
            self.assertEqual(self.state()["pullRequests"][0]["state"], expected)
        changed = github(head=OTHER)
        changed["ci"]["headSha"] = SHA
        changed["review"]["headSha"] = SHA
        self.mutate("refresh", self.snapshot(a=changed))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "RunningCI")
        changed["ci"]["headSha"] = OTHER
        self.mutate("refresh", self.snapshot(a=changed))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "ReadyForReview")

    def test_deploy_gate_waits_for_apply_after_confirmation(self):
        self.config()
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[deployment("confirmation_required")]))
        state = self.state()
        self.assertEqual(state["pullRequests"][0]["state"], "ConfirmationRequired")
        self.assertFalse(state["pullRequests"][1]["mergeReady"])
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[deployment("running")]))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "Merged")
        report = self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[deployment()]))
        self.assertTrue(self.state()["pullRequests"][1]["mergeReady"])
        self.assertTrue(any(a["kind"] == "merge" for a in report["actions"]))

    def test_merge_gate_releases_before_deployment(self):
        self.config(edge_type="merge")
        self.mutate("refresh", self.snapshot(a=github("merged")))
        state = self.state()
        self.assertEqual(state["pullRequests"][0]["state"], "Merged")
        self.assertTrue(state["pullRequests"][1]["mergeReady"])

    def test_wrong_branch_cannot_release_gate(self):
        self.config(edge_type="merge")
        wrong = github("merged")
        wrong["baseBranch"] = "feature"
        report = self.mutate("refresh", self.snapshot(a=wrong))
        self.assertFalse(self.state()["pullRequests"][1]["mergeReady"])
        self.assertTrue(any(a["kind"] == "dependency" for a in report["actions"]))

    def test_closed_unmerged_and_conflicts_are_not_merge_ready(self):
        self.config(edge_type="merge")
        report = self.mutate("refresh", self.snapshot(a=github("closed")))
        self.assertFalse(self.state()["pullRequests"][1]["mergeReady"])
        self.assertTrue(any(a["kind"] == "closed" for a in report["actions"]))
        conflicting = github()
        conflicting["mergeability"] = "conflicting"
        self.mutate("refresh", self.snapshot(a=conflicting))
        self.assertFalse(self.state()["pullRequests"][0]["mergeReady"])

    def test_multiple_stacks_all_required(self):
        self.config(targets=[target(target_id="one"), target(target_id="two")])
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[deployment(target_id="one")]))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "Merged")
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[deployment(target_id="two")]))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "Deployed")

    def test_wrong_sha_proposed_and_unproven_descendant_rejected(self):
        self.config()
        for bad in (dict(deployment(), commitSha=OTHER), dict(deployment(), runType="proposed"),
                    dict(deployment(), commitSha=OTHER, correlation={"kind": "verified_descendant", "evidenceUrls": []})):
            self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[bad]), ok=False)
        proven = dict(deployment(), commitSha=OTHER,
                      correlation={"kind": "verified_descendant", "evidenceUrls": ["https://github.com/Gusto/terraform/compare/a...b"]})
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[proven]))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "Deployed")

    def test_published_module_release(self):
        spec = target("github_release")
        spec["releaseTag"] = "v2.1.0"
        self.config(targets=[spec])
        observation = deployment(kind="github_release")
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]), ok=False)
        observation["release"] = {"tag": "v2.1.0", "isDraft": True, "publishedAt": None}
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]), ok=False)
        observation["release"]["isDraft"] = False
        observation["release"]["publishedAt"] = flow.now()
        observation["release"]["tag"] = "v2.0.0"
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]), ok=False)
        observation["release"]["tag"] = "v2.1.0"
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]))
        self.assertTrue(self.state()["pullRequests"][1]["mergeReady"])

    def test_buildkite_requires_entire_recursive_trigger_graph(self):
        self.config(kind="buildkite")
        observation = deployment(kind="buildkite")
        observation["builds"] = [build(children=["child"])]
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]), ok=False)
        observation["builds"].append(build("child", ["grandchild"]))
        observation["builds"].append(build("grandchild"))
        for field, value in (("state", "failed"), ("blocked", True), ("triggersResolved", False)):
            bad = copy.deepcopy(observation)
            bad["builds"][-1][field] = value
            self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[bad]), ok=False)
        self.mutate("refresh", self.snapshot(a=github("merged"), deployments=[observation]))
        self.assertEqual(self.state()["pullRequests"][0]["state"], "Deployed")

    def test_no_deployment_pr_completes_at_merge(self):
        config = self.config()
        config["pullRequests"][0]["deployment"] = {"mode": "none", "targets": []}
        self.mutate("configure", config)
        self.mutate("refresh", self.snapshot(a=github("merged"), b=github("merged")))
        self.assertEqual(self.state()["status"], "complete")
        self.assertTrue(all(p["state"] == "Deployed" for p in self.state()["pullRequests"]))

    def test_unknown_fields_cycles_and_stale_revision_are_atomic(self):
        config = self.config()
        config["dependencies"].append({"upstream": B, "downstream": A, "type": "merge", "reason": "cycle"})
        self.mutate("configure", config, ok=False)
        snapshot = self.snapshot()
        snapshot["pullRequests"][0]["github"]["accidentalExtra"] = True
        self.mutate("refresh", snapshot, ok=False)
        self.mutate("refresh", self.snapshot(), revision=0, ok=False)

    def test_unchanged_poll_has_no_changes_and_stale_poll_rejected(self):
        self.config()
        snapshot = self.snapshot()
        self.mutate("refresh", snapshot)
        self.mutate("refresh", snapshot, ok=False)
        snapshot["observedAt"] = flow.now()
        report = self.mutate("refresh", snapshot)
        self.assertEqual(report["changes"], [])

    def test_observation_error_preserves_evidence_and_disables_merge(self):
        self.config()
        self.mutate("refresh", self.snapshot())
        snapshot = self.snapshot()
        snapshot["pullRequests"][0].update(github=None, error="GitHub credentials unavailable")
        self.mutate("refresh", snapshot)
        pr = self.state()["pullRequests"][0]
        self.assertEqual(pr["state"], "Reviewed")
        self.assertFalse(pr["mergeReady"])
        self.assertIsNotNone(pr["github"])

    def test_coordination_survives_status_updates(self):
        coordination = self.state()["coordination"]
        coordination["automationId"] = "monitor-1"
        coordination["messages"] = [{"key": "review:one:team", "kind": "slack", "status": "uncertain",
                                     "destination": "channel", "body": "Review request", "url": None, "updatedAt": flow.now()}]
        self.mutate("coordination", coordination)
        self.config()
        self.mutate("refresh", self.snapshot())
        self.assertEqual(self.state()["coordination"], coordination)

    def test_lock_contention_leaves_state_untouched(self):
        before = self.state_path.read_bytes()
        with open(str(self.state_path) + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.cli("validate", ok=False)
        self.assertEqual(self.state_path.read_bytes(), before)

    def test_mermaid_renders_both_dependency_types(self):
        self.config()
        result = self.cli("mermaid")
        self.assertIn("-->|deploy|", result.stdout)
        self.assertIn(A, result.stdout)
        self.config(edge_type="merge")
        self.assertIn("-->|merge|", self.cli("mermaid").stdout)

    def test_missing_run_investigation_needs_two_spaced_checks(self):
        self.config()
        state = self.state()
        state["createdAt"] = "2020-01-01T00:00:00Z"
        observation = deployment("pending")
        observation.update(runId=None, commitSha=None, rawStatus="NO_MATCHING_RUN",
                           correlation={"kind": "unknown", "evidenceUrls": []})
        for timestamp, should_notify in (("2020-01-01T00:00:01Z", False),
                                          ("2020-01-01T00:05:01Z", False),
                                          ("2020-01-01T00:15:01Z", True)):
            snapshot = self.snapshot(a=github("merged"), deployments=[observation])
            snapshot["observedAt"] = timestamp
            flow.refresh(state, snapshot)
            flow.derive(state)
            self.assertEqual(any(a["kind"] == "missing_run" for a in flow.actions(state)), should_notify)

    def test_pause_and_out_of_order_merge_are_visible(self):
        self.config()
        report = self.mutate("refresh", self.snapshot(b=github("merged")))
        self.assertTrue(any(a["key"].startswith("gate-violation:") for a in report["actions"]))
        self.cli("control", "--status", "paused", "--expected-revision", str(self.state()["revision"]))
        report = self.mutate("refresh", self.snapshot(b=github("merged")))
        self.assertEqual(report["actions"], [])

    def test_documented_json_examples_follow_schema(self):
        reference = SCRIPT.parents[1] / "references/state.md"
        examples = re.findall(r"```json\n(.*?)\n```", reference.read_text(), flags=re.S)
        self.assertEqual(len(examples), 3)
        for example, kind in zip(examples, ("configuration", "github", "report")):
            flow.validate(json.loads(example), kind)


if __name__ == "__main__":
    unittest.main()
