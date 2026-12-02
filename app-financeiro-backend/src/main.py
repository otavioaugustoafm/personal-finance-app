from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum

from src.config import ALLOWED_ORIGINS, validar_config_api
from src.routes import analises, auth, categorias, contas, fechamentos, previsoes, regras, sincronizacao, transacoes

validar_config_api()

app = FastAPI(title="API Financeira")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router)
app.include_router(categorias.router)
app.include_router(contas.router)
app.include_router(transacoes.router)
app.include_router(previsoes.router)
app.include_router(fechamentos.router)
app.include_router(regras.router)
app.include_router(analises.router)
app.include_router(sincronizacao.router)


@app.get("/")
def health_check():
    return {"status": "ok"}


# Ponto de entrada da AWS Lambda
handler = Mangum(app)
