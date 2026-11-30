import os

import pytest

TEST_DB = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="defina TEST_DATABASE_URL (banco descartavel!)")


@pytest.fixture
def api():
    from fastapi.testclient import TestClient
    from src.main import app

    c = TestClient(app)
    token = c.post("/api/v1/auth/login", json={"senha": "senha-de-teste-123"}).json()["token"]
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


def test_definir_trocar_e_voltar_ao_padrao(api):
    assert api.get("/api/v1/fechamentos").json() == {"fechamentos": []}
    r = api.put("/api/v1/fechamentos/2026-11", json={"fechamento": "2026-11-30"})
    assert r.status_code == 200 and r.json() == {"periodo": "2026-11", "fechamento": "2026-11-30"}
    assert api.put("/api/v1/fechamentos/2026-11", json={"fechamento": "2026-12-01"}).json()["fechamento"] == "2026-12-01"
    assert api.get("/api/v1/fechamentos").json()["fechamentos"] == [{"periodo": "2026-11", "fechamento": "2026-12-01"}]
    assert api.delete("/api/v1/fechamentos/2026-11").status_code == 204
    assert api.get("/api/v1/fechamentos").json()["fechamentos"] == []


def test_rejeita_data_longe_do_periodo_e_periodo_invalido(api):
    assert api.put("/api/v1/fechamentos/2026-11", json={"fechamento": "2026-12-20"}).status_code == 422
    assert api.put("/api/v1/fechamentos/2026-11", json={"fechamento": "2026-10-01"}).status_code == 422
    assert api.put("/api/v1/fechamentos/2026-01", json={"fechamento": "2025-12-27"}).status_code == 200
    assert api.put("/api/v1/fechamentos/2026-13", json={"fechamento": "2026-12-01"}).status_code == 422
