from typing import Annotated

from fastapi import Depends

from schemas import UserPublic

from api.auth_routes import get_current_user

from user_storage import (
    UserStorage,
    get_storage_for_user,
)


def get_current_user_storage(
    current_user: UserPublic = Depends(get_current_user)
) -> UserStorage:

    return get_storage_for_user(
        current_user.id
    )


UserStorageDep = Annotated[
    UserStorage,
    Depends(get_current_user_storage)
]