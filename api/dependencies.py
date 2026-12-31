from typing import Annotated

from fastapi import Depends, Request

from schemas import UserPublic

from api.auth_routes import get_current_user

from user_storage import (
    UserStorage,
    get_storage_for_user,
)


def get_current_user_storage(
    request: Request,
    current_user: UserPublic = Depends(get_current_user)
) -> UserStorage:

    return get_storage_for_user(
        current_user.id,
        root=request.app.state.user_data_root
    )


UserStorageDep = Annotated[
    UserStorage,
    Depends(get_current_user_storage)
]
