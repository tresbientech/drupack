#!/usr/bin/env bash
set -euo pipefail

# Finds the newest run of WORKFLOW that QUERY selects, waits for it, and exits 0
# only on success. It names each failed job as soon as it ends, while the run
# goes on to its other jobs. A failed run gets one rerun of its failed jobs,
# which GitHub allows once the run has completed, and up to 3 more when its red
# jobs all found no runner. Reads GITHUB_API and GITHUB_TOKEN.
# Usage: build/release/wait-for-run.sh WORKFLOW QUERY
# WORKFLOW is a workflow file name, such as publish.yml.
# QUERY is a runs query string, such as event=push&branch=1.0.0.

workflow=${1:?Usage: build/release/wait-for-run.sh WORKFLOW QUERY}
query=${2:?Usage: build/release/wait-for-run.sh WORKFLOW QUERY}
api() { curl -fsS --retry 5 --retry-all-errors -H "Authorization: Bearer $GITHUB_TOKEN" "$@"; }

# A dispatch or a push answers before its run exists.
for attempt in $(seq 30); do
    run=$(api "$GITHUB_API/actions/workflows/$workflow/runs?$query" | jq -r '.workflow_runs[0].id // empty')
    [ -n "$run" ] && break
    sleep 10
done
[ -n "$run" ] || { echo "No $workflow run matches $query."; exit 1; }
echo "Run: $(api "$GITHUB_API/actions/runs/$run" | jq -r .html_url)"

# Names each job of the run's latest attempt that ended red. A run holds fewer
# than 100 jobs.
failed_jobs() {
    api "$GITHUB_API/actions/runs/$run/jobs?filter=latest&per_page=100" | jq -r '.jobs[]
        | select(.conclusion == "failure" or .conclusion == "timed_out" or .conclusion == "cancelled")
        | "Failed: \(.name) \(.html_url)"'
}

# A plain call keeps set -e, so a failed status read ends the script.
wait_for_run() {
    reported=
    while sleep 120; do
        state=$(api "$GITHUB_API/actions/runs/$run" | jq -r '"\(.status) \(.conclusion)"')
        read -r status conclusion <<<"$state"
        [ "$status" = completed ] && break
        failed=$(failed_jobs)
        if [ "$failed" != "$reported" ]; then
            printf '%s\nRun %s goes on to its other jobs.\n' "$failed" "$run"
            reported=$failed
        fi
    done
    echo "Run $run: $conclusion"
    [ "$conclusion" = success ] || failed_jobs
}

no_runner=3 other=1
wait_for_run
while [ "$conclusion" != success ]; do
    if bash "$(dirname "$0")/no-runner.sh" "$run"; then
        [ "$no_runner" -gt 0 ] || exit 1
        no_runner=$((no_runner - 1))
        echo "Every red job found no runner: rerun."
    else
        [ "$other" -gt 0 ] || exit 1
        other=$((other - 1))
    fi
    api -X POST "$GITHUB_API/actions/runs/$run/rerun-failed-jobs"
    wait_for_run
done
