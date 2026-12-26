#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE"
args=(status --repo-root "$GITHUB_WORKSPACE" --policy "$INPUT_POLICY" --markdown)
if [[ -n "${INPUT_MANIFEST:-}" ]]; then
  args+=(--manifest "$INPUT_MANIFEST")
fi
if [[ -n "${INPUT_SKILL_LOCK:-}" ]]; then
  args+=(--skill-lock "$INPUT_SKILL_LOCK")
fi

# Ignore Python modules in the caller's checkout, including an unrelated asga/.
export PYTHONPATH="$ASGA_ACTION_PATH"
summary=/dev/null
if [[ "$INPUT_SUMMARY" == true && -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  summary="$GITHUB_STEP_SUMMARY"
fi
python3 -B -P -m asga "${args[@]}" | tee -a "$summary"
