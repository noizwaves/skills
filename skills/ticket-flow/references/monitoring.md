# Durable monitoring

## State and each check

Store private runtime state outside source control at `${CODEX_HOME:-$HOME/.codex}/ticket-flow/<flow-id>/state.json`. Use the environment to resolve this path; do not store credentials or raw sensitive logs. Initialize it at flow start, before waiting for discovery. Read [state.md](state.md) for the schema and helper commands.

Each wake reads the installed skill and durable state, collects fresh observations for every enrolled PR, and runs `flow.py refresh` with the revision it read. The script preserves coordination metadata, rejects stale revisions/observations, updates derived gates, and outputs JSON changes and current actions. A revision conflict means reread and recollect; never replay a stale observation over newer work. If an integration fails, record its error, preserve prior evidence, notify once, and continue independent checks. The script does not call integrations itself.

The script locks each state mutation with an OS file lock. Additionally serialize the **whole check and any outbound sends** with a flow-specific exclusive directory lock. Record an execution token and start time; release it in cleanup. A competing wake skips the flow. Reclaim a stale directory lock only after verifying its owner is inactive; age alone is insufficient. If ownership cannot be established, surface it once in Codex and send nothing. Do not hold the script's short-lived file lock while calling external services.

Use `flow.py coordination` for scheduler IDs, review-route evidence, and messages. Preserve existing entries when updating the coordination document. Before sending, persist `pending`; after confirmed delivery, persist `sent` and the returned link. An ambiguous response becomes `uncertain`. Inspect recent channel messages for the PR before retrying uncertain delivery. If unresolved, notify once in Codex and do not resend. Never mark sent based solely on a tool call being attempted.

The output's `changes` omits poll timestamps/revision churn. Its `actions` describes **all currently actionable work**, including unchanged actions. Deduplicate sends using durable message keys; the presence of an action is not authorization for a repeat message. Review request keys are `review:<pr>:<team>` across heads; helper review actions merely prompt checking outstanding teams. Manual action keys include the PR, target, run, and raw state; merge-ready keys include PR and head. Do not repeat unchanged failures or waiting states every 15 minutes. Re-notify for a new run, materially changed blocker, or explicit user request. Record completion once with `complete:<flow-id>` even though a complete flow has no pending actions.

After a material graph/state change, regenerate `dag.mmd` with `flow.py mermaid`. It is a disposable rendering of `state.json`, never a second source of truth.

## Scheduler

A skill file does not execute after a turn ends. For an invocation with an existing draft PR set, set up recurring execution with `mcp__codex_app__automation_update` if available. Use a thread heartbeat every 15 minutes. Inspect existing automations and reuse/update the matching monitor; do not create duplicates.

Keep one monitor per originating chat, with that chat's active flow-state paths. Preserve this behavior in the prompt:

> Check the active Ticket Flow state paths for this chat every 15 minutes. Read the installed skill and versioned state; enroll no other PRs and create no PRs. Collect fresh current-head GitHub observations and post-merge Spacelift, GitHub Release, and Buildkite evidence. Follow triggered Buildkite builds recursively. Update each state only through flow.py refresh; consume its changes and keyed actions, and persist outbound-message status through flow.py coordination. Remain quiet when nothing actionable changes. Wait for the user to mark PRs ready, merge, publish releases, and perform manual deployment actions. Send only authorized initial reviews to Switchboard-verified Slack channels. Never mutate deployments. Notify this Codex chat for concrete blockers, manual actions, merge readiness, or completion; deduplicate notifications.

Use the tool's supported schedule format. Do not hand-write automation directives or install a cron workaround. Record the confirmed automation ID with the coordination command. A configured skill or an unconfirmed tool call is not an active monitor.

If scheduling is unavailable, record `monitorStatus: unavailable`, report that background monitoring is inactive, and leave state usable for an explicit “check Ticket Flow” invocation. Do not claim monitoring continues or spin in a sleep loop.

## Recovery and stopping

Reconcile actual remote state after an uncertain Slack or scheduler call; reuse confirmed resources. Authentication failure does not establish approval or completion. Keep uncertain PR/stack/build/release mappings unresolved and ask for missing evidence.

A PR closed unmerged gets a `closed` action and blocks its downstream gates; no new lifecycle enum value is needed. Agree on cancellation or a revised input set rather than silently dropping it. Pausing/canceling uses `flow.py control` and disables that flow's recurring checks. Retire a shared heartbeat only when no other active flow needs it. Do not archive the chat unless requested.
