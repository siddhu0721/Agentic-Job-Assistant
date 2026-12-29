import pytest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.main import create_app

from api.agent_service import validate_approval

from api.schemas import (
    PendingApproval,
    PendingToolCall,
    ApprovalRequest
)


def test_empty_message(tmp_path):

    app = create_app(data_dir=tmp_path)

    with TestClient(app) as client:

        response = client.post(
            "/chat",
            json={"message": "   "}
        )

        assert response.status_code == 422


def test_stale_approval():

    pending = PendingApproval(
        interrupt_id="interrupt1",
        checkpoint_id="checkpoint1",
        calls=[
            PendingToolCall(
                id="call1",
                name="track_job",
                args={}
            )
        ]
    )

    request = ApprovalRequest(
        interrupt_id="interrupt1",
        checkpoint_id="old_checkpoint",
        decisions={"call1": True}
    )

    with pytest.raises(HTTPException) as exc:

        validate_approval(
            pending,
            request
        )

    assert exc.value.status_code == 409