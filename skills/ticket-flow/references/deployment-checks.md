# GitHub Releases and Buildkite evidence

Use these checks after merge. The configured target's evidence must contain the PR's actual merge SHA, or a verified descendant containing the intended change. Keep provider IDs, raw state, source URLs, and correlation in the normalized observation; the helper validates the structural evidence, while the collector is responsible for verifying the remote facts.

## Terraform modules: GitHub Release

Classify PRs with changes only under `modules/*` as module changes. Inspect repository release configuration and commit prefixes to understand its strict semver bump. Check the actual published artifact instead of treating the predicted next version as deployed.

Use GitHub MCP to retrieve releases and resolve the release tag to its commit (peeling annotated tags as needed). Compare that commit with the PR merge SHA. A branch name in `target_commitish` is not proof of the tag's current target. A published release containing the merge is sufficient; save the release URL, tag, publication time, and resolved commit. Draft releases, bare tags, and releases that exclude the merge do not pass. When the consumer pins an explicit tag, configure `releaseTag` and require that exact release. Otherwise null accepts a published release containing the change. Do not invent a prefix-to-version mapping; use repository rules.

For a successful `github_release` observation, use its release ID as `runId`, `runType: other`, the resolved tag commit as `commitSha`, and `release: {tag, isDraft: false, publishedAt}`. Link the release and any ancestry/contents evidence. A missing release remains pending. If an actual release workflow is waiting for a human action, use `confirmation_required` with concrete evidence and the precise step; an absent release alone does not establish a manual gate. Never publish a release from this workflow.

The [GitHub release API documentation](https://docs.github.com/en/rest/releases/releases) describes draft/publication fields and the meaning of `target_commitish`.

## Applications: post-merge Buildkite and triggered builds

Prefer the installed `bk` CLI for read-only inspection; fall back to Buildkite MCP when the CLI lacks required data or fails. Verify CLI help before assuming flags. These forms were checked locally:

```bash
bk build list --pipeline 'ORG/PIPELINE' --branch 'MAIN_BRANCH' --commit 'MERGE_SHA' --output json --limit 100
bk build view 'BUILD_NUMBER' --pipeline 'ORG/PIPELINE' --output json
bk api --method GET '/pipelines/PIPELINE/builds/BUILD_NUMBER'
```

Select the required post-merge build(s) for the actual merge commit on the intended branch, not a PR/preview build or an unrelated latest run. Resolve required root pipelines from repository configuration and observed build links. Represent multiple roots as separate required targets. If a later commit is used, prove ancestry and that it includes the change. Missing, ambiguous, or inaccessible builds remain pending; expand/page the lookup rather than assuming no result means success.

Inspect the complete jobs for each root, including dynamically uploaded jobs and trigger jobs. Follow each `triggered_build` recursively, including async triggers; record parent→child IDs, pipeline, commit, URL, state, and the independent `blocked` flag for every build. Child builds can have different commits: prove their relationship through the actual trigger job, not a guessed commit match. Fetch complete/paginated jobs when the build response is truncated. Only set `triggersResolved: true` after all jobs/trigger relationships are accounted for. A required trigger with no build yet is unresolved; do not silently drop it. A terminal parent with no trigger jobs has an empty child list and resolved triggers.

`passed` is necessary for every required build. Also require `blocked: false`; the REST API can retain a previous state while independently reporting a build blocked. Scheduled/running/waiting builds remain pending or running. Failed/canceled/skipped/not-run builds do not count as passed. Missing descendants and unresolved triggers keep the target incomplete even if the parent passed. Only mark the aggregate target `succeeded` once the entire reachable build graph passes. A failed child makes it failed; a concrete manual unblock/approval makes it `confirmation_required`, with the affected build link and exact action. Never retry, rebuild, create, cancel, or unblock a build here.

Use the root's globally unique build ID for `runId`, `runType: other`, and the full reachable build set in `builds`. Keep pipeline-local build numbers for CLI lookups; they are not globally unique IDs. Save all source links in `evidenceUrls`.

The [Buildkite Builds API](https://buildkite.com/docs/apis/rest-api/builds) defines `blocked`, build IDs versus numbers, and trigger jobs' `triggered_build` data.
