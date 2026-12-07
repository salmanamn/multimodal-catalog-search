#!/usr/bin/env bash
# Terraform helpers (D47). CI (.github/workflows/ci.yml: iac-static, iac-plan) runs the same commands as the laptop.
# Nothing here plans or applies against Azure (D1): envs/azure is validated and scanned only.
#
#   install-tools          CI only: Checkov (uv tool) and Conftest (checksum-verified), at versions.env's versions
#   static [--evidence F]  fmt · validate both envs · Checkov per env · Conftest and every IaC mutation on the
#                          stand-in plan (tests/unit/plan_fixture.py), no emulator needed          (CI: iac-static)
#   wait-floci             wait until floci-az serves its TLS certificate
#   gate [--evidence F]    the whole stack planned against floci-az -> Conftest -> every IaC mutation  (CI: iac-plan)
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091  # versions.env: plain KEY=value lines
source versions.env

LOCAL=infra/envs/local
AZURE=infra/envs/azure
POLICY=infra/policy
RESOURCES=61 # the stack's resources: hand-counted, and the stand-in plan's count (test_iac_policy.py)
export TF_IN_AUTOMATION=1 CHECKPOINT_DISABLE=1

install_tools() {
  local dir=${CONFTEST_DIR:-$HOME/.local/bin}
  uv tool install --quiet "checkov==${CHECKOV_VERSION}"
  CONFTEST_DIR=$dir ./scripts/install-conftest.sh
  # By its path: in CI the directory joins PATH only from the next step ($GITHUB_PATH).
  checkov --version && "$dir/conftest" --version | head -1
}

# envs/local has no backend: its init downloads the providers once; later runs reuse them (no registry access).
init_local() {
  [[ -d $LOCAL/.terraform/providers ]] || terraform -chdir="$LOCAL" init -input=false -no-color >/dev/null
}

# The result lines, not a pipe's exit code (a pipe drops it): each check prints its success line.
require() {
  local log=$1 pattern=$2 what=$3
  grep -qE "$pattern" "$log" || { echo "FAIL $what"; return 1; }
}

static_checks() {
  local d out fixture
  [[ $(checkov --version) == "$CHECKOV_VERSION" ]] || { echo "FAIL checkov $(checkov --version) != $CHECKOV_VERSION (uv tool install checkov==$CHECKOV_VERSION)"; return 1; }
  [[ $(terraform version -json | jq -r .terraform_version) == "$TERRAFORM_VERSION" ]] || { echo "FAIL terraform is not $TERRAFORM_VERSION"; return 1; }
  echo "# IaC static checks (D47), $(date -u +%FT%TZ)"
  echo "# terraform $TERRAFORM_VERSION, checkov $CHECKOV_VERSION, conftest $(conftest --version | head -1 | awk '{print $2}')"

  terraform fmt -recursive -check -diff infra && echo "OK   terraform fmt"

  init_local
  terraform -chdir="$LOCAL" validate -no-color >/dev/null && echo "OK   terraform validate $LOCAL"
  # envs/azure: a separate data dir and the providers copied from envs/local (-plugin-dir): no second download, and
  # no backend (it has none, D1)
  TF_DATA_DIR=.terraform-validate terraform -chdir="$AZURE" init -backend=false -input=false -no-color \
    -plugin-dir="$PWD/$LOCAL/.terraform/providers" >/dev/null
  TF_DATA_DIR=.terraform-validate terraform -chdir="$AZURE" validate -no-color >/dev/null && echo "OK   terraform validate $AZURE"

  out=$(mktemp)
  for d in "$LOCAL" "$AZURE"; do
    if checkov -d "$d" --framework terraform --compact --quiet --skip-download >"$out" 2>/dev/null; then
      echo "OK   checkov $d ($(grep -o 'Passed checks: [0-9]*, Failed checks: [0-9]*, Skipped checks: [0-9]*' "$out"))"
    else
      cat "$out"
      echo "FAIL checkov $d"
    fi
  done
  rm -f "$out"

  # The policies under Conftest's own OPA, on the stand-in plan: the unit tests use regopy, this is the real engine
  fixture=$(mktemp --suffix=.json)
  uv run --no-sync python tests/unit/plan_fixture.py >"$fixture"
  conftest test --no-color --policy "$POLICY" "$fixture" | grep -E "^FAIL|tests,"
  uv run --no-sync python scripts/iac_must_fail.py "$fixture" | tail -1
  rm -f "$fixture"
}

static() {
  local evidence=${1:-} log
  log=$(mktemp)
  static_checks 2>&1 | tee "$log"
  if ! require "$log" '^OK   terraform fmt' "terraform fmt" ||
    ! require "$log" "^OK   terraform validate $AZURE" "terraform validate" ||
    ! require "$log" "^OK   checkov $AZURE" "checkov" || grep -q '^FAIL' "$log" ||
    ! require "$log" ' 0 failures' "conftest on the stand-in plan" ||
    ! awk '/ mutations denied$/ { split($1, n, "/"); ok = (n[1] == n[2]) } END { exit !ok }' "$log"; then
    echo "FAIL the static checks"
    rm -f "$log"
    exit 1
  fi
  if [[ -n $evidence ]]; then cp "$log" "$evidence" && echo "wrote $evidence"; fi
  rm -f "$log"
}

wait_floci() {
  local i
  for i in $(seq 1 60); do
    if curl -sf http://localhost:4577/_floci/tls-cert -o /dev/null; then echo "OK   floci-az up (${i}x2s)"; return 0; fi
    sleep 2
  done
  echo "FAIL floci-az not reachable on :4577"
  return 1
}

floci_reachable() {
  curl -sf https://localhost:4577/metadata/endpoints >/dev/null || {
    echo "floci-az not reachable over TLS: docker compose --profile iac up -d floci-az && ./scripts/trust-floci-cert.sh"
    exit 1
  }
}

gate() {
  local evidence=${1:-} log
  floci_reachable
  init_local
  log=$(mktemp)
  {
    echo "# Terraform gate (D47): the whole stack planned against ${FLOCI_IMAGE}, $(date -u +%FT%TZ)"
    echo "# terraform $(terraform version -json | jq -r .terraform_version), conftest $(conftest --version | head -1 | awk '{print $2}')"
    # A fresh plan of everything. Plan only: never applied, here or on Azure (D1).
    # Only the summary line: its errors go to stderr (into the log); the policy XML in the plan mentions LastError
    terraform -chdir="$LOCAL" plan -input=false -no-color -out=full.tfplan | grep -E '^Plan:'
    terraform -chdir="$LOCAL" show -json full.tfplan >"$LOCAL/plan.json"
    echo "resources by type:"
    jq -r '.resource_changes[] | select(.change.actions == ["create"]) | .type' "$LOCAL/plan.json" | sort | uniq -c | sed 's/^/  /'
    # The stand-in plan the unit tests use must hold the same resources (else its rules are tested on another shape)
    if diff <(jq -r '.resource_changes[].address' "$LOCAL/plan.json" | sort) \
      <(uv run --no-sync python tests/unit/plan_fixture.py | jq -r '.resource_changes[].address' | sort) >/dev/null; then
      echo "OK   the stand-in plan has the same $RESOURCES addresses"
    else
      echo "FAIL the stand-in plan's addresses differ from the plan's"
    fi
    conftest test --no-color --policy "$POLICY" "$LOCAL/plan.json" | grep -E "^FAIL|tests,"
    uv run --no-sync python scripts/iac_must_fail.py "$LOCAL/plan.json"
  } 2>&1 | tee "$log"
  if ! require "$log" "^Plan: $RESOURCES to add, 0 to change, 0 to destroy" "expected $RESOURCES resources to add" ||
    grep -q '^FAIL' "$log" || ! require "$log" ' 0 failures' "conftest" ||
    ! awk '/ mutations denied$/ { split($1, n, "/"); ok = (n[1] == n[2]) } END { exit !ok }' "$log"; then
    echo "FAIL the gate"
    rm -f "$log"
    exit 1
  fi
  if [[ -n $evidence ]]; then cp "$log" "$evidence" && echo "wrote $evidence"; fi
  rm -f "$log"
}

case "${1:-}" in
  install-tools) install_tools ;;
  static)
    if [[ ${2:-} == --evidence ]]; then static "${3:?--evidence FILE}"; else static; fi
    ;;
  wait-floci) wait_floci ;;
  gate)
    if [[ ${2:-} == --evidence ]]; then gate "${3:?--evidence FILE}"; else gate; fi
    ;;
  *) echo "usage: $0 install-tools | static [--evidence FILE] | wait-floci | gate [--evidence FILE]" >&2; exit 2 ;;
esac
