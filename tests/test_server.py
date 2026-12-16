"""MCP protocol and fully mocked tool round-trip tests."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from mcp import Client
from mcp.types import LATEST_PROTOCOL_VERSION

from docketwise_mcp.client import DocketWiseClient
from docketwise_mcp.config import Settings
from docketwise_mcp.server import READ, create_server

API_BASE = "https://app.docketwise.com/api/v1/"
EXPECTED_TOOLS = {
    "list_contacts",
    "get_contact",
    "list_matters",
    "get_matter",
    "list_matter_receipts",
    "list_documents",
    "get_document_download_url",
    "list_invoices",
    "list_invoice_charges",
    "list_matter_types",
    "list_matter_statuses",
    "list_users",
    "experimental_create_contact",
    "create_note",
}


def make_server():
    client = DocketWiseClient(Settings(access_token="offline-tool-test-token"))
    return create_server(client)


@pytest.mark.anyio
async def test_server_negotiates_required_2026_07_28_protocol_revision() -> None:
    assert LATEST_PROTOCOL_VERSION == "2026-07-28"
    async with Client(make_server()) as mcp_client:
        assert str(mcp_client.protocol_version) == "2026-07-28"


@pytest.mark.anyio
async def test_tool_inventory_has_plain_descriptions_and_described_parameters() -> None:
    async with Client(make_server()) as mcp_client:
        listing = await mcp_client.list_tools()

    assert {tool.name for tool in listing.tools} == EXPECTED_TOOLS
    for tool in listing.tools:
        assert tool.description
        assert "\n" not in tool.description
        for parameter in tool.input_schema.get("properties", {}).values():
            assert parameter.get("description"), f"{tool.name} has an undescribed parameter"


READ_TOOL_CASES = [
    (
        "list_contacts",
        {"contact_type": "Person", "filter": "all", "page": 1, "limit": 200},
        "contacts",
        {"type": "Person", "filter": "all", "page": 1},
        [{"id": 1}],
        "items",
    ),
    ("get_contact", {"contact_id": 7}, "contacts/7", None, {"id": 7}, "contact"),
    ("list_matters", {"page": 1, "limit": 200}, "matters", {"page": 1}, [{"id": 2}], "items"),
    ("get_matter", {"matter_id": 2}, "matters/2", None, {"id": 2}, "matter"),
    (
        "list_matter_receipts",
        {"matter_id": 2, "limit": 200},
        "matters/2/receipts",
        None,
        [{"id": 3}],
        "items",
    ),
    (
        "list_documents",
        {"search": "visa", "page": 1, "limit": 200},
        "documents",
        {"search": "visa", "page": 1},
        [{"id": 4}],
        "items",
    ),
    (
        "get_document_download_url",
        {"document_id": 4},
        "documents/4/download",
        None,
        {"url": "https://download.example.test/one-hour"},
        "download",
    ),
    ("list_invoices", {"page": 1, "limit": 200}, "invoices", {"page": 1}, [{"id": 5}], "items"),
    (
        "list_invoice_charges",
        {"invoice_id": 5, "page": 1, "limit": 200},
        "invoices/5/charges",
        {"page": 1},
        [{"id": 6}],
        "items",
    ),
    (
        "list_matter_types",
        {"page": 1, "limit": 200},
        "matter_types",
        {"page": 1},
        [{"id": 8}],
        "items",
    ),
    (
        "list_matter_statuses",
        {"page": 1, "limit": 200},
        "matter_statuses",
        {"page": 1},
        [{"id": 9}],
        "items",
    ),
    ("list_users", {"page": 1, "limit": 200}, "users", {"page": 1}, [{"id": 10}], "items"),
]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool_name", "arguments", "path", "params", "payload", "result_key"),
    READ_TOOL_CASES,
)
async def test_each_read_tool_makes_its_documented_round_trip(
    tool_name: str,
    arguments: dict[str, Any],
    path: str,
    params: dict[str, Any] | None,
    payload: Any,
    result_key: str,
) -> None:
    with respx.mock(assert_all_called=True, assert_all_mocked=True) as router:
        route = (
            router.get(f"{API_BASE}{path}", params=params)
            if params
            else router.get(f"{API_BASE}{path}")
        )
        route.respond(200, json=payload)
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool(tool_name, arguments)

    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content[result_key] == payload


@pytest.mark.anyio
async def test_experimental_create_contact_posts_documented_wrapper() -> None:
    with respx.mock(assert_all_called=True, assert_all_mocked=True) as router:
        route = router.post(f"{API_BASE}contacts").respond(201, json={"id": 11})
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool(
                "experimental_create_contact",
                {
                    "contact_type": "Person",
                    "confirm": True,
                    "first_name": "Example",
                    "last_name": "Person",
                    "lead": True,
                    "addresses": [{"city": "London", "physical": True}],
                    "phone_numbers": [{"number": "+44 20 0000 0000", "daytime": True}],
                },
            )

    assert result.is_error is False
    assert result.structured_content == {"contact": {"id": 11}}
    request_body = route.calls[0].request.content
    assert httpx.Response(200, content=request_body).json() == {
        "contact": {
            "first_name": "Example",
            "last_name": "Person",
            "type": "Person",
            "lead": True,
            "addresses_attributes": [{"data": {"city": "London", "physical": True}}],
            "phone_numbers_attributes": [{"data": {"number": "+44 20 0000 0000", "daytime": True}}],
        }
    }


@pytest.mark.anyio
async def test_create_note_posts_flat_documented_body() -> None:
    response_payload = {"id": 12, "title": "Called client"}
    with respx.mock(assert_all_called=True, assert_all_mocked=True) as router:
        route = router.post(f"{API_BASE}notes").respond(201, json=response_payload)
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool(
                "create_note",
                {
                    "matter_id": 2,
                    "title": "Called client",
                    "content": "Left a voicemail.",
                    "confirm": True,
                },
            )

    assert result.is_error is False
    assert result.structured_content == {"note": response_payload}
    assert httpx.Response(200, content=route.calls[0].request.content).json() == {
        "matter_id": 2,
        "title": "Called client",
        "content": "Left a voicemail.",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("confirmation", [{}, {"confirm": False}])
@pytest.mark.parametrize(
    ("tool_name", "arguments", "target"),
    [
        (
            "experimental_create_contact",
            {"contact_type": "Person", "last_name": "Private"},
            "DocketWise contacts (Person)",
        ),
        ("create_note", {"client_id": 3, "title": "Call", "content": "Private"}, "client_id=3"),
    ],
)
async def test_write_preview_is_local_and_structured(
    monkeypatch, confirmation, tool_name, arguments, target
) -> None:
    monkeypatch.delenv("DOCKETWISE_ACCESS_TOKEN", raising=False)
    with respx.mock(assert_all_mocked=True) as router:
        async with Client(create_server()) as mcp_client:
            result = await mcp_client.call_tool(tool_name, arguments | confirmation)
        assert not router.calls.called

    assert not result.is_error
    preview = result.structured_content
    assert preview["status"] == "confirmation_required"
    assert preview["action"] == tool_name
    assert preview["target"] == target
    assert preview["effect"]
    assert preview["reversible"] is False
    assert preview["retry_with"] == {"confirm": True}
    assert "Private" not in result.content[0].text


@pytest.mark.anyio
@pytest.mark.parametrize("confirm", ["true", 1, "yes", "on", "false", 0, None, {}])
@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("experimental_create_contact", {"contact_type": "Person"}),
        ("create_note", {"matter_id": 2, "title": "Call", "content": "Private"}),
    ],
)
async def test_non_boolean_confirmation_is_rejected_before_http(
    tool_name, arguments, confirm
) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().respond(201, json={"id": 1})
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool(tool_name, arguments | {"confirm": confirm})
        assert not router.calls.called

    assert result.is_error
    assert result.content[0].text.startswith("VALIDATION_ERROR:")
    assert "confirm" in result.content[0].text


@pytest.mark.anyio
@pytest.mark.parametrize("confirmation", [{}, {"confirm": False}, {"confirm": True}])
async def test_create_note_requires_target_before_preview_or_write(confirmation) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().respond(201, json={"id": 1})
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool(
                "create_note", {"title": "Call", "content": "Private"} | confirmation
            )
        assert not router.calls.called

    assert result.is_error
    assert result.content[0].text.startswith("VALIDATION_ERROR:")
    assert "matter_id or client_id" in result.content[0].text


@pytest.mark.anyio
async def test_duplicate_prospect_guidance_requires_complete_coverage() -> None:
    async with Client(create_server()) as mcp_client:
        guide = await mcp_client.read_resource("docketwise://guide/workflows")

    section = guide.contents[0].text.partition("duplicate prospect check")[2].split("\n\n")[0]
    assert "never report no match on partial coverage" in section.lower()


@pytest.mark.anyio
async def test_tool_error_redacts_vendor_message_from_result_and_logs(caplog) -> None:
    with respx.mock(assert_all_called=True, assert_all_mocked=True) as router:
        router.get(f"{API_BASE}contacts/999").respond(
            404, json={"error": "Contact could not be found."}
        )
        async with Client(make_server()) as mcp_client:
            result = await mcp_client.call_tool("get_contact", {"contact_id": 999})

    assert result.is_error is True
    assert "Resource not found. Check the record ID and account access." in result.content[0].text
    assert "Contact could not be found." not in result.content[0].text
    assert "Contact could not be found." not in caplog.text


@pytest.mark.anyio
async def test_capabilities_reflect_registration_after_first_read() -> None:
    server = create_server()

    async def read_registry(client):
        response = await client.read_resource("docketwise://capabilities")
        return json.loads(response.contents[0].text)

    async with Client(server, cache=None) as client:
        before = await read_registry(client)

        @server.tool(annotations=READ)
        def get_example() -> str:
            """Return a synthetic record."""
            return "example"

        after = await read_registry(client)

    assert before["counts"] == {"R": 12, "W": 2, "D": 0, "U": 0, "prompts": 5, "resources": 4}
    assert after["counts"]["R"] == 13
    assert after["tools"].keys() - before["tools"].keys() == {"get_example"}
    assert after["tools"]["get_example"]["class"] == "R"


@pytest.mark.anyio
async def test_guidance_protects_firm_wide_documents(gold_adapter) -> None:
    async with gold_adapter({"package": "docketwise_mcp"}) as app:
        for name, sample in app.prompt_samples.items():
            prompt = await app.client.get_prompt(name, sample)
            body = prompt.messages[0].content.text
            assert "get_document_download_url" not in body
            assert "Never generate or share a public download link" in body
            if name == "matter_file_brief":
                assert "list_documents(" in body and "firm-wide" in body

        brief = await app.client.get_prompt("matter_file_brief", {"matter_id": "1001"})
        assert "list_documents" not in brief.messages[0].content.text
        terms = await app.client.read_resource("docketwise://reference/immigration-terms")
        assert "A-number" in terms.contents[0].text
        assert "RFE" in terms.contents[0].text
        assert not app.mutations
