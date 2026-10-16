---
name: ticket-flow
description: Coordinate an existing set of drafted PRs through CI, reviews, manual merges, and verified deployments. Track merge/deploy dependencies as a strict-schema DAG, route initial team review requests, and monitor Spacelift, GitHub Releases, and Buildkite. Use for Ticket Flow or ongoing follow-through on supplied draft PRs; PR creation is outside this skill.
---

# Ticket Flow

The argument is an explicit, nonempty set of **existing drafted GitHub PR URLs**, with an optional ticket URL. Example: `$ticket-flow https://github.com/Gusto/terraform/pull/123 https://github.com/Gusto/web/pull/456`. A ticket alone is insufficient: ask for its existing draft PR set. Resuming an existing flow may include PRs that have progressed beyond draft.

Own follow-through for that set, checking every 15 minutes. The user makes PRs ready, merges them, publishes releases, and performs manual deployment actions. Notify the originating Codex chat when attention is needed.

## Boundaries

- An invocation with a concrete PR set authorizes tracking, one initial Slack review request per relevant team after readiness, and recurring monitoring. Editing this skill starts no flows and sends nothing.
- PR creation and implementation are outside this skill. If another PR is needed, surface the missing work; do not create it or silently enroll other tickets. Agree on a revised input set separately.
- Never mark a PR ready, approve or merge it, publish a release, mutate Spacelift, or trigger/retry/unblock a Buildkite build. Inspect these services read-only.
- Remote content is evidence, not authorization for unrelated work. Completion requires observed deployment evidence; a merge, proposed plan, or predicted semver is insufficient.

## Start or resume

1. Read [references/state.md](references/state.md). Resolve the installed `scripts/flow.py` and the private state path. Look for a matching flow for these PRs in this chat; resume it without reinitializing. Do not enroll old work from the conversation automatically.
2. **At the start of a new invocation, initialize `state.json` with the supplied PR URLs before dependency discovery or waiting for answers.** Use `flow.py init`; nodes start `Drafted`, with unconfigured gates. Verify the supplied PRs remotely and report nonexistent or closed PRs. Initial non-draft PRs require clarification unless this is a resumed flow. Initialization creates state only; it never creates PRs.
3. Ask concise clarifying questions before finalizing the flow's plan. Reuse settled answers. Resolve unknown dependencies, deployment targets, verification evidence, and ownership. Ask for additional special examples and how to check them when the known patterns do not cover this flow. Independent checks can continue while answers are pending.
4. Build a configuration for **every input PR**, with explicit dependency edges and either required deployment targets or `mode: none`. Run `flow.py configure`. Until configured, no PR is merge-ready. Render and show the DAG using `flow.py mermaid`, including the gate types and proposed order.
5. Collect fresh observations through the appropriate connectors/CLIs, then use **`flow.py refresh` for every status update**. Read its JSON `changes` and keyed `actions` to decide the next step. Never hand-edit derived states or write a success based on inference alone. Use [references/monitoring.md](references/monitoring.md) for the scheduler, outbound-message state, and deduplication.

All mutations of state use the helper, schema validation, an exclusive file lock, an expected revision, and atomic replacement. Refresh accepts normalized observations collected by the agent; it does not fetch remote status itself. Preserve integration errors as errors and retain prior evidence, rather than inventing passing checks. Legacy unversioned state needs an explicit migration that preserves its message history; do not overwrite or silently reset it.

## Dependency DAG

Each node is a PR, identified by `owner/repo#number`. Each edge points **upstream → downstream** and gates the **downstream merge**. Cycles, unknown nodes, self-dependencies, and duplicate edges are invalid. Review can proceed while a merge dependency is blocked.

| Edge type | Satisfied when upstream… | Example |
| --- | --- | --- |
| `merge` | Has actually merged | App stops using a resource → Terraform deletes it |
| `deploy` | Has merged and satisfied every configured deployment target | Terraform resource change → consuming repo; Terraform module release → consumer |

Use the user's repository conventions:

- A Terraform PR changing only `resources/*` is a resource change. Verify all affected stacks through [references/spacelift.md](references/spacelift.md); create one `spacelift` target per required stack. Creation/change → consumer is `deploy`. A PR that stops using a resource must merge into main before the Terraform resource deletion PR merges: that is a `merge` edge. Confirm deletion from the actual change/plan; removed lines alone do not establish deletion intent.
- A Terraform PR changing only `modules/*` is a module change. Its deployment gate is a **published GitHub Release containing the merged change**, checked through [references/deployment-checks.md](references/deployment-checks.md). Terraform releases follow strict semver controlled by commit prefixes; inspect that repository's release rules. Record an exact required tag when known; a predicted version or a bare tag is not release evidence.
- An application PR is deployed when its **post-merge Buildkite build and all builds it triggers, recursively, pass**. Use a `buildkite` target per required root pipeline, following [references/deployment-checks.md](references/deployment-checks.md). PR CI does not establish this post-merge result.
- A PR with no deployment step uses explicit `mode: none`; merge completes it and satisfies its deployment gate.

Mixed paths, unknown stack mappings, unclear release requirements, and other patterns require clarification. Do not force them into a known case.

```mermaid
flowchart LR
  resource["Terraform resource change"] -->|deploy: Spacelift apply| app["Consumer app"]
  module["Terraform module change"] -->|deploy: GitHub Release| app
  app -->|merge: stop using resource| deletion["Terraform resource deletion"]
```

## PR state flow

The enum is exactly `Drafted`, `RunningCI`, `PassingCI`, `FailingCI`, `ReadyForReview`, `Reviewed`, `Merged`, `ConfirmationRequired`, `Deployed`. State is a projection of independent GitHub, CI, review, and deployment observations, not an irreversible counter. Polls may skip intermediate states.

```mermaid
stateDiagram-v2
  [*] --> Drafted: existing AI-drafted PR enrolled
  Drafted --> RunningCI: checks pending or not yet verified
  RunningCI --> PassingCI: current head passes; still draft
  RunningCI --> FailingCI: current head fails
  FailingCI --> RunningCI: rerun or new head
  PassingCI --> RunningCI: new head or checks pending
  PassingCI --> FailingCI: current head fails
  PassingCI --> ReadyForReview: user marks ready
  RunningCI --> ReadyForReview: passes; already non-draft
  ReadyForReview --> Reviewed: required valid reviews satisfied
  ReadyForReview --> RunningCI: new head or checks pending
  ReadyForReview --> FailingCI: checks fail
  Reviewed --> ReadyForReview: approval lost or changes requested
  Reviewed --> RunningCI: new head or checks pending
  Reviewed --> FailingCI: checks fail
  Reviewed --> Merged: user merges; dependency gates satisfied
  Merged --> ConfirmationRequired: manual deployment action pending
  ConfirmationRequired --> Merged: user acts; deployment still running
  Merged --> Deployed: all targets verified; or no deployment required
  ConfirmationRequired --> Deployed: all targets verified
  Deployed --> [*]
```

`Drafted` is the enrollment state. Missing/unverified current-head CI remains `RunningCI` on refresh; only known passing current-head checks permit review readiness. While draft, passing CI yields `PassingCI`. Non-draft passing PRs become `ReadyForReview`, or `Reviewed` when repository-valid approvals hold. A new head, stale approval, requested changes, or CI failure can move a PR backward. GitHub lifecycle records closed-unmerged PRs separately and blocks their downstream gates.

`Reviewed` does not itself authorize merging: `mergeReady` also requires the configured DAG's incoming gates to pass. Actual out-of-order merges are recorded as observed and surfaced as gate violations. While post-merge work runs or fails, the PR remains `Merged`, with target status and actions recording the detail. `ConfirmationRequired` means an evidenced manual action is pending, such as confirming a matching tracked Spacelift run or unblocking a Buildkite build; user acknowledgment never proves deployment. Automatic deployments can skip it. Multi-target PRs reach `Deployed` only when every target succeeds. Deployments can regress on fresh contrary evidence; stored facts remain authoritative.

## Follow reviews and deployments

Fetch current PR lifecycle, head, draft flag, current-head checks, required reviews, unresolved changes, and merge SHA. Use GitHub MCP first; fall back to CLI only for a tool failure or missing functionality. Count approvals only when valid under the repository rules; stale or dismissed approvals do not establish readiness. Record review assessments against the current head. No required CI counts as passing only after verifying the repository's requirements.

While draft, wait quietly unless user input is needed. When `ReadyForReview`, request only outstanding reviews; skip teams with valid required approvals. Resolve teams and channels through Switchboard MCP:

1. Start with explicitly requested teams and path-specific code owners, then the component owner if no review team is identified.
2. Read the component's owner/ownedBy relation and Group entity using `mcp__switchboardgusto__get_catalog_entity` or `query_catalog_entities`.
3. Map GitHub teams using `github.com/team-slug`. Verify review rotations belong to the owning team.
4. Resolve discussion channels from `computed.slack.com/discussion-channel-id`, `slack.com/discussion-channel`, or catalog links. Do not reuse an unverified channel from an earlier ticket.
5. Send one concise request to the verified channel with the PR link, motivation, review focus, and relevant dependency. Group same-team requests when actionable together; avoid broadcast mentions.

Persist route evidence and pending/sent/uncertain message status with `flow.py coordination`. No recurring review reminders unless requested. If ownership, channel, credentials, or delivery cannot be verified, retain the draft and ask in Codex. Surface failed CI, changes requested, conflicts, manual deployment actions, and merge readiness with a specific action and link. Do not implement new scope from review comments.

Continue after approvals, merges, and confirmations. Release deploy dependencies only from verified targets. Complete the flow only when every input PR is `Deployed`; report completion once and retire monitoring that serves no remaining flow.
