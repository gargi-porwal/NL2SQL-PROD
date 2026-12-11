import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_create_item(client: AsyncClient):
    resp = await client.post("/items", json={"name": "Foo", "price": 9.99})
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Foo"
    assert data["description"] is None
    assert data["price"] == 9.99
    assert "id" in data
    assert "created_at" in data


@pytest.mark.asyncio
async def test_create_item_with_description(client: AsyncClient):
    resp = await client.post(
        "/items",
        json={"name": "Coffee", "description": "Espresso beans", "price": 12.5},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Coffee"
    assert data["description"] == "Espresso beans"
    assert data["price"] == 12.5


@pytest.mark.asyncio
async def test_list_items_empty(client: AsyncClient):
    resp = await client.get("/items")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_list_items(client: AsyncClient):
    await client.post("/items", json={"name": "A", "price": 1})
    await client.post("/items", json={"name": "B", "price": 2})
    resp = await client.get("/items")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


@pytest.mark.asyncio
async def test_list_items_pagination(client: AsyncClient):
    for name in ["A", "B", "C", "D"]:
        await client.post("/items", json={"name": name, "price": 1})
    resp = await client.get("/items", params={"skip": 1, "limit": 2})
    assert resp.status_code == 200
    assert [item["name"] for item in resp.json()] == ["B", "C"]


@pytest.mark.asyncio
async def test_get_item(client: AsyncClient):
    create = await client.post("/items", json={"name": "Foo", "price": 1})
    item_id = create.json()["id"]
    resp = await client.get(f"/items/{item_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == item_id


@pytest.mark.asyncio
async def test_get_item_not_found(client: AsyncClient):
    resp = await client.get("/items/999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_item_invalid_id(client: AsyncClient):
    resp = await client.get("/items/not-an-int")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_update_item(client: AsyncClient):
    create = await client.post(
        "/items",
        json={"name": "Foo", "description": "Initial", "price": 1},
    )
    item_id = create.json()["id"]
    resp = await client.put(f"/items/{item_id}", json={"price": 5.5})
    assert resp.status_code == 200
    assert resp.json()["price"] == 5.5
    assert resp.json()["name"] == "Foo"
    assert resp.json()["description"] == "Initial"


@pytest.mark.asyncio
async def test_update_item_clear_description(client: AsyncClient):
    create = await client.post(
        "/items",
        json={"name": "Foo", "description": "Initial", "price": 1},
    )
    item_id = create.json()["id"]
    resp = await client.put(f"/items/{item_id}", json={"description": None})
    assert resp.status_code == 200
    assert resp.json()["description"] is None


@pytest.mark.asyncio
async def test_update_item_not_found(client: AsyncClient):
    resp = await client.put("/items/999", json={"price": 5.5})
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_update_item_validation(client: AsyncClient):
    create = await client.post("/items", json={"name": "Foo", "price": 1})
    item_id = create.json()["id"]
    resp = await client.put(f"/items/{item_id}", json={"price": 0})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_delete_item(client: AsyncClient):
    create = await client.post("/items", json={"name": "Foo", "price": 1})
    item_id = create.json()["id"]
    resp = await client.delete(f"/items/{item_id}")
    assert resp.status_code == 204
    assert resp.content == b""
    resp = await client.get(f"/items/{item_id}")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_delete_item_not_found(client: AsyncClient):
    resp = await client.delete("/items/999")
    assert resp.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "price": 1},
        {"name": "x" * 101, "price": 1},
        {"name": "Foo", "price": 0},
        {"name": "Foo", "price": -5},
        {"name": "Foo"},
        {"price": 5},
    ],
)
async def test_create_item_validation(client: AsyncClient, payload: dict):
    resp = await client.post("/items", json=payload)
    assert resp.status_code == 422