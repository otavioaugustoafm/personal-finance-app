-- =====================================================================
-- 006 - Data de fechamento da fatura definida por voce, periodo a periodo
--
-- O "mes" do painel vai do dia seguinte ao fechamento anterior ate o fechamento deste periodo.
-- Sem linha aqui, o painel usa o padrao (dia 26: novembro = 27/10 a 26/11).
-- periodo = 'AAAA-MM' (o mes que da nome ao periodo), igual as previsoes.
--
-- Rode DEPOIS do 001 a 005 (se ja rodou os cinco, rode so este). Pode rodar no SQL Editor do Neon.
-- =====================================================================
BEGIN;

CREATE TABLE fechamentos (
  periodo        CHAR(7) PRIMARY KEY CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  fechamento     DATE NOT NULL,
  atualizado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMIT;
