# Offline release evidence v1

`check-release` still requires every existing Layer 4 check, including the
written human authorization. Optional evidence **adds** requirements; it never
creates a receipt, approves a job, or authorizes deployment. Model reviews remain
`advisory_only: true`. No production API or GitHub token is needed.

## Enable prospectively

Add this object to a **trusted, protected** policy; omit either rule if not
required. Each inclusive cutoff must be at or above `prospective_release_cutoff`.
Choose new cutoffs beyond existing history: earlier releases keep their existing
checks and receipts without a new context, export or bundle.

```json
{
  "release_evidence": {
    "repository": "example/repo",
    "workflow": "example/repo/.github/workflows/release.yml@refs/heads/main",
    "environment": "production",
    "approval": {
      "cutoff": "2.5.0",
      "reviewer_ids": ["42"],
      "max_age_seconds": 3600
    },
    "sigstore": {
      "cutoff": "2.6.0",
      "issuer": "https://token.actions.githubusercontent.com",
      "identity": "https://github.com/example/repo/.github/workflows/release.yml@refs/heads/main"
    }
  }
}
```

Set manifest `environment` to match. Add `approval_evidence` (e.g.
`evidence/reviews.json`) and/or `sigstore_bundle` (e.g.
`evidence/api.sigstore.json`) to the applicable service entries, **not** the
receipt. Paths must resolve to regular files inside the manifest directory.
Never execute candidate code in the verifying job. Pin the verifier, policy,
workflow, immutable checkout and expected release target independently of the
candidate. In particular, enforce version monotonicity externally; the gate
cannot distinguish a rollback to a grandfathered version from historical replay.

For applicable releases, supply trusted GitHub Actions `GITHUB_REPOSITORY`,
`GITHUB_WORKFLOW_REF`, `GITHUB_SHA` (40 lowercase hex characters), `GITHUB_RUN_ID`,
`GITHUB_RUN_ATTEMPT` and `GITHUB_ACTOR_ID`. For offline use, provision these
out-of-band from the intended protected run, not from the files being checked.
Repository and workflow must match policy exactly. Ensure the workflow checks
out the specified commit. Use a trusted clock.

## Build the unsigned statement

```sh
python3 -m asga.evidence --manifest releases.json --policy asga.policy.json \
  --service checkout-api > checkout.statement.json
```

This emits bytes only, **not** a gate result. Require a unique service entry.
The [in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md)
uses the [SLSA provenance v1](https://slsa.dev/spec/v1.0/provenance) predicate.
The build type `https://github.com/mutedloop/asga/release-evidence/v1` describes
assembly of a release candidate, not a claim about upstream image builds,
SLSA level, or human approval.

| Input | v1 location and SHA-256 preimage |
| --- | --- |
| Candidate | `subject[0]`, name = service, exact `deploy_config` bytes (not the container image) |
| Plan | `predicate.buildDefinition.resolvedDependencies` named `plan`, exact `change_plan` bytes |
| Policy | `policy`, UTF-8 of Python `json.dumps(asdict(policy), sort_keys=True)` including defaults, using the pinned ASGA version |
| Report | `report`, exact benchmark report bytes |
| Receipt | `receipt`, exact release receipt bytes |

All digests are lowercase hex in `digest.sha256`. `externalParameters` binds
service, version, repository, workflow, environment, commit, run ID, attempt
and actor ID. `runDetails` identifies the workflow builder and run attempt.
Statement bytes are UTF-8 of `json.dumps(statement, sort_keys=True,
separators=(",", ":"), allow_nan=False)` without a newline. Do not reformat.

## Independent protected-environment approval

Configure required human reviewers, prevent self-review and disable admin
bypass. [GitHub plan constraints](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#required-reviewers):
on Free, Pro and Team, required reviewers are public-repository only. For
private/internal repositories verify Enterprise availability or use an
equivalently controlled external review system. Never silently downgrade to a
declaration when protection or evidence is unavailable.

An independent trusted collector must join authenticated environment review
history, run metadata and immutable candidate/statement digests presented to
the reviewer. GitHub's review history alone does not bind artifact digests.
Require a real, current human approval for this attempt, not a bypass or a bot;
resolve the original actor, rerun initiator and commit author to stable GitHub
user IDs. Refuse ambiguous, missing, superseded or revoked reviews. Export one
record per service in a single file; example shape (placeholders, not valid
evidence):

```json
{
  "reviews": [{
    "service": "checkout-api", "version": "2.5.0",
    "repository": "example/repo", "environment": "production",
    "workflow": "example/repo/.github/workflows/release.yml@refs/heads/main",
    "commit": "<commit>", "run_id": "501", "run_attempt": "1",
    "actor_id": "12", "triggering_actor_id": "13", "author_id": "14",
    "reviewer_id": "42", "reviewer_type": "User", "state": "approved",
    "approved_at": "2026-03-10T12:00:00Z",
    "candidate_sha256": "<deploy config digest>",
    "statement_sha256": "<unsigned statement digest>"
  }]
}
```

Deliver **`ASGA_APPROVAL_SHA256`**, the lowercase SHA-256 of those exact export
bytes, separately through a protected authenticated channel. **Never compute
the expected digest from a submitted file in the gate** or let the candidate
choose environment variables. The pin authenticates the collector's export;
ASGA does not fetch reviews, establish identities itself, or detect revocation
since export. Re-export immediately before release and keep the age limit
short. The allowlisted human reviewer must differ from all three IDs. Missing,
future, stale, mismatched or ambiguous evidence fails the gate.

## Optional offline Sigstore verification

Have the independently trusted workflow sign the exact statement as a blob
using [Cosign](https://docs.sigstore.dev/cosign/verifying/verify/) and supply a
modern Sigstore JSON bundle including certificate and transparency evidence.
Provision absolute paths `ASGA_COSIGN` (trusted pinned Cosign 3 executable)
and `ASGA_TRUSTED_ROOT` (independently authenticated, current local Sigstore
trusted root JSON). The core has no Python dependencies. Run:

```sh
python3 -m asga check-release --manifest releases.json --policy asga.policy.json
```

The gate reconstructs the statement and pipes it to `cosign verify-blob
--offline --trusted-root … --certificate-identity … --certificate-oidc-issuer …
--bundle … -` with a 30-second timeout. Missing inputs, process errors, and
nonzero exits fail closed. No candidate-provided executable, URLs for evidence
retrieval, or signature-status declarations are accepted. Deny network egress
at the runner boundary. For hosts prohibiting subprocesses, do not provision
`ASGA_COSIGN`; required verification then fails rather than being skipped.
Provenance never substitutes for a human decision.
