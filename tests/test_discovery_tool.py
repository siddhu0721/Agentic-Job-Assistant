from discovery_tool import (
    check_filter,
    create_discovery_tool
)


def test_matching_filter():

    assert check_filter(
        "Remote", ["Remote"]
    ) == "match"


def test_mismatching_filter():

    assert check_filter(
        "Onsite", ["Remote"]
    ) == "mismatch"


def test_unknown_filter():

    assert check_filter(
        None, ["Remote"]
    ) == "unknown"


def test_hidden_profile_path():

    discovery_tool = create_discovery_tool(
        "data/demo_profile.json"
    )

    schema = discovery_tool.args_schema.model_json_schema()

    assert "profile_path" not in schema["properties"]