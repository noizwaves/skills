# Spacelift apply tracking

Use the local Gusto `spacelift` CLI. Check `--help` if its interface has changed. These read-only forms were verified against the installed CLI:

```bash
spacelift list-stacks --format json
spacelift runs list --stack-name 'VERIFIED_STACK_NAME' --tracked-only --sha 'MERGED_COMMIT_SHA' --limit 20 --format json
spacelift runs status --stack-name 'VERIFIED_STACK_NAME' --run-id 'VERIFIED_RUN_ID' --format json
spacelift runs plan --stack-name 'VERIFIED_STACK_NAME' --run-id 'VERIFIED_RUN_ID' --format json
spacelift stack status --stack-name 'VERIFIED_STACK_NAME' --format json
```

`stack status` checks locks; it is not proof an apply succeeded. `runs plan --latest` selects a proposed run and is not post-merge apply evidence. Do not run commands named apply, confirm, promote, trigger, task, unlock, force-unlock, discard, or init as part of this monitoring workflow.

## Correlate the correct runs

1. Use changed paths, the repository's stack/catalog metadata, stack project roots, module consumers, and live stack configuration to find every affected stack. A PR touching a shared component can affect several stacks. Save mappings and their evidence; a guessed stack name is insufficient.
2. Read the PR's actual merged commit SHA. Squash-merge SHAs differ from branch heads.
3. Find tracked runs for that change using `runs list --sha`. Save immutable run IDs and the returned links. Page or expand the bounded lookup when needed; no exact match means pending, not applied.
4. Inspect the selected run's actual state, commit, and type. Do not substitute the newest unrelated or proposed run.
5. If a later tracked commit supersedes the exact merge, verify ancestry with the GitHub compare API or freshly fetched local Git history. Verify its plan includes the intended changes and its tracked apply succeeds. If that cannot be established, request missing evidence and keep the gate pending; user acknowledgment alone is not apply evidence.

Do not require a new run merely because a tracked change was a confirmed no-op. Accept a terminal tracked no-op only when its exact commit and explicit no-change result prove the requested configuration is already applied. A discarded, canceled, failed, or superseded run does not prove completion by itself.

## Interpret progress

Preserve raw status and use the CLI's documented meaning rather than hardcoding a guessed list of every status:

- Queued, initializing, planning, or applying: keep monitoring quietly while progress is normal.
- `UNCONFIRMED`, policy approval needed, blocked dependency, or a lock preventing progress: notify the user once with the required manual step.
- Failure or cancellation: report the relevant diagnostic and the missing action; do not trigger a replacement run.
- No matching tracked run after two distinct scheduled checks, at least 15 minutes apart: notify that dispatch or mapping needs investigation. Continue checks without guessing or auto-triggering.
- Terminal success: confirm it is the relevant tracked apply, or the verified tracked no-op described above. Proposed-plan completion alone never satisfies the apply gate.

Some stacks apply automatically. Observe those to completion. For manually gated stacks, wait for the user and keep watching after they confirm/apply.

An attention message should be concrete:

> TICKET-123 needs your action: PR link is merged. Stack NAME, run LINK (ID), is UNCONFIRMED and ready for manual confirmation. This run is for MERGE_SHA. Downstream app PR remains gated until the apply succeeds.

Do not say “ready to apply” when the run is still planning, has policy failures, belongs to another commit, or has an unresolved dependency. Mention the actual blocker instead.
