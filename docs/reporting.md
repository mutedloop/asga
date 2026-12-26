# Diagnostics, simulation and measurement

## Report a failed check

`check-governance`, `preflight`, `check-writeback`, `check-release`, `guard-path`,
`check-skill-lock`, `status` and `doctor` accept `--format json` (also `--json`)
or `--format sarif`. Codes identify the gate, not a unique message. Each JSON
diagnostic includes severity, the primary input URI, message and remediation.
Use `python3 -m asga explain ASGA-P001` for a lookup. Use native hook protocols,
not diagnostic formats, inside agent hosts.

Example GitHub Actions steps after checkout and Python setup. Enable code
scanning and grant `contents: read` and `security-events: write` in a trusted
workflow with appropriate repository permissions. The upload does not turn a
failed check into a passing one. Reports may include repository paths and values.

```yaml
- name: Check release
  run: python3 -m asga check-release --manifest examples/service-release/releases.json --policy asga.policy.json --format sarif > release.sarif
- name: Upload findings
  if: ${{ !cancelled() && hashFiles('release.sarif') != '' }}
  uses: github/codeql-action/upload-sarif@536ab0cf61cdc964bbc218ac93b5274e7c297b2c
  with:
    sarif_file: release.sarif
    category: asga-release
```

## Compare plans before adopting a new policy

```sh
python3 -m asga policy diff --base HEAD
python3 -m asga policy simulate --base HEAD --history examples/service-release/changes
```

Both read the same `--policy` path at the Git revision and in the working
tree. Use a directory containing only dated JSON service plans for one policy.
With the unchanged example, one plan is grandfathered and one remains
compliant. Lowering the proposed canary cap to 4 makes the 5% rollout newly
failing. The inclusive cutoff only exempts prospective rules. Transitions
take precedence over grandfathered counts. This command reports differences,
not release eligibility: exit 0 means comparison succeeded, even for newly
failing plans. Invalid history or an unavailable revision is an error.

## Local audit trail

Recording is **off** by default. Use an operator-controlled file in a private
directory outside the checkout. Use opaque run identifiers, never personal data.

```sh
export ASGA_AUDIT_LOG="$HOME/asga-decisions.jsonl"
export ASGA_RUN_ID=example-42
python3 -m asga preflight --plan examples/packs/service-release/plan.pass.json
python3 -m asga audit list
python3 -m asga audit show --run example-42
python3 -m asga audit summary
python3 -m asga audit export --run example-42
unset ASGA_AUDIT_LOG ASGA_RUN_ID
```

The gates above, native file adapters and `budget record` append UTC decisions,
including retry/terminal states. The policy digest covers the normalized policy;
it is null for standalone locks, budget events or unavailable hook policies.
`ASGA_HARNESS=ci` distinguishes CI from local CLI. Events omit paths, prompts,
arguments and free-text reasons. No event is guaranteed before a gate reaches
a decision. Failure to record a requested decision is an error, not a rollback
of already persisted budget state. Local logs are mutable, not trusted evidence
of approval. Rotate between campaigns and delete expired logs under your own
retention policy. `audit export` writes JSONL to stdout.

## Reproduce the decision benchmark

Run `python3 -m benchmarks.governance` from the checkout. It uses temporary
fixture copies, not production releases. The reference run had 0/11 false
acceptances, 0/6 false rejections, 11/17 blocked or stopped decisions, and
3/3 matching Claude/Copilot allow-versus-block decisions. Elapsed wall time
includes subprocess startup and is reported per run. Nonzero exit indicates a
mismatch or execution error. This is a deterministic regression set, not a
live model evaluation. Measure real agent trials separately, reporting harness
versions, task distribution and human interventions.

## Optional integrations

Install in a dedicated environment from the same checkout:

```sh
python3 -m pip install . './integrations[mcp,otel]'
python3 -m unittest discover -s integrations/tests -v
```

Select just `mcp` or `otel` if preferred. Configure a local stdio MCP client to
launch `asga-mcp --root /absolute/repo` with optional `--plan`, `--manifest`,
and `--state` paths relative to that root. The operator chooses inputs, not
the model. The server exposes policy, governance and diagnostic lookup plus
the configured preflight, release and budget reads. It cannot grant approval,
change files or request overrides. Only expose a trusted checkout and policy
to a trusted client: results can reveal policy contents and validation errors.
The MCP server refuses release checks under Sigstore-enabled policies; run
the CLI in a trusted verifier environment instead.

`asga-otel --log /private/decisions.jsonl --endpoint http://127.0.0.1:4318`
explicitly replays a bounded log segment as OTLP/HTTP protobuf delta counts
and point-in-time spans. Non-loopback endpoints require HTTPS. Only rule,
harness, decision and timing are exported, never run IDs. Use a trusted
collector. Replay is not idempotent: if metrics succeeded but spans failed,
retrying can duplicate metrics. The exporter exits nonzero on errors and
cannot change the recorded gate result. No gate automatically sends telemetry.
