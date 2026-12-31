"""Per-turn safeguards for requests to discover jobs against the saved profile."""

from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar
import re

from job_filters import contains_keyword


DISCOVERY_TOOL = "search_job_opportunities"
GENERIC_WEB_TOOL = "search_web_job_leads"
active_search = ContextVar("personalized_search", default=None)
ROLE_GROUPS = (
    (r"\b(?:software develop(?:ment|ers?)|software engineer(?:ing|s)?)\b",
     ("Software Developer", "Software Engineer", "Software Development", "Software Engineering")),
    (r"\b(?:ai engineer(?:ing|s)?|artificial intelligence engineer(?:ing|s)?)\b",
     ("AI Engineer", "AI Engineering", "Artificial Intelligence Engineer")),
    (r"\bdata scien(?:tists?|ce)\b", ("Data Scientist", "Data Science")),
    (r"\b(?:geospatial analys(?:is|ts?)|gis analys(?:is|ts?))\b",
     ("Geospatial Analyst", "Geospatial Data Analyst", "GIS Analyst", "GIS Data Analyst")),
)


def _positive_values(text, choices):
    """Read explicit positive constraints, leaving unsupported phrasing to the model."""
    values = []
    for label, pattern in choices:
        for match in re.finditer(pattern, text):
            if not re.search(r"\b(?:not|no|exclude|excluding|avoid|remove)\s+$", text[:match.start()]):
                values.append(label)
                break
    return tuple(values)


@dataclass(frozen=True)
class PersonalizedSearch:
    roles: tuple[tuple[str, ...], ...]
    work_modes: tuple[str, ...]
    employment_types: tuple[str, ...]
    eligibility_requested: bool
    constrain_role_scope: bool

    def tool_arguments(self, supplied, *, allow_web, from_generic=False):
        arguments = {} if from_generic else dict(supplied)
        roles = arguments.get("role_keywords")
        if roles is None or isinstance(roles, list) and all(isinstance(role, str) for role in roles):
            roles = list(roles or ())
            if self.constrain_role_scope:
                roles = [role for role in roles if any(
                    contains_keyword(role, synonym) for group in self.roles for synonym in group
                )]
            for group in self.roles:
                if self.constrain_role_scope or not any(contains_keyword(role, synonym) for role in roles for synonym in group):
                    roles.extend(synonym for synonym in group if synonym.casefold() not in {role.casefold() for role in roles})
            if roles:
                arguments["role_keywords"] = roles
        for key, values in (("work_modes", self.work_modes), ("employment_types", self.employment_types)):
            if values:
                arguments[key] = list(values)

        # Keep profile facts inside the matching pipeline. An approved web query
        # for this path is assembled only from known public role and filter terms.
        wants_web = from_generic or arguments.pop("web_query", None)
        if wants_web and allow_web and self.roles:
            arguments["web_query"] = " ".join(
                (*self.work_modes, " ".join(group[0] for group in self.roles), *self.employment_types, "jobs")
            )
        return arguments


def identify_personalized_search(query: str) -> PersonalizedSearch | None:
    text = query.casefold()
    action = re.search(r"\b(?:find|search|show|recommend|list|looking for|look for|suggest|discover|rank)\b", text)
    if action is None and not re.match(r"(?:any|which|best|remote|hybrid|onsite|on-site)\b", text):
        return None
    if not re.search(r"\b(?:jobs?|internships?|roles?|openings?|positions?|opportunit(?:y|ies)|work|listings)\b", text):
        return None
    if re.search(r"\b(?:tracked applications?|application tracker|application (?:id|number|#))\b", text):
        return None
    eligibility = bool(re.search(
        r"\b(?:eligib\w*|i (?:do not |don't )?qualify|qualifications? i meet|can reasonably apply)\b", text,
    ))
    if not eligibility and not re.search(
        r"\b(?:for me|my (?:(?:saved|uploaded) )?(?:profile|r[eé]sum[eé]|background|skills|qualifications))\b", text,
    ):
        return None
    search_text = text[action.start():] if action else text
    criteria = re.split(r"[.!?]|,\s*(?=identify|rank|remove|exclude|compare|explain|tell)", search_text, maxsplit=1)[0]
    roles = tuple(group for pattern, group in ROLE_GROUPS if re.search(pattern, criteria))
    work_modes = _positive_values(criteria, (
        ("Remote", r"\b(?:remote|work from home)\b"), ("Onsite", r"\bon[- ]?site\b"), ("Hybrid", r"\bhybrid\b"),
    ))
    employment = _positive_values(criteria, (
        ("Internship", r"\bintern(?:s|ships?|roles?)?\b"), ("Full-time", r"\bfull[- ]time\b"),
        ("Part-time", r"\bpart[- ]time\b"), ("Contract", r"\bcontracts?\b"),
    ))
    fragments = re.split(r",|\band\b|\bor\b", criteria)
    constrain = bool(roles) and all(
        any(re.search(pattern, fragment) for pattern, _ in ROLE_GROUPS) for fragment in fragments
    )
    return PersonalizedSearch(roles, work_modes, employment, eligibility, constrain)


@contextmanager
def discovery_context(search):
    token = active_search.set(search)
    try:
        yield
    finally:
        active_search.reset(token)


def fallback_discovery_answer(payload):
    """Render the actual tool result when the model ends a search without using a tool."""
    if not payload["success"]:
        return payload["error"]
    data = payload["data"]
    sections = []
    for label, jobs in (("Ranked recommendations", data["jobs"]), ("Needs verification", data["needs_verification"])):
        if jobs:
            rows = []
            for job in jobs:
                title = " ".join(job["title"].split())
                company = " ".join(job["company"].split())
                unknown = [check["criterion"] for check in job["eligibility_checks"] if check["status"] == "Unknown"]
                if "work_mode_unknown" in job.get("verification_reasons", ()):
                    unknown.append("Work mode")
                if "employment_type_unknown" in job.get("verification_reasons", ()):
                    unknown.append("Employment type")
                details = f" Verify: {', '.join(unknown)}." if unknown else ""
                rows.append(f"- {title} at {company} — {job['eligibility_status']}.{details} {job['application_link']}")
            sections.append(f"**{label}**\n\n" + "\n".join(rows))
    if not data["jobs"]:
        sections.insert(0, "No verified posting met the available checks and search criteria well enough to recommend.")
    elif data["best_match"]:
        best = data["best_match"]
        sections.insert(0, f"Best match from the checked listings: {best['title']} at {best['company']}.")
    if data["failed_sources"] or data["failed_analysis_count"] or data["web_verification"]["search_error"]:
        sections.append("Some sources or listings could not be checked, so the search is incomplete.")
    return "\n\n".join(sections)
