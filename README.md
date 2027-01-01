# Agentic Job Search Assistant

A local, multi-user workspace for discovering jobs, checking how they fit your profile, and tracking applications. You can search configured employer boards, ask a chat agent to explain a listing, approve changes to your tracker, and receive in-app alerts from scheduled searches. You submit applications on the employer's site.

The browser app uses **Next.js, React, and TypeScript**. The backend uses **FastAPI, LangGraph, Gemini, and SQLite**. Gemini interprets chat requests and extracts structured information. Application code handles filtering, ranking, authorization, approvals, persistence, and scheduling.

- [Quick start](#quick-start)
- [Use the workspace](#use-the-workspace)
- [Scheduled watches](#scheduled-watches)
- [How the system works](#how-the-system-works)
- [API reference](#api-reference)
- [Configuration and security](#configuration-and-security)
- [Testing and evaluation](#testing-and-evaluation)
- [Operational monitoring](#operational-monitoring)
- [Troubleshooting](#troubleshooting)
- [Repository map and project status](#repository-map-and-project-status)

## Quick start

Use **Python 3.11**, **Node.js 22.13 or newer**, and npm. Live chat, résumé extraction, and fresh job analysis require a Gemini API key. Greenhouse and Lever use their public posting APIs. A Tavily key is optional and enables wider web discovery through chat.

### 1. Install dependencies

From the repository root on Windows PowerShell:

```powershell
python -m venv myenv
.\myenv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix frontend ci
if (-not (Test-Path frontend/.env.local)) { Copy-Item frontend/.env.example frontend/.env.local }
```

On macOS or Linux, use `python3.11 -m venv myenv` and replace `.\myenv\Scripts\python.exe` with `./myenv/bin/python` in the commands. Copy `frontend/.env.example` to `frontend/.env.local` if the latter is absent.

### 2. Configure local HTTP

Create or update `.env` in the repository root with the following settings. Fill in `GOOGLE_API_KEY` locally and leave `TAVILY_API_KEY` empty if you only want to use the configured boards.

```dotenv
APP_ENV=development
FRONTEND_ORIGIN=http://127.0.0.1:3000
API_ORIGIN=http://127.0.0.1:8000
AUTH_COOKIE_SECURE=false
GOOGLE_API_KEY=
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_TIMEOUT_SECONDS=60
TAVILY_API_KEY=
LANGSMITH_TRACING=false
```

Set `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` in `frontend/.env.local`. Use **`127.0.0.1` consistently** in both files and the browser. A different hostname changes which origin and cookies the browser uses. API keys belong in the backend environment. Restart the relevant process after editing configuration.

### 3. Start the API and frontend

Run each command from the repository root in a separate terminal.

```powershell
.\myenv\Scripts\python.exe -m api.server
```

```powershell
npm --prefix frontend run dev -- --hostname 127.0.0.1 --port 3000
```

Open [the workspace](http://127.0.0.1:3000/) and register using an email address and a password of **15–128 characters**. The registration form signs you in after creating the account. Check [API health](http://127.0.0.1:8000/health) for `{"status":"ok"}` and use the [interactive API docs](http://127.0.0.1:8000/docs) in development. Health confirms that the API responds. A live chat or search is the way to check provider access.

Run the worker in a third terminal when you want [scheduled watches](#scheduled-watches).

```powershell
.\myenv\Scripts\python.exe -m scheduler_worker
```

## Use the workspace

| Page | What you can do |
| --- | --- |
| **Agent Chat** `/` | Discover jobs in conversation, analyze a description, ask about saved applications, start a new chat, and approve or reject tracker changes. |
| **Job Discovery** `/jobs` | Search the configured boards, review ranked matches, open employer links, and filter your saved inventory by status. |
| **Applications** `/applications` | Review your tracker, filter by status, and search by company or role. Make changes through Agent Chat. |
| **Alerts** `/alerts` | Read alerts from scheduled watches, refresh the list, and mark an alert as read. |
| **Profile** `/profile` | Import a résumé, edit and save the candidate profile as JSON, and manage search preferences separately. |
| **Sign in** `/login` and **Register** `/register` | Open your account or create one. Use **Sign out** in the workspace navigation to revoke your session. |

### Create a profile and save preferences

1. Open **Profile**. Choose a text-based PDF, then click **Extract Profile**. The importer accepts PDFs up to 5 MiB and 30 pages, with an extracted-text limit of 100,000 characters. Scanned PDFs without selectable text and encrypted PDFs are unsupported.
2. Review the draft. Correct anything the extractor missed, then click **Save Profile**. If you prefer manual entry, paste JSON into the editor and save it. Uploading a PDF alone leaves the saved profile as it was.
3. Save your **Search Preferences** separately. Enter comma-separated role keywords, titles to exclude, and preferred locations. Use **Use Saved Preferences** on the Jobs page to populate those fields. Personalized chat can also use the saved preferences and adapt them to your current request.

Example manual profile with synthetic data:

```json
{
  "education": [{"degree": "B.Tech", "branch": "Computer Science", "graduation_year": 2025}],
  "skills": ["Python", "SQL", "FastAPI"],
  "experience": [],
  "projects": [{"name": "Job search demo", "technologies": ["Python", "SQLite"]}],
  "professional_experience_years": 0
}
```

The importer sends extracted résumé text to Gemini and uses a temporary file for the PDF. A manual profile avoids the import request. Later chat and hybrid matching can still send relevant saved profile data to Gemini. Use synthetic or redacted information when testing.

### Search for jobs and interpret results

- **Job Discovery** runs a board search using the fields shown in the form. For example, enter `AI Engineer, Machine Learning Engineer`, exclude `Senior, Staff, Principal`, and prefer `Remote, Bengaluru`. Any matching role phrase qualifies, and a matching excluded title takes precedence. Preferred locations influence ordering and leave jobs from other locations in scope. Clear the fields for a broader board search.
- **Agent Chat** supports more specific filtering and follow-ups. Try *“Find remote AI engineering internships that fit my saved profile. Show separately any listings where remote work or internship status needs verification.”* Then try *“Include onsite internships in Bengaluru too”* or paste a job description and ask which requirements you meet and which need review.
- **Application links** lead to the original posting. A verified listing was checked against a supported provider. Availability can change, and it is possible for an employer to withhold salary, deadline, or eligibility details.
- **Inventory** records listings seen during searches and watches. `observed` means the posting was seen. `missing` means the posting was absent from a successful snapshot of its board. `unavailable` indicates a targeted provider lookup confirmed it unavailable. A failed board request alone does not mark its jobs missing.

The **relevance score** measures skill coverage. When both required and preferred skills are available, the score weights them 80% and 20%. Required coverage alone is used when no preferred skills are listed. A missing required-skill list can leave the score unavailable. Search results sort by eligibility group, known scores before unknown scores, highest relevance first, then preferred location for ties. The score is a comparison aid and does not predict hiring outcomes.

| Eligibility result | How to read it |
| --- | --- |
| **Meets checked requirements** | The available evidence satisfies the checks the matcher could perform. Verify the full employer criteria yourself. |
| **Does not meet requirements** | At least one checked requirement conflicts with the saved profile. A high skill score can still appear. |
| **Needs review** | A restriction or candidate detail could not be resolved. Degree requirements extracted as free text are reviewed conservatively. |
| **No explicit restrictions** | The matcher found no restriction among the fields it checks. Ranking places these results in the review group. |

The deterministic matcher checks graduation batch, engineering branch, experience, and whether a degree restriction was stated. Visa, work authorization, and employer-specific rules may require manual confirmation. Hybrid analysis can suggest related skills and learning priorities using embeddings and Gemini advice. It keeps the deterministic eligibility result separate.

### Review and track an application

1. Ask the agent to track a specific job with its company, role, and link, or to update an existing tracker record by ID. Try *“List my tracked jobs with their IDs”* before an update.
2. Read the exact action and arguments in the approval panel. Select **Approve** or **Reject** for each call, then choose **Submit decisions**. Review the final chat state before resubmitting anything.
3. Open **Applications** and refresh. Supported statuses are `Interested`, `Applied`, `Interviewing`, `Offer`, `Rejected`, and `Withdrawn`. New records default to `Interested`. Mark a record `Applied` after you submit the application on the employer site.

Chat shows progress while working and restores the current account's last browser conversation on reload. **New chat** starts a separate conversation. **Stop waiting** stops the browser from reading the stream. The backend may still finish an accepted turn for the original account. Use **Recover conversation** or reload to check saved state before resending a request.

## Scheduled watches

The **Alerts** page displays unread results. Manage watch schedules through the authenticated `/watches` API. Start the worker, sign in, and save your profile before creating a watch. In local development, open [the Watches API in Swagger](http://127.0.0.1:8000/docs#/Watches) on the same `127.0.0.1` host as the frontend so the browser can send your session cookie.

Create a watch with `POST /watches`. For a local smoke test, use a short interval and narrow keywords, then pause or delete the test watch when finished.

```json
{
  "criteria": {
    "role_keywords": ["Software Engineer"],
    "excluded_title_keywords": ["Senior", "Staff"],
    "preferred_locations": ["Remote"]
  },
  "employment_types": ["Internship"],
  "work_modes": ["Remote"],
  "min_relevance": 60,
  "include_needs_review": true,
  "interval_minutes": 60,
  "enabled": true
}
```

- List watches with `GET /watches`. Store the returned `watch_id`. Use `PUT /watches/{watch_id}` with the full settings and `enabled: false` to pause it. Use `DELETE /watches/{watch_id}` to remove the schedule.
- A watch uses its own criteria and your latest saved profile. The interval defaults to 60 minutes. Employment-type and work-mode restrictions use the posting evidence, and a missing value does not pass a requested strict filter. Explicitly ineligible jobs and jobs below the minimum relevance are excluded from alerts.
- The APScheduler worker reconciles watched settings every 30 seconds and deduplicates alerts by watch and posting. Run one worker per auth database on the same host. A paused or deleted watch may have an active invocation that still finishes. Intervals missed while the worker was offline are not replayed.
- Look in **Alerts** after the first scheduled run. An empty list can also mean no new result passed the filters. Alerts are delivered in the workspace.

## How the system works

```mermaid
flowchart LR
    UI[Next.js workspace] -->|REST and streaming chat| API[FastAPI]
    API --> Auth[(SQLite auth and ownership)]
    API --> Graph[LangGraph and approvals]
    Graph --> Gemini[Gemini]
    API --> Search[Discovery, analysis and ranking]
    Graph --> Search
    Worker[APScheduler worker] --> Auth
    Worker --> Search
    Graph --> Data[(Owner-scoped SQLite stores)]
    Search --> Data
    Worker --> Data
    Search --> Boards[Greenhouse and Lever]
    Graph --> Tavily[Optional Tavily web leads]
    Search --> Gemini
```

### Discovery and caching

1. Fetch the boards configured in [`source_registry.py`](source_registry.py). The current Greenhouse entries are Razorpay, Enterpret, Britive, and Nexla. Lever entries are Hevo Data, Acceldata, and Neuron7. Edit the registry to change the default board list.
2. For chat web searches with Tavily configured, resolve supported Greenhouse or Lever leads against the provider before treating them as verified jobs. Unsupported or failed verification remains distinguishable from confirmed jobs. The Jobs page and scheduled watches search the configured boards directly.
3. Normalize and deduplicate by provider, board, and posting ID. Update the owner's inventory, filter title criteria, extract structured requirements with Gemini when needed, then match and rank with the current profile. Provider and extraction failures remain visible in the API results.
4. Cache structured job extraction per owner and listing. The cache accounts for listing content and extraction schema, prompt, and model versions. Profile changes affect matching on the next search without requiring the listing to be extracted again.

### Agent and approvals

| Tool | Purpose |
| --- | --- |
| `search_job_opportunities` | Search verified postings and rank them for the current saved profile. |
| `search_web_job_leads` | Look for public web leads when Tavily is configured. |
| `analyze_job_description` | Extract structured facts from a supplied job description. |
| `match_job` | Compare a description with the saved candidate profile using basic or hybrid analysis. |
| `list_jobs`, `get_job` | Read the owner's application tracker. |
| `track_job`, `update_job_status` | Propose tracker mutations for approval. |

LangGraph persists checkpoints in the user's SQLite store. Approval decisions are tied to the owner, thread, checkpoint, interrupt, and exact pending calls. Stale approvals cannot authorize a different action. The tracker commits covered writes and their operation-ledger entries together so retries do not duplicate the same approved operation.

### Storage and privacy

| Location | Data |
| --- | --- |
| `data/auth.sqlite3` | Accounts, Argon2id password hashes, session digests, auth throttle buckets, saved profiles and preferences, and conversation ownership. |
| `data/users/<user-uuid>/applications.sqlite3` | Tracker records and covered-operation ledger. |
| `data/users/<user-uuid>/checkpoints.sqlite3` | LangGraph conversation history and pending approval state. |
| `data/users/<user-uuid>/inventory.sqlite3` | Observed postings and availability state. |
| `data/users/<user-uuid>/analysis_cache.sqlite3` | Cached structured job extraction. |
| `data/users/<user-uuid>/monitoring.sqlite3` | Watch configurations and alerts. |

The API and worker should share `AUTH_DB_PATH` and `USER_DATA_ROOT`. Relative overrides resolve from the repository root. Back up the auth database and user directory together using SQLite-aware backups or while the processes are stopped. Treat both as private data and keep database files, résumés, and environment files out of Git.

An educational terminal demo is available via `python main.py`. It uses separate demo databases and a profile at `data/demo_profile.json`. To generate that file with `python -m profile_store`, supply your own text-based PDF at `data/Anonymized_Resume.pdf` and configure Gemini. This generator replaces the demo profile and leaves registered account profiles separate. Legacy demo scripts and files are not automatically imported into an account.

## API reference

In development, use `/docs`, `/redoc`, or `/openapi.json` at the API origin for exact request and response schemas. Most API routes require the `session_token` cookie. State-changing routes require an exact trusted `Origin`, including login, registration, and streamed POSTs. The frontend sends cookies with `credentials: "include"` and uses `X-Expected-User` on scoped requests to detect account switches.

| Method and route | Purpose |
| --- | --- |
| `GET /health` | Basic service status. |
| `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | Register, establish or revoke a session, and fetch the signed-in account. |
| `GET /profile`, `PUT /profile`, `POST /profile/parse-resume` | Read or save the profile, or extract an unsaved profile from a multipart `file` upload. |
| `GET /profile/preferences`, `PUT /profile/preferences` | Read or save search preferences. |
| `GET /jobs`, `POST /jobs/search` | Read inventory, optionally filtered by `status`, or run a ranked search. |
| `GET /applications` | List the owner's tracker records. |
| `POST /chat`, `POST /chat/stream`, `GET /chat/{thread_id}/history` | Run a synchronous or streamed chat turn, or recover a persisted conversation. |
| `POST /chat/{thread_id}/approve`, `POST /chat/{thread_id}/approve/stream` | Submit one boolean decision per pending call using the returned `checkpoint_id` and `interrupt_id`. |
| `GET /watches`, `POST /watches`, `PUT /watches/{watch_id}`, `DELETE /watches/{watch_id}` | Manage scheduled watches. |
| `GET /alerts`, `PATCH /alerts/{alert_id}/read` | List unread alerts and acknowledge one. |

For `POST /jobs/search`, omit `criteria` to use saved preferences or the default empty criteria. Send explicit criteria to replace them for that search. `max_results` defaults to 10 and accepts 1–20. `max_analyses` optionally caps how many listings are attempted for analysis. Limiting the returned result count alone does not cap extraction work.

The streaming endpoints use `text/event-stream` with `started`, `progress`, and a terminal `state` or `error` event, plus keepalive comments. Chat state includes `ready`, `awaiting_approval`, or `incomplete`. An HTTP `200` or open stream only confirms transport setup. Consume the terminal event and check persisted history if the stream drops.

## Configuration and security

| Environment variable | Purpose and default |
| --- | --- |
| `GOOGLE_API_KEY` | Backend Gemini credential for live model features. |
| `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS` | Default `gemini-3.1-flash-lite` and a 60-second model request timeout. |
| `TAVILY_API_KEY` | Optional backend credential for chat web leads. |
| `NEXT_PUBLIC_API_BASE_URL` | Browser API base URL, normally `http://127.0.0.1:8000` locally. |
| `FRONTEND_ORIGIN`, `API_ORIGIN` | Exact origins. Local defaults are `http://127.0.0.1:3000` and `http://127.0.0.1:8000`. |
| `APP_ENV`, `AUTH_COOKIE_SECURE` | `development` is the default environment. Secure cookies are enabled by default. Set `AUTH_COOKIE_SECURE=false` only for local HTTP. |
| `AUTH_DB_PATH`, `USER_DATA_ROOT` | Override the default auth SQLite path and owner storage root. |
| `AUTH_RATE_LIMIT_SECRET` | A stable 64-character hex value representing 32 random bytes. Required in production. An unset development secret is generated once and stored in the local auth database. |
| `AUTH_LOGIN_ACCOUNT_LIMIT`, `AUTH_LOGIN_SOURCE_LIMIT`, `AUTH_LOGIN_WINDOW_SECONDS` | Defaults `10`, `30`, and `900` for login. |
| `AUTH_REGISTER_SOURCE_LIMIT`, `AUTH_REGISTER_WINDOW_SECONDS` | Defaults `5` and `3600` for registration. |
| `AUTH_RATE_LIMIT_MAX_BUCKETS` | Counter storage cap, default `50000` rows. |
| `AUTH_TRUSTED_PROXY_IPS` | Optional comma-separated list of exact proxy IPs. Leave empty for direct local access. |
| `API_DOCS_ENABLED` | Defaults to enabled in development and disabled in production. |
| `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING`, `LANGCHAIN_TRACING_V2`, `LANGSMITH_OTEL_ENABLED` | External tracing switches. Keep them disabled for private application traffic. Production rejects enabled switches. |
| `JOB_AGENT_TELEMETRY_DIR` | Optional local telemetry directory. Unset disables the sink. |
| `LANGSMITH_API_KEY` | Optional credential for explicitly authorized synthetic evaluation imports. |

Sessions use opaque, server-side tokens with only the token digest stored in SQLite. The cookie is HttpOnly and SameSite=Strict. Sessions expire after 24 hours, rotate on login, and are revoked on logout. The public response for unknown accounts and incorrect passwords is the same. Duplicate registration currently returns `409`, which can reveal account existence. Credentialed CORS allows the configured frontend origin.

Rate limiting uses fixed windows aligned to the Unix epoch. One SQLite write transaction admits both the account and source allowance for a login, or the source allowance for a registration. All processes must share the database, secret, policy, and host clock. An admitted attempt consumes allowance before password hashing or verification. Throttled requests return `429` with `Retry-After` and do not extend the window. Auth storage failures fail closed with `503`. The counter keys are namespaced HMAC digests. Expired rows are cleaned in bounded batches. Clients behind one source IP share its allowance.

`APP_ENV=production` requires explicit HTTPS origins, secure cookies, a configured rate-limit secret, disabled HTTP API docs, and disabled external tracing. For a future proxy, use `python -m api.server`, keep the API listener private, and configure the immediate trusted peer by exact IP. Configure the proxy to replace `X-Forwarded-For` with one verified client address and strip other forwarding headers. The launcher disables Uvicorn's automatic forwarding-header rewriting and IP-bearing access log. TLS terminates at the deployment boundary you configure.

Generate a secret locally and put it in the backend `.env` or your secret store:

```powershell
.\myenv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

## Testing and evaluation

### Application checks

Run from the repository root with the dependencies already installed.

```powershell
.\myenv\Scripts\python.exe -m pip check
.\myenv\Scripts\python.exe -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
npm --prefix frontend exec -- tsc --noEmit --project frontend/tsconfig.json
git diff --check
```

Application tests use temporary storage and test doubles for external providers. When an API schema changes, regenerate `frontend/src/lib/generated-api.ts` with `.\myenv\Scripts\python.exe -B -m scripts.generate_api_types`. The generator reads FastAPI's OpenAPI document in process and requires the frontend dependencies.

### Agent benchmark

The provisional synthetic golden dataset is **1.4.0** with **49 cases**. It contains **43 development** and **6 holdout** cases for tool selection, eligibility, ranking, human-in-the-loop approvals, groundedness, and workflows. The runner exercises application paths in temporary owner-scoped sandboxes using scripted models and providers by default.

The benchmark measures tool proposals and dispatches, selection and argument accuracy, ordering, retrieval and conditional versus end-to-end ranking, eligibility, persisted approvals and mutations, and multi-turn task completion and recovery. Optional semantic judging measures claim grounding, factual correctness, relevance, completeness, uncertainty, and helpfulness. A separate synthetic calibration dataset measures judge agreement against provisional references. Scripted scores describe the observed engineering behavior on fixtures.

```powershell
.\myenv\Scripts\python.exe -m evaluations.validate_dataset
.\myenv\Scripts\python.exe -m evaluations.run
.\myenv\Scripts\python.exe -m evaluations.run --category ranking --k 1 --k 3 --k 5 --k 10
.\myenv\Scripts\python.exe -m evaluations.run --workflow-only --timeout 90
.\myenv\Scripts\python.exe -m evaluations.run --split holdout
.\myenv\Scripts\python.exe -m evaluations.run --category groundedness --judge scripted
.\myenv\Scripts\python.exe -m evaluations.judging.calibration --judge scripted
.\myenv\Scripts\python.exe -m evaluations.ci
```

Default evaluations use development cases, disable semantic judging, and write Git-ignored reports under `evaluations/results/`. Holdout is an explicit selection for reviewed measurement. Live agent calls require `--mode live --allow-live-model`, and live judge calls separately require `--judge live --allow-live-judge`. Preserve synthetic inputs when running either mode. Optional LangSmith import sends a sanitized summary from an existing synthetic report using `evaluations.langsmith_import --report PATH --allow-upload` and a configured `LANGSMITH_API_KEY`.

The [evaluation guide](evaluations/README.md) explains metric formulas, calibration, provenance, live modes, and quality gates. After running the benchmark, substitute an actual report filename for `RUN_ID.json` in the following commands:

```powershell
.\myenv\Scripts\python.exe -m evaluations.baseline candidate --report evaluations/results/RUN_ID.json
.\myenv\Scripts\python.exe -m evaluations.compare --candidate evaluations/results/RUN_ID.json
.\myenv\Scripts\python.exe -m evaluations.gate --candidate evaluations/results/RUN_ID.json
```

Candidate creation leaves approval pending. As of Version 11 Step 1, this checkout has no approved baseline, so the gate reports missing comparison coverage with exit code `4`. Promotion is an explicit reviewed action. The [offline GitHub Actions workflow](.github/workflows/evaluation.yml) runs dependency, dataset, Python, evaluation gate, and frontend checks. A critical safety failure blocks the gate independently of scores.

## Operational monitoring

Set `JOB_AGENT_TELEMETRY_DIR=.ops-telemetry` on the API and worker to write bounded, rotating JSONL files. Start both processes from the same working directory or use an absolute directory path. Use a private directory. Events contain allowlisted operation outcomes, durations, and optional provider, cache, token, and authentication counts. The reporting CLI reads dedicated telemetry files and does not open app databases.

```powershell
.\myenv\Scripts\python.exe -m ops_monitoring.report --window 1h
.\myenv\Scripts\python.exe -m ops_monitoring.report --window 1h --operation auth
.\myenv\Scripts\python.exe -m ops_monitoring.report --window 24h --json --thresholds ops_monitoring/thresholds.example.json
```

Reports distinguish completed operations, failures, pending approvals, client disconnects, and operations with missing terminal evidence. A stream opening does not count as a completed chat. Latency is observed server-side, and token usage is counted when the provider reports it. [Monitoring guide](ops_monitoring/README.md)

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Session validation or `Failed to fetch` | Open `/health` on port 8000 and check both origin settings and the frontend API base URL. Use the same hostname throughout. For local HTTP, check `AUTH_COOKIE_SECURE=false`. |
| Login or registration returns `429` | Wait for the displayed `Retry-After` duration. Account and source limits can both apply. |
| Authentication returns `503` | Check the API process, auth database write access and SQLite contention, and the configured limiter capacity. The API rejects attempts when admission cannot be checked safely. |
| Profile parsing fails | Use an unencrypted, selectable-text PDF within the limits. Confirm Gemini configuration, or save a manual JSON profile. |
| Search needs a profile or produces few results | Save the profile and recheck role and excluded-title filters. Look at provider warnings and your board coverage. Clear unnecessary strict constraints and check the employer link for the latest status. |
| Chat stopped, disconnected, or shows a stale approval | Use **Recover conversation** to retrieve the current checkpoint and approval before sending another request. For a new conversation, use **New chat**. |
| Alerts stay empty | Confirm the worker is running against the same auth and user storage paths, the watch is enabled, a profile is saved, and a result meets the watch's filters. Allow time for reconciliation and the next interval. |
| Live model calls are slow or fail | Check the configured model, API key, connectivity, quota, and timeout. Broad search criteria can trigger more fresh extractions. |

## Repository map and project status

| Area | Where to look |
| --- | --- |
| Browser workspace | [`frontend/src/app/`](frontend/src/app/), [`frontend/src/components/`](frontend/src/components/), [`frontend/src/lib/`](frontend/src/lib/) |
| REST, SSE, and validation | [`api/`](api/), [`schemas.py`](schemas.py), [`scripts/generate_api_types.py`](scripts/generate_api_types.py) |
| Agent, tools, and checkpoint execution | [`graph_agent.py`](graph_agent.py), [`agent.py`](agent.py), [`tools.py`](tools.py), [`api/agent_service.py`](api/agent_service.py) |
| Auth, policy, and owner paths | [`auth_store.py`](auth_store.py), [`auth_rate_limit.py`](auth_rate_limit.py), [`settings.py`](settings.py), [`user_storage.py`](user_storage.py) |
| Discovery and recommendations | [`job_sources/`](job_sources/), [`discovery_pipeline.py`](discovery_pipeline.py), [`web_verification.py`](web_verification.py), [`matcher.py`](matcher.py), [`ranking.py`](ranking.py) |
| Watches and alerts | [`scheduler_worker.py`](scheduler_worker.py), [`background_jobs.py`](background_jobs.py), [`job_worker.py`](job_worker.py), [`monitoring_store.py`](monitoring_store.py), [`alert_store.py`](alert_store.py) |
| Tests, evaluations, and operations | [`tests/`](tests/), [`evaluations/`](evaluations/), [`ops_monitoring/`](ops_monitoring/) |

Version 9 consolidated the authenticated workspace, SSE and history recovery, owner-scoped data, approvals, and scheduler. Version 10 added observability, the benchmark and evaluation engine, regression gates, synthetic LangSmith import, and local monitoring. Version 11 Step 1 added durable auth throttling and production configuration guardrails. The most recent Version 11 verification recorded **325 passing Python tests** and **7 passing frontend tests**, with lint, type checking, and a production frontend build passing. The scripted benchmark passed the critical safety gate and detected the intentional `workflow-09` dispatch-budget failure. Twenty-six of 43 development cases were not fully assessed with the judge disabled. [Historical project brief](Job_Search_Agent_Codex_Audit_and_Fix_Brief.md)

This is a single-host learning project. Search coverage depends on configured boards, supported ATS providers, and available listing evidence. Before public deployment, review verified registration, breached-password screening, account recovery, MFA, TLS and proxy configuration, SQLite backups, concurrent load, and data-handling requirements. Watch management is currently API-only, and missed watch intervals are not backfilled. Operational thresholds are examples, and synthetic benchmark results do not establish live model quality or Internet-wide search coverage.
