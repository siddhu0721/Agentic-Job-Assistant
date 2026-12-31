import json
from functools import lru_cache

from schemas import MatchAdvice, HybridMatchResult
from matcher import match_candidate, get_candidate_skills
from semantic_matcher import find_semantic_matches
from prompts import match_advice_prompt


@lru_cache(maxsize=1)
def get_advice_chain():

    from llm import get_model

    return match_advice_prompt | get_model().with_structured_output(
        MatchAdvice,
        method="json_schema"
    )


def hybrid_match(candidate, job, embeddings=None, advice_chain=None, include_advice=True) -> HybridMatchResult:

    exact = match_candidate(candidate, job)

    missing = (
        exact.missing_required_skills
        + exact.missing_preferred_skills
    )

    available = get_candidate_skills(candidate)

    semantic = find_semantic_matches(
        missing,
        available,
        embeddings=embeddings
    )

    advice = None

    if include_advice:

        if advice_chain is None:
            advice_chain = get_advice_chain()

        response = advice_chain.invoke({
            "candidate": candidate.model_dump_json(),
            "job": job.model_dump_json(),
            "exact_match": exact.model_dump_json(),
            "semantic_matches": json.dumps([
                s.model_dump() for s in semantic
            ])
        })

        advice = MatchAdvice.model_validate(response)

    return HybridMatchResult(
        exact_match=exact,
        semantic_matches=semantic,
        advice=advice
    )
