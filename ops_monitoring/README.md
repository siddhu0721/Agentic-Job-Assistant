# Local operational monitoring

Set `JOB_AGENT_TELEMETRY_DIR=.ops-telemetry` for the FastAPI and scheduler
processes to enable JSONL telemetry. An unset value disables the sink. Use
an access-restricted local directory outside any public or served path.
Relative paths are resolved by the process working directory, so start both
processes from the same directory or supply an absolute path.

```powershell
python -m ops_monitoring.report --window 1h
python -m ops_monitoring.report --window 24h --operation watch --json
python -m ops_monitoring.report --directory .ops-telemetry --window 1h --thresholds ops_monitoring/thresholds.example.json --fail-on critical
```

## Collection and privacy

The writer hooks into the existing operation and stage instrumentation.
Each FastAPI process and scheduler worker uses its own rotating JSONL file.
Each file rotates at 2 MiB with three backups. An active writer checks hourly
for dedicated files older than seven days. The queue holds up to 1,024
events, and writes happen on a background thread. A healthy writer reports
queued event loss and recovered write errors as numeric counts. Disk outages
can prevent the loss record itself from being written. In that case process
logs contain a limited generic warning and monitoring coverage can be
incomplete. Protect the folder with host permissions and monitor disk space.

The strict schema contains UTC time, generated event and diagnostic operation
IDs, operation and stage, low-cardinality result and provider categories,
monotonic timings, optional counters, and the application version. Credentials,
account IDs, chats, résumés, URLs, raw tool arguments, checkpoint IDs, and
exception contents have no telemetry fields. FastAPI requests and scheduled
watch runs disable automatic LangSmith tracing. The report reads only dedicated
telemetry files and their rotations. No databases, checkpoints, external
services or public monitoring routes are involved.

Chat telemetry also records saved-profile load outcomes and coarse
availability, allowlisted tool names, and personalized, redirected, or generic
discovery. Search events include retrieved, verified, unresolved lead,
eligibility, and recommendation counts. These events contain no profile
fields, résumé text, or search query.

Use `python -m ops_monitoring.report --window 1h --operation auth` for
authentication event counts. These counts include successful and failed logins,
throttled logins and registrations, session validation failures, logout, and
limiter failures. They carry no account or source identifiers and are excluded
from the terminal-operation completion and latency denominators.

## Windows and denominators

The window is UTC and half-open `[start, end)`. Starts and terminal outcomes
are joined over retained history. An older start with a terminal inside the
window appears in carry-in terminals. An older start with observed activity
in the window and no terminal appears in carry-in unresolved. A terminal with
a missing start is reported separately. Event IDs deduplicate records across files. Several
notifications of one terminal outcome count once per operation. Contradictory
terminal outcomes remain unknown. Active operations without a terminal remain
unresolved, with a five-minute default grace period separating recent and
older unresolved operations. A missing terminal gives no evidence of failure.

Completion and error rates divide by the sum of completed and failed
terminal operations in the window. An empty search and a partially successful
search both returned an execution result and also have separate counters.
Awaiting approval, explicit incomplete states, rejected requests, deferred
watches, and skipped watches have separate counts. Terminal coverage divides
window starts with an observed terminal by all window starts, including recent
unresolved operations. Use the recent unresolved count when reviewing that
rate. Open SSE connections and HTTP response codes alone give no evidence of
completion. Observed client disconnects are independent of backend outcomes.
Server-side state yield is available for streamed turns. Browser rendering
and client receipt latency are unavailable.

Provider failure rates divide failed instrumented board or Tavily calls by all
such calls, including empty successful results. Cache hit rate uses observed
job extraction lookups. Model and tool counts use instrumented application
attempts. SDK-internal retries, legacy paths, and some web verification stages
are outside these counts. Token usage includes only observed model responses
with provider-reported counts, and coverage is visible for each token field.
Latency uses monotonic durations and nearest-rank percentiles
`sorted[ceil(p × n) - 1]`, with an explicit sample count. End-to-end operation
latency includes observed terminal preparation. Stage durations are separate
and can overlap. Search latency covers the discovery and analysis pipeline.

## Thresholds and deployment boundaries

Copy the example threshold file and calibrate it against representative local
traffic. Its values are illustrative. Each rule declares a lookback, minimum
sample count and severity. Rules with too little evidence return
`insufficient_data`. Malformed records or unreadable files appear in parsing
findings. Use `--fail-on warning`, `--fail-on critical`, or
`--fail-on insufficient_data` for a local automation exit status. Empty
telemetry does not indicate a healthy service.

This single-host design has no cross-host aggregation, alert delivery,
browser instrumentation or API cost model. Local disk loss, abrupt process
termination and retention can remove evidence. Verify host access controls,
retention and thresholds before using the reports as release signals.
