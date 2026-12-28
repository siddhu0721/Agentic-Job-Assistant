from langchain_core.messages import HumanMessage

from langchain_core.messages.utils import (
    count_tokens_approximately
)


def select_context(
    messages,
    max_tokens=8000
):

    starts = [
        i
        for i, msg in enumerate(messages)
        if isinstance(msg, HumanMessage)
    ]

    if not starts:
        return list(messages)

    selected = list(messages[starts[-1]:])

    if count_tokens_approximately(selected) > max_tokens:
        raise ValueError("Current turn exceeds context budget")

    for i in range(len(starts) - 2, -1, -1):

        turn = list(
            messages[starts[i]:starts[i + 1]]
        )

        candidate = turn + selected

        if count_tokens_approximately(candidate) > max_tokens:
            break

        selected = candidate

    return selected