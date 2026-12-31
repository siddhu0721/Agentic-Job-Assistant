# Agentic Job Search Assistant — Full Project Specification and Codex Audit & Repair Brief

**Project:** Job search Agent / Agentic Job Search Assistant  
**Owner:** Siddhant Singh  
**Scope:** All functionality designed and implemented through Version 9, Step 5 (multi-user scheduler), as discussed through 30 December 2026.

## 0. Instructions for Codex

You are working inside my existing Agentic Job Search Assistant repository. Act as a senior full-stack software engineer, AI engineer, and QA engineer. I built this project incrementally while learning LangChain, LangGraph, AI agents, backend engineering, and production architecture. Some changes were implemented independently in my IDE, and earlier tutorial snippets may not exactly match the final code.

**Your job is to audit AND repair the repository, not just provide recommendations.**

1. Read the repository's AGENTS.md and any relevant nested instructions. Inspect the current Git status, directory structure, README, environment examples, dependency files, Pydantic schemas, Python modules, generated API types, frontend routes, and tests. Do not assume filenames or interfaces in this brief are exact.
2. Treat the feature requirements and acceptance criteria below as the intended contract. Treat the live repository as authoritative for actual implementation and existing interfaces. Identify implemented, partially implemented, missing, broken, obsolete, or insecure functionality; distinguish verified facts from hypotheses.
3. Establish a baseline: run existing tests, dependency checks, frontend type checking/lint/build, and relevant mocked integrations. Capture actual commands/results. Preserve working user changes and existing business logic.
4. Fix defects and complete missing code required by the already-covered scope. Prioritize cross-user security, data integrity, agent/approval correctness, runtime crashes, broken integrations, and then missing features and UX issues. Fix root causes, not merely suppress symptoms.
5. Follow current package APIs and installed versions. Check local package versions and official docs if needed; do not blindly copy old tutorial syntax or arbitrarily upgrade dependencies.
6. Add/update meaningful unit and integration tests for each regression. Use mocks and temporary, isolated databases by default. Do not weaken assertions, remove tests to get green results, or silently change expected semantics.
7. Run the full regression suite and perform a local end-to-end verification (ideally browser-based with mock models/providers, followed by a small live Gemini smoke test if credentials and connectivity permit). Do not claim tests passed if they weren't run.
8. Update the README, dependency declarations, environment examples, startup instructions, and API client contracts wherever affected. Keep secrets and personal data private. Do not send user data to unrelated services.
9. Deliver a final audit report with findings, root causes, files changed, security fixes, implemented missing features, before/after test results, manual smoke-test results, and remaining limitations. Report blockers explicitly.

### Constraints

- Work incrementally in the existing repository. Do not rebuild the project from scratch, replace its framework, introduce a different LLM provider, or delete user data.
- Preserve Python + FastAPI + LangChain/LangGraph + Gemini + SQLite + Next.js + APScheduler architecture. Use configured Gemini model IDs. Do not impose arbitrary Gemini free-tier quotas; retain sensible agent loop limits, timeouts, retries and optional operational limits.
- Never overwrite or migrate existing real databases/profiles without explicit owner selection and a recoverable backup. Use temporary databases during tests; preserve legacy data. Do not auto-assign legacy single-user records to a newly registered user.
- Do not commit secrets, personal résumés, checkpoints, auth databases, caches or private application records. Inspect environment variable names without printing the values. Do not expose the app publicly during this audit.
- Preserve the existing human-in-the-loop approval requirement for agent-driven application mutations. Do not actually apply for jobs or send messages/emails.
- Do not create broad unrestricted scraping, automated job application submission, outreach sending, or future features outside the covered scope merely because they appear in an early roadmap.
- If an implementation is already correct, keep it; this is not a request to churn code. Prefer small compatible changes. If a missing requirement needs a consequential architectural choice or destructive migration, report it and request approval first.
- Unless explicitly asked, do not push, publish, deploy, or commit changes automatically.

## 1. Project purpose and user experience

This is an agentic AI job search assistant for students, fresh graduates, and other job seekers. A candidate registers/logs in, uploads a résumé, reviews the extracted profile, configures preferences, searches for jobs, receives ranked recommendations, tracks applications, and receives alerts from background monitoring.

Example user requests:

- "Find remote AI Engineer internships suitable for my profile."
- "Find full-time software engineering jobs for 2027 graduates in India."
- "Analyze this job description and compare it with my resume."
- "Show my tracked applications."
- "Track the first recommended job."
- "Mark my ABC Technologies application as Applied."
- "Show my interviewing applications."
- "Find more jobs from startups outside the configured company boards."

The agent should choose tools dynamically, use actual source data, maintain context over multiple turns, report uncertainty rather than inventing eligibility or URLs, and request explicit approval before writing tracked applications.

The project began as a small structured-output CLI, evolved into an actual tool-calling agent, and then grew into a local multi-user web application. Not every function needs an LLM: deterministic code handles storage, filtering, matching, ranking, scheduling and authorization.

## 2. Intended architecture and stack

```mermaid
flowchart TD
    U[Candidate in browser] --> F[Next.js and React frontend]
    F -->|REST and POST-based SSE; session cookie| A[FastAPI]
    A --> Auth[Authentication and thread ownership]
    Auth --> G[LangGraph agent with Gemini]
    G --> T[Validated tools and human approval]
    A --> D[Discovery services]
    T --> D
    D --> P[Greenhouse and Lever]
    D --> W[Optional Tavily search and ATS verification]
    D --> M[Extraction, filtering, matching, ranking]
    T --> S[User-owned storage]
    M --> S
    G --> C[User-scoped SQLite checkpoints]
    B[Standalone APScheduler worker] --> D
    B --> S
    S --> A
```

| Layer | Expected technologies / responsibility |
|---|---|
| LLM | Gemini via langchain-google-genai and google-genai; configured model ID |
| Embeddings | Gemini embeddings for semantic match suggestions |
| AI integration | LangChain prompts, structured outputs, tools and LCEL |
| Orchestration | LangGraph StateGraph, message reducer, routing, runtime context, interrupt/resume, checkpoints, streaming |
| Data contracts | Pydantic v2 domain and API models |
| Persistence | SQLite, legacy JSON profile support where appropriate, user ownership |
| Providers | Greenhouse and Lever public ATS APIs, optional Tavily |
| PDF | pypdf local extraction; temporary file handling |
| Backend | FastAPI, Uvicorn, REST, SSE, lifespan, CORS |
| Frontend | Next.js App Router, React, TypeScript, Tailwind (as configured), openapi-typescript/openapi-fetch |
| Auth | Argon2 password hashing (pwdlib), random hashed session tokens, HttpOnly cookies |
| Scheduling | APScheduler 3.x standalone worker; filelock for local coordination |
| Testing | pytest, mocks, HTTPX/FastAPI TestClient, frontend ESLint and TypeScript checks |

### Expected source areas (names are indicative)

```text
llm.py, schemas.py, prompts.py, analyzer.py
resume_parser.py, matcher.py, semantic_matcher.py, hybrid_matcher.py
profile_store.py, workflow.py
database.py, tools.py, agent.py, graph_agent.py, context_manager.py
job_sources/{base,greenhouse,lever,utils}.py
source_registry.py, discovery.py, job_filters.py
discovery_pipeline.py, ranking.py, job_cache.py, discovery_tool.py
web_discovery.py, web_search_tool.py, web_verification.py
job_inventory.py, alert_store.py, job_worker.py, watch_config.py
scheduler.py / scheduler_worker.py, background_jobs.py, watch_adapter.py
auth_store.py, user_data_store.py, user_storage.py, thread_store.py, agent_context.py
api/{main,schemas,agent_service,streaming,profile_routes,auth_routes,dependencies}.py
frontend/src/app/, frontend/src/components/, frontend/src/contexts/,
frontend/src/hooks/, frontend/src/lib/
tests/, data/, requirements.txt, README.md, .env.example, .gitignore
```

Some modules may have different names or be consolidated. Do not add duplicate modules just to match this tree.

## 3. Confirmed historical handoff — preserve these fixes

The **last explicit repository verification provided by me** occurred after the first chat frontend implementation. It is not evidence that every later tutorial feature has been implemented or tested. The latest repo must be inspected.

- graph_agent.py: restored input for every new turn, including the HumanMessage and resets of per-turn counters. Added optional stream=False to run_turn() and resume_approval(), supporting synchronous API and SSE.
- api/agent_service.py: corrected swapped query/thread_id arguments. Emit started only AFTER validating the thread; execution/history must use the same thread ID.
- api/streaming.py: unexpected exceptions log a full server-side traceback; the client receives a safe generic error. HTTP 200 only means the stream opened; final state event confirms completion or an expected pause.
- frontend/src/app/page.tsx (possibly moved to protected route group): history 404 clears stale saved thread ID; failed send before a recoverable thread restores the user's typed text; recovery remains available when a checkpoint exists.
- profile_store.py: importing the module no longer parses the demo résumé, calls Gemini, or overwrites candidate profiles. Explicit python -m profile_store regenerates the demo profile.
- discovery_pipeline.py: wraps exact match in HybridMatchResult and uses the schema's exact case-sensitive analysis mode "Basic" (not "basic").
- ranking.py: reads eligibility from analysis.result.exact_match; maps "Meets checked requirements" to eligible; "Does not meet requirements" to ineligible; "Needs review" and "No explicit restrictions" to needs_review.
- api/main.py: GET /jobs was reattached to the inventory and status-filter handler, separate from GET /applications.
- Historical requirements additions as reported in handoff: fastapi==0.170.2, uvicorn==0.58.0, filelock==4.7.0, tavily-python==0.8.5, apscheduler==3.11.4. Verify the actual pinned and installed versions rather than assuming these remain correct.

Historical verification reported 76 passing Python tests, frontend ESLint and TypeScript checks, pip check, offline requirements dry run, and a simulated integration of approval persistence, chat history across restarts, search inventory and alert deduplication.

**Known unresolved observation:** In one live Chrome/Gemini test, the first reply was saved in SQLite but appeared in the browser only after backend restart and frontend refresh. A follow-up completed live and both turns survived refresh. The cause of this initial SSE stall was unconfirmed. Investigate and reproduce; do not mark it fixed based solely on HTTP 200 or successful checkpoint persistence. Earlier primary failure came from passing stream=True into a function that did not accept it; the missing input and swapped arguments were separate bugs.

## 4. Detailed feature requirements by development phase

### V0 — Structured job description analyzer

- Accept free-form job description text and return a validated JobDescription using Gemini structured output through LangChain (with_structured_output; native JSON-schema mode where supported).
- Fields cover company, role, location, domain, employment_type, work_mode, min/max experience in years, required/preferred skills, education, eligible branches/batches, fresher_eligible, salary, deadline and application link.
- Unknown scalar fields remain null; missing lists remain empty; fresher eligibility is True/False/None, not guessed.
- Normalize and deduplicate skills; reject contradictory experience ranges and inconsistent explicit mandatory-experience/fresher eligibility values; distinguish mandatory and preferred experience.
- Use separate prompt module, LCEL pipeline, lazy chain construction and dependency injection for tests. No import-time API calls.
- Reject blank input; validate outputs; handle malformed responses and transient model errors without unbounded retries.
- Treat externally supplied descriptions as untrusted data; extraction is tool-free and ignores embedded instructions.

### V1 — Resume parser and candidate matching

**Resume parser**
- Extract PDF text locally with pypdf. Handle missing/invalid/encrypted PDFs and empty text. Scanned image PDFs without extractable text should have a clear unsupported message (OCR is not required).
- Parse validated CandidateProfile using Gemini: Education (degree, branch, graduation year), skills, WorkExperience (role, employment type, duration, technologies, responsibilities), Project (name, description, technologies), professional_experience_years.
- Do not invent achievements or skill proficiency. Internship duration is not automatically mandatory full-time professional experience.
- Keep extraction independent of persistence. Preserve explicit demo CLI. Use synthetic/redacted data in tests; disclose that résumé text goes to Gemini; avoid unnecessarily retaining or logging PII.

**Deterministic matching**
- Normalize exact aliases (JS/JavaScript, Postgres/PostgreSQL, NodeJS/Node.js, etc.) without conflating C, C++ and C#.
- Combine candidate skills and evidenced project/experience technologies. Deduplicate and compute matched/unmatched required and preferred skills separately.
- Required/preferred skill coverage = matched distinct skills / total distinct requirements * 100; missing requirements produce null coverage, not an arbitrary 0 or 100.
- Separate eligibility checks for graduation batch, branch, professional experience and free-form degree requirements (ambiguous cases require review). Preserve statuses and explanations; do not automatically disqualify vague "related discipline" text.
- MatchResult fields include skill lists, coverage percentages, eligibility_checks and eligibility_status. Exact labels are defined by the actual current schema.
- Do not mistake skill coverage or rank score for a hiring probability.

**Hybrid matching**
- Semantic matching embeds unmatched skill names and available skills, computes cosine similarities and returns top-k related skill candidates. Handle empty sets and mismatched vector dimensions. No arbitrary fixed confidence threshold treated as a proven skill match.
- Gemini advice adds transferable skills, missing-skill learning priorities, truthful résumé suggestions and uncertainties. Related skills do not establish proficiency; AI advice cannot override deterministic eligibility or exact scores.
- HybridMatchResult wraps exact_match, semantic_matches and optional advice.
- ApplicationAnalysis wraps job, result=HybridMatchResult, analysis_mode="Basic" or "Hybrid" (actual case-sensitive schema).
- Basic path: extract job and match locally; hybrid adds semantic embeddings and optional recommendation model. Parse candidate once per operation and reuse across multiple jobs. Profile and preferences must be distinct.

### V2 — SQLite application tracker and manual agent

- ApplicationRecord: id, company, role, application_link, status, created_at, updated_at.
- Status enum: Interested, Applied, Interviewing, Offer, Rejected, Withdrawn. No assumption that every record advances linearly.
- Parameterized SQLite CRUD (at least create/read/list/update). No arbitrary LLM-generated SQL. Transactions close connections and roll back failures; invalid or missing IDs handled.
- Tracking a listing is NOT actually applying to the employer. No false claim that an application was submitted.
- LangChain tools (names may vary): track_job, get_job, list_jobs, update_job_status, analyze_job_description, match_job. Tool schemas and descriptions must match callable signatures; model cannot select filesystem paths or user identities.
- Manual model-tool loop receives AIMessage.tool_calls, executes allowlisted functions, supplies corresponding ToolMessage with correct call ID, and repeats until a final answer or bounded limit.
- Preserve original AIMessage metadata (e.g., provider-specific content blocks); never execute malformed or unknown calls.
- Read-only or analysis operations can execute automatically; writes need explicit approval; declined calls result in a failure/decline tool message, not a write.
- Handle multi-tool requests; writes sequentially where appropriate; bounded calls and iterations; no false success without tool results.
- CLI demos and in-memory history originally supported; after graph migration, legacy demos may remain educational but must not bypass multi-user security in the active app.

### V3 — LangGraph orchestration, memory and reliability

- StateGraph with MessagesState/message reducer, model node, conditional routing, review/approval node for writes, tools node, loop back to model, END when done.
- AgentState maintains messages, per-turn model call count, tool call count, approvals, stable write batch/operation IDs, token-usage counters as appropriate.
- START/new turn appends a HumanMessage and resets all per-turn counters and stale approval decisions. Keep saved messages via checkpointer. Do not overwrite/checkpoint the wrong thread or duplicate history.
- Bound model/tool iterations and graph recursion; preserve valid tool-call/result sequences. Avoid launching writes when unable to finish processing the round.
- Persist conversation state with SQLite checkpointer; thread_id isolates conversations. Conversation checkpoints are separate from business records.
- Use interrupt() to pause before writes; store pending calls and per-call decisions; resume same checkpoint with Command(resume=...). Validate complete boolean decisions, interrupt_id, checkpoint_id and current call IDs.
- No business mutation before approval. History must show pending approval after process restart. A rejected or stale approval cannot trigger any mutation.
- Transactional idempotency: operation ID injected by trusted application (e.g., checkpointed write-batch ID + tool call ID); store request+result alongside actual application mutation in the same SQLite transaction. A replay with same ID/args should return existing result, not duplicate write; same ID with conflicting args should fail. Retain idempotency on updates as well as inserts.
- Context trimming must keep complete conversation turns and active tool-call/result groups, not truncate message history in a way that breaks provider requirements. Keep full saved checkpoint separate from selected prompt context. Handle overlong active input.
- Selective retry for transient model/provider errors. Avoid retrying permanent validation/auth errors or blindly duplicating side effects.
- Capture token metadata for the outer agent when available; explicitly distinguish it from nested calls/embeddings/retries if not comprehensive.
- Completed states, pending interrupts and failed/unfinished graph states must be distinguishable. Refuse new turns on unfinished/invalid state rather than blindly continuing. Provide safe recovery affordance; don't simply rerun possibly completed writes.

### V4 — Automated discovery, filters, ranking and extraction cache

**Providers and abstraction**
- Common DiscoveredJob: source, board_token, source_job_id, company, title, location, description, application_link, optional updated_at, source_work_mode/source_employment_type, verified_at and source_application_deadline as available.
- JobSource Protocol/adapter with stable source_id and fetch_jobs(); DiscoveryResult stores jobs and successful/failed sources separately.
- Greenhouse board jobs endpoint with content=true, correctly normalized HTML, filter non-vacancy general application posts when identifiable. Validate tokens, timeouts and statuses.
- Multi-company registry. A failed source must not erase results from other sources or imply an empty board.
- Distinguish full successful board retrieval from a failed/partial result; this is required by inventory reconciliation.

**Filtering**
- Normalize role keywords, hyphens and case; word-aware matching to avoid obvious false positives. Deduplicate by (source, board_token, source_job_id).
- Role and explicitly excluded title keywords are hard filters; preferred locations are soft prioritization by default. Strict work mode/employment-type filters when explicitly requested; unknown values are exposed separately for verification.
- Avoid treating "remote" as proof of eligibility to work from every country. Retain uncertainties.
- Preserve all inventory observations before filtering.

**Analysis and ranking**
- Orchestrate discovery -> merge additional verified postings -> inventory reconciliation -> deduplication/filtering -> structured job extraction -> candidate matching -> rank.
- Report discovered, filtered, analyzed, failed, skipped, deferred and cache counters; isolate failed jobs/sources. Support optional max_analyses without imposing a Gemini free-tier default cap.
- Preserve authentic source metadata and application URL, not hallucinated extracted URL.
- Ranking: eligibility group first (eligible, needs_review, ineligible), then known relevance score descending, then preferred location as tie-breaker. Score heuristic 80% required coverage + 20% preferred coverage; if preferred unspecified use required coverage alone; if required unspecified score unknown.
- Correctly read HybridMatchResult.exact_match and map actual eligibility labels from the previous handoff.
- Discovery tool returns compact job summaries, source/count/failure/verification information and relevant unknown fields rather than huge raw listings. Use trusted configured candidate/profile and storage; no path controlled by LLM.
- Cache-aside JobCache in SQLite: key includes provider identity, hash of the exact formatted extraction input and extractor version. Validates cached JSON; invalid schema is a miss. Prompt/schema/model changes invalidate via version/fingerprint.
- Cache ONLY job requirement extraction as candidate-independent data by default, then recompute matches for latest candidate; if any cache stores personalized matches, it must include user namespace + candidate profile fingerprint + relevant config/job identity. Do not claim public-job-only cache needs profile fingerprint.
- Cached extraction is not evidence that a job is still available.

### V5 — Additional providers, web leads, lifecycle and monitoring

**Lever**
- Support published listings via public Postings API, complete paginated retrieval with progress detection and bounded timeouts. Combine descriptionPlain, requirements/list sections, additional information and location metadata. Deduplicate posting IDs, map employment/workplace types only when unambiguous.
- Prefer reliable explicitly provided provider metadata over model inference; retain/review contradictions. Keep provider interface compatible with Greenhouse.

**Optional Tavily web discovery and verification**
- WebJobLead remains separate from verified DiscoveredJob. Search score is search relevance, not candidate match. Search queries omit private résumé/account data.
- Parse supported Greenhouse/Lever job URLs using exact HTTPS host allowlists and validated board/posting IDs. Do not fetch arbitrary URLs or follow uncontrolled redirects. Prevent lookalike hosts and SSRF; validate network behavior appropriately.
- Retrieve individual postings through fixed known ATS API endpoints; confirm matching posting ID. Normalize and deduplicate into same pipeline.
- HTTP 404/410 = unavailable through endpoint; 429, 5xx, network failure = inconclusive; unsupported URLs remain unverified. API retrieval is not proof that applications are accepted. Show unresolved employer identity and any known deadline.
- If Tavily is unconfigured or errors, direct discovery still works; optional web tool should not register when unavailable or fail unclearly. No fabricated URLs, openings, employer identity or eligibility.

**Persistent inventory**
- Inventory key: source + board_token + source_job_id; store source JSON, content hash, first_seen_at, last_seen_at, last_changed_at and last_seen_run.
- Statuses: observed, missing, unavailable. Rediscovery/reappearance and changes recorded; do not delete missing items or equate missing with officially closed.
- Fingerprint meaningful listing content excluding volatile verification/update timestamps. Upsert transactionally.
- Mark missing only for jobs absent from a complete successful full-board retrieval (including legitimately empty successful board). Never mark missing from a failed board, filtered search, partial web results or timeout.
- Record unavailable targeted postings only when confirmed by appropriate response; fresh successful observation should supersede conflicting unavailable evidence. Avoid older observations overriding newer ones.
- Return InventoryReport (new, changed, reappeared, unchanged, newly missing/unavailable). Protect overlapping interactive/scheduled full-board retrieval and reconciliation, using consistent lock scope and database namespace on one machine.

**Job watches and alert inbox**
- Persist per-user watch ID, criteria, employment/work modes, relevance threshold, include-needs-review option, enabled state, interval or existing cron configuration and timezone/anchor timestamp.
- Worker runs discovery/ranking against current saved profile and the watch's criteria; excludes mismatching jobs and handles unknown/ineligible appropriately; deduplicate alerts per owner/watch/job identity. First run may alert for pre-existing matching jobs; changed/reappeared jobs need not create a second alert under current design.
- Unread alert inbox persists; marking read updates only that user's alert. Errors, missing profiles and failed sources handled without cross-user leakage.
- Local alerts, not external email/SMS delivery. The original fixed 9 AM/6 PM IST schedule was a development example; multi-user configurable schedules should preserve existing scheduling semantics where implemented.

### V6 — FastAPI backend and streaming

- Shared app factory and lifespan initialize stores and resources explicitly. No network or model execution just from importing modules. Avoid saving real test state.
- Existing REST contracts:
  - GET /health
  - GET /jobs (inventory; optional observed/missing/unavailable status)
  - POST /jobs/search (criteria, max_results, optional max_analyses; ranked results/find counts/errors/cache information)
  - GET /applications
  - GET /alerts
  - PATCH /alerts/{alert_id}/read (204 on success; 404 for missing record)
  - POST /chat (message; optional thread ID)
  - GET /chat/{thread_id}/history
  - POST /chat/{thread_id}/approve
  - POST /chat/stream
  - POST /chat/{thread_id}/approve/stream
- Preserve actual route names, types and documented responses. Use Pydantic request/response schemas and OpenAPI.
- ChatResponse: thread_id, status ready/awaiting_approval/incomplete, user-facing messages, optional PendingApproval. Pending approval includes interrupt_id, checkpoint_id and tool-call IDs/names/args.
- Validate message length, blank requests, UUIDs, strict booleans, stale checkpoint IDs, complete decisions, and ownership. Do not expose raw internal state, private reasoning, tool outputs, or sensitive data beyond explicitly needed approval fields.
- SSE: POST streaming via fetch. Events started (validated thread ID), progress (safe stage/status and counts), state (final authoritative ChatResponse), error (safe error code/message). Heartbeat comments can maintain connection. Custom progress includes discovery/filtering/analysis/ranking/model/tool/web verification when implemented. No raw LLM reasoning or nested-model token streaming.
- Preserve synchronous and streaming variants; run blocking operations off async loop via existing worker/thread pool. Keep SQLite checkpointer and lock alive until graph stream consumed, including disconnect/error cleanup.
- HTTP response 200 means stream opened, not successful completion; final state or expected interrupt confirms completion. Initial history 404 should restore typed text safely.
- Browser disconnect can leave accepted execution running and checkpoint saved; no automatic duplicate retry. Recovery via history with correct authorized thread.
- Log unexpected backend exceptions with traceback (sanitized as needed), while browser receives generic error. Ensure SSE body/event parsing handles fragmented chunks, UTF-8, CRLF, delimiters, keepalive, stream ending with no final state, and 401/409 errors both HTTP-level and SSE-level.
- CORS explicit frontend origin and credentials; consistent local hostname. No public exposure until all authorization safeguards pass.

### V7 — Next.js frontend

- Preserve existing chat UI, SSE progress and approval panel. User can send messages, display history, review each requested operation, approve/reject, and recover state after refresh/failure.
- Backend is authoritative. Pending approval blocks new turn; stale approval rejected and current pending state refreshable; don't falsely show write success.
- REST dashboard uses generated OpenAPI types (openapi-typescript + openapi-fetch) rather than divergent hand-written schema where feasible. Regenerate after API changes; preserve streaming client contract.
- Navigation pages: / (Agent Chat), /jobs (discovery and persisted inventory), /applications (tracker), /alerts (unread alerts), /profile (candidate settings).
- Discovery form can specify role keywords, preferred locations, excluded titles, and load saved preferences; display ranked results and separate inventory status filter. Display partial failures/loading/errors/empty states. External links only safe HTTP(S); preserve source URL.
- Applications dashboard: list records, search company/role, filter statuses, counts, refresh. Existing agent/HITL is the intended mutation path; do not bypass it accidentally.
- Alerts dashboard: show unread records with relevant details and mark as read after backend confirms 204; refresh and handle errors.
- Reusable resource hooks with request cancellation and stable dependencies; avoid infinite effect loops, stale responses and updates after unmount. Preserve responsive and accessible controls, readable loading/error states.
- Profile changes should affect later searches; don't show stale cross-account state. User switch/logout cancels browser stream consumption and remounts workspace. Server-accepted operations may continue for original owner.
- Avoid unnecessary hardcoded dummy rows in production UI. Sample data is for testing only.

### V8 — Profile and preference management

- GET/PUT /profile retrieves/saves CandidateProfile; initial missing profile returns null.
- POST /profile/parse-resume accepts multipart PDF, maximum 5 MB; reject empty/oversized/incorrect format/non-extractable PDFs; temporary file cleanup; no user-supplied filesystem paths. Enforce reasonable parsing resource limits and sanitize failures. Does NOT activate extracted data.
- GET/PUT /profile/preferences persists JobSearchCriteria independently.
- Profile page: choose file -> extract -> display editable draft -> explicit save/discard. Existing JSON editor is acceptable as an intermediate UI; no requirement for elaborate form redesign.
- Store real personal data only within user-owned resource once migrated from legacy active_profile.json/preferences files; no module-level parsing or overwrite. No fallback to another user's demo/profile.
- Job tools, REST search and scheduler load current saved candidate profile per operation; missing profile yields a meaningful error/skip. Ordinary chat still works when no candidate profile exists.
- Preference precedence: explicit current request > saved preferences when unspecified > system defaults. A saved watch uses its own explicit criteria; changing general preferences should not silently modify that watch.
- Keep original cached public extraction independent of candidate changes; never reuse stale personalized match results.

### V9 — Authentication and multi-user architecture

**Backend authentication**
- Auth SQLite users(id UUID, normalized unique email, password_hash), sessions(token_hash, user_id FK, expires_at). Pydantic AuthCredentials (EmailStr, SecretStr), UserPublic(id/email only).
- Argon2 password hashes, long cryptographically random tokens, SHA-256 token hashes in storage, session expiry and revocation, rotate previous token on login. Password validation as implemented; generic invalid-credentials responses. Do not log passwords/token contents/validation payloads.
- POST /auth/register, POST /auth/login, GET /auth/me, POST /auth/logout (204). HttpOnly, SameSite=Strict and Secure cookies for deployed HTTPS; explicit development setting AUTH_COOKIE_SECURE=false only for local HTTP. No tokens in localStorage.
- get_current_user() FastAPI dependency derives identity from session. Unauthenticated protected routes return 401. Validate exact trusted Origin on browser mutations (including login, register, logout, profile, search, chat/approval, alerts and watches), not merely CORS. Missing/untrusted origins are rejected per current strategy.
- Enable credentialed CORS with explicit origin; use 127.0.0.1 consistently for both local frontend/backend (or configure consistent localhost). Client fetch credentials include.
- Authentication tests cover registration, duplicate email, invalid credentials, revoked/expired session, unknown user, session rotation and trusted-origin rejection.
- Full production identity hardening (managed identity, email verification, password recovery, durable throttling, HTTPS configuration) was identified as future work unless already implemented. Flag any high-severity gap; do not label the app production-secure.

**User-specific data**
- Profiles/preferences are rows keyed by authenticated user_id in auth DB, with FK enforcement per SQLite connection. JSON payload validated against existing models.
- Per-user SQLite namespace for legacy application/inventory/monitoring/cache/checkpoint stores: data/users/<normalized-user-uuid>/... (validate UUID; no path traversal; trusted root). Preserve existing compatible table schemas and current storage grouping. UserStorage object supplies paths. Separate alerts.db and watches DB is fine if actual code uses them.
- API derives owner from session, never request body, model arguments, arbitrary path, or default shared identity. All reads and writes use owner's store. No global DB_PATH reassignment per request.
- Historical data remains isolated unless explicitly migrated. No automatic demo data import into each account. Use SQLite backup, not unsafe live file copies.
- Profile-independent public data may be shared if truly free of user-specific info. Any private cache must isolate by user and profile revision. Verify all indirect call paths (agent, discovery, background worker, tools, imports/demos).

**Multi-user LangGraph**
- Persistent chat_threads ownership registry (UUID -> user_id); create server-side, require_owned_thread() checks owner. Foreign or absent thread returns 404; no existence disclosure. Authenticate and owner-check every chat/history/approval method, sync and streaming, including any legacy routes.
- Per-user checkpointer DB and per-thread lock; same thread ID across turn/history/approval. Acquire valid context before graph stream begins, release only after consumption/cleanup. Lock conflict handled clearly (409 or corresponding SSE error). Ensure history recovery behaves sensibly while running.
- Use AgentContext via LangGraph context_schema/runtime context or equivalent trusted dependency injection. Preserve model binding and tools when compiling graph. Never let model choose user_id, DB path or injected operation ID.
- Custom executor pattern: build tools with trusted per-user storage/loader closures, OR proper runtime injection with ToolNode where safe. Direct tool.invoke does not automatically inject ToolRuntime; adapt the existing manual approval executor explicitly. Do not route write tools around review.
- Preserve all previous new-turn state initialization, approved/rejected tool result handling, idempotency, execution budgets and stream options. Do not regress to an illustrative simplified graph that drops write approvals, checkpoint ID validation, counters or progress.
- Validate thread owner, pending interrupt, matching checkpoint ID, call IDs and decisions at resume, inside consistent locking; stale/double approval rejected or safely recognized. Writes target original owner's database. Replays of approved operations remain idempotent.
- Test with two authenticated users (including collision of local numeric application/alert IDs), foreign thread read/chat/approve, thread lock races, restart persistence, rejected approvals and no shared fallback.

**Frontend auth and local state**
- /login and /register routes, protected App Router route group without changing existing URLs, centralized AuthProvider/useAuth, protected layout and navigation/logout.
- Restore session via /auth/me; expected auth 401 handled separately from genuine session expiry; cookie-based authenticated fetch for REST, multipart, history, SSE chat and approvals. If SSE opens with 200 but emits auth failure, handle the event appropriately.
- Session and account switching: public user ID only in auth context; user-specific stored thread key, remount protected workspace on owner change, abort existing requests, discard outdated responses. Cross-tab synchronization using BroadcastChannel or equivalent, with server session verification. No prior account data remains displayed.
- Handle authentication failure, login-cookie verification, logout network uncertainty, expired session, stale thread 404, and initial SSE failure. Frontend route gate is not authorization; API remains the security boundary.

**Multi-user scheduler (most recently covered step)**
- Standalone APScheduler 3.x worker (python -m scheduler_worker, or actual module), separate from FastAPI and Next.js; no duplicate worker from Uvicorn reload/multiple web processes.
- Persist watches in each user's monitoring storage, with create/list/update/enable/disable/delete operations and authenticated ownership/CSRF wherever exposed. If this persistence or API was only assumed by tutorial code, complete the minimal usable watch configuration/managing path (API, existing CLI or existing UI as appropriate) rather than leaving adapters to nonexistent modules. Full polished watch UI was not separately specified.
- Discover users from trusted auth DB. Adapter returns enabled watch ID, interval or cron config, timezone-aware start/anchor; worker rechecks account/watch enabled and loads latest CandidateProfile at each execution.
- run_watch_for_user(user_id, watch_id) obtains user's storage, profile and watch settings server-side; calls existing discovery/filter/rank pipeline; writes only that user's inventory and alerts/cache. Retain strict watch filtering and dedup.
- Reconciliation periodically (example 30 seconds) schedules new watches, updates changed schedules, removes disabled/deleted watches, preserves unchanged schedule next_run_time. Composite scheduler ID such as watch:<user_id>:<watch_id> prevents collision.
- Distinguish failed watch-store reads from empty/deleted config; don't unschedule on temporary DB failure. Ensure startup reconciliation, worker restart reconstruction, controlled concurrency (example 4 tasks), per-user run coordination, one instance per watch, coalescing and missed-run policy.
- Global file lock prevents duplicate worker processes on same host. Interactive and scheduled inventory coordination must share consistent lock convention, not independent locks that allow stale snapshots.
- Disabled watch may already be executing; document behavior. No obligation to replay all missed runs while worker offline. Support same-machine operation; distributed-worker infrastructure is future scope.

## 5. High-priority audit traps and integration mismatches

The project was constructed across many incremental lessons, and several snippets were schematic rather than complete. These are checks to investigate, not verified present bugs.

| Area | Specific check / expected correction |
|---|---|
| Imports | Missing imports, malformed snippets, circular imports, missing functions/modules, inconsistent relative paths, Windows/local working-directory dependence, import-time side effects |
| API shape | ApplicationAnalysis.result is HybridMatchResult; Basic/Hybrid casing; exact_match.eligibility_status path; generated API types vs actual routes; 204 responses have no body |
| Profiles | Every old load_profile(path) vs new authenticated get_user_profile API; closures should load current profile not stale snapshot retained forever; guard missing profile; public extraction cache vs personalized cache |
| Graph constructor | Preserve actual build_graph(model_with_tools, tools, checkpointer,...) signature or refactor ALL callers; explicit context injection on invoke and stream/resume; no missing model/tools/bound args |
| Graph limits | All counters reset at new turn, not on resume; preserve write batch key across replay; unfinished state guarded; no malformed tool sequences; max recursion accounts for review nodes |
| Graph approvals | Validate interrupt AND checkpoint IDs and all decisions; no write before approval; stable idempotency key; check operation result before success; no old approval authorizes new call |
| Stream correctness | run_turn(graph, query, thread_id) argument order or actual signature; stream keyword supported; retain existing custom event mode/version; final state emitted exactly once on normal completion; exceptions logged; no generic '200 means success' |
| Initial SSE stall | Reproduce first request vs follow-up with mock/live model; inspect timestamps around worker submit/start, graph execution, queue emit, final state, keepalive, fetch parser, React state and history; verify server closes stream and first response renders without refresh |
| Data isolation | No shared app.state graph/tool factory or global DB/repository leaking user across namespaces; unauthorized requests blocked even when using REST directly; background worker owner-scoped |
| Concurrency | Resource lifecycle across stream; per-thread lock held through state read and resume; lock errors mapped appropriately; multiple processes use same discovery lock; prevent concurrent global path reassignment |
| Scheduler | Earlier tutorial assumed MonitoringStore/watch CRUD and run_watch signatures; verify actual AlertStore/job_worker/watch_config. Implement missing adapters/repository with real schemas, enabled watches and persistent schedules. Remove old in-process scheduler startup |
| Provider normalization | Lever BASE_URL/site/UUID and full pagination; HTML cleaning; exact allowed ATS URLs; official APIs and actual schemas; unsupported/failed distinct from unavailable |
| Inventory | Full-board completeness is explicit; no marking missing from filtered/partial or failed results; fresh source data and authoritative URL; timestamp ordering and conflict behavior |
| Ranking | Eligibility categories exact labels; unknown score not zero; soft vs strict filters; 80/20 weights are heuristic; no claims of guaranteed selection |
| Tool schemas | LLM never receives user_id, file paths, or trusted idempotency fields; manual execution injects needed context; every tool name in correct allowlist; tool arguments and output serialization valid |
| Auth | Password hash/secret redaction, cookie settings and origin validation, session ownership/expiry, 401 vs 403 vs 404, all protected routes and direct test calls, test auth DB isolated |
| Browser | Route-group duplicate pages, auth context race, cookie origin and credentials, stale account requests, typed API generation, abort semantics, error/empty/loading recovery |
| Dependencies | Actual pinned packages, import compatibility, required dotenv keys/example env, no missing python-multipart/filelock/etc.; package-lock and requirements consistent |

## 6. Verification plan and definition of done

### A. Establish an audit matrix

For each subsystem, record status (implemented/partial/missing/broken), evidence (file and line/function), impact and intended fix. Prioritize:

1. P0: cross-user data access, authorization/CSRF bypass, secrets, destructive data loss, approvals bypassed.
2. P1: crashes, broken chat/stream/resume, duplicate application mutations, incorrect discovery/ranking/inventory, unusable scheduler, incorrect active profile.
3. P2: missing covered endpoints/UI/integration, failure recovery, tests and documentation.
4. P3: nonessential cleanup and ergonomic improvements. Avoid scope creep.

Then make changes and rerun checks; don't stop after writing the matrix.

### B. Suggested commands (adapt to actual repo and OS)

```bash
git status --short
git diff --stat
python -m pip check
python -m pytest -q
# Optional targeted tests, then rerun full suite
# python -m pytest tests/test_chat_api.py -v
# python -m pytest tests/test_user_isolation.py -v
# python -m pytest tests/test_scheduler_worker.py -v
cd frontend
npm ci
npx tsc --noEmit
npx eslint .
npm run build
```

Use existing virtual environment/package manager where possible; do not unnecessarily reinstall or upgrade packages. If npm ci would alter a user's active working environment unexpectedly, establish baseline with installed dependencies first. Regenerate OpenAPI TS if backend changed (run backend with temporary test data and use its OpenAPI output; source can also be generated from app.openapi() offline if supported). Check any repo-specific scripts rather than assuming these commands are exhaustive.

### C. Required regression scenarios

| Test scenario | Expected behavior |
|---|---|
| Valid/invalid JDs and PDF input | Accurate validated extraction; unknowns preserved; no automatic profile overwrite |
| Match exact aliases and missing skills | Correct exact coverage and eligibility, no false proficiency inference |
| Cached changed listing or changed profile | Extraction cache invalidates appropriately; candidate match always fresh |
| Provider timeout and empty successful board | Failure isolated; only complete successful snapshot changes missing status |
| Unsupported/unavailable/web verification failure | Correct classification, no fabricated verified listing |
| Multi-turn read-only chat | Context persists and follow-up resolves references |
| New graph turn and restart | User message/counters correct; history survives |
| Track / update with approve | Wait before mutation; correct record after valid approval |
| Decline / stale / duplicate approval | No unauthorized write or duplicate mutation |
| Simulated crash after write, before checkpoint | Replay returns prior idempotent result |
| Sync vs SSE chat and approval | Same semantics, correct authoritative final state |
| First SSE request | Renders live without backend restart or refresh; error if stream silently truncates |
| Disconnect and recovery | Correct original thread history; no automatic duplicate write; typed input recoverable |
| Registration/login/logout and expiry | Correct cookie/session and status codes; passwords not exposed |
| Two accounts | Independent candidate profiles/preferences, inventory, cache (when personalized), applications, alerts and watches |
| Foreign thread ID on history/chat/approve | 404, no private data or mutation |
| Unauthenticated/untrusted-origin request to each mutation route | 401/403 as appropriate, no side effects |
| Account switch during SSE | Old UI state canceled/ignored; backend uses originally authorized owner |
| Multi-user same watch IDs | Distinct scheduled jobs; use owner profile and storage |
| Change/disable/delete watch | Reconciliation updates/removes schedule without resetting unchanged work |
| Repeated monitoring runs | Alert deduplication; read state persists |
| Worker restart / duplicate process | Future schedules reconstructed; only one worker per local root |
| Real browser UX | Login, upload draft/save, search, chat, approve, applications, alerts, logout/restore; loading/error/empty states |

Use test fixtures for synthetic candidates and job listings; deterministic fake model tool calls and mocked HTTP providers/Tavily. Use unique temp directories for auth/user data/checkpoints/inventory/cache so no regression test touches real accounts or files. Verify actual rows or returned states, not just HTTP response codes. Use real model tests only as a small optional separately labeled smoke test; their variable outputs and network errors should not be mistaken for deterministic unit tests.

### D. Manual runtime smoke test

Use actual startup commands from the repo and isolated test data. Expected local development shape:

- FastAPI: python -m uvicorn api.main:app --host 127.0.0.1 --port 8000 (use --reload only during local development).
- Next.js: cd frontend; npm run dev -- --hostname 127.0.0.1 (port 3000).
- Scheduler: python -m scheduler_worker (once separate worker migration complete).
- Set AUTH_COOKIE_SECURE=false solely for local HTTP; use consistent FRONTEND_ORIGIN, API_ORIGIN and NEXT_PUBLIC_API_BASE_URL. Configure backend Gemini API key/working model via .env; Tavily key optional. Ensure environment is loaded before reading settings.

Use Swagger /docs and /openapi.json to compare contracts with frontend. Open two separate browser sessions or isolated profiles to test data separation and end-to-end workflows. Exercise a full first chat stream and follow-up; verify pending approval survives reload/restart; confirm database outcomes. Stop any temporary processes launched for the audit when finished.

## 7. Out of scope for this audit unless existing code is broken

These were proposed future enhancements or not built as dedicated phases yet:

- Version 10: LangSmith tracing, evaluation datasets, tool-selection/argument accuracy, groundedness, ranking evaluation, regression evaluations, end-to-end latency and cost monitoring.
- Deployment, Docker, CI/CD, PostgreSQL/Redis migration, distributed workers, production account management, rate limiting and public launch hardening.
- Automated outreach/referral email drafting as a separate product phase, sending external emails, or applying to external employers automatically. This was an early roadmap idea, not an established completed subsystem.
- Arbitrary career portal scraping, OCR for scanned résumés, token-by-token final text streaming, elaborate profile form redesign, external push/email notifications, billing, full multi-agent architecture.

Do not implement these from scratch during the bug-fix audit. However, report any critical security or reliability gap uncovered and fix within the current architecture where practical.

## 8. Requested final deliverables from Codex

Provide:
1. Brief architecture summary of the actual repository.
2. Audit matrix table (priority, issue, reproduction/evidence, root cause, files changed, status).
3. Actual repairs committed to the working tree, including missing required components, without overwriting unrelated work.
4. New regression tests and full test command outputs/results, before versus after where possible.
5. End-to-end smoke test results, including SSE first-turn reliability and two-user isolation; mark unavailable checks honestly.
6. Updated README/setup instructions with actual dependency and startup commands, env variable names, migration notes, and worker operation.
7. Remaining limitations/blockers and suggested next steps, with the highest-impact items first.

**Do the audit and implement the fixes directly in the repo. Don't just explain what I should fix.**

---

## Note on provenance

This document consolidates our conversation's expected behavior and the explicit historical project handoff. It is not a source-code audit and does not prove that every V0–V9 feature exists in the current repository. The historical 76 passing tests are a baseline reported before the later dashboard, authentication and scheduler steps; verify the latest actual tests rather than quoting that number as current. The original one-off live SSE stall remains unresolved until reproduced and tested. The chosen separate-user SQLite approach, heuristic ranking weights, example scheduling intervals/limits, and intermediate JSON editor are intentional design choices to preserve unless the repository has a better compatible implementation.
