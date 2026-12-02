"""Analise do periodo com IA: GET devolve a ultima salva (gratis); POST gera uma nova (custa ~US$ 0,05)."""
import logging
from datetime import date, datetime, timedelta, timezone

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Path, status
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, model_validator

from src.analise import ErroAnalise, analisar
from src.database import get_db_connection
from src.dependencies import exigir_acesso

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/analises", tags=["Analises"], dependencies=[Depends(exigir_acesso)])

PERIODO = r"^[0-9]{4}-(0[1-9]|1[0-2])$"
FUSO_BRASILIA = timezone(timedelta(hours=-3))


class Intervalo(BaseModel):
    de: date
    ate: date


class PedidoAnalise(BaseModel):
    """O painel manda os intervalos porque e ele que sabe os fechamentos de cada mes.
    intervalos[0] = periodo analisado; depois, ate 3 periodos anteriores."""
    intervalos: list[Intervalo] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def _coerentes(self):
        for i in self.intervalos:
            if i.de > i.ate or (i.ate - i.de).days > 62:
                raise ValueError("Intervalo de periodo invalido.")
        return self


@router.get("/{periodo}")
def ultima(periodo: str = Path(pattern=PERIODO)):
    try:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT periodo, criado_em, modelo, numeros, texto FROM analises WHERE periodo = %s", (periodo,))
            return {"analise": cur.fetchone()}
    except psycopg.Error:
        logger.exception("Erro ao ler analise")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao acessar o banco de dados.")


@router.post("/{periodo}")
def gerar(payload: PedidoAnalise, periodo: str = Path(pattern=PERIODO)):
    hoje = datetime.now(FUSO_BRASILIA).date()
    try:
        with get_db_connection() as conn:
            return {"analise": analisar(conn, periodo, [(i.de, i.ate) for i in payload.intervalos], hoje)}
    except ErroAnalise as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(erro))
    except psycopg.Error:
        logger.exception("Erro ao gerar analise")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao acessar o banco de dados.")
