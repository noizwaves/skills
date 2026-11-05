---
name: investigate
description: Deeply investigate a failing system from a snippet, error, logs, link, or description. Trace problems across repositories to their root cause, then share an evidence-backed hypothesis and what fixing it would involve. Research only; do not implement changes.
disable-model-invocation: true
---

# Investigate

Deeply investigate the reported failure and explain the causal chain from symptom
to root cause. Treat the supplied snippet and any initial diagnosis as leads to
verify, not conclusions.

## Research only

Inspect code, configuration, logs, traces, metrics, and deployment records. Do not
edit source files, implement fixes, change configuration or data, retry jobs, or
perform operational actions. Cloning repositories for inspection is allowed.

## Evidence sources

- **Datadog:** Use the MCP and `pup` CLI to investigate logs and metrics.
- **AWS:** Use read-only AWS CLI commands with an explicit `--profile`, limited
  to these profiles:
  - `atlas.gusto-cicd-buildkite-compute-sandbox.read`
  - `atlas.gusto-cicd-buildkite-compute-default.read`
  - `gusto-main.gusto-main.buildstabilityprodinfra`
- **Switchboard:** Use the MCP to inspect deployments.
- **Upstream status pages:** Check official status pages for services in the
  failing dependency path, such as [GitHub](https://www.githubstatus.com/) and
  [Buildkite](https://www.buildkitestatus.com/). Discover the equivalent page for
  other providers as needed.

## Follow the evidence

- Establish the actual failure, expected behavior, affected scope, and relevant
  environment and time window. Ask for missing context only when it blocks useful
  progress.
- Check upstream incident history for that time window early in the investigation,
  even if the service is currently operational. Read relevant incident details
  and updates; compare impact and recovery times, affected components, and regions
  with the observed failures, accounting for time zones. Link matching incidents
  as evidence, and verify the causal connection with runtime evidence. An overlap
  alone does not establish causation; an absent incident report does not rule out
  an upstream failure.
- Trace each problem through callers, dependencies, infrastructure, and external
  services until its underlying cause is understood. Separate initiating failures
  from downstream symptoms; do not stop at an error wrapper, system boundary, or
  first plausible explanation.
- Follow payloads, configuration, and execution paths across repositories. Clone
  additional repositories into `~/workspace` when required. Inspect the revision
  used by the failing build or deployment rather than assuming current code
  explains historical behavior.
- Correlate runtime evidence with code using identifiers, versions, and event
  times. Compare failing cases with successful ones, and check query scope and
  sampling before interpreting missing results.
- Test competing explanations against the evidence, including observations that
  could disprove the leading hypothesis. Verify that the proposed cause explains
  the timing, symptom, and affected scope. Continue until the causal chain is
  supported and credible alternatives have been checked, or evidence or access
  prevents further progress.

## Share the conclusion

Give a succinct, clear hypothesis explaining the problems and their root cause,
with links to the decisive runtime evidence and relevant code. Distinguish facts
from inferences and state confidence and unresolved gaps; if the root cause is
not established, say so and identify the next check needed.

Explain what fixing the root cause would involve: where the change belongs, why
it addresses the cause, and how to verify it. Propose the fix without making it.
