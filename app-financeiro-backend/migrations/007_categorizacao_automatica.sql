-- =====================================================================
-- 007 - Categorizacao automatica: regras, historico e sugestao da IA
--
-- Ordem em cada transacao nova sem categoria: 1) suas regras  2) seu historico  3) IA (so sugere)
-- Nada aqui mexe em categoria que voce escolheu: so preenche o que esta vazio e nunca foi tocado.
--
-- Rode DEPOIS do 001 a 006 (se ja rodou os seis, rode so este). Pode rodar no SQL Editor do Neon.
-- =====================================================================
BEGIN;

-- ---------- regras ----------
-- O texto e comparado com a descricao ORIGINAL do banco, sem acento e sem diferenca de maiusculas.
CREATE TABLE regras (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  texto           TEXT NOT NULL CHECK (length(trim(texto)) > 0),
  comeca_com      BOOLEAN NOT NULL DEFAULT FALSE,          -- FALSE = "contem"
  excecao         TEXT,                                    -- nao aplica se a descricao tiver este texto
  valores_exatos  NUMERIC(14,2)[],                         -- ex.: {24.90, 39.90}
  valor_min       NUMERIC(14,2),
  valor_max       NUMERIC(14,2),
  categoria_id    UUID NOT NULL REFERENCES categorias(id) ON DELETE CASCADE,
  certeza         BOOLEAN NOT NULL DEFAULT TRUE,           -- FALSE = "provavel": aplica com a marca para conferir
  observacao      TEXT,
  ativa           BOOLEAN NOT NULL DEFAULT TRUE,
  aplicacoes      INT NOT NULL DEFAULT 0,                  -- quantas vezes categorizou algo
  correcoes       INT NOT NULL DEFAULT 0,                  -- quantas dessas voce trocou depois
  criado_em       TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (valor_min IS NULL OR valor_max IS NULL OR valor_min <= valor_max)
);

-- ---------- de onde veio a categoria de cada transacao ----------
ALTER TABLE transacoes
  ADD COLUMN categoria_origem      TEXT CHECK (categoria_origem IN ('MANUAL', 'REGRA', 'HISTORICO', 'IA')),
  ADD COLUMN categoria_pendente    BOOLEAN NOT NULL DEFAULT FALSE,  -- sugestao (IA ou regra provavel) ainda nao confirmada
  ADD COLUMN regra_id              UUID REFERENCES regras(id) ON DELETE SET NULL,
  ADD COLUMN ia_tentada_em         TIMESTAMPTZ,                     -- a IA tenta cada transacao uma vez so
  ADD COLUMN motivo_categoria      TEXT;                            -- o que aparece ao tocar no ✦ ou no x

-- O que voce ja categorizou ate hoje conta como escolha sua (vira historico)
UPDATE transacoes SET categoria_origem = 'MANUAL' WHERE categoria_id IS NOT NULL;

CREATE INDEX transacoes_a_categorizar_idx ON transacoes (data DESC)
  WHERE categoria_id IS NULL AND categoria_origem IS NULL AND sumiu_em IS NULL;

-- ---------- registro de cada chamada da IA (limite diario e custo) ----------
CREATE TABLE uso_ia (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  criado_em     TIMESTAMPTZ NOT NULL DEFAULT now(),
  tipo          TEXT NOT NULL CHECK (tipo IN ('CATEGORIZACAO', 'ANALISE')),
  modelo        TEXT NOT NULL,
  transacoes    INT NOT NULL DEFAULT 0,
  tokens_in     INT NOT NULL DEFAULT 0,
  tokens_out    INT NOT NULL DEFAULT 0
);

-- ---------- regras iniciais (so entram se a categoria existir com esse nome) ----------
INSERT INTO regras (texto, comeca_com, excecao, valores_exatos, valor_min, valor_max, categoria_id, certeza, observacao)
SELECT r.texto, r.comeca_com, r.excecao, r.valores_exatos, r.valor_min, r.valor_max, c.id, r.certeza, r.observacao
FROM (VALUES
  -- gastos
  ('APPLE.COM/BILL',              FALSE, NULL,   '{24.90,39.90}'::NUMERIC[], NULL::NUMERIC, NULL::NUMERIC, 'Gastos da Mãe',         'SAIDA',   TRUE,  'Novelas da mãe'),
  ('APPLE.COM/BILL',              FALSE, NULL,   '{19.90}'::NUMERIC[],       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'iCloud (meu e da mãe)'),
  ('DONA DEJA',                   FALSE, NULL,   NULL,                       NULL,          NULL,          'Alimentação',           'SAIDA',   TRUE,  'Almoço'),
  ('VINY LANCHES',                FALSE, NULL,   NULL,                       NULL,          NULL,          'Alimentação',           'SAIDA',   TRUE,  'Lanche na faculdade'),
  ('UBER',                        FALSE, 'EATS', NULL,                       NULL,          NULL,          'Transporte',            'SAIDA',   TRUE,  'Corridas de Uber (Uber Eats fica de fora)'),
  ('99*',                         TRUE,  'FOOD', NULL,                       NULL,          NULL,          'Transporte',            'SAIDA',   TRUE,  'Corridas de 99 (99Food fica de fora)'),
  ('SPOTIFY',                     FALSE, NULL,   NULL,                       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'Spotify'),
  ('NETFLIX',                     FALSE, NULL,   NULL,                       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'Netflix'),
  ('DL*GOOGLE YOUTUB',            FALSE, NULL,   NULL,                       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'YouTube Premium'),
  ('DL*GOOGLE GOOGLE',            FALSE, NULL,   NULL,                       20,            30,            'Contas Mensais',        'SAIDA',   TRUE,  'Gemini Pro (R$ 23,99)'),
  ('ANTHROPIC',                   FALSE, NULL,   NULL,                       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'Claude'),
  ('CONTORNO DO CORPO',           FALSE, NULL,   NULL,                       NULL,          NULL,          'Contas Mensais',        'SAIDA',   TRUE,  'Academia'),
  ('IFD*',                        TRUE,  NULL,   NULL,                       NULL,          NULL,          'Alimentação',           'SAIDA',   FALSE, 'iFood: pode ser pedido para outra pessoa'),
  -- entradas
  ('CREDITO DE SALARIO',          FALSE, NULL,   NULL,                       NULL,          NULL,          'Salário',               'ENTRADA', TRUE,  'Salário'),
  ('PIX RECEBIDO OLDA SUELY',     FALSE, NULL,   NULL,                       1090,          1130,          'Salário',               'ENTRADA', FALSE, 'Vale-refeição (normalmente R$ 1.110)'),
  ('PIX RECEBIDO OLDA SUELY',     FALSE, NULL,   NULL,                       NULL,          NULL,          'Reembolsos e Estornos', 'ENTRADA', TRUE,  'Reembolsos da mãe'),
  ('PIX RECEBIDO SOFIA MEDEIROS', FALSE, NULL,   NULL,                       NULL,          NULL,          'Reembolsos e Estornos', 'ENTRADA', TRUE,  'Parte da Sofia no Gemini'),
  ('PIX RECEBIDO',                FALSE, NULL,   NULL,                       NULL,          NULL,          'Reembolsos e Estornos', 'ENTRADA', FALSE, 'Outros PIX recebidos')
) AS r(texto, comeca_com, excecao, valores_exatos, valor_min, valor_max, categoria, tipo, certeza, observacao)
JOIN categorias c ON lower(c.nome) = lower(r.categoria) AND c.tipo = r.tipo;

COMMIT;
