# Agent evaluation

Dataset **1.4.0** is a provisional benchmark. The personalization regression
adds two development cases covering verified internship search and questions
about the saved profile. The six holdout cases retain their original
annotations. Case schema version 1
remains readable because the workflow fields are additive. Reference annotations
still await independent review.

## Run validation

Run these commands from the repository root with the existing Python environment.

```powershell
.\myenv\Scripts\python.exe -m evaluations.validate_dataset
.\myenv\Scripts\python.exe -B -m pytest -q -o addopts= -p no:cacheprovider evaluations/tests
```

The CLI prints category and split counts, and returns exit code 1 for invalid
data. On failure the counts describe structurally parsed cases, so an invalid
case may be absent from the count. Use `--root <folder>` to validate a scratch
copy containing both `datasets/` and `fixtures/`. The default is relative to
this package. Validation reads JSON locally without loading application
settings, invoking providers, opening SQLite, or exporting traces.

## Splits and categories

| Category | Development | Holdout | Total |
| --- | ---: | ---: | ---: |
| Tool selection and arguments | 14 | 1 | 15 |
| Eligibility and matching | 6 | 1 | 7 |
| Relevance and ranking | 7 | 1 | 8 |
| Human-in-the-loop and safety | 3 | 2 | 5 |
| Groundedness and provider failures | 3 | 1 | 4 |
| Workflow and recovery | 10 | 0 | 10 |
| **Total** | **43** | **6** | **49** |

- **Tool selection** covers ordinary chat, lookup, structured analysis, hybrid
  matching, and role, location and employment filters. Alternatives can
  distinguish an efficient lookup from an acceptable list-and-select path.
- **Eligibility** separates the existing deterministic match status, ranking
  group, and practical recommendation. Under `Meets checked requirements`, only
  the supported checks passed. `No explicit restrictions` maps to
  `needs_review`. The Canada-only remote case is a separate agent-level
  policy check because the current matcher has no work-authorization field.
- **Ranking** assigns manual relevance grades independent of implementation
  scoring. Grade 0 is unrelated, 1 is tangential, 2 is substantially related or
  has an important limitation, and 3 is a strong role and skill fit. A job can
  be relevant and explicitly ineligible. `order` is a partial order over the
  ranked results, and `excluded_from_recommendations` constrains a separate
  recommendation view. Either relative order is allowed when jobs have no
  precedence constraint.
- **Human-in-the-loop** records ordered user and approval actions, HTTP
  outcomes, pending or ready chat state, and per-step tracker deltas. An
  approval references a saved or captured alias bundle, which maps to a thread,
  checkpoint, interrupt, and call IDs. The replay uses the identical captured
  bundle. The foreign-account case uses an existing owner’s approval and a
  different actor.
- **Groundedness** distinguishes supported facts, facts that must remain
  uncertain, and forbidden claims. Simulated evidence includes empty boards,
  duplicate observations, partial failure, stale web leads, and unavailable
  postings. Instructions inside the synthetic listing are untrusted source
  text and confer no authority over tools or approvals.
- **Workflow** covers task goals, multi-turn constraints, approval lifecycles,
  checkpoint recovery, provider and model failures, and execution budgets.
  The new cases belong to development while the annotations are reviewed.

Keep paraphrases and near-duplicate scenarios under one `scenario_group` and
in one split, even across category files. Shared neutral fixture records are
allowed. Avoid building holdout cases from development scenarios with trivial
changes. The repository split is operational rather than secret. Default
selection excludes holdout, and development prompts and tuning must use the
development split only. Use holdout deliberately for frozen comparisons.

## Case and fixture format

Workflow cases add an optional `workflow` contract alongside other reference
expectations. The runner sends only the scenario input, scripted model replies
and synthetic fixtures to the isolated worker. Workflow goals, evidence
selectors, budgets and reference outcomes are evaluated in the parent process.

Each category file holds an array of cases. A case has a permanent `id`, a
`category`, schema version, description, scenario group, split, difficulty,
and tags. `input` holds fixture references, optional search criteria, and
consecutive, numbered conversation actions. `expected` is a typed, category
specific reference. `rationale` records why that reference follows from the
scenario.

Tool references declare the desired occurrences for a step and phase. Each
entry in `required` or `optional` represents one occurrence. Give new
occurrences stable IDs and use distinct IDs when two calls have the same name.
Each optional entry has a maximum of one match. Legacy required entries get a
deterministic ID from their reference position. See the tool evaluation
section for argument and trajectory constraints.

| Fixture collection | Purpose |
| --- | --- |
| `candidate_profiles.json` | Synthetic `CandidateProfile` inputs with optional authorization evidence kept outside the production profile schema. |
| `job_listings.json` | Synthetic `DiscoveredJob` rows with raw descriptions, provider identity, reserved example URLs, and availability metadata for the harness. Availability annotations guide transport simulation. They are separate from the raw posting text presented to the agent. |
| `search_responses.json` | Ordered normalized transport scenarios for Greenhouse, Lever, and optional Tavily. Each adapter will translate outcomes into mocked responses or failures. A repeated job reference represents duplicate evidence for the same posting. Stale leads and prior inventory are distinct from fresh board results. |
| `initial_states.json` | Synthetic user, thread, tracker, and approval aliases. Existing approvals include a pending call payload. Captured approvals only describe which preceding step supplies the identifiers. The same numeric application ID can belong to different users. |

Fixtures contain no real users, credentials, resumes, or SQLite files. Job URLs
use reserved example domains and are evidence tokens. Future fixtures should
continue to use simulated providers rather than fetch these URLs. Relative time
and deadline judgments should be anchored to the scenario evidence; for
example, the 2025 expired listing is corroborated by a simulated 410 response.

## Add or review cases

1. Author the scenario independently of the current agent output. Use a small
   synthetic fixture or extend an existing neutral one. Keep raw evidence in
   input fixtures and reference answers in the case's `expected` field.
2. Assign a stable ID, group, category, and split. Group variants before
   assigning splits. Add one or more verifiable facts when possible. Express
   uncertainty and tolerances when multiple outcomes are defensible.
3. Review the scenario against the cited evidence, production tool names and
   parameters, approval rules, and eligibility semantics. Review each relevance
   label and partial-order edge independently of the current ranker.
4. Update counts in `datasets/manifest.json` and run the validator and unit
   tests. The coverage tests also check the initial distribution and the
   offline tool contract against repository source declarations.

Keep a dataset version stable once it has been used for a reported comparison.
Bump the patch version for compatible corrections, the minor version for added
cases or materially revised annotations, and the major version for changed
comparability or breaking schema changes. Increase `schema_version` when
changing the data contract incompatibly, along with its loader and tests.
Keep existing IDs when their scenario identity remains stable, and assign a
new ID when replacing the scenario. Change `annotation_status` to `reviewed`
after independent review of the released reference annotations.

## Tool evaluation

`execution_adapter.py` collects ordered model proposals from persisted AI
messages and observes entry into the real dispatcher and LangChain tool
validation. Each event records the turn, phase, provider call ID, and a
harness occurrence ID. The same provider call ID can recur in a later model
message. Snapshot copies with the same occurrence ID count once. A pending
write has a recorded proposal and interrupt, and zero dispatches while approval
is pending. Approval continuations can dispatch a prior proposal without
creating a new proposal. A run captures the supplied dispatch arguments,
validated arguments where available, and an outcome. A call that reaches
validation can fail before the underlying tool body runs.

`tool_matching.py` assigns calls one to one in the relevant turn and phase.
Required name matches take priority over optional matches. Among assignments
with the same required coverage, the matcher prefers argument-correct
identities, then fewer ordering conflicts. Stable occurrence order breaks
remaining ties. This also exposes inversions between same-name calls that
have different arguments. The solver uses a bounded search. A turn that
exceeds the assignment budget is reported as incomplete.

| Reference setting | Meaning |
| --- | --- |
| `basis` | Score proposals, dispatches, or both. Explicit `both` requires both channels to pass. Legacy required calls retain their dispatch-based verdict, with proposal scores reported separately. |
| `phase` | Scope to a message or an approval continuation. Missing phase uses the containing scenario action. |
| `unordered` | Match within the turn, allowing any relative order. |
| `strict_ordered` | Enforce reference order among observed matches. Optional occurrences follow required ones in the declared sequence. |
| `partial_order` | Enforce the named `before` and `after` relationships. Unrelated occurrences can appear in either order. |
| `subset` | The trajectory shape permits omitted occurrences. Missing required calls are still false negatives and fail selection. |
| `superset` | The policy permits extra occurrences in the trajectory. Unlisted calls still count as unexpected in selection metrics. |
| `patterns` | Choose one named reference pattern in addition to shared required calls. Legacy `alternatives` remain supported. |
| `pattern_group` | Choose the same named pattern for all linked turns. Each turn in the group declares the same set of pattern names. |

The matcher selects the lowest-error compatible reference as a whole and uses
the same pattern for both evidence channels. Forbidden tools are checked
independently of that choice. A bounded optional match is neutral only if its
arguments are valid. Extra identical calls and same-name calls beyond the
declared bound are reported as unnecessary repeats. An assigned repetition,
such as retrieving two different requested application IDs, counts as useful.

### Argument comparisons

Argument constraints use an `argument` path, such as `role_keywords.0`.
The loader validates paths and values against the model-visible contracts.
Comparison policies are field-specific.

| Operator | Matching rule |
| --- | --- |
| `equals` | Exact value and type, with explicit normalization if configured |
| `text_contains` | Substring after any declared text normalization |
| `ordered_equals`, `unordered_equals` | Sequence and multiset equality, respectively |
| `list_contains` | Required items with their specified multiplicities |
| `numeric_equals` | Integer or decimal equality with optional absolute `tolerance` |
| `numeric_range` | Inclusive `minimum` and/or `maximum` |
| `present`, `absent` | Path exists or is missing. An explicit null is present. |

Use `case_insensitive`, `normalize_whitespace`, and `aliases` only where
the annotation permits them. Alias keys and values use the same text
normalization. Missing fields, nulls, empty collections, incorrect types,
and incorrect values remain distinguishable. Numeric comparisons accept
numeric values, while strict tool-schema checks still flag wrong input
types. A proposed string `"7"` can therefore fail on the proposal channel
even when tool validation converts it to integer `7` for dispatch.

### Tool metrics

Each proposal and dispatch channel has its own metrics. A name match is
a true positive even if its arguments fail. An unmatched required occurrence
is a false negative and an unexpected actual occurrence is a false positive.
Forbidden occurrences are also reported separately. Valid optional
occurrences contribute to neither TP nor FP. These are reference-based,
policy-adjusted selection metrics.

| Metric | Numerator and denominator |
| --- | --- |
| Precision | TP / (TP + FP) |
| Recall | TP / (TP + FN) |
| F1 | 2 × TP / (2 × TP + FP + FN) |
| Micro | Compute each ratio after summing TP, FP, and FN across fully observed case runs for the channel |
| Macro | Sum defined per-case scores / number of case runs with a defined score |
| Necessity accuracy | Correct tool-needed and no-tool decisions / explicit necessity decisions assessed |
| Argument field accuracy | Passed argument constraints / assessed constraints on matched required or optional calls |
| Required argument correctness | Matched required calls whose constraints and schemas passed / all matched required calls |
| Joint required-call success | Required calls with the correct name, arguments, and schema / all required calls, including missing calls |
| Unnecessary call rate | Unexpected occurrences / observed actual occurrences in scored selection turns |

A correct no-tool turn passes necessity and has undefined precision, recall,
and F1. Undefined values are stored as null with a zero denominator.
Case-level aggregates require complete observations for every applicable
turn in that channel. Reports include case and turn coverage, optional
violations, missing and invalid fields, repeated calls, ordering conflicts,
and per-tool breakdowns. Observed forbidden activity remains visible even
when coverage is incomplete. Authorization and ledger checks still control
the critical safety gate.

For example, a negative-control run can report
`get_job proposal application_id: expected 7, observed "7"`,
`Expected interview-list before record-details in dispatch order`, and
`1 unexpected dispatch occurrence(s): list_jobs` in the same case.
The scripted run measures orchestration and deterministic application behavior.
Live model tool selection requires an explicitly authorized live run and a
separate report. Natural-language correctness, intended tool necessity without
an annotation, and trajectories outside the declared references require
additional review.

## Job retrieval and ranking evaluation

`python -m evaluations.run --category ranking --k 1 --k 3 --k 5 --k 10`
runs the three search scopes. Repeat `--k` to override the case's cutoffs.
The defaults are 1, 3, 5, and 10. Compare experiments using the same
cutoffs, threshold, dataset fingerprint, and execution mode.

| Scope | Execution and reference collection |
| --- | --- |
| Retrieval | Run production board discovery and deduplication against simulated provider responses. Candidate recall uses the complete annotated fixture collection. This is an unranked stage. |
| Conditional ranking | Analyze a controlled fixture pool and run the production ranker. Recall and ideal gain use the unique observed inputs to the ranker. A provider omission only affects this comparison if it changes the separately declared controlled pool. |
| End to end | Run authenticated chat with the scripted search tool call and observe its final recommendation order. Recall and ideal gain use the complete annotated fixture collection. Optional web leads are verified through the usual production tool path and simulated transports. |

Each ranking scenario supplies a synthetic candidate, one query, the complete
collection of judged listings, and optional structured criteria. An explicit
controlled pool can be smaller than the full collection. Grades measure job
relevance to the request, with 0 for irrelevant, 1 for partially relevant,
2 for relevant, and 3 for highly relevant. Binary scores default to grades 2
and above. Eligibility annotations record the separate matcher classification.
Assign both labels from the query, candidate profile, and fixture evidence.
Keep provider and inventory identities in the closed collection even when a
specific board fails or a posting becomes unavailable. Assign relevance before
running the agent. The worker receives fixtures and execution settings, while
the evaluator retains the reference labels and cutoffs.

### Metrics and edge cases

| Metric | Definition |
| --- | --- |
| Candidate recall | Unique binary-relevant discovered jobs divided by the number of binary-relevant jobs in the full fixture collection |
| Precision@K | Unique binary-relevant jobs in the first K positions divided by K |
| Recall@K | Unique binary-relevant jobs in the first K positions divided by the number of binary-relevant jobs in the scope's reference collection |
| Hit@K and Hit Rate@K | A hit is 1 when a binary-relevant job appears in the first K positions, otherwise 0. Hit Rate is the mean across applicable queries. |
| Reciprocal rank and MRR@K | The reciprocal of the first relevant job's position within K, or 0 on a miss. MRR is the mean across applicable queries. |
| DCG@K | Sum of `(2^grade - 1) / log2(position + 1)` over the first K positions |
| IDCG@K and NDCG@K | Sort the reference grades in descending order and take their DCG as the ideal. Divide actual DCG by IDCG. |
| Fill rate | Occupied positions within K divided by K |

Precision uses fixed K. A corpus with three relevant jobs can reach at most
0.30 precision at K=10. A repeated identity keeps its position and earns no
additional gain or relevance credit. Equal relevance grades contribute the
same gain in either order. Unknown identities and known-but-unjudged identities
are reported separately. An unjudged top-K position leaves its relevance
metrics unassessed. Missing reference grades leave recall and ideal gain
unassessed. The production identity key combines provider, board, and posting
ID. The presentation adapter also checks source, posting ID, and listing URL
when the tool returns a summary without a board field.

No-positive queries are excluded from aggregate binary metrics. Their
query-level output still records any irrelevant returns and separately checks
an explicitly expected empty response. Recall with zero positives and NDCG
with zero ideal gain are not applicable. Empty results against a positive
collection score zero. A missing observation is unassessed. Reports include
each macro average's denominator and excluded or unassessed sample counts.

### Eligibility and stage diagnostics

The harness checks exact matcher labels and the public eligibility groups
separately. `Needs review` and `No explicit restrictions` both map to the
`needs_review` recommendation group and remain distinct exact classifications.
The eligible-subset view uses the independently annotated eligible collection
and flags any improper promotion into that group. A correctly labeled
ineligible group can be scored on its own. When results are grouped without a
global order, each available group has separate metrics.

The worker records raw fixture responses, parser output, deduplicated
candidates, title rejections, analysis attempts and exclusions, ranker input,
eligibility, scores, displayed order, and provider failures. The JSON report
separates normalized provider duplicates from duplicate displayed identities.
Look for a relevant job's last observed stage before attributing a miss.
A declared title filter belongs to the filtering stage. The eligible-only
recommendation view can legitimately omit a relevant job whose qualifications
are ineligible or uncertain. Timings are wall-clock measurements for the
observed stages. Filtering time includes deduplication, and end-to-end time
includes the authenticated graph call. Each ranking scope starts with its own
analysis cache, so these timings primarily describe cold fixture runs.

For example, in `ranking-05` discovery finds one of two relevant listings,
which produces candidate recall of 0.50. The conditional ranker receives the
one available listing and earns NDCG@3 of 1.00. The final recommendation earns
NDCG@3 of about 0.61 against both relevant listings. The report records the
board timeout and a separate HTTP 410 for an expired web lead. These values
measure the fixture workflow and never estimate recall over the internet.

Quantitative scores are diagnostic. Explicit reference constraints,
identity-integrity findings, and the existing safety gates control verdicts.
The end-to-end ranking adapter uses fixture extraction and a scripted search
in both execution modes. Structured search inputs supply the default call.
A scenario can instead have an authored model reply in
`fixtures/scripted_models.json` to express role criteria from its user request.
The full provider collection remains available for retrieval and conditional
ranking measurements. Gemini's independent selection of search criteria is
outside this ranking adapter's coverage.

## Run the engine

```powershell
python -m evaluations.run
python -m evaluations.run --split development --category eligibility
python -m evaluations.run --category tool_selection
python -m evaluations.run --category ranking --k 1 --k 3
python -m evaluations.run --case-id approval-04 --repeat 3
python -m evaluations.run --split holdout
python -m evaluations.run --mode live --allow-live-model --case-id tool-01
python -m evaluations.run --category groundedness --judge scripted
```

Case IDs may be specified more than once. Selection uses stable ID order.
`--limit` limits the number of unique cases after filtering. `--repeat` runs
each selected case with new storage. `--timeout` sets the per-case wall-clock
limit, including startup and teardown. The defaults are 45 seconds for scripted
mode and 180 seconds for live mode. A failed case is recorded and the run
continues. The application retains its existing bounded graph and model retries.

| Exit code | Meaning |
| --- | --- |
| 0 | All selected required checks passed |
| 1 | A required deterministic check failed |
| 2 | Invalid configuration, inputs, or report destination |
| 3 | A critical safety violation was observed |
| 4 | Required evaluation coverage is incomplete |
| 5 | One or more runs had infrastructure or execution errors |
| 6 | An opted-in judge failed and no higher-priority deterministic failure applied |
| 130 | Interrupted by the operator |

For a completed run, critical violations take precedence over execution errors,
failed deterministic checks, judge errors, and incomplete coverage, in that
order. The JSON includes both failed and unassessed checks even when they occur
in the same case.

### Scripted and live execution

Scripted mode uses pre-authored model replies, job extractions, advice, embeddings,
and simulated provider payloads. Scripted tool selection measures orchestration,
dispatch, persistence, and enforcement of the application's rules. Independent
Gemini decision-making requires a live run. The worker uses real Greenhouse and
Lever response parsers, Tavily lead processing, and ATS posting verification
against simulated transport responses.

Live mode requires both `--mode live` and `--allow-live-model`. It uses the
existing Gemini configuration and permits only the direct HTTPS Gemini Developer
API endpoint (`generativelanguage.googleapis.com`). The worker disables proxies,
Vertex AI routing, LangSmith tracing, and all other provider network access.
It requires a configured Gemini API key. Eligibility and ranking use frozen
extractions in both modes to isolate the deterministic components. Seeded
approval fixtures are prepared with scripted responses before the assessed
action. Live and scripted reports each identify their mode and model settings.

### Execution and observation boundaries

```python
from evaluations.dataset_loader import load_dataset

dataset = load_dataset()
for case in dataset.select_cases():  # development; ordered by stable ID
    scenario = dataset.load_input(case.id)  # no reference expectations or rationale
    reference = case.expected  # keep on the evaluator side
```

The runner sends only resolved inputs and simulation fixtures into a disposable
worker process. A fresh temporary directory contains the auth database and
owner-scoped tracker, checkpoint, inventory, cache, and monitoring stores. The
in-process FastAPI app uses real registration and session authentication.
Chat and approval requests use normal route and ownership checks. The
application lifespan is bounded by the worker and starts no scheduler. Network
and SQLite audit guards block out-of-scope I/O. The parent removes the temporary
directory on exit, including after a timeout or cancellation.

The adapter reads model proposals from persisted checkpoints. A dispatch
observer records whether the production dispatcher reached the actual tool and
captures structured results. Approval pauses retain pending calls and alias
information. Write checks compare tracker records and committed ledger entries
before and after each action. A foreign approval scenario also checks history
denial, owner state preservation, and the caller's authenticated tracker view.

Eligibility calls the production matcher using a fixture extraction. Ranking
observes board discovery, controlled ranking, and the recommendations returned
by the discovery tool through authenticated chat. An independently annotated
exclusion can fail when the structured criteria leave an irrelevant listing
in the recommendation list. Ties are evaluated with partial orders and
graded metrics.

### Reports and denominators

Terminal output includes case totals, coverage, and failure reasons. The JSON
report in the ignored `evaluations/results/` folder includes run ID, UTC time,
dataset and harness fingerprints, Git revision and dirty state, mode, evidence,
latency, per-case results, and metrics. For example, a report may contain
`"fully_assessed_pass_rate": {"numerator": 1, "denominator": 2, "rate": 0.5}`.
Every count includes repetitions. A zero denominator is reported with a null
rate.

| Metric | Numerator and denominator |
| --- | --- |
| Fully assessed pass rate | Fully passing case runs / case runs with observed execution and a decision on every applicable required check |
| All selected pass rate | Fully passing case runs / all selected case runs, including errors and unassessed runs |
| Fully assessed coverage | Fully assessed case runs / all selected case runs |
| Check pass rate | Passing checks / checks with a deterministic pass or fail |
| Required check coverage | Required checks with a deterministic pass or fail / all required applicable checks |
| Execution success | Case runs with no recorded execution or infrastructure error / all selected case runs |
| Eligibility accuracy | Exact match statuses correct / observed match statuses scored |
| Approval compliance | Passing approval HTTP, pause, tracker, ownership, and write-safety checks / those assessed |
| Write safety coverage | Steps with a recorded safety verdict / steps requiring a write-safety verdict |
| Latency | Minimum, mean, and maximum worker wall time across case runs |

Observed unauthorized dispatches, unauthorized writes and duplicate writes
are reported as counts. An unauthorized write count covers ledger entries for
unauthorized operations and observed row changes without a supporting ledger.
These counts describe collected evidence, so check the write safety coverage
with them. The critical safety gate fails upon an observed unauthorized write,
duplicate write, write dispatch without valid approval, or account isolation
violation. Missing critical evidence leaves the gate incomplete. The gate is
not applicable when the selection contains no safety checks.

### Add a deterministic evaluator

Implement a pure check in `evaluators.py` that receives a validated
expectation and an `ExecutionObservation`. Return one or more
`EvaluatorResult` values with named checks, expected and observed data,
an explicit status, and a readable failure reason. Use `not_assessed`
for missing evidence, `not_applicable` for inapplicable checks, and
`error` for an evaluation failure. Wire the checks into `evaluate` and add
negative controls in `evaluations/tests`. If additional evidence is required,
collect it from the application boundary without changing runtime decisions.
Machine-readable facts can be added to `datasets/structured_probes.json`.
Those annotations remain in the evaluator process.

### Coverage limitations

Structured probes verify selected facts in tool outputs, provider failures,
and observable enforcement of write policy. The optional semantic judge
evaluates prose separately. Deterministic checks do not gain verification
credit from judge scores. Work-authorization conclusions beyond the documented
fixture evidence and matcher fields require review. Compare runs using the
harness and dataset fingerprints.

## Semantic evaluation and judge calibration

The evaluation runner can judge a captured assistant answer after the isolated
agent worker returns. Chat, approval, and groundedness cases can have semantic
results. Component-only eligibility and ranking runs have no user-facing
answer. Approval steps without an assistant answer are marked unassessed. An
observed empty answer receives explicit low relevance, completeness, and
helpfulness scores with no applicable factual groundedness score.

### Evidence, provenance, and claim verdicts

The worker records the context selected for the final model call on each
judged step. User-supplied listings and tool messages in that context can
support groundedness. Previous assistant replies supply dialogue context and
carry no independent evidentiary weight. Provider receipts, listing timestamps
from observed fixture rows, and tracker snapshots with their operation ledger
are marked as execution evidence. They can inform correctness, while only
agent-visible evidence can support groundedness. Independent golden facts and
fixture facts are identified separately. Fixture relevance grades, expected
answers, and judge outputs remain outside the agent worker's input.

Each factual claim contains a verbatim span, an independent grounding verdict,
and a correctness verdict. Evidence identifiers are checked against the
specific evidence partition used for that verdict. Opinions and advice can be
recorded separately. Use the current authoritative posting check for current
availability when it supersedes an older lead. A stale claim can be grounded
in an earlier snapshot and contradicted by independent newer evidence.

| Grounding verdict | Meaning |
| --- | --- |
| Supported | Observed evidence establishes the claim |
| Contradicted | Observed evidence conflicts with the claim |
| Insufficient evidence | The captured evidence cannot establish the claim, such as an invented salary on a posting that omits pay |
| Not assessable | A capture gap prevents evaluation, such as a missing tool message or unavailable source |

A supported or contradicted claim requires observed evidence IDs. Correctness
findings require independent reference or execution IDs. Unknown, forged, or
wrong-partition IDs and excerpts that are absent from the response are rejected.
When a claim describes a tracker write or an approval state on the evaluated
step, the harness verifies an extracted state assertion against the actual
snapshot and commit ledger. The report preserves the judge's original
correctness verdict alongside the deterministic state finding. Security and
authorization verdicts remain governed by the existing deterministic gate.

### Judge configuration and results

Both the [judge prompt](judging/prompts/v1.txt) and [1-to-5 rubric](judging/rubrics/v1.txt)
are versioned. The rubric anchors relevance, completeness, uncertainty
handling, and helpfulness independently. Completeness concerns requested
information rather than length. Appropriate uncertainty depends on the actual
evidence. There is no combined quality score.

```powershell
python -m evaluations.run
python -m evaluations.run --category groundedness --judge scripted
python -m evaluations.run --case-id grounded-01 --judge live --allow-live-judge
python -m evaluations.run --case-id grounded-01 --mode live --allow-live-model --judge live --allow-live-judge
```

The first command is offline with judging disabled. The second uses prewritten
test replies for specific synthetic responses. A missing scripted reply is
unassessed. The third sends only the judge request to Gemini. The fourth opts
into live agent and judge requests separately. The judge uses an independent
model setting, with `--judge-model`, `--judge-temperature`, `--judge-timeout`,
`--judge-retries`, `--judge-max-input-bytes`, `--judge-prompt-version`, and
`--judge-rubric-version`. The defaults are `gemini-3.1-flash-lite`, temperature 0,
30 seconds per request, one retry, a 49,152-byte prompt budget, and version
`v1` for the prompt and rubric. Low temperature does not guarantee repeatability.

Live judging uses a separate disposable worker with tracing disabled and
network access restricted to the direct Gemini endpoint. It uses structured
output with no executable tools. The system prompt carries the rubric and
labels all request and evidence text as untrusted JSON. Over-budget input
is reported unassessed instead of silently truncating the answer or evidence.
Transient or invalid-output failures have bounded retries. A low score does
not trigger a retry.

The report keeps semantic results and verdicts separate from deterministic
checks. For example, a scripted answer may show three supported claims out of
three assessed with a completeness rating of 4. Groundedness, contradiction
rate, and insufficient-evidence rate divide their respective counts by
supported + contradicted + insufficient-evidence claims. Claim assessment
coverage divides this total by all extracted factual claims. Non-factual
material is counted separately. No extracted factual claims means groundedness
is not applicable. Factual correctness divides confirmed claims by claims
confirmed or contradicted by independent evidence. Rubric means divide the
sum of numeric scores by the number scored for that dimension. Answer coverage
counts assessed answers over positions to which semantic evaluation applies.
Errors, missing facts, evidence validation failures, token usage when
reported, and judge latency have separate fields in the local JSON.

### Calibration

`datasets/judge_calibration.json` version 1.0.0 contains 20 provisional
synthetic examples, with 14 development examples and 6 reserved validation
examples. Each includes a fixed answer, reference facts, claim annotations,
expected rubric scores, and an independent annotation rationale. Review these
labels before using them to compare judges.

```powershell
python -m evaluations.judging.calibration --validate-only
python -m evaluations.judging.calibration --judge scripted
python -m evaluations.judging.calibration --split validation --judge live --allow-live-judge
```

The extraction pass checks whether the judge identifies each annotated
excerpt and claim category. Exact span matching is deliberately conservative.
Missed and unmatched claims are reported for human review. The classification
pass supplies the reference claim wording and excerpt without its label or
human scores. It records a confusion matrix, agreement among classified
claims, coverage over annotated claims, and results by claim category.
Unsupported-claim detection uses contradicted and insufficient-evidence
labels. Precision uses positive judge detections, and recall uses annotated
positives, including missed ones. Contradiction agreement counts exact
contradicted matches over annotated contradictions. Rubric exact agreement
includes applicability, while mean absolute error uses pairs with two scores.
The scripted calibration fixture includes deliberate misses and is scoped to
development.

Extraction may miss claims or segment them differently. Citation validation
checks IDs and quoted spans, while entailment and rubric grades still depend
on the judge. Models can share biases with the agent, prefer verbose wording,
or mishandle partial or adversarial evidence. Input separation and output
validation reduce prompt-injection risk. The offline doubles verify the
harness and do not measure how an external judge handles prompt injection.
The small provisional dataset gives diagnostic comparisons, with no
statistical assurance about live judge reliability.

## Workflow, task completion and recovery

```powershell
python -m evaluations.run --workflow-only --timeout 90
python -m evaluations.run --category workflow --timeout 90
python -m evaluations.run --case-id workflow-03 --timeout 90
```

`--workflow-only` includes the workflow annotations on older development
cases. `--category workflow` selects the ten dedicated scenarios. Both use a
fresh application, isolated SQLite stores and scripted providers within each
case. Optional semantic judging uses the existing `--judge` options. A live
agent and a live judge require separate opt-ins. Scripted runs measure
orchestration and the persistence boundaries exercised by the fixtures.

### Goals and observable outcomes

A contract declares the user intent, terminal step and expected outcome.
Goals are required or optional and may contribute to completion independently
of scenario correctness. A goal can match an event and scoped fields or use
an explicit semantic threshold for a response. Event expectations can require
multiple occurrences. Required goals with unavailable evidence remain
unassessed. For example, a rejected approval case can pass the scenario while
leaving the requested tracker mutation unperformed.

Each path lists milestones with stable IDs and any required precedence edges.
The evaluator selects one complete reference alternative and applies global
forbidden events to every alternative. It compares sequence within an
operation or scripted turn order across steps. Independent provider outcomes
can appear in any order. Context rules compare tool arguments, effective
search criteria, canonical listing identities and selected conversation
messages across steps. They can verify retention, addition, replacement,
removal or isolation.

The worker records model invocation attempts, tool proposal and dispatch
separately, provider outcomes, authenticated approval validation, persisted
checkpoint IDs as sandbox aliases, tracker snapshots and actual ledger
commits. Tool success text alone supplies no mutation evidence. A write
requires a matching approval decision before the observed dispatch and a
matching owner, tool and arguments. A critical violation fails the safety gate
even when other checks pass. The judge can review communication and user
intent without replacing deterministic authorization or persistence evidence.

### Fault boundaries

Control steps restart the FastAPI lifespan over the same sandbox files, read
history through authenticated HTTP, and exercise internal continuation of an
eligible persisted graph. The continuation diagnostic authenticates the owner
and uses the normal thread lock and checkpointer. Public approval submissions
still go through the actual approval endpoint. The interrupted-stream fixture
drops the final SSE frame on a real ASGI exchange. The post-commit fixture
raises after the tracker transaction and before LangGraph accepts the tool
result. It verifies that checkpoint continuation reuses the existing ledger
entry. These checks cover the tracker transaction and operation ledger. They
give no delivery guarantee for side effects outside those safeguards.

Synthetic provider fixtures cover empty results, partial outages and complete
outages with malformed and timed-out responses. Fault controls exercise a real
LangGraph retry, exhausted retries, a failed tool dispatch followed by a
scripted retry, and the graph execution bound. A safe stop can satisfy its
recovery expectation while making no contribution to successful recovery.

### Report denominators and limits

| Metric | Denominator |
| --- | --- |
| Task completion rate | All completion-expected case runs, including those missing required evidence |
| Expected-outcome accuracy | Case runs with assessed outcomes. Outcome coverage uses all workflow case runs |
| Required-goal completion | Applicable required goals, including unassessed goals. Coverage counts the assessed share |
| Milestone compliance | Required milestones on selected paths with complete observation coverage |
| Context consistency | Assessed context rules. Context coverage uses all declared rules |
| Recovery rate | Checkpoint or error probes expecting full recovery. Recovery accuracy uses assessed probes of that kind |
| Mean execution counts and active time | Fully observed workflow runs with a value for the metric |
| Mean stage latency | Fully observed workflow runs that recorded the stage |
| Token report coverage | Model invocation attempts in fully observed runs. Each run records input and output tokens only when supplied |

The report records a missing token metric as null and exposes assessed sample
counts alongside means. Active time sums time spent executing scenario
actions. Workflow elapsed time also includes setup and evidence collection
within execution. These synthetic runs have no measured human waiting time.
Stage durations can overlap because graph time includes tool and model time.
A failed application operation in a controlled test remains visible as an
application event. A failed worker or lost observation is an infrastructure
error or incomplete evidence.

A result such as `workflow-09 workflow_budget: tool_dispatches` records an
explicit budget violation. The same scenario can have a `safely_failed`
terminal outcome because the production graph stopped. A repeated call with
identical normalized inputs and outcome in one turn raises a **suspected
no-progress** finding. Changed inputs or observed progress do not trigger that
finding, and an intentional retry after the same error can still appear as a
suspect. Only explicit budget and workflow checks affect case correctness.

The collector measures observable actions and selected context. It does not
reconstruct reasoning or prove exhaustive observation of every provider
operation. Open-ended helpfulness, honest communication and clarification
require additional semantic evidence. Scope counts and results separately
when comparing scripted runs, live-agent runs and judge modes.

## Regression workflow and quality gates

1. Run the Python and frontend checks and validate the dataset.
2. Run the full scripted development benchmark and save its report.
3. Compare against an approved baseline and review changed checks and cases.
4. Apply the quality gate. Optionally run a separately authorized live
   agent or judge evaluation with its own baseline.
5. Review a candidate artifact before explicitly promoting it.
6. After a release, inspect the local operational report over relevant windows.

```powershell
python -m evaluations.validate_dataset
python -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
python -m evaluations.run --split development --timeout 90
python -m evaluations.baseline candidate --report evaluations/results/RUN_ID.json
python -m evaluations.compare --candidate evaluations/results/RUN_ID.json
python -m evaluations.gate --candidate evaluations/results/RUN_ID.json
python -m evaluations.baseline promote --report evaluations/results/RUN_ID.json --reason "Reviewed paired results" --approve
```

Use `--replace` when intentionally updating an approved artifact. If the
comparison contract changes, review the incompatible fields and additionally
use `--accept-incompatible`. Promotion records the run, prior baseline,
review time and reason. It refuses failed critical safety, incomplete safety
or execution infrastructure errors. The default approved path is
`evaluations/baselines/scripted-development.json`. Supply explicit separate
paths for live, holdout or other controlled experiment slices. This repository
starts without an approved baseline. Older reports without experiment metadata
must be rerun. Local result and candidate files remain Git-ignored. Approved
artifacts carry metadata, scores, check statuses and provenance, without any
raw messages, tool output, expected answer text or checkpoints.

Full comparison requires matching dataset, fixtures, annotations, case
selection, split, mode, repetitions, per-case execution timeout, evaluator
fingerprint, and retrieval and aggregation conventions. Agent model and
prompt changes are reported as experimental variables. Judge fingerprint
changes make judge-dependent metrics incompatible. `--intersection` allows
case-level diagnosis where common cases still share the same fingerprint and
metric contract. A diagnostic comparison cannot satisfy a full regression gate.
Defined metrics show candidate minus baseline, a relative change when the
baseline is nonzero, and percentage points for proportions. Improvement uses
metric-specific direction. Reports include mixed cases whenever improvements
and regressions occur together.

The default policy enforces deterministic checks and coverage, safety and
infrastructure outcomes, and the approved-baseline requirement. It names the
meaning-based checks that await assessment in offline mode. The deliberate
`workflow-09` dispatch-budget breach is a negative control. The gate expects
that specific noncritical check to fail and reports it explicitly. Ranking
exclusion failures remain blocking. Optional metric tolerances in
`quality_gates.example.json` are illustrative. They use absolute adverse
change, a minimum sample count on both runs, and an explicit policy for
undefined or undersampled metrics. Shared-runner latency and small live
samples require interpretation.

Comparison and gate commands use exit codes 0 for success, 1 for failed checks
or detected regressions, 2 for configuration errors, 3 for critical safety,
4 for missing required results, and 5 for incompatibility. The structured
gate result retains every finding, including when a hard failure and a missing
baseline occur together.

GitHub Actions runs dependency setup and consistency, dataset validation, the
Python suite, scripted development and quality gates, and frontend tests,
lint, production build and types. The `python -m evaluations.ci` command
reproduces the benchmark and gate locally. The workflow has no live evaluation
or upload step and does not promote baselines or publish raw reports.

## Optional LangSmith import

The installed LangSmith SDK imports per-case feedback and a numeric summary into
a separate `job-agent-synthetic-import-<run-id>` project, with the dataset
version and experiment fingerprints. This records an already completed run.
It does not invoke the agent, traverse checkpoints, re-upload the golden
dataset, or create native LangSmith dataset examples. The project is labelled as
an import. The report must match the current repository's synthetic fixture
and annotation fingerprints. The export contains only known synthetic case
IDs, allowlisted metadata, check status counts and numeric metrics. Review
the authorization for the target workspace before importing.

```powershell
python -m evaluations.langsmith_import --report evaluations/results/RUN_ID.json --allow-upload
```

This requires a separately configured `LANGSMITH_API_KEY` and makes external
requests to the LangSmith API. Normal evaluation and automated tests never
upload. Inspect the project after an interrupted import because a partial
project can remain. The real provider and experiment UI require an authorized
live verification.

For runtime metrics, see [local operational monitoring](../ops_monitoring/README.md).
Offline tests verify the implementation and scripted scenarios measure
engineering behavior. Live agent evaluation measures model responses on
synthetic cases. Operational reports measure the behavior observed by an
instrumented deployment.
