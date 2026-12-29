from dataclasses import dataclass

from user_storage import (
    UserStorage,
    get_storage_for_user,
)


@dataclass(frozen=True)
class AgentContext:

    user_id: str


def get_context_storage(
    context: AgentContext | None
) -> UserStorage:

    if context is None:

        raise RuntimeError(
            "Authenticated agent context required"
        )

    return get_storage_for_user(
        context.user_id
    )