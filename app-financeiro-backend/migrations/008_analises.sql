-- =====================================================================
-- 008 - Analise do periodo feita pela IA (so quando voce aperta o botao)
--
-- Guarda a ultima analise de cada periodo: reabrir nao custa nada.
-- Rode DEPOIS do 001 a 007 (se ja rodou os sete, rode so este). Pode rodar no SQL Editor do Neon.
-- =====================================================================
BEGIN;

CREATE TABLE analises (
  periodo     CHAR(7) PRIMARY KEY CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  criado_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
  modelo      TEXT NOT NULL,
  numeros     JSONB NOT NULL,   -- contas feitas no backend (gasto real, projecao...): nao dependem da IA
  texto       JSONB NOT NULL    -- o que a IA escreveu (resumo e destaques)
);

COMMIT;
