import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_openapi_and_docs(client: AsyncClient):
    openapi_resp = await client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    assert "/health" in paths
    assert "/items" in paths
    assert "/items/{item_id}" in paths

    docs_resp = await client.get("/docs")
    assert docs_resp.status_code == 200
