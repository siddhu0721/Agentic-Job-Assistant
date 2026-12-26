import pytest

from semantic_matcher import (
    cosine_similarity,
    find_semantic_matches
)


def test_identical_vectors():

    assert cosine_similarity([1, 0], [1, 0]) == 1


def test_orthogonal_vectors():

    assert cosine_similarity([1, 0], [0, 1]) == 0


def test_invalid_dimensions():

    with pytest.raises(ValueError):
        cosine_similarity([1, 0], [1, 0, 0])


def test_empty_missing_skills():

    assert find_semantic_matches([], {"python"}) == []


class FakeEmbeddings:

    def embed_documents(self, texts):

        data = {
            "backend development": [1, 0],
            "fastapi": [0.9, 0.1],
            "photoshop": [0, 1]
        }

        return [data[t] for t in texts]


def test_semantic_matching():

    result = find_semantic_matches(
        ["Backend Development"],
        {"fastapi", "photoshop"},
        embeddings=FakeEmbeddings(),
        top_k=1
    )

    assert len(result) == 1
    assert result[0].related_skill == "fastapi"