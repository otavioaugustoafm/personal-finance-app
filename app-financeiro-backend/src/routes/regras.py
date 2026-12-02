"""Regras de categorizacao automatica (ver src/categorizacao.py)."""
import logging
from decimal import Decimal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response, status
from psycopg.errors import ForeignKeyViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator, model_validator

from src.categorizacao import aplicar_regras_e_historico
from src.database import get_db_connection
from src.dependencies import exigir_acesso

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/regras", tags=["Regras"], dependencies=[Depends(exigir_acesso)])

COLUNAS = """r.id, r.texto, r.comeca_com, r.excecao, r.valores_exatos, r.valor_min, r.valor_max,
             r.categoria_id, c.nome AS categoria_nome, c.cor AS categoria_cor, c.tipo AS categoria_tipo,
             r.certeza, r.observacao, r.ativa, r.aplicacoes, r.correcoes"""


def _texto_opcional(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


class RegraIn(BaseModel):
    texto: str = Field(min_length=1, max_length=120)
    comeca_com: bool = False
    excecao: str | None = Field(default=None, max_length=120)
    valores_exatos: list[Decimal] | None = Field(default=None, max_length=10)
    valor_min: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    valor_max: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    categoria_id: UUID
    certeza: bool = True
    observacao: str | None = Field(default=None, max_length=200)

    _limpar = field_validator("excecao", "observacao")(_texto_opcional)

    @field_validator("texto")
    @classmethod
    def _texto(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Use pelo menos 2 caracteres, para a regra nao pegar compras demais.")
        return v

    @model_validator(mode="after")
    def _valores(self):
        if self.valor_min is not None and self.valor_max is not None and self.valor_min > self.valor_max:
            raise ValueError("O valor minimo nao pode ser maior que o maximo.")
        if self.valores_exatos == []:
            self.valores_exatos = None
        return self


class RegraUpdate(BaseModel):
    ativa: bool | None = None
    certeza: bool | None = None
    observacao: str | None = Field(default=None, max_length=200)
    zerar_placar: bool | None = None


def _erro_interno(erro: Exception) -> HTTPException:
    logger.exception("Erro no banco em regras: %s", erro)
    return HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao acessar o banco de dados.")


def _linha(cur, regra_id):
    cur.execute(f"SELECT {COLUNAS} FROM regras r JOIN categorias c ON c.id = r.categoria_id WHERE r.id = %s", (regra_id,))
    return cur.fetchone()


@router.get("")
def listar():
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT {COLUNAS} FROM regras r JOIN categorias c ON c.id = r.categoria_id ORDER BY c.tipo DESC, c.nome, r.texto")
            return {"regras": cur.fetchall()}
    except psycopg.Error as erro:
        raise _erro_interno(erro)


@router.post("", status_code=status.HTTP_201_CREATED)
def criar(payload: RegraIn):
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """INSERT INTO regras (texto, comeca_com, excecao, valores_exatos, valor_min, valor_max, categoria_id, certeza, observacao)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (payload.texto, payload.comeca_com, payload.excecao, payload.valores_exatos, payload.valor_min,
                 payload.valor_max, payload.categoria_id, payload.certeza, payload.observacao),
            )
            return _linha(cur, cur.fetchone()["id"])
    except ForeignKeyViolation:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Categoria nao encontrada.")
    except psycopg.Error as erro:
        raise _erro_interno(erro)


@router.patch("/{regra_id}")
def atualizar(regra_id: UUID, payload: RegraUpdate):
    sets, valores = [], []
    for campo in ("ativa", "certeza", "observacao"):
        if campo in payload.model_fields_set and (campo == "observacao" or getattr(payload, campo) is not None):
            sets.append(f"{campo} = %s")
            valores.append(_texto_opcional(payload.observacao) if campo == "observacao" else getattr(payload, campo))
    if payload.zerar_placar:
        sets += ["aplicacoes = 0", "correcoes = 0"]
    if not sets:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Nada para atualizar.")
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"UPDATE regras SET {', '.join(sets)} WHERE id = %s", valores + [regra_id])
            if cur.rowcount == 0:
                raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Regra nao encontrada.")
            return _linha(cur, regra_id)
    except psycopg.Error as erro:
        raise _erro_interno(erro)


@router.delete("/{regra_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir(regra_id: UUID):
    """As transacoes que a regra ja categorizou mantem a categoria."""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM regras WHERE id = %s", (regra_id,))
    except psycopg.Error as erro:
        raise _erro_interno(erro)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/aplicar")
def aplicar_agora():
    """Aplica regras e historico (sem IA, sem custo) em tudo o que esta sem categoria e nunca foi tocado."""
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            r = aplicar_regras_e_historico(cur)
            return {"por_regra": r["por_regra"], "por_historico": r["por_historico"], "sem_categoria": len(r["sobras"])}
    except psycopg.Error as erro:
        raise _erro_interno(erro)
