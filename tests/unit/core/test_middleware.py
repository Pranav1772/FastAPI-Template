from httpx import AsyncClient


async def test_request_without_request_id_gets_generated_one(client_no_db: AsyncClient) -> None:
    response = await client_no_db.get("/health/live")

    assert response.status_code == 200
    assert len(response.headers["X-Request-ID"]) == 32


async def test_request_with_valid_request_id_is_echoed(client_no_db: AsyncClient) -> None:
    response = await client_no_db.get("/health/live", headers={"X-Request-ID": "trace-abc.123"})

    assert response.headers["X-Request-ID"] == "trace-abc.123"


async def test_request_with_unsafe_request_id_is_replaced(client_no_db: AsyncClient) -> None:
    response = await client_no_db.get(
        "/health/live", headers={"X-Request-ID": "bad id\nwith newline"}
    )

    assert response.headers["X-Request-ID"] != "bad id\nwith newline"
    assert len(response.headers["X-Request-ID"]) == 32
