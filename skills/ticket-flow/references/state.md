# Versioned flow state and CLI

## Contract

The source of truth is `state.json`, validated against [../schemas/ticket-flow.schema.json](../schemas/ticket-flow.schema.json), JSON Schema draft 2020-12. The schema root describes state; `$defs/configuration`, `$defs/observations`, `$defs/coordination`, and `$defs/report` describe the other documents. Every object rejects unknown fields, every documented field is required (nullable where indicated), and `schemaVersion` is exactly `1`. An incompatible change requires a schema version and migration; never silently reinterpret an older version.

The Python helper uses `jsonschema` with format checking. Run with `uv run --script` to resolve its declared dependency, or use an environment with `jsonschema[format]>=4.23,<5`. It performs no remote operations. Remote adapters/agents collect and normalize evidence; only the helper writes state. The helper also enforces cross-document rules that JSON Schema alone cannot express: a DAG, valid node/target references, unique IDs, current revision, monotonic observations, and provider-specific success evidence.

| State field | Meaning |
| --- | --- |
| `flowId`, `chatId`, `ticketUrl` | Flow identity, originating chat, optional ticket |
| `schemaVersion`, `revision` | Versioned format and concurrency token |
| `configured` | False until every PR's branch, deployment policy, and the DAG are explicit |
| `status` | `active`, `paused`, `cancelled`, or derived `complete` |
| `pullRequests` | Fixed enrolled PR set, evidence, derived states, incoming gate blockers, and `mergeReady` |
| `dependencies` | `{upstream, downstream, type, reason}`; `type` is `merge` or `deploy` |
| `coordination` | Confirmed monitor ID/status, verified review routes, and outbound-message ledger |

PR IDs retain the `owner/repo#number` spelling from the supplied URLs. Timestamps are RFC 3339 UTC ending in `Z`; commit SHAs are full 40-character lowercase hex. IDs, URLs, and configuration must agree. Each pair has at most one edge: `deploy` already implies `merge`. Review gates remain independent from merge dependencies.

`mergeBranch` records the intended base branch, normally the repository's main branch. `merge` edges require the upstream to have merged into that branch. `mergeReady` requires current-head passing CI, repository-valid reviews, a non-draft open PR, known clean mergeability, the intended base branch, no observation error, a configured graph, and all incoming gates satisfied. It is advisory; only the user merges. A closed-unmerged PR satisfies neither edge type.

A deployment policy is `unconfigured` only during initialization, `none` for explicit no-deployment PRs, or `required` with at least one target. All configured targets are required; represent stacks/pipelines separately. Targets have stable local IDs plus `kind`, `environment`, `locator`, `verification`, and nullable `releaseTag`. Supported kinds:

| Kind | Locator | Success evidence |
| --- | --- | --- |
| `spacelift` | Verified stack name | Matching tracked apply or verified tracked no-op |
| `github_release` | `owner/repo` | Published release whose resolved tag commit includes the merge; exact tag if `releaseTag` is set |
| `buildkite` | `organization/pipeline` | Passing merged-commit root build and recursively passing triggered builds |
| `custom` | Agreed target identity | Explicitly agreed verification, commit correlation, and evidence URLs |

Changing a target's configuration clears its observations. An unchanged target keeps its evidence. Configuration changes should follow newly agreed requirements, not be used to remove a failing gate. The helper never expands or shrinks the enrolled PR set; a revised set is a separately agreed flow.

## Commands

Resolve the installed skill path into `FLOW_SCRIPT`. Resolve the private runtime path from the environment. These are local files, not repository artifacts:

```bash
FLOW_SCRIPT="$HOME/.agents/skills/ticket-flow/scripts/flow.py"
FLOW_DIR="${CODEX_HOME:-$HOME/.codex}/ticket-flow/BUILD-123"
FLOW_STATE="$FLOW_DIR/state.json"

uv run --script "$FLOW_SCRIPT" init --state "$FLOW_STATE" \
  --flow-id BUILD-123 --chat-id ORIGINATING_CHAT_ID \
  --ticket-url https://example.atlassian.net/browse/BUILD-123 \
  --pr https://github.com/Gusto/terraform/pull/123 \
  --pr https://github.com/Gusto/web/pull/456
```

`init` creates private directories, a mode-600 state file, and a sibling lock file. It refuses to overwrite existing state. No GitHub or deployment write occurs. Start here before waiting for clarifications; unknown gates cannot produce merge readiness.

Create `configuration.json` matching `$defs/configuration`. For example:

```json
{
  "schemaVersion": 1,
  "pullRequests": [
    {
      "id": "Gusto/terraform#123",
      "title": "Create resource needed by the app",
      "mergeBranch": "main",
      "deployment": {
        "mode": "required",
        "targets": [{
          "id": "production-stack",
          "kind": "spacelift",
          "environment": "production",
          "locator": "verified-stack-name",
          "verification": "Inspect tracked apply for the actual merged commit",
          "releaseTag": null
        }]
      }
    },
    {
      "id": "Gusto/web#456",
      "title": "Use the resource",
      "mergeBranch": "main",
      "deployment": {
        "mode": "required",
        "targets": [{
          "id": "merged-build",
          "kind": "buildkite",
          "environment": "ci",
          "locator": "gusto/verified-pipeline",
          "verification": "Merged build and every recursively triggered build pass",
          "releaseTag": null
        }]
      }
    }
  ],
  "dependencies": [{
    "upstream": "Gusto/terraform#123",
    "downstream": "Gusto/web#456",
    "type": "deploy",
    "reason": "The app requires the resource to exist before it merges"
  }]
}
```

Read `revision` from state before each mutation. These example revisions assume no intervening writes; substitute the actual current revision:

```bash
jq '.revision' "$FLOW_STATE"
uv run --script "$FLOW_SCRIPT" configure --state "$FLOW_STATE" \
  --expected-revision 0 --input "$FLOW_DIR/configuration.json"
uv run --script "$FLOW_SCRIPT" refresh --state "$FLOW_STATE" \
  --expected-revision 1 --input "$FLOW_DIR/observations.json"
uv run --script "$FLOW_SCRIPT" mermaid --state "$FLOW_STATE" > "$FLOW_DIR/dag.mmd"
uv run --script "$FLOW_SCRIPT" validate --state "$FLOW_STATE"
```

Other writers use the same concurrency checks:

```bash
uv run --script "$FLOW_SCRIPT" coordination --state "$FLOW_STATE" \
  --expected-revision 2 --input "$FLOW_DIR/coordination.json"
uv run --script "$FLOW_SCRIPT" control --state "$FLOW_STATE" \
  --expected-revision 3 --status paused
```

`coordination` replaces only the coordination document; start from its existing contents and retain all message keys. `control` accepts `active`, `paused`, or `cancelled`; the agent must also update the actual scheduler. Resuming with `active` reconciles completion from the stored facts. Reconfiguration, refresh, and coordination updates preserve unrelated state.

## Observation input

An observation document has `schemaVersion: 1`, `observedAt`, and exactly one entry in `pullRequests` per enrolled PR. Each entry has `id`, `github`, nullable `error`, and `deployments`. Use `github: null` plus an explanatory error on lookup failure; old facts stay stored, and that PR is not merge-ready. Omit an unavailable deployment observation from the array and record the integration error. Unobserved deployment targets retain their last evidence. Never submit an invented success to fill a missing result.

A complete GitHub observation looks like this (use actual SHAs and source links):

```json
{
  "lifecycle": "open",
  "isDraft": false,
  "baseBranch": "main",
  "mergeability": "clean",
  "headSha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "mergeSha": null,
  "ci": {"status": "passing", "headSha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
  "review": {"status": "approved", "headSha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
  "evidenceUrls": ["https://github.com/Gusto/web/pull/456"]
}
```

CI statuses are `unknown`, `running`, `passing`, `failing`; review statuses are `unknown`, `pending`, `approved`, `changes_requested`. Only the current head's assessments count. A merged observation needs its actual `mergeSha`, which may differ from `headSha`. Once observed merged, its lifecycle and merge SHA cannot be replaced by a contradictory observation. A newer observation of the same facts produces no timestamp-only changes.

Deployment observations match `$defs/deploymentObservation`; every field is required:

| Field | Use |
| --- | --- |
| `targetId` | Existing configured target |
| `status` | `pending`, `running`, `confirmation_required`, `succeeded`, or `failed` |
| `commitSha` | Observed applied/released/root-build commit, nullable while unknown |
| `runId`, `runType` | Provider ID and `tracked`, `proposed`, `other`, or null |
| `rawStatus`, `note` | Raw provider state and concise interpretation |
| `evidenceUrls` | Source links; nonempty for success/confirmation |
| `correlation` | `{kind: unknown/exact/verified_descendant, evidenceUrls: [...]}` |
| `confirmationAction` | Concrete human action, required when confirmation is pending; otherwise null |
| `release` | `{tag, isDraft, publishedAt}` for a release (publication time can be null while draft); otherwise null |
| `builds` | Complete reachable Buildkite build set; empty for other kinds |

`exact` requires `commitSha == mergeSha`. `verified_descendant` requires a resolved commit and evidence URLs proving ancestry **and that the deployed/released result includes the intended change**. Provider-specific checks still apply. If that proof is unavailable, use `unknown` and keep the target pending. User acknowledgment is never correlation evidence.

A Buildkite record has `id`, `pipeline` (`organization/pipeline`), `url`, `commitSha`, raw `state`, `blocked`, `triggeredBuildIds`, and `triggersResolved`. Use globally unique build IDs, not pipeline-local build numbers. `runId` selects the root record; it must match the target pipeline and observed commit. Set `triggersResolved` only after inspecting the complete job/trigger set. Success requires every reachable record to be `passed`, unblocked, and trigger-resolved, with every child present and no disconnected records. This includes async triggers; a green parent alone is insufficient. Do not claim success when a trigger child is still unknown or missing.

For missing Spacelift tracked runs, report `status: pending`, `rawStatus: NO_MATCHING_RUN`, unknown correlation, and null run ID. The helper persists first-missing time and check count; it emits an investigation action after at least two distinct checks 15 minutes apart.

## Output and failures

Successful mutation commands emit a single JSON document matching `$defs/report`:

```json
{
  "schemaVersion": 1,
  "flowId": "BUILD-123",
  "revision": 4,
  "changes": [{"path": "/pullRequests/0/state", "before": "Merged", "after": "ConfirmationRequired"}],
  "actions": [{
    "key": "manual:Gusto/terraform#123:production-stack:run-123:UNCONFIRMED",
    "kind": "confirm",
    "prId": "Gusto/terraform#123",
    "targetId": "production-stack",
    "message": "Confirm the matching tracked run in Spacelift"
  }]
}
```

Changes use JSON Pointer paths and before/after JSON values; array indexes refer to the corresponding state snapshots. Timestamps and revision churn are excluded. An initial report includes the complete initial state as the root change. `actions` lists currently actionable work, not only newly arising work: consume keys with the durable notification ledger. An unchanged poll has `changes: []`. Completion appears as a `/status` change; notify once even when `actions` is empty.

Validation, graph, timestamp, revision, and evidence failures exit `2`, emit a JSON error on stderr, and leave state unchanged. Do not take downstream actions on a failed refresh. File locks release automatically on process exit; do not delete an active lock file. `validate` is read-only and checks both schema and derived consistency; `mermaid` prints the current DAG only.
