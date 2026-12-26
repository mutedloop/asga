# ASGA distributions and provenance

## Release and support policy

ASGA supports CPython 3.11–3.15. CI tests each stable minor; only the newest
ASGA release receives fixes. While ASGA is pre-1.0, minor versions can change
interfaces; review migration notes before updating. Report defects via GitHub
Issues and sensitive findings privately to the maintainers.

1. Review the version in `pyproject.toml`, changes since the last release and
   the green CI matrix, including the separate consumer fixture. Review
   Dependabot's weekly action updates against upstream release commits;
   keep full SHA pins in workflows, the composite action and example snippets.
   Dependabot does not update prose examples.
2. Protect release tags and configure required human reviewers on the `pypi`
   environment. Configure PyPI Trusted Publishing for `mutedloop/asga`,
   `publish-pypi.yml`, environment `pypi`. A maintainer publishes a stable
   GitHub release tagged `v` plus the exact package version on the reviewed
   commit. Do not move tags or replace published files; issue a new version.
3. The [workflow](../.github/workflows/publish-pypi.yml) tests the release
   and compares two builds. Manual dispatch and prereleases only build.
   After approval, a separate job downloads the compared files, signs GitHub
   build provenance using OIDC, checks both files and rejects altered copies
   before uploading the originals to PyPI. Neither provenance nor publication
   authorizes production deployment.

## Rebuild

Use a fresh checkout of the reviewed tag, Ubuntu 24.04 and Python 3.12.
From the repository root with no existing `dist/`:

```sh
python3.12 -m venv .build-env
.build-env/bin/python -m pip install -r scripts/ci_build.txt
.build-env/bin/python scripts/ci_build.py
```

Only committed `HEAD` is built. Each build starts with a separate Git archive.
The builder sets `SOURCE_DATE_EPOCH` to the commit timestamp, normalizes
setuptools' sdist tar ownership, timestamps, ordering and gzip header, and
builds the wheel from that sdist. It compares filenames and SHA-256 values
before copying either distribution to `dist/`. Compare the printed hashes
with the released bytes. This tests repeatability on one runner, not
independent builders or reproducibility across OS, Python or compression
library changes. The pinned build tools and CI's `jsonschema` are not
runtime dependencies.

## Verify downloaded files

Use a recent authenticated GitHub CLI. Obtain the **expected tag and full
commit SHA independently** from release review, not from the artifact.
Set `VERSION` (without `v`) and `COMMIT` to those values. Save the wheel and
sdist from PyPI in `downloads/` without repacking. For releases made with
this workflow (not historical releases such as v0.2.0):

```bash
set -euo pipefail
: "${VERSION:?set reviewed version}" "${COMMIT:?set reviewed full commit SHA}"
for file in "downloads/asga-$VERSION-py3-none-any.whl" "downloads/asga-$VERSION.tar.gz"; do
  sha256sum "$file"
  gh attestation verify "$file" --repo mutedloop/asga \
    --signer-workflow mutedloop/asga/.github/workflows/publish-pypi.yml \
    --source-ref "refs/tags/v$VERSION" --source-digest "$COMMIT" \
    --predicate-type https://slsa.dev/provenance/v1 --deny-self-hosted-runners
done
```

`gh` computes each local artifact digest and verifies it against a signed
in-toto subject, verifying the certificate identity and the
[SLSA provenance v1](https://slsa.dev/spec/v1.0/provenance) predicate type.
`--source-digest` binds the **source commit**, not the package SHA-256.
Reject missing evidence, verification errors, unexpected workflow identities
or mismatched digests. Do not rely on an unsigned hash alone. The release
job repeats verification against its signed bundle after appending a byte
to each copy; those checks must fail. This is evidence about a particular
workflow run, not a claim of a specific SLSA level or code safety.
