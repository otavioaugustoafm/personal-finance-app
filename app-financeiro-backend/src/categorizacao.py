"""Categorizacao automatica das transacoes sem categoria.

Ordem, para cada transacao que chegou do banco e NUNCA foi categorizada (categoria_origem IS NULL):
  1. Suas regras   -> aplica direto ("certeza") ou com a marca para conferir ("provavel").
  2. Seu historico -> se a mesma descricao do banco ja foi categorizada por voce sempre com a MESMA
                      categoria, copia. Se ja teve categorias diferentes, e ambigua: vai para a IA.
  3. IA (Haiku)    -> so sugere (fica com a marca ate voce confirmar). Roda em bloco: quando chegam
                      transacoes novas, no maximo IA_MAX_CHAMADAS_DIA vezes por dia; o que sobrar entra
                      no dia seguinte. Cada transacao e tentada uma vez so.

Nunca altera categoria que voce escolheu, nem renomeia nada.
Para a IA vao apenas: descricao do banco, valor, data, forma de pagamento e direcao
(e, nos exemplos do seu historico, o nome que voce deu). Nada de conta, saldo ou banco.
"""
import logging
import os
import re
import unicodedata
from decimal import Decimal

import requests
from psycopg.rows import dict_row

logger = logging.getLogger("categorizacao")

IA_MODELO = os.getenv("IA_MODELO_CATEGORIZACAO", "claude-haiku-5-5").strip()
IA_MAX_CHAMADAS_DIA = int(os.getenv("IA_MAX_CHAMADAS_DIA", "2"))
IA_MAX_TRANSACOES = 40       # por chamada
IA_MAX_EXEMPLOS = 60
JANELA_DIAS = 90             # so tenta categorizar o que e recente
FUSO = "America/Sao_Paulo"

MOTIVO_AMBIGUO = "Compras com essa descrição já foram para {cats}; não deu para decidir."
MOTIVO_SEM_IA = "Nenhuma regra ou compra parecida no histórico (a IA está desligada)."
MOTIVO_LIMITE = "Limite diário da IA atingido; tento de novo amanhã."
MOTIVO_IA_FORA = "A IA não respondeu agora; tento de novo na próxima sincronização."


# ======================= funcoes puras =======================
def normalizar(texto: str | None) -> str:
    """Sem acento, maiusculo e com espacos simples: e assim que regras e descricoes sao comparadas."""
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", t).strip()


def chave_historico(texto: str | None) -> str:
    """Descricao do banco sem os pedacos que mudam a cada compra (codigos com numeros).
    'DL *Spotify P49C7AD0CC' -> 'DL *SPOTIFY'."""
    palavras = [p for p in normalizar(texto).split(" ") if not any(ch.isdigit() for ch in p)]
    return " ".join(palavras)


def regra_bate(regra: dict, descricao_banco: str, valor: Decimal, direcao: str) -> bool:
    if not regra.get("ativa", True) or regra["tipo_categoria"] != direcao:
        return False
    desc, texto = normalizar(descricao_banco), normalizar(regra["texto"])
    if not (desc.startswith(texto) if regra["comeca_com"] else texto in desc):
        return False
    if regra.get("excecao") and normalizar(regra["excecao"]) in desc:
        return False
    valor = Decimal(str(valor))
    exatos = regra.get("valores_exatos")
    if exatos and valor not in {Decimal(str(v)) for v in exatos}:
        return False
    if regra.get("valor_min") is not None and valor < Decimal(str(regra["valor_min"])):
        return False
    if regra.get("valor_max") is not None and valor > Decimal(str(regra["valor_max"])):
        return False
    return True


def prioridade(regra: dict) -> tuple:
    """Quando mais de uma regra bate: ganha a que tem condicao de valor, depois o texto mais longo."""
    tem_valor = bool(regra.get("valores_exatos")) or regra.get("valor_min") is not None or regra.get("valor_max") is not None
    return (1 if tem_valor else 0, len(normalizar(regra["texto"])), 1 if regra["certeza"] else 0)


def escolher_regra(regras: list[dict], descricao_banco: str, valor, direcao: str) -> dict | None:
    candidatas = [r for r in regras if regra_bate(r, descricao_banco, valor, direcao)]
    return max(candidatas, key=prioridade) if candidatas else None


# ======================= IA (Claude API) =======================
FERRAMENTA = {
    "name": "classificar",
    "description": "Registra a categoria escolhida para cada transacao.",
    "input_schema": {
        "type": "object",
        "properties": {
            "resultados": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "t": {"type": "string", "description": "codigo da transacao, ex.: T3"},
                        "c": {"type": ["string", "null"], "description": "codigo da categoria, ex.: C2; null se nao der para decidir"},
                        "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]},
                        "motivo": {"type": "string", "description": "frase curta em portugues explicando a escolha ou a duvida"},
                    },
                    "required": ["t", "c", "confianca", "motivo"],
                },
            }
        },
        "required": ["resultados"],
    },
}

INSTRUCOES = """Voce categoriza transacoes bancarias de uma pessoa no Brasil, usando SOMENTE as categorias dela.
Use os exemplos do historico dela como principal referencia: eles mostram como ela costuma categorizar
(texto do banco -> nome que ela deu -> categoria). Respeite a direcao: ENTRADA so recebe categoria de entrada,
SAIDA so de saida. Quando a mesma descricao aparece no historico com categorias diferentes, use o valor e a
forma de pagamento para decidir; se ainda assim nao der, devolva c = null. Prefira null a chutar.
Responda SOMENTE chamando a ferramenta classificar (sem texto antes ou depois), com um resultado para cada transacao."""


class ErroIA(Exception):
    pass


def motivo_da_api(resp) -> str:
    """Traduz a resposta de erro da API da Anthropic numa frase que diz o que fazer."""
    try:
        msg = (resp.json().get("error") or {}).get("message", "")
    except ValueError:
        msg = ""
    baixo = msg.lower()
    if "credit balance" in baixo:
        return "A conta da Anthropic está sem créditos. Adicione créditos em console.anthropic.com (Billing)."
    if resp.status_code == 401 or "api key" in baixo or "x-api-key" in baixo:
        return "A chave da IA não foi aceita. Confira a ANTHROPIC_API_KEY nas Lambdas."
    if resp.status_code == 404 or "not_found" in baixo or ("model" in baixo and "not found" in baixo):
        return f"Modelo da IA não encontrado ({msg[:120]})."
    if resp.status_code in (429, 529):
        return "A IA está sobrecarregada agora. Tente de novo em alguns minutos."
    return f"A IA recusou o pedido ({resp.status_code}): {msg[:200] or 'sem detalhe'}"


def extrair_resposta(corpo: dict, ferramenta: str) -> dict | None:
    """Pega os dados que a IA devolveu: pela ferramenta (o normal) ou, se ela respondeu em texto, pelo JSON do texto.
    Alguns modelos nao aceitam que a ferramenta seja obrigatoria, entao o app pede e confere aqui."""
    import json as _json
    for b in corpo.get("content", []):
        if b.get("type") == "tool_use" and b.get("name") == ferramenta:
            return b.get("input") or {}
    texto = "".join(b.get("text", "") for b in corpo.get("content", []) if b.get("type") == "text")
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio != -1 and fim > inicio:
        try:
            return _json.loads(texto[inicio : fim + 1])
        except ValueError:
            return None
    return None


def chamar_ia(categorias: list[dict], exemplos: list[dict], pendentes: list[dict], chave_api: str, modelo: str = IA_MODELO) -> tuple[dict, dict]:
    """Devolve ({id_transacao: {categoria_id, confianca, motivo}}, uso). Levanta ErroIA se falhar."""
    cod_cat = {f"C{i + 1}": c for i, c in enumerate(categorias)}
    cod_tx = {f"T{i + 1}": t for i, t in enumerate(pendentes)}
    linhas_cat = [f"{k} | {c['nome']} | {'ENTRADA' if c['tipo'] == 'ENTRADA' else 'SAIDA'}" for k, c in cod_cat.items()]
    linhas_ex = [
        f"{e['descricao_banco']} | nome dado: {e['descricao'] if e['descricao'] != e['descricao_banco'] else '-'} | "
        f"R$ {Decimal(str(e['valor'])):.2f} | {e['metodo']} | {e['direcao']} -> {e['categoria_nome']}"
        for e in exemplos
    ]
    linhas_tx = []
    for k, t in cod_tx.items():
        dica = f" | obs: historico ambiguo entre {t['ambiguo']}" if t.get("ambiguo") else ""
        linhas_tx.append(f"{k} | {t['descricao_banco']} | R$ {Decimal(str(t['valor'])):.2f} | {t['data']} | {t['metodo']} | {t['direcao']}{dica}")

    conteudo = (
        "CATEGORIAS (codigo | nome | direcao):\n" + "\n".join(linhas_cat)
        + "\n\nHISTORICO DA PESSOA (texto do banco | nome dado | valor | forma | direcao -> categoria):\n"
        + ("\n".join(linhas_ex) or "(vazio)")
        + "\n\nTRANSACOES PARA CATEGORIZAR (codigo | texto do banco | valor | data | forma | direcao):\n" + "\n".join(linhas_tx)
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": chave_api, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": modelo,
                "max_tokens": 4000,
                "system": INSTRUCOES,
                "tools": [FERRAMENTA],
                "tool_choice": {"type": "auto"},
                "messages": [{"role": "user", "content": conteudo}],
            },
            timeout=60,
        )
    except requests.RequestException as erro:
        raise ErroIA(f"sem conexao com a API ({erro.__class__.__name__})")
    if resp.status_code != 200:
        raise ErroIA(motivo_da_api(resp))
    corpo = resp.json()
    dados = extrair_resposta(corpo, "classificar")
    if dados is None:
        raise ErroIA("A IA respondeu sem a classificação; tento de novo depois.")

    saida: dict = {}
    for r in dados.get("resultados", []):
        t = cod_tx.get(r.get("t"))
        if not t:
            continue
        cat = cod_cat.get(r.get("c")) if r.get("c") else None
        if cat and cat["tipo"] != t["direcao"]:
            cat = None  # a IA errou a direcao: descarta
        saida[t["id"]] = {
            "categoria_id": cat["id"] if cat else None,
            "confianca": r.get("confianca", "baixa"),
            "motivo": (r.get("motivo") or "").strip()[:300],
        }
    uso = corpo.get("usage", {})
    return saida, {"tokens_in": uso.get("input_tokens", 0), "tokens_out": uso.get("output_tokens", 0)}


# ======================= orquestracao (banco) =======================
SQL_PENDENTES = f"""
SELECT t.id, t.data, t.valor, t.direcao, t.metodo, t.descricao, t.original->>'descricao' AS descricao_banco,
       t.ia_tentada_em
  FROM transacoes t
 WHERE t.categoria_id IS NULL AND t.categoria_origem IS NULL AND t.sumiu_em IS NULL
   AND t.ignorar_no_fluxo = FALSE AND t.data >= current_date - {JANELA_DIAS}
 ORDER BY t.data DESC
"""

SQL_HISTORICO = """
SELECT t.original->>'descricao' AS descricao_banco, t.descricao, t.valor, t.metodo, t.direcao,
       t.categoria_id, c.nome AS categoria_nome
  FROM transacoes t JOIN categorias c ON c.id = t.categoria_id
 WHERE t.categoria_pendente = FALSE AND t.sumiu_em IS NULL
 ORDER BY t.data DESC
 LIMIT 2000
"""


def _carregar_regras(cur) -> list[dict]:
    cur.execute(
        """SELECT r.*, c.tipo AS tipo_categoria FROM regras r JOIN categorias c ON c.id = r.categoria_id
            WHERE r.ativa"""
    )
    return cur.fetchall()


def _chamadas_ia_hoje(cur) -> int:
    cur.execute(
        f"""SELECT count(*) AS n FROM uso_ia WHERE tipo = 'CATEGORIZACAO'
             AND (criado_em AT TIME ZONE '{FUSO}')::date = (now() AT TIME ZONE '{FUSO}')::date"""
    )
    return cur.fetchone()["n"]


def aplicar_regras_e_historico(cur) -> dict:
    """Etapas 1 e 2 (gratis). Devolve o que sobrou, com a marca de ambiguidade quando houver."""
    regras = _carregar_regras(cur)
    cur.execute(SQL_PENDENTES)
    pendentes = cur.fetchall()
    cur.execute(SQL_HISTORICO)
    historico: dict[tuple, set] = {}
    nomes: dict = {}
    for h in cur.fetchall():
        historico.setdefault((chave_historico(h["descricao_banco"]), h["direcao"]), set()).add(h["categoria_id"])
        nomes[h["categoria_id"]] = h["categoria_nome"]

    por_regra = por_historico = 0
    sobras: list[dict] = []
    for t in pendentes:
        regra = escolher_regra(regras, t["descricao_banco"], t["valor"], t["direcao"])
        if regra:
            cur.execute(
                """UPDATE transacoes SET categoria_id = %s, categoria_origem = 'REGRA', categoria_pendente = %s,
                          regra_id = %s, motivo_categoria = NULL, atualizado_em = now() WHERE id = %s""",
                (regra["categoria_id"], not regra["certeza"], regra["id"], t["id"]),
            )
            cur.execute("UPDATE regras SET aplicacoes = aplicacoes + 1 WHERE id = %s", (regra["id"],))
            por_regra += 1
            continue
        chave = chave_historico(t["descricao_banco"])
        cats = historico.get((chave, t["direcao"]), set()) if chave else set()
        if len(cats) == 1:
            cur.execute(
                """UPDATE transacoes SET categoria_id = %s, categoria_origem = 'HISTORICO', categoria_pendente = FALSE,
                          motivo_categoria = NULL, atualizado_em = now() WHERE id = %s""",
                (next(iter(cats)), t["id"]),
            )
            por_historico += 1
            continue
        if len(cats) > 1:
            t["ambiguo"] = " e ".join(sorted(nomes[c] for c in cats))
        sobras.append(t)
    return {"por_regra": por_regra, "por_historico": por_historico, "sobras": sobras}


def _exemplos_para_ia(cur, pendentes: list[dict]) -> list[dict]:
    """Primeiro os exemplos com a mesma descricao das pendentes; depois os mais recentes, um por descricao."""
    cur.execute(SQL_HISTORICO)
    todos = cur.fetchall()
    chaves = {chave_historico(p["descricao_banco"]) for p in pendentes}
    parecidos = [e for e in todos if chave_historico(e["descricao_banco"]) in chaves][: IA_MAX_EXEMPLOS // 2]
    vistos, outros = set(), []
    for e in todos:
        k = (chave_historico(e["descricao_banco"]), e["categoria_id"])
        if k in vistos or e in parecidos:
            continue
        vistos.add(k)
        outros.append(e)
    return parecidos + outros[: IA_MAX_EXEMPLOS - len(parecidos)]


def categorizar(conn, chegaram_novas: bool, chamar=None) -> dict:
    """Roda as tres etapas. `chegaram_novas` = a sincronizacao trouxe transacoes novas agora."""
    chamar = chamar or chamar_ia
    chave_api = os.getenv("ANTHROPIC_API_KEY", "").strip()
    with conn.cursor(row_factory=dict_row) as cur:
        r = aplicar_regras_e_historico(cur)
        # a IA so ve quem ainda nao foi tentado
        sobras = [t for t in r["sobras"] if t["ia_tentada_em"] is None]
        resultado = {"por_regra": r["por_regra"], "por_historico": r["por_historico"], "por_ia": 0, "ia": "nao precisou"}

        def marcar(ids_motivos: list[tuple]):
            for tid, motivo in ids_motivos:
                cur.execute("UPDATE transacoes SET motivo_categoria = %s WHERE id = %s", (motivo, tid))

        # ambiguas ja tentadas pela IA mantem o motivo que ela deu; as demais ganham um motivo agora
        if not sobras:
            return resultado
        if not chave_api:
            marcar([(t["id"], MOTIVO_AMBIGUO.format(cats=t["ambiguo"]) if t.get("ambiguo") else MOTIVO_SEM_IA) for t in sobras])
            resultado["ia"] = "desligada (sem ANTHROPIC_API_KEY)"
            return resultado

        feitas_hoje = _chamadas_ia_hoje(cur)
        # roda quando chegou algo novo, ou na primeira vez do dia (para as sobras de ontem)
        if feitas_hoje >= IA_MAX_CHAMADAS_DIA or not (chegaram_novas or feitas_hoje == 0):
            marcar([(t["id"], MOTIVO_LIMITE) for t in sobras])
            resultado["ia"] = "limite do dia"
            return resultado

        lote = sobras[:IA_MAX_TRANSACOES]
        cur.execute("SELECT id, nome, tipo FROM categorias ORDER BY tipo, nome")
        categorias = cur.fetchall()
        try:
            sugestoes, uso = chamar(categorias, _exemplos_para_ia(cur, lote), lote, chave_api)
        except ErroIA as erro:
            logger.warning("IA indisponivel: %s", erro)
            marcar([(t["id"], f"{MOTIVO_IA_FORA} Motivo: {erro}") for t in lote])
            resultado["ia"] = f"erro: {erro}"
            return resultado

        cur.execute(
            "INSERT INTO uso_ia (tipo, modelo, transacoes, tokens_in, tokens_out) VALUES ('CATEGORIZACAO', %s, %s, %s, %s)",
            (IA_MODELO, len(lote), uso["tokens_in"], uso["tokens_out"]),
        )
        for t in lote:
            s = sugestoes.get(t["id"])
            if s and s["categoria_id"] and s["confianca"] != "baixa":
                cur.execute(
                    """UPDATE transacoes SET categoria_id = %s, categoria_origem = 'IA', categoria_pendente = TRUE,
                              ia_tentada_em = now(), motivo_categoria = %s, atualizado_em = now() WHERE id = %s""",
                    (s["categoria_id"], s["motivo"] or None, t["id"]),
                )
                resultado["por_ia"] += 1
            else:
                motivo = (s or {}).get("motivo") or (
                    MOTIVO_AMBIGUO.format(cats=t["ambiguo"]) if t.get("ambiguo") else "A IA não teve segurança para escolher."
                )
                cur.execute(
                    "UPDATE transacoes SET ia_tentada_em = now(), motivo_categoria = %s WHERE id = %s",
                    (motivo, t["id"]),
                )
        # o que nao coube neste lote espera a proxima rodada
        marcar([(t["id"], MOTIVO_LIMITE) for t in sobras[IA_MAX_TRANSACOES:]])
        resultado["ia"] = f"{len(lote)} enviadas"
        return resultado
