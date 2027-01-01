# Agentic Job Search Assistant

A local multi-user job discovery and application tracker. Next.js calls FastAPI over
REST and POST-based Server-Sent Events (SSE). LangGraph uses Gemini for tool selection,
job and résumé extraction, and chat. Matching, ranking, storage, authorization,
approval checks, and scheduling use deterministic code.

## Local setup

Use Python 3.11 and Node.js 22.13 or newer.

```powershell
python -m venv myenv
.\myenv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path frontend/.env.local)) { Copy-Item frontend/.env.example frontend/.env.local }
npm --prefix frontend ci
```

Create the environment files only if they are absent. Set `GOOGLE_API_KEY` in the
backend `.env` and keep it out of the frontend environment. `GEMINI_MODEL` and
`GEMINI_TIMEOUT_SECONDS` configure the model and per-request timeout. Set
`TAVILY_API_KEY` to enable optional web leads.

Use `127.0.0.1` consistently in the browser and both environment files. The API
uses `FRONTEND_ORIGIN` for credentialed CORS and checks the exact frontend or API
origin on mutations. Set `AUTH_COOKIE_SECURE=false` for local HTTP development.
The default cookie setting requires HTTPS.

Start these from the repository root in separate terminals.

```powershell
.\myenv\Scripts\python.exe -m api.server
npm --prefix frontend run dev -- --hostname 127.0.0.1 --port 3000
.\myenv\Scripts\python.exe -m scheduler_worker
```

Open [the frontend](http://127.0.0.1:3000/) and register, then upload a text-based PDF
or edit the profile JSON. Résumé extraction sends the extracted text to Gemini and
returns a draft. Save the draft explicitly to use it for searches. The [API reference](http://127.0.0.1:8000/docs)
lists routes and payloads.

The API launcher preserves the socket peer for authentication rate limiting.
See [Authentication and deployment settings](AUTHENTICATION.md) for local
credentials, production startup checks, proxy trust, and shared SQLite limits.

## Search, chat, and watches

- `POST /jobs/search` uses explicit `criteria` if supplied. Omit it to use saved
  preferences or the default empty criteria. `max_analyses` is optional.
- The cache stores job extraction only. Each search recomputes the match from the current
  candidate profile. The relevance score is a skill-coverage heuristic.
- `GET /jobs` shows inventory status. `missing` means absent from a successful board
  snapshot. `unavailable` records a confirmed targeted ATS response.
- Chat streams progress and one final state. If a connection drops, recover the original
  conversation from history before retrying. `Stop waiting` stops browser consumption.
  The server may finish an already-accepted turn for its original account.
- Personalized chat uses the current saved profile on each turn. For a request
  such as “Find remote AI engineering internships and show which ones fit my
  profile,” chat uses verified discovery and matching. It separates listings
  needing verification and applies explicit search requirements for that turn.
- Approvals refer to a specific checkpoint and set of tool calls. Tracking and updating
  an application records it locally. Application submission happens on the employer site.
- Use `GET /watches` and `POST /watches` to list or create watches. Use
  `PUT /watches/{watch_id}` with the full settings and `enabled: false` to pause one,
  or `DELETE /watches/{watch_id}` to remove it. Use the authenticated API reference or
  a cookie-aware client, and include a trusted `Origin` on writes.

A watch requires `criteria` and accepts `interval_minutes`, `enabled`,
`employment_types`, `work_modes`, `min_relevance`, and `include_needs_review`.
The worker uses each watch’s criteria and the latest saved profile. It reconciles
changes every 30 seconds, keeps unchanged schedules, and deduplicates alerts.
Disabling or deleting a watch can leave an already-running invocation to finish.
Runs missed while the worker was offline are not replayed. Only one worker may run
for the same auth database on a machine.

## Storage and migration

The default auth database is `data/auth.sqlite3`. Profiles, preferences,
sessions, and the thread ownership registry use that database. Applications,
checkpoints, inventory, extraction cache, and monitoring are stored under
`data/users/<user-uuid>/`. The API and worker share `AUTH_DB_PATH` and
`USER_DATA_ROOT` overrides. These paths are resolved relative to the repository.

Legacy demo files stay separate from user accounts. For historical data import,
choose a target account explicitly and take a SQLite backup before copying data.
The educational CLI and demo profile generator are available separately
through `python main.py` and `python -m profile_store`.

## Verification

```powershell
.\myenv\Scripts\python.exe -m pip check
.\myenv\Scripts\python.exe -B -m pytest -q -o addopts= -p no:cacheprovider
.\myenv\Scripts\python.exe -B -m scripts.generate_api_types
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

The generator reads FastAPI’s OpenAPI document in-process and writes
`frontend/src/lib/generated-api.ts`. The test suite uses temporary data and fake
model/provider responses. Live provider checks should use synthetic material.

## Agent evaluation

The benchmark has 49 provisional synthetic cases. The runner uses isolated
temporary storage to evaluate tool behavior, retrieval, ranking, eligibility,
multi-turn workflows, approval state and recovery.

```powershell
python -m evaluations.validate_dataset
python -m evaluations.run
python -m evaluations.run --category tool_selection
python -m evaluations.run --category ranking --k 1 --k 3 --k 5 --k 10
python -m evaluations.run --split holdout
python -m evaluations.run --category groundedness --judge scripted
python -m evaluations.run --workflow-only --timeout 90
python -m evaluations.run --case-id workflow-03 --timeout 90
python -m evaluations.judging.calibration --judge scripted
python -m evaluations.ci
python -m evaluations.gate --candidate evaluations/results/RUN_ID.json
```

The default run is offline with judging disabled. Optional semantic reports
use claim grounding, correctness, and four independent rubric dimensions.
Live judge and live agent requests require separate authorization flags.
See the [evaluation guide](evaluations/README.md) for interpretation, calibration,
and live commands.

## Local operational monitoring

Set `JOB_AGENT_TELEMETRY_DIR=.ops-telemetry` to enable local telemetry for
FastAPI and the scheduler worker. Use an access-restricted directory.

```powershell
python -m ops_monitoring.report --window 1h
python -m ops_monitoring.report --window 24h --json --thresholds ops_monitoring/thresholds.example.json
```

See the [monitoring guide](ops_monitoring/README.md) and
[Version 10 completion report](VERSION_10_REPORT.md).

Public deployment needs identity hardening, durable login throttling, HTTPS, and
operational limits for large numbers of accounts or concurrent jobs.
