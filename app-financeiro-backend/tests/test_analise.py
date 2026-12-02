import os
from datetime import date
from decimal import Decimal

import psycopg
import pytest
from psycopg.rows import dict_row

from src.analise import recorrentes, resumo_do_periodo


def tx(valor, cat=None, direcao="SAIDA", metodo="CREDITO", desc="LOJA"):
    return {"valor": Decimal(str(valor)), "categoria": cat, "direcao": direcao, "metodo": metodo,
            "descricao": desc, "descricao_banco": desc}


def test_gasto_real_tira_o_que_volta():
    r = resumo_do_periodo([
        tx(3000, "Alimentação"), tx(1500, "Gastos da Mãe"), tx(500, "Estornáveis", metodo="PIX"), tx(1700, "Salário", "ENTRADA"),
    ])
    assert (r["gasto_total"], r["volta_para_voce"], r["gasto_real"]) == (5000, 2000, 3000)
    assert (r["fatura"], r["entradas"]) == (4500, 1700)


def test_recorrentes_por_periodo():
    atual = [tx("44.90", desc="NETFLIX.COM")]
    anterior = [tx("39.90", desc="NETFLIX.COM"), tx(10, desc="AVULSA")]
    r = recorrentes([atual, anterior])
    assert r == [{"descricao_banco": "NETFLIX.COM", "seu_nome": "NETFLIX.COM", "por_periodo": {"atual": [44.9], "-1": [39.9]}}]


TEST_DB = os.getenv("TEST_DATABASE_URL", "")


@pytest.mark.skipif(not TEST_DB, reason="defina TEST_DATABASE_URL (banco descartavel!)")
def test_analise_ponta_a_ponta(monkeypatch):
    import src.analise as mod
    from fastapi.testclient import TestClient
    from src.main import app
    from tests.test_sync_db import ClienteFalso, rodar, t

    with psycopg.connect(TEST_DB, row_factory=dict_row) as conn:
        mae = conn.execute("INSERT INTO categorias (nome, tipo) VALUES ('Gastos da Mãe','SAIDA') RETURNING id").fetchone()["id"]
        conn.execute("INSERT INTO previsoes (periodo, tipo, descricao, valor) VALUES ('2026-11','ENTRADA','Salário',1700)")
        conn.execute("INSERT INTO previsoes (periodo, tipo, descricao, categoria_id) VALUES ('2026-11','ENTRADA','Reembolso da mãe',%s)", (mae,))
    os.environ.pop("ANTHROPIC_API_KEY", None)
    c = ClienteFalso(transacoes={"cc-1": [], "cart-1": [
        t("a", "IFD*PIZZA", 100, "2026-11-05T00:00:00.000Z"), t("b", "APPLE.COM/BILL", 40, "2026-11-06T00:00:00.000Z"),
        t("c", "IFD*PIZZA", 60, "2026-10-10T00:00:00.000Z"),
    ]})
    rodar(c)
    with psycopg.connect(TEST_DB) as conn:
        conn.execute("UPDATE transacoes SET categoria_id = %s WHERE descricao = 'APPLE.COM/BILL'", (mae,))

    api = TestClient(app)
    api.headers.update({"Authorization": "Bearer " + api.post("/api/v1/auth/login", json={"senha": "senha-de-teste-123"}).json()["token"]})
    corpo = {"intervalos": [{"de": "2026-10-27", "ate": "2026-11-30"}, {"de": "2026-09-27", "ate": "2026-10-26"}]}

    r = api.post("/api/v1/analises/2026-11", json=corpo)
    assert r.status_code == 422 and "desligada" in r.json()["detail"]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    recebido = {}

    def ia_falsa(numeros, previsoes, compras, recorr, chave):
        recebido.update(numeros=numeros, previsoes=previsoes, recorr=recorr)
        return {"resumo": "Mês tranquilo.", "destaques": [{"tipo": "subiu", "titulo": "Pizza", "detalhe": "R$ 100 na Forneria.", "tom": "atencao"}]}, {"tokens_in": 10, "tokens_out": 5}

    monkeypatch.setattr(mod, "chamar_ia", ia_falsa)
    assert api.get("/api/v1/analises/2026-11").json() == {"analise": None}
    r = api.post("/api/v1/analises/2026-11", json=corpo)
    assert r.status_code == 200, r.text
    n = recebido["numeros"]
    assert (n["gasto_total"], n["volta_para_voce"], n["gasto_real"], n["fatura_atual"]) == (140.0, 40.0, 100.0, 140.0)
    assert n["media_gasto_real_3m"] == 60.0 and n["meses_comparados"] == 1
    assert n["a_receber"] == 1740.0  # salario + reembolso automatico (= total de Gastos da Mae)
    assert {p["descricao"] for p in recebido["previsoes"]} == {"Salário", "Reembolso da mãe"}
    assert recebido["recorr"][0]["descricao_banco"] == "IFD*PIZZA"
    salva = api.get("/api/v1/analises/2026-11").json()["analise"]
    assert salva["texto"]["resumo"] == "Mês tranquilo." and salva["numeros"]["gasto_real"] == 100.0
    assert api.post("/api/v1/analises/2026-11", json={"intervalos": []}).status_code == 422
