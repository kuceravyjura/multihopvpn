#!/usr/bin/env bash
# One ansible-playbook run for CI (runbook 16), tried once more when the only problem was a lost
# connection: PLAY RECAP shows unreachable > 0 and failed = 0. The path from home to Server 2
# drops packets now and then (2026-12-01: up to 7%, coming and going); an upload that stalls past
# Ansible's timeout then shows as "unreachable" although nothing failed. Playbook runs are safe
# to repeat; a real failure (failed > 0) is never retried.
#
#   ci-ansible.sh <log file> <ansible-playbook arguments...>
# The output goes to the log file only (public Actions logs never see it); the first try's log is
# kept as <log>.try1. Exit status: ansible-playbook's, of the last try.
set -uo pipefail
log=$1; shift
ansible-playbook "$@" > "$log" 2>&1; rc=$?
recap=$(grep -E '^\S+\s*: ok=' "$log" || true)
if echo "$recap" | grep -qE 'unreachable=[1-9]' && ! echo "$recap" | grep -qE 'failed=[1-9]'; then
  mv "$log" "$log.try1"
  echo "a connection was lost (nothing failed); trying once more" >&2
  sleep 20
  ansible-playbook "$@" > "$log" 2>&1; rc=$?
fi
exit $rc
