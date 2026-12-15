"""Shared offline test configuration."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from mcp import Client

from docketwise_mcp.client import DocketWiseClient
from docketwise_mcp.config import Settings
from docketwise_mcp.resources import CAPPED, PAGED, TOOL_GROUPS
from docketwise_mcp.server import create_server


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on the stdlib asyncio backend only."""

    return "asyncio"


# MCP prompt arguments travel as strings, including numeric IDs and limits.
PROMPT_SAMPLES = {
    "caseload_status_review": {"attorney_name": "Maya Chen", "max_matters": "400"},
    "receipt_notice_audit": {"matter_id": "1001"},
    "matter_file_brief": {"matter_id": "1001", "document_search": "I-485 receipt"},
    "unpaid_invoice_review": {"max_invoices": "300"},
    "add_matter_note": {
        "matter_id": "1001",
        "note_title": "Request for Evidence received",
        "note_content": "Attorney reviewed the notice and calendared the response.",
    },
}

ERROR_STATUSES = {
    "AUTH_FAILED": 401,
    "PERMISSION_DENIED": 403,
    "NOT_FOUND": 404,
    "VALIDATION_ERROR": 422,
    "RATE_LIMITED": 429,
    "UPSTREAM_ERROR": 503,
    "UNSUPPORTED": 405,
}


@pytest.fixture
def gold_adapter():
    """Exercise MCP discovery, prompts, previews and errors using the actual HTTP client."""

    @asynccontextmanager
    async def factory(config):
        mutations = []
        requests = []
        failure = None

        def respond(request):
            requests.append(request)
            if request.method != "GET":
                mutations.append(request)
            assert failure is not None, "Discovery and previews must be entirely local"
            code, marker = failure
            if code == "TIMEOUT":
                raise httpx.ReadTimeout(marker, request=request)
            return httpx.Response(ERROR_STATUSES[code], json={"message": marker})

        async with httpx.AsyncClient(
            base_url="https://vendor.invalid/", transport=httpx.MockTransport(respond)
        ) as http:
            vendor = DocketWiseClient(Settings("synthetic"), http_client=http, max_retries=0)
            server = create_server(vendor)
            metadata = {name: {"group": group} for name, group in TOOL_GROUPS.items()}
            for name, info in metadata.items():
                if name.startswith("list_"):
                    info["pagination"] = CAPPED if name == "list_matter_receipts" else PAGED

            async with Client(server, cache=None) as client:

                async def error_probe(code, marker):
                    nonlocal failure
                    if failure is None:
                        assert not requests
                    failure = (code, marker)
                    before = len(requests)
                    result = await client.call_tool("get_matter", {"matter_id": 1001})
                    assert len(requests) == before + 1 and result.is_error
                    return result.content[0].text

                yield SimpleNamespace(
                    server=server,
                    client=client,
                    prompt_samples=PROMPT_SAMPLES,
                    tool_samples={
                        "experimental_create_contact": {"contact_type": "Person"},
                        "create_note": {"title": "Review", "content": "Draft", "matter_id": 1001},
                    },
                    metadata=metadata,
                    mutations=mutations,
                    error_probe=error_probe,
                    stdio=config["package"] + ".server:main",
                )

    return factory
