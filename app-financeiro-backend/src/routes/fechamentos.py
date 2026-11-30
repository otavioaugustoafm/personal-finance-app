"""Data de fechamento da fatura de cada periodo (o fim do "mes" do painel), definida por voce."""
import logging
from datetime import date

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from psycopg.rows import dict_row
from pydantic import BaseModel

from src.database import get_db_connection
from src.dependencies import exigir_acesso

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/fechamentos", tags=["Fechamentos"], dependencies=[Depends(exigir_acesso)])

PERIODO = r"^[0-9]{4}-(0[1-9]|1[0-2])$"


class FechamentoIn(BaseModel):
    fechamento: date


def _erro_interno(erro: Exception) -> HTTPException:
    logger.exception("Erro no banco ao tratar fechamentos: %s", erro)
    return HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao acessar o banco de dados.")


def _validar(periodo: str, fechamento: date) -> None:
    """O fechamento de 'novembro' tem de cair entre o dia 15 de outubro e o dia 15 de dezembro."""
    ano, mes = int(periodo[:4]), int(periodo[5:])
    anterior = date(ano - 1, 12, 15) if mes == 1 else date(ano, mes - 1, 15)
    seguinte = date(ano + 1, 1, 15) if mes == 12 else date(ano, mes + 1, 15)
    if not anterior <= fechamento <= seguinte:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"O fechamento deste periodo precisa ficar entre {anterior:%d/%m} e {seguinte:%d/%m}.",
        )


@router.get("")
def listar():
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT periodo, fechamento FROM fechamentos ORDER BY periodo")
            return {"fechamentos": cur.fetchall()}
    except psycopg.Error as erro:
        raise _erro_interno(erro)


@router.put("/{periodo}")
def definir(payload: FechamentoIn, periodo: str = Path(pattern=PERIODO)):
    _validar(periodo, payload.fechamento)
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """INSERT INTO fechamentos (periodo, fechamento) VALUES (%s, %s)
                   ON CONFLICT (periodo) DO UPDATE SET fechamento = EXCLUDED.fechamento, atualizado_em = now()
                   RETURNING periodo, fechamento""",
                (periodo, payload.fechamento),
            )
            return cur.fetchone()
    except psycopg.Error as erro:
        raise _erro_interno(erro)


@router.delete("/{periodo}", status_code=status.HTTP_204_NO_CONTENT)
def voltar_ao_padrao(periodo: str = Path(pattern=PERIODO)):
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM fechamentos WHERE periodo = %s", (periodo,))
    except psycopg.Error as erro:
        raise _erro_interno(erro)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
