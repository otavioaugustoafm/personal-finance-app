import os
from decimal import Decimal

import psycopg
import pytest
from psycopg.rows import dict_row

from src.categorizacao import chave_historico, escolher_regra, normalizar


# ---------------- funcoes puras (rodam sempre) ----------------
def R(texto, cat, tipo="SAIDA", **kw):
    base = {"id": texto + cat, "texto": texto, "comeca_com": False, "excecao": None, "valores_exatos": None,
            "valor_min": None, "valor_max": None, "categoria_id": cat, "certeza": True, "ativa": True, "tipo_categoria": tipo}
    return {**base, **kw}


REGRAS = [
    R("APPLE.COM/BILL", "mae", valores_exatos=[Decimal("24.90"), Decimal("39.90")]),
    R("APPLE.COM/BILL", "contas", valores_exatos=[Decimal("19.90")]),
    R("UBER", "transporte", excecao="EATS"),
    R("99*", "transporte", comeca_com=True, excecao="FOOD"),
    R("IFD*", "alimentacao", comeca_com=True, certeza=False),
    R("PIX RECEBIDO OLDA SUELY", "salario", tipo="ENTRADA", valor_min=Decimal("1090"), valor_max=Decimal("1130"), certeza=False),
    R("PIX RECEBIDO OLDA SUELY", "reembolso_mae", tipo="ENTRADA"),
    R("PIX RECEBIDO", "reembolso", tipo="ENTRADA", certeza=False),
]


@pytest.mark.parametrize("desc,valor,direcao,esperado", [
    ("APPLE.COM/BILL", "39.90", "SAIDA", "mae"),
    ("apple.com/bill", "24.90", "SAIDA", "mae"),
    ("APPLE.COM/BILL", "19.90", "SAIDA", "contas"),
    ("APPLE.COM/BILL", "29.90", "SAIDA", None),          # preco novo: nenhuma regra, vai para historico/IA
    ("UBER * PENDING", "50.93", "SAIDA", "transporte"),
    ("DL*UberRides", "4.50", "SAIDA", "transporte"),
    ("UBER *EATS PEDIDO", "60", "SAIDA", None),
    ("99*", "31.50", "SAIDA", "transporte"),
    ("99*FOOD", "40", "SAIDA", None),
    ("LOJA 99* CENTRO", "10", "SAIDA", None),             # "comeca com", nao "contem"
    ("IFD*FORNERIA+PIZZAS LTDA", "228.99", "SAIDA", "alimentacao"),
    ("PIX RECEBIDO OLDA SUELY FERREIRA", "1110", "ENTRADA", "salario"),
    ("PIX RECEBIDO OLDA SUELY FERREIRA", "1372.39", "ENTRADA", "reembolso_mae"),
    ("PIX RECEBIDO SOFIA MEDEIROS", "13", "ENTRADA", "reembolso"),
    ("PIX RECEBIDO OLDA SUELY", "1110", "SAIDA", None),   # direcao errada
])
def test_regras(desc, valor, direcao, esperado):
    r = escolher_regra(REGRAS, desc, Decimal(valor), direcao)
    assert (r["categoria_id"] if r else None) == esperado


def test_normalizacao_e_chave_do_historico():
    assert normalizar("  Padaria   São  João ") == "PADARIA SAO JOAO"
    assert chave_historico("DL *Spotify P49C7AD0CC") == "DL *SPOTIFY"
    assert chave_historico("PIX RECEBIDO OLDA SUELY") == "PIX RECEBIDO OLDA SUELY"


# ---------------- com banco ----------------
TEST_DB = os.getenv("TEST_DATABASE_URL", "")
banco = pytest.mark.skipif(not TEST_DB, reason="defina TEST_DATABASE_URL (banco descartavel!)")


def consultar(sql, *args):
    with psycopg.connect(TEST_DB, row_factory=dict_row) as conn:
        return conn.execute(sql, args).fetchall()


def _cenario():
    """Conta, categorias, uma regra e historico: 'PADARIA' sempre Alimentacao; 'LOJA X' ambigua."""
    from tests.test_sync_db import ClienteFalso, rodar, t
    with psycopg.connect(TEST_DB, row_factory=dict_row) as conn:
        cats = {n: conn.execute("INSERT INTO categorias (nome, tipo) VALUES (%s, %s) RETURNING id", (n, tp)).fetchone()["id"]
                for n, tp in [("Alimentação", "SAIDA"), ("Transporte", "SAIDA"), ("Outros", "SAIDA"), ("Salário", "ENTRADA")]}
        regra = conn.execute("INSERT INTO regras (texto, categoria_id) VALUES ('UBER', %s) RETURNING id", (cats["Transporte"],)).fetchone()["id"]
    c = ClienteFalso(transacoes={"cc-1": [t("h1", "PADARIA BOA 123"), t("h2", "LOJA X"), t("h3", "LOJA X")], "cart-1": []})
    os.environ.pop("ANTHROPIC_API_KEY", None)
    rodar(c)
    with psycopg.connect(TEST_DB) as conn:  # o "historico": voce categorizou na mao
        conn.execute("UPDATE transacoes SET categoria_id = %s, categoria_origem = 'MANUAL' WHERE provedor_transacao_id = 'h1'", (cats["Alimentação"],))
        conn.execute("UPDATE transacoes SET categoria_id = %s, categoria_origem = 'MANUAL' WHERE provedor_transacao_id = 'h2'", (cats["Alimentação"],))
        conn.execute("UPDATE transacoes SET categoria_id = %s, categoria_origem = 'MANUAL' WHERE provedor_transacao_id = 'h3'", (cats["Outros"],))
    return c, cats, regra, rodar, t


def _linha(pid):
    return consultar("SELECT categoria_id, categoria_origem, categoria_pendente, motivo_categoria, ia_tentada_em FROM transacoes WHERE provedor_transacao_id = %s", pid)[0]


@banco
def test_regra_historico_e_sem_ia(monkeypatch):
    c, cats, regra, rodar, t = _cenario()
    c.transacoes_por_conta["cc-1"] += [t("n1", "UBER *TRIP"), t("n2", "PADARIA BOA 987"), t("n3", "LOJA X"), t("n4", "NOVIDADE")]
    r = rodar(c)
    assert r["categorizacao"]["por_regra"] == 1 and r["categorizacao"]["por_historico"] == 1
    assert (_linha("n1")["categoria_id"], _linha("n1")["categoria_origem"]) == (cats["Transporte"], "REGRA")
    assert (_linha("n2")["categoria_id"], _linha("n2")["categoria_origem"]) == (cats["Alimentação"], "HISTORICO")
    assert _linha("n3")["categoria_id"] is None and "Alimentação e Outros" in _linha("n3")["motivo_categoria"]
    assert _linha("n4")["categoria_id"] is None and "desligada" in _linha("n4")["motivo_categoria"]
    assert consultar("SELECT aplicacoes FROM regras WHERE id = %s", regra)[0]["aplicacoes"] == 1


@banco
def test_ia_sugere_respeita_limite_e_nao_repete(monkeypatch):
    import src.categorizacao as cat_mod
    c, cats, regra, rodar, t = _cenario()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    chamadas = []

    def ia_falsa(categorias, exemplos, pendentes, chave):
        chamadas.append([p["descricao_banco"] for p in pendentes])
        assert all("conta" not in p for p in pendentes)
        saida = {}
        for p in pendentes:
            if p["descricao_banco"] == "LOJA X":
                saida[p["id"]] = {"categoria_id": None, "confianca": "baixa", "motivo": "Historico dividido."}
            else:
                saida[p["id"]] = {"categoria_id": cats["Outros"], "confianca": "alta", "motivo": "Parece compra variada."}
        return saida, {"tokens_in": 100, "tokens_out": 20}

    monkeypatch.setattr(cat_mod, "chamar_ia", ia_falsa)
    c.transacoes_por_conta["cc-1"] += [t("n3", "LOJA X"), t("n4", "NOVIDADE")]
    rodar(c)
    assert len(chamadas) == 1 and sorted(chamadas[0]) == ["LOJA X", "NOVIDADE"]
    n4 = _linha("n4")
    assert (n4["categoria_id"], n4["categoria_origem"], n4["categoria_pendente"]) == (cats["Outros"], "IA", True)
    assert _linha("n3")["categoria_id"] is None and _linha("n3")["motivo_categoria"] == "Historico dividido."

    rodar(c)  # nada novo e ja rodou hoje: a IA nao e chamada, e LOJA X nao e tentada de novo
    assert len(chamadas) == 1
    c.transacoes_por_conta["cc-1"] += [t("n5", "OUTRA COISA")]
    rodar(c)  # chegou algo novo: segunda chamada do dia
    c.transacoes_por_conta["cc-1"] += [t("n6", "MAIS UMA")]
    rodar(c)  # terceira vez: limite de 2 por dia
    assert len(chamadas) == 2 and chamadas[1] == ["OUTRA COISA"]
    assert "Limite diário" in _linha("n6")["motivo_categoria"]
    assert consultar("SELECT count(*) AS n FROM uso_ia")[0]["n"] == 2


@banco
def test_trocar_categoria_vira_manual_e_conta_correcao_da_regra():
    from fastapi.testclient import TestClient
    from src.main import app
    c, cats, regra, rodar, t = _cenario()
    c.transacoes_por_conta["cc-1"] += [t("n1", "UBER *TRIP")]
    rodar(c)
    api = TestClient(app)
    api.headers.update({"Authorization": "Bearer " + api.post("/api/v1/auth/login", json={"senha": "senha-de-teste-123"}).json()["token"]})
    tid = consultar("SELECT id FROM transacoes WHERE provedor_transacao_id = 'n1'")[0]["id"]
    item = next(x for x in api.get("/api/v1/transacoes").json()["transacoes"] if x["id"] == str(tid))
    assert (item["categoria_origem"], item["regra_texto"]) == ("REGRA", "UBER")
    r = api.patch(f"/api/v1/transacoes/{tid}", json={"categoria_id": str(cats["Outros"])})
    assert r.json()["categoria_origem"] == "MANUAL"
    assert consultar("SELECT correcoes FROM regras WHERE id = %s", regra)[0]["correcoes"] == 1
    # regras pela API
    nova = api.post("/api/v1/regras", json={"texto": "PADARIA", "categoria_id": str(cats["Alimentação"]), "certeza": False})
    assert nova.status_code == 201 and nova.json()["certeza"] is False
    assert api.post("/api/v1/regras", json={"texto": "X", "categoria_id": str(cats["Outros"])}).status_code == 422
    assert len(api.get("/api/v1/regras").json()["regras"]) == 2
    assert api.post("/api/v1/regras/aplicar").status_code == 200
    assert api.delete(f"/api/v1/regras/{nova.json()['id']}").status_code == 204
