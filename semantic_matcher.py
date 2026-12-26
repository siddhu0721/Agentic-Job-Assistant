from functools import lru_cache
from dotenv import load_dotenv
from math import sqrt

from langchain_google_genai import GoogleGenerativeAIEmbeddings

from schemas import SemanticMatch
from matcher import normalize_skill

@lru_cache(maxsize=1)
def get_embedding_model():

    load_dotenv()

    return GoogleGenerativeAIEmbeddings(
        model="models/gemini-embedding-001",
        task_type="SEMANTIC_SIMILARITY"
    )


def cosine_similarity(a: list[float], b: list[float]) -> float:

    if len(a) != len(b):
        raise ValueError("Vector dimensions must match")

    dot = sum(x * y for x, y in zip(a, b))

    na = sqrt(sum(x * x for x in a))
    nb = sqrt(sum(y * y for y in b))

    if na == 0 or nb == 0:
        return 0.0

    return max(-1.0, min(1.0, dot / (na * nb)))


def find_semantic_matches(missing_skills: list[str], available_skills: set[str], embeddings=None, top_k: int = 2) -> list[SemanticMatch]:

    missing = {
        normalize_skill(s): s
        for s in missing_skills
        if s.strip()
    }

    required = list(missing.keys())
    available = sorted(available_skills)

    if not required or not available or top_k <= 0:
        return []

    if embeddings is None:
        embeddings = get_embedding_model()

    vectors = embeddings.embed_documents(
        required + available
    )

    if len(vectors) != len(required) + len(available):
        raise ValueError("Unexpected number of embeddings")

    req_vectors = vectors[:len(required)]
    avail_vectors = vectors[len(required):]

    result = []

    for i, skill in enumerate(required):

        matches = []

        for j, candidate_skill in enumerate(available):

            score = cosine_similarity(
                req_vectors[i],
                avail_vectors[j]
            )

            matches.append((candidate_skill, score))

        matches.sort(key=lambda x: x[1], reverse=True)

        for related, score in matches[:top_k]:

            result.append(
                SemanticMatch(
                    required_skill=missing[skill],
                    related_skill=related,
                    similarity=round(score, 4)
                )
            )

    return result