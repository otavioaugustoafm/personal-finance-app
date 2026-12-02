"""Analise do periodo com IA (Sonnet), so quando voce aperta o botao.

Divisao de trabalho, para a IA nao inventar numero:
- as CONTAS sao feitas aqui, em Python (gasto real, comparacao com os 3 meses anteriores, projecao da fatura,
  saldo no fim do periodo com as previsoes);
- a IA recebe esses numeros prontos mais a lista de compras e escreve a interpretacao: o que subiu e por que,
  o que fugiu do padrao, assinaturas que mudaram de preco, e como o mes deve fechar.

"Volta para voce" = gastos nas categorias de CATEGORIAS_QUE_VOLTAM (sua mae ou amigos te pagam depois).
Gasto real = gasto total - o que volta.
"""
import logging
import os
from collections import defaultdict
from datetime import date
from decimal import Decimal

import requests
from psycopg.rows import dict_row

from src.categorizacao import chave_historico, normalizar

logger = logging.getLogger("analise")

MODELO = os.getenv("IA_MODELO_ANALISE", "claude-sonnet-5-5").strip()
MAX_ANALISES_DIA = int(os.getenv("IA_MAX_ANALISES_DIA", "10"))
CATEGORIAS_QUE_VOLTAM = {normalizar(n) for n in os.getenv("CATEGORIAS_QUE_VOLTAM", "Gastos da Mãe,Estornáveis").split(",")}
FUSO = "America/Sao_Paulo"


class ErroAnalise(Exception):
    pass


def _d(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def _f(v) -> float:
    return float(_d(v))


# ======================= contas (sem IA) =======================
def _transacoes(cur, de: date, ate: date) -> list[dict]:
    cur.execute(
        """SELECT t.data, t.descricao, t.original->>'descricao' AS descricao_banco, t.valor, t.direcao, t.metodo,
                  t.parcela_atual, t.total_parcelas, c.nome AS categoria
             FROM transacoes t LEFT JOIN categorias c ON c.id = t.categoria_id
            WHERE t.data BETWEEN %s AND %s AND t.sumiu_em IS NULL AND t.ignorar_no_fluxo = FALSE
            ORDER BY t.data""",
        (de, ate),
    )
    return cur.fetchall()


def resumo_do_periodo(txs: list[dict]) -> dict:
    """Totais de um periodo. Funcao pura (facil de testar)."""
    gasto_total = volta = fatura = entradas = Decimal(0)
    por_categoria: dict[str, Decimal] = defaultdict(Decimal)
    for t in txs:
        v = _d(t["valor"])
        if t["direcao"] == "ENTRADA":
            entradas += v
            continue
        gasto_total += v
        cat = t["categoria"] or "Sem categoria"
        por_categoria[cat] += v
        if normalizar(cat) in CATEGORIAS_QUE_VOLTAM:
            volta += v
        if t["metodo"] == "CREDITO":
            fatura += v
    return {
        "gasto_total": gasto_total, "volta_para_voce": volta, "gasto_real": gasto_total - volta,
        "fatura": fatura, "entradas": entradas,
        "por_categoria": dict(sorted(por_categoria.items(), key=lambda kv: -kv[1])),
    }


def recorrentes(periodos_txs: list[list[dict]]) -> list[dict]:
    """Gastos com a mesma descricao do banco em 2+ periodos (assinaturas, contas): valores de cada periodo."""
    por_chave: dict[str, dict] = {}
    for i, txs in enumerate(periodos_txs):  # 0 = atual, 1 = anterior...
        for t in txs:
            if t["direcao"] != "SAIDA":
                continue
            k = chave_historico(t["descricao_banco"])
            if not k:
                continue
            item = por_chave.setdefault(k, {"descricao": t["descricao"], "valores": defaultdict(list)})
            item["valores"][i].append(_f(t["valor"]))
    saida = []
    for k, item in por_chave.items():
        if len(item["valores"]) >= 2:
            saida.append({"descricao_banco": k, "seu_nome": item["descricao"],
                          "por_periodo": {("atual" if i == 0 else f"-{i}"): v for i, v in sorted(item["valores"].items())}})
    return saida[:40]


def calcular_numeros(cur, periodo: str, intervalos: list[tuple[date, date]], hoje: date) -> tuple[dict, list, list]:
    """intervalos[0] = periodo analisado; os seguintes = 3 anteriores."""
    txs = [_transacoes(cur, de, ate) for de, ate in intervalos]
    resumos = [resumo_do_periodo(t) for t in txs]
    atual, anteriores = resumos[0], [r for r, t in zip(resumos[1:], txs[1:]) if t]
    de, ate = intervalos[0]

    # projecao (so faz sentido com o periodo em andamento)
    em_andamento = de <= hoje <= ate
    dias_total = (ate - de).days + 1
    dias_passados = min(max((hoje - de).days + 1, 1), dias_total) if em_andamento else dias_total
    fator = Decimal(dias_total) / Decimal(dias_passados)
    fatura_proj = (atual["fatura"] * fator).quantize(Decimal("0.01")) if em_andamento else atual["fatura"]
    gasto_real_proj = (atual["gasto_real"] * fator).quantize(Decimal("0.01")) if em_andamento else atual["gasto_real"]

    # previsoes do periodo (as ligadas a categoria valem o total da categoria no periodo)
    cur.execute(
        """SELECT p.tipo, p.descricao, p.valor, p.concluida, c.nome AS categoria
             FROM previsoes p LEFT JOIN categorias c ON c.id = p.categoria_id WHERE p.periodo = %s""",
        (periodo,),
    )
    previsoes = []
    a_receber = a_pagar = Decimal(0)
    for p in cur.fetchall():
        valor = _d(p["valor"]) if p["valor"] is not None else _d(sum(
            _d(t["valor"]) for t in txs[0] if t["categoria"] == p["categoria"] and t["direcao"] == "SAIDA"))
        previsoes.append({"tipo": p["tipo"], "descricao": p["descricao"], "valor": _f(valor), "ja_aconteceu": p["concluida"]})
        if not p["concluida"]:
            if p["tipo"] == "ENTRADA":
                a_receber += valor
            else:
                a_pagar += valor

    cur.execute("SELECT COALESCE(SUM(saldo), 0) AS s FROM contas WHERE tipo = 'CORRENTE'")
    saldo = _d(cur.fetchone()["s"])

    media = lambda campo: _d(sum(r[campo] for r in anteriores) / len(anteriores)) if anteriores else None  # noqa: E731
    medias_cat: dict[str, float] = {}
    for r in anteriores:
        for cat, v in r["por_categoria"].items():
            medias_cat[cat] = medias_cat.get(cat, 0) + float(v) / len(anteriores)

    numeros = {
        "periodo": periodo, "de": de.isoformat(), "ate": ate.isoformat(), "hoje": hoje.isoformat(),
        "em_andamento": em_andamento, "dias_passados": dias_passados, "dias_total": dias_total,
        "gasto_total": _f(atual["gasto_total"]), "volta_para_voce": _f(atual["volta_para_voce"]),
        "gasto_real": _f(atual["gasto_real"]), "gasto_real_projetado": _f(gasto_real_proj),
        "media_gasto_real_3m": _f(media("gasto_real")) if anteriores else None,
        "fatura_atual": _f(atual["fatura"]), "fatura_projetada": _f(fatura_proj),
        "media_fatura_3m": _f(media("fatura")) if anteriores else None,
        "entradas": _f(atual["entradas"]),
        "saldo_em_conta": _f(saldo), "a_receber": _f(a_receber), "a_pagar": _f(a_pagar),
        "saldo_presumido": _f(saldo + a_receber - a_pagar - atual["fatura"]),
        "saldo_fim_projetado": _f(saldo + a_receber - a_pagar - fatura_proj),
        "meses_comparados": len(anteriores),
        "por_categoria": [
            {"categoria": c, "atual": _f(v), "media_3m": round(medias_cat.get(c, 0), 2) if anteriores else None,
             "volta_para_voce": normalizar(c) in CATEGORIAS_QUE_VOLTAM}
            for c, v in atual["por_categoria"].items()
        ],
    }
    # categorias que sumiram neste mes tambem interessam ("caiu")
    for c, m in medias_cat.items():
        if c not in atual["por_categoria"] and m >= 30:
            numeros["por_categoria"].append({"categoria": c, "atual": 0.0, "media_3m": round(m, 2), "volta_para_voce": normalizar(c) in CATEGORIAS_QUE_VOLTAM})
    return numeros, previsoes, txs


# ======================= IA =======================
FERRAMENTA = {
    "name": "registrar_analise",
    "description": "Registra a analise do periodo.",
    "input_schema": {
        "type": "object",
        "properties": {
            "resumo": {"type": "string", "description": "2 ou 3 frases: como o mes esta e como deve fechar"},
            "destaques": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "properties": {
                        "tipo": {"type": "string", "enum": ["subiu", "caiu", "fora_do_padrao", "recorrente", "projecao", "previsao"]},
                        "titulo": {"type": "string", "description": "curto, ate 8 palavras"},
                        "detalhe": {"type": "string", "description": "1 ou 2 frases com numeros concretos e o motivo"},
                        "tom": {"type": "string", "enum": ["bom", "atencao", "neutro"]},
                    },
                    "required": ["tipo", "titulo", "detalhe", "tom"],
                },
            },
        },
        "required": ["resumo", "destaques"],
    },
}

INSTRUCOES = """Voce analisa as financas pessoais de uma pessoa no Brasil (valores em reais) para um periodo da fatura do cartao.
Os NUMEROS ja vem calculados: use-os como estao, nao recalcule nem invente valores.
Conceitos dela:
- "volta_para_voce": gastos que outras pessoas devolvem (categorias Gastos da Mae e Estornaveis).
  O gasto que importa e o gasto_real (total menos o que volta). Nao trate gastos que voltam como problema.
- Previsoes: entradas e saidas que ela anotou para o periodo (salario, contas). "ja_aconteceu" = ja esta no saldo.
- saldo_fim_projetado = saldo em conta + a receber - a pagar - fatura projetada (ritmo atual ate o fechamento).
Escreva em portugues do Brasil, direto e especifico, citando estabelecimentos e valores reais das compras.
Nada generico (proibido: "acompanhe seus gastos", "considere economizar"). Se algo esta normal, nao invente alerta.
Priorize: categorias que mais subiram ou cairam vs a media dos 3 meses (com o motivo: quais compras puxaram),
compras fora do padrao (muito acima do normal, possivel cobranca duplicada), recorrentes que mudaram de valor,
e como o periodo deve fechar (fatura projetada e saldo no fim, considerando as previsoes).
Responda chamando a ferramenta registrar_analise. No maximo 8 destaques, os mais relevantes primeiro."""


def _linhas_compras(txs: list[dict]) -> str:
    linhas = []
    for t in txs[-250:]:
        parcela = f" | parcela {t['parcela_atual']}/{t['total_parcelas']}" if t["total_parcelas"] and t["total_parcelas"] > 1 else ""
        nome = f" ({t['descricao']})" if t["descricao"] != t["descricao_banco"] else ""
        linhas.append(f"{t['data']} | {t['direcao']} | {t['descricao_banco']}{nome} | R$ {_f(t['valor']):.2f} | {t['metodo']} | {t['categoria'] or 'Sem categoria'}{parcela}")
    return "\n".join(linhas)


def chamar_ia(numeros: dict, previsoes: list, compras: list[dict], recorr: list, chave_api: str) -> tuple[dict, dict]:
    import json as _json
    conteudo = (
        "NUMEROS DO PERIODO (calculados):\n" + _json.dumps(numeros, ensure_ascii=False)
        + "\n\nPREVISOES ANOTADAS:\n" + (_json.dumps(previsoes, ensure_ascii=False) if previsoes else "(nenhuma)")
        + "\n\nGASTOS QUE SE REPETEM (descricao do banco -> valores por periodo; 'atual' = este, '-1' = anterior...):\n"
        + (_json.dumps(recorr, ensure_ascii=False) if recorr else "(nenhum)")
        + "\n\nLANCAMENTOS DO PERIODO (data | direcao | texto do banco (nome dado) | valor | forma | categoria):\n" + _linhas_compras(compras)
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": chave_api, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": MODELO, "max_tokens": 1500, "system": INSTRUCOES,
                "tools": [FERRAMENTA], "tool_choice": {"type": "tool", "name": "registrar_analise"},
                "messages": [{"role": "user", "content": conteudo}],
            },
            timeout=27,  # o API Gateway corta em 30 s
        )
    except requests.Timeout:
        raise ErroAnalise("A IA demorou demais para responder. Tente de novo em instantes.")
    except requests.RequestException:
        raise ErroAnalise("Não foi possível falar com a IA agora.")
    if resp.status_code == 401:
        raise ErroAnalise("A chave da IA não foi aceita. Confira a ANTHROPIC_API_KEY na Lambda da API.")
    if resp.status_code != 200:
        raise ErroAnalise(f"A IA respondeu com erro ({resp.status_code}). Tente de novo mais tarde.")
    corpo = resp.json()
    bloco = next((b for b in corpo.get("content", []) if b.get("type") == "tool_use"), None)
    if not bloco:
        raise ErroAnalise("A IA não devolveu a análise. Tente de novo.")
    texto = {"resumo": str(bloco["input"].get("resumo", "")).strip(), "destaques": bloco["input"].get("destaques", [])[:8]}
    uso = corpo.get("usage", {})
    return texto, {"tokens_in": uso.get("input_tokens", 0), "tokens_out": uso.get("output_tokens", 0)}


def analisar(conn, periodo: str, intervalos: list[tuple[date, date]], hoje: date, chamar=None) -> dict:
    chamar = chamar or chamar_ia
    chave_api = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not chave_api:
        raise ErroAnalise("A IA está desligada: falta a ANTHROPIC_API_KEY na Lambda da API.")
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT count(*) AS n FROM uso_ia WHERE tipo = 'ANALISE'
                 AND (criado_em AT TIME ZONE '{FUSO}')::date = (now() AT TIME ZONE '{FUSO}')::date"""
        )
        if cur.fetchone()["n"] >= MAX_ANALISES_DIA:
            raise ErroAnalise(f"Limite de {MAX_ANALISES_DIA} análises por dia atingido. A última análise continua salva.")
        numeros, previsoes, txs = calcular_numeros(cur, periodo, intervalos, hoje)
        if not txs[0]:
            raise ErroAnalise("Ainda não há lançamentos neste período para analisar.")
        texto, uso = chamar(numeros, previsoes, txs[0], recorrentes(txs), chave_api)
        cur.execute(
            "INSERT INTO uso_ia (tipo, modelo, transacoes, tokens_in, tokens_out) VALUES ('ANALISE', %s, %s, %s, %s)",
            (MODELO, len(txs[0]), uso["tokens_in"], uso["tokens_out"]),
        )
        from psycopg.types.json import Jsonb
        cur.execute(
            """INSERT INTO analises (periodo, modelo, numeros, texto) VALUES (%s, %s, %s, %s)
               ON CONFLICT (periodo) DO UPDATE SET criado_em = now(), modelo = EXCLUDED.modelo,
                      numeros = EXCLUDED.numeros, texto = EXCLUDED.texto
               RETURNING periodo, criado_em, modelo, numeros, texto""",
            (periodo, MODELO, Jsonb(numeros), Jsonb(texto)),
        )
        return cur.fetchone()
