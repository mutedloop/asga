# JSON authoring contracts

The standalone [v1 schemas](../schemas/v1/) use JSON Schema Draft 2020-12.
Use them for completion and early feedback, **not release authorization**.
Copy the directory from a reviewed ASGA tag into your workspace at `schemas/v1/`.
Pin that copy and review changes before upgrading. The `$id` identifies each
contract; local references do not require network access. Breaking contract
changes belong in a new version directory.

## Editor setup

In VS Code, merge these entries into `.vscode/settings.json`. Adapt the file
patterns to your naming conventions. Associate files externally rather than
adding `$schema` fields to signed, locked or hash-bound artifacts.

```json
{
  "json.schemas": [
    {"fileMatch": ["**/asga.policy.json"], "url": "./schemas/v1/policy.schema.json"},
    {"fileMatch": ["**/changes/plan*.json", "**/plan.*.json"], "url": "./schemas/v1/plan.schema.json"},
    {"fileMatch": ["**/releases.json"], "url": "./schemas/v1/manifest.schema.json"},
    {"fileMatch": ["**/*.benchmark.json"], "url": "./schemas/v1/benchmark.schema.json"},
    {"fileMatch": ["**/*.assurance.json"], "url": "./schemas/v1/assurance-receipt.schema.json"},
    {"fileMatch": ["**/*.release.json"], "url": "./schemas/v1/release-receipt.schema.json"},
    {"fileMatch": ["**/skills-lock.asga.json"], "url": "./schemas/v1/skill-lock.schema.json"},
    {"fileMatch": ["**/campaign-state.json"], "url": "./schemas/v1/campaign-state.schema.json"}
  ]
}
```

## Examples and limits

- Compare the [rollout policy](../asga.policy.json) and [migration rules](../examples/db-migration/asga.policy.json).
  `check-governance` checks governed files, links, required tokens and actual
  [skill lock](../skills-lock.asga.json) tree hashes. The policy schema targets
  explicit v1 documents, not every partial input Python can default.
- The [plan examples](../examples/service-release/changes/) include a historical
  canary. `preflight` resolves the active preset, calendar cutoff, overrides,
  region allowlist, SLO bounds and custom dot-path rules. Custom plans and
  metric objects can extend the base shape. A [failing plan](../examples/packs/service-release/plan.fail.json)
  can be structurally valid yet exceed the selected policy's canary limit.
- Follow the [manifest](../examples/service-release/releases.json) to the
  [release receipt](../examples/service-release/receipts/checkout-v240.release.json),
  [benchmark](../examples/service-release/receipts/checkout-v240.benchmark.json)
  and [advisory review](../examples/service-release/receipts/checkout-v240.assurance.json).
  `check-writeback` and `check-release` apply policy-specific assurance keys,
  transport and waiver rules, verify writeback, path containment, digests,
  versions, prospective evidence requirements and baseline regressions. A string
  in `human_authorization` is not independent proof of approval.
- Generate `campaign-state.json` using the [bounded-loop pack](../examples/packs/README.md).
  Validate the persisted ledger, **not** the starter config or `budget status`
  summary. Python enforces transitions, active time, retries and terminal states
  during operations; it does not replay an arbitrary edited ledger.

## Development checks

From the ASGA checkout, in a development environment:

```sh
python3 -m pip install 'jsonschema>=4.18,<5'
python3 -m unittest discover -s tests -p test_schemas.py -v
```

CI runs schema meta-validation and positive/negative fixture checks alongside
the Python gates. Without `jsonschema`, only the schema-specific tests skip.
Consumers need no JSON Schema library to run ASGA.
