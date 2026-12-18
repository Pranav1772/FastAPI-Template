from httpx import AsyncClient


async def test_unknown_route_returns_404_error_envelope(client_no_db: AsyncClient) -> None:
    response = await client_no_db.get("/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": None}
    }


async def test_wrong_method_returns_405_error_envelope(client_no_db: AsyncClient) -> None:
    response = await client_no_db.post("/health/live")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
