-- =====================================================================
-- SISTEMA DE OFICINA MECÂNICA – ESTRUTURA DO BANCO (PostgreSQL 11+)
--
-- Substitui os arquivos JSON do app.py:
--   estoque.json       -> peca
--   consertos.json     -> conserto + item_conserto + comentario_conserto
--   movimentacoes.json -> movimentacao_estoque
--
-- Ordem do script: tabelas -> índices -> triggers -> views.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. PEÇAS (estoque)
-- ---------------------------------------------------------------------
CREATE TABLE peca (
    id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome         VARCHAR(120)  NOT NULL,
    quantidade   INTEGER       NOT NULL DEFAULT 0,
    preco_custo  NUMERIC(12,2) NOT NULL,             -- quanto a oficina paga
    preco_venda  NUMERIC(12,2) NOT NULL,             -- quanto o cliente paga
    -- Peça com histórico nunca é apagada com DELETE (fk_mov_peca é RESTRICT).
    -- "Excluir" = ativo false; o app esconde nas listas (WHERE ativo).
    ativo        BOOLEAN       NOT NULL DEFAULT true,
    CONSTRAINT ck_peca_nome_preenchido CHECK (btrim(nome) <> ''),
    CONSTRAINT ck_peca_quantidade      CHECK (quantidade >= 0),
    CONSTRAINT ck_peca_preco_custo     CHECK (preco_custo >= 0),
    CONSTRAINT ck_peca_preco_venda     CHECK (preco_venda >= 0)
);

-- "Filtro de Óleo" e "filtro de óleo" são a mesma peça (vale também
-- para inativas: para reutilizar o nome, reative a peça).
CREATE UNIQUE INDEX uq_peca_nome ON peca (lower(nome));

-- ---------------------------------------------------------------------
-- 2. CONSERTOS (atendimentos)
-- ---------------------------------------------------------------------
CREATE TABLE conserto (
    id             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente        VARCHAR(120)  NOT NULL,
    veiculo        VARCHAR(120)  NOT NULL,   -- "modelo/placa"
    mecanico       VARCHAR(120)  NOT NULL,
    problema       TEXT          NOT NULL,
    situacao       VARCHAR(20)   NOT NULL DEFAULT 'Pendente',
    mao_de_obra    NUMERIC(12,2) NOT NULL DEFAULT 0,
    valor_total    NUMERIC(12,2),            -- peças + mão de obra, gravado só ao concluir
    data_entrada   TIMESTAMP(0)  NOT NULL DEFAULT now(),
    data_conclusao TIMESTAMP(0),             -- NULL até concluir
    CONSTRAINT ck_conserto_cliente   CHECK (btrim(cliente)  <> ''),
    CONSTRAINT ck_conserto_veiculo   CHECK (btrim(veiculo)  <> ''),
    CONSTRAINT ck_conserto_mecanico  CHECK (btrim(mecanico) <> ''),
    CONSTRAINT ck_conserto_problema  CHECK (btrim(problema) <> ''),
    CONSTRAINT ck_conserto_situacao  CHECK (situacao IN ('Pendente', 'Em execução', 'Concluído', 'Cancelado')),
    CONSTRAINT ck_conserto_mao_obra  CHECK (mao_de_obra >= 0),
    -- valor_total existe se, e somente se, o conserto está concluído
    -- (Cancelado, Pendente e Em execução ficam sem valor).
    CONSTRAINT ck_conserto_valor_total CHECK (
        (situacao = 'Concluído' AND valor_total IS NOT NULL AND valor_total >= mao_de_obra)
        OR
        (situacao <> 'Concluído' AND valor_total IS NULL)
    ),
    -- data_conclusao existe se, e somente se, o conserto está concluído
    CONSTRAINT ck_conserto_conclusao CHECK (
        (situacao = 'Concluído' AND data_conclusao IS NOT NULL AND data_conclusao >= data_entrada)
        OR
        (situacao <> 'Concluído' AND data_conclusao IS NULL)
    )
);

CREATE INDEX ix_conserto_situacao     ON conserto (situacao);
CREATE INDEX ix_conserto_data_entrada ON conserto (data_entrada DESC);

-- ---------------------------------------------------------------------
-- 3. PEÇAS USADAS EM CADA CONSERTO (relação N:N)
--    preco_unitario guarda o preço de venda NO MOMENTO do uso.
-- ---------------------------------------------------------------------
CREATE TABLE item_conserto (
    id             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conserto_id    INTEGER       NOT NULL,
    peca_id        INTEGER       NOT NULL,
    quantidade     INTEGER       NOT NULL,
    preco_unitario NUMERIC(12,2) NOT NULL,
    CONSTRAINT fk_item_conserto
        FOREIGN KEY (conserto_id) REFERENCES conserto (id) ON DELETE CASCADE,
    CONSTRAINT fk_item_peca
        FOREIGN KEY (peca_id) REFERENCES peca (id) ON DELETE RESTRICT,
    CONSTRAINT ck_item_quantidade CHECK (quantidade > 0),
    CONSTRAINT ck_item_preco      CHECK (preco_unitario >= 0)
);

-- O PostgreSQL NÃO cria índice automático em chave estrangeira.
CREATE INDEX ix_item_conserto ON item_conserto (conserto_id);
CREATE INDEX ix_item_peca     ON item_conserto (peca_id);

-- ---------------------------------------------------------------------
-- 4. COMENTÁRIOS DO MECÂNICO
-- ---------------------------------------------------------------------
CREATE TABLE comentario_conserto (
    id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conserto_id INTEGER      NOT NULL,
    mecanico    VARCHAR(120) NOT NULL,   -- quem escreveu (pode ser diferente do responsável)
    texto       TEXT         NOT NULL,
    data_hora   TIMESTAMP(0) NOT NULL DEFAULT now(),
    CONSTRAINT fk_comentario_conserto
        FOREIGN KEY (conserto_id) REFERENCES conserto (id) ON DELETE CASCADE,
    CONSTRAINT ck_comentario_mecanico CHECK (btrim(mecanico) <> ''),
    CONSTRAINT ck_comentario_texto    CHECK (btrim(texto)    <> '')
);

CREATE INDEX ix_comentario_conserto ON comentario_conserto (conserto_id, data_hora);

-- ---------------------------------------------------------------------
-- 5. HISTÓRICO DE MOVIMENTAÇÕES DO ESTOQUE
--    conserto_id é preenchido nas saídas/devoluções ligadas a um conserto.
-- ---------------------------------------------------------------------
CREATE TABLE movimentacao_estoque (
    id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    peca_id     INTEGER      NOT NULL,
    conserto_id INTEGER,                      -- NULL: compra de peças, ou conserto já excluído
    tipo        VARCHAR(10)  NOT NULL,        -- 'Entrada' ou 'Saída'
    quantidade  INTEGER      NOT NULL,
    motivo      VARCHAR(200) NOT NULL,
    data_hora   TIMESTAMP(0) NOT NULL DEFAULT now(),
    CONSTRAINT fk_mov_peca
        FOREIGN KEY (peca_id) REFERENCES peca (id) ON DELETE RESTRICT,
    -- Se o conserto for apagado, o histórico permanece e só perde o vínculo.
    CONSTRAINT fk_mov_conserto
        FOREIGN KEY (conserto_id) REFERENCES conserto (id) ON DELETE SET NULL,
    CONSTRAINT ck_mov_tipo       CHECK (tipo IN ('Entrada', 'Saída')),
    CONSTRAINT ck_mov_quantidade CHECK (quantidade > 0),
    CONSTRAINT ck_mov_motivo     CHECK (btrim(motivo) <> '')
);

CREATE INDEX ix_mov_peca      ON movimentacao_estoque (peca_id);
CREATE INDEX ix_mov_conserto  ON movimentacao_estoque (conserto_id);
CREATE INDEX ix_mov_data_hora ON movimentacao_estoque (data_hora DESC);

-- ---------------------------------------------------------------------
-- 6. REGRAS DE NEGÓCIO NO BANCO (o banco é a última barreira)
-- ---------------------------------------------------------------------

-- 6.1 Conserto fechado (Concluído ou Cancelado) não aceita INSERT, UPDATE
--     nem DELETE de itens e comentários.
--     Na exclusão em cascata de um conserto, a linha dele já sumiu quando
--     este gatilho roda: v_situacao fica NULL e a exclusão é permitida
--     (quem protege o conserto em si é a trigger 6.6).
CREATE OR REPLACE FUNCTION fn_bloquear_conserto_fechado()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_id       INTEGER;
    v_situacao VARCHAR(20);
BEGIN
    IF TG_OP = 'DELETE' THEN v_id := OLD.conserto_id; ELSE v_id := NEW.conserto_id; END IF;

    -- FOR SHARE impede que o conserto seja fechado por outra transação
    -- enquanto este registro está sendo gravado.
    SELECT situacao INTO v_situacao FROM conserto WHERE id = v_id FOR SHARE;

    IF v_situacao IN ('Concluído', 'Cancelado') THEN
        RAISE EXCEPTION 'O conserto % está % e não aceita alterações.', v_id, lower(v_situacao);
    END IF;

    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_item_conserto_bloqueio
    BEFORE INSERT OR UPDATE OR DELETE ON item_conserto
    FOR EACH ROW EXECUTE FUNCTION fn_bloquear_conserto_fechado();

CREATE TRIGGER trg_comentario_bloqueio
    BEFORE INSERT OR UPDATE OR DELETE ON comentario_conserto
    FOR EACH ROW EXECUTE FUNCTION fn_bloquear_conserto_fechado();

-- 6.2 Item não é editado: para trocar peça ou quantidade, remove-se e
--     adiciona-se de novo. Assim a baixa de estoque sempre bate com os itens.
CREATE OR REPLACE FUNCTION fn_item_nao_editavel()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Item de conserto não pode ser alterado: remova o item e adicione novamente.';
END;
$$;

CREATE TRIGGER trg_item_conserto_sem_update
    BEFORE UPDATE ON item_conserto
    FOR EACH ROW EXECUTE FUNCTION fn_item_nao_editavel();

-- 6.3 Baixa de estoque automática ao ADICIONAR um item.
--     FOR UPDATE trava a linha da peça: duas pessoas usando a última
--     unidade ao mesmo tempo não se atropelam.
--     O app NÃO deve descontar estoque nem gravar a "Saída": basta inserir
--     em item_conserto.
CREATE OR REPLACE FUNCTION fn_item_baixar_estoque()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_nome  VARCHAR(120);
    v_qtd   INTEGER;
    v_ativo BOOLEAN;
BEGIN
    SELECT nome, quantidade, ativo INTO v_nome, v_qtd, v_ativo
      FROM peca WHERE id = NEW.peca_id FOR UPDATE;

    IF NOT v_ativo THEN
        RAISE EXCEPTION 'A peça "%" está inativa e não pode ser usada.', v_nome;
    END IF;
    IF v_qtd < NEW.quantidade THEN
        RAISE EXCEPTION 'Estoque insuficiente de "%": disponível %, pedido %.',
                        v_nome, v_qtd, NEW.quantidade;
    END IF;

    UPDATE peca SET quantidade = quantidade - NEW.quantidade WHERE id = NEW.peca_id;

    INSERT INTO movimentacao_estoque (peca_id, conserto_id, tipo, quantidade, motivo)
    VALUES (NEW.peca_id, NEW.conserto_id, 'Saída', NEW.quantidade,
            'Uso no conserto #' || NEW.conserto_id);
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_item_baixar_estoque
    AFTER INSERT ON item_conserto
    FOR EACH ROW EXECUTE FUNCTION fn_item_baixar_estoque();

-- 6.4 Devolução ao estoque ao REMOVER um item de conserto em aberto.
--     Se o conserto inteiro está sendo excluído, a linha dele já sumiu
--     (FOUND é falso) e a devolução é feita pela trigger 6.6 (evita devolver 2x).
CREATE OR REPLACE FUNCTION fn_item_devolver_estoque()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM 1 FROM conserto WHERE id = OLD.conserto_id;
    IF FOUND THEN
        -- ativo = true: se a peça estava "excluída", ela volta a aparecer no estoque.
        UPDATE peca SET quantidade = quantidade + OLD.quantidade, ativo = true
         WHERE id = OLD.peca_id;

        INSERT INTO movimentacao_estoque (peca_id, conserto_id, tipo, quantidade, motivo)
        VALUES (OLD.peca_id, OLD.conserto_id, 'Entrada', OLD.quantidade,
                'Estorno: item removido do conserto #' || OLD.conserto_id);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_item_devolver_estoque
    AFTER DELETE ON item_conserto
    FOR EACH ROW EXECUTE FUNCTION fn_item_devolver_estoque();

-- 6.5 Ao concluir um conserto, grava o valor final (peças + mão de obra)
--     uma única vez. Roda ANTES do UPDATE, então o CHECK já o encontra preenchido.
CREATE OR REPLACE FUNCTION fn_fechar_valor_conserto()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.valor_total := NEW.mao_de_obra + COALESCE(
        (SELECT SUM(quantidade * preco_unitario)
           FROM item_conserto
          WHERE conserto_id = NEW.id), 0);
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_conserto_fechar_valor
    BEFORE UPDATE OF situacao ON conserto
    FOR EACH ROW
    WHEN (NEW.situacao = 'Concluído' AND OLD.situacao <> 'Concluído')
    EXECUTE FUNCTION fn_fechar_valor_conserto();

-- 6.6 Regras do próprio conserto -------------------------------------

-- 6.6a Conserto fechado é imutável: não muda situação, mão de obra, nada.
--      Impede Concluído -> Cancelado (o faturamento fica protegido) e
--      mudar a mão de obra depois de concluído.
CREATE OR REPLACE FUNCTION fn_conserto_imutavel()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'O conserto % está % e não pode ser alterado.',
                    OLD.id, lower(OLD.situacao);
END;
$$;

CREATE TRIGGER trg_conserto_imutavel
    BEFORE UPDATE ON conserto
    FOR EACH ROW
    WHEN (OLD.situacao IN ('Concluído', 'Cancelado'))
    EXECUTE FUNCTION fn_conserto_imutavel();

-- 6.6b Cancelar (Pendente ou Em execução -> Cancelado): devolve as peças.
--      Os itens continuam gravados, como histórico do que havia sido usado.
CREATE OR REPLACE FUNCTION fn_conserto_cancelar()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    r RECORD;
BEGIN
    -- Agrupa por peça: o mesmo conserto pode ter a mesma peça em várias linhas.
    FOR r IN
        SELECT peca_id, SUM(quantidade)::INTEGER AS qtd
          FROM item_conserto
         WHERE conserto_id = OLD.id
         GROUP BY peca_id
         ORDER BY peca_id   -- ordem fixa evita deadlock entre cancelamentos simultâneos
    LOOP
        -- ativo = true: peça "excluída" volta a aparecer ao receber a devolução.
        UPDATE peca SET quantidade = quantidade + r.qtd, ativo = true WHERE id = r.peca_id;

        INSERT INTO movimentacao_estoque (peca_id, conserto_id, tipo, quantidade, motivo)
        VALUES (r.peca_id, OLD.id, 'Entrada', r.qtd,
                'Estorno: conserto #' || OLD.id || ' cancelado');
    END LOOP;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_conserto_cancelar
    BEFORE UPDATE OF situacao ON conserto
    FOR EACH ROW
    WHEN (OLD.situacao IN ('Pendente', 'Em execução') AND NEW.situacao = 'Cancelado')
    EXECUTE FUNCTION fn_conserto_cancelar();

-- 6.6c Excluir conserto:
--      Concluído -> proibido (preserva o faturamento)
--      Cancelado -> permitido, sem devolver de novo (já devolveu ao cancelar)
--      Em aberto -> devolve as peças ao estoque
--      BEFORE DELETE porque o CASCADE só apaga os itens depois.
CREATE OR REPLACE FUNCTION fn_devolver_estoque_conserto()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    r RECORD;
BEGIN
    IF OLD.situacao = 'Concluído' THEN
        RAISE EXCEPTION 'O conserto % está concluído e não pode ser excluído.', OLD.id;
    END IF;

    IF OLD.situacao <> 'Cancelado' THEN
        FOR r IN
            SELECT peca_id, SUM(quantidade)::INTEGER AS qtd
              FROM item_conserto
             WHERE conserto_id = OLD.id
             GROUP BY peca_id
             ORDER BY peca_id
        LOOP
            -- ativo = true: peça "excluída" volta a aparecer ao receber a devolução.
            UPDATE peca SET quantidade = quantidade + r.qtd, ativo = true WHERE id = r.peca_id;

            -- conserto_id fica NULL: esse conserto está sendo apagado.
            INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
            VALUES (r.peca_id, 'Entrada', r.qtd,
                    'Estorno: conserto #' || OLD.id || ' excluído');
        END LOOP;
    END IF;
    RETURN OLD;
END;
$$;

CREATE TRIGGER trg_conserto_devolver_estoque
    BEFORE DELETE ON conserto
    FOR EACH ROW EXECUTE FUNCTION fn_devolver_estoque_conserto();

-- ---------------------------------------------------------------------
-- 7. VIEWS (cálculos que o app fazia em Python)
-- ---------------------------------------------------------------------

-- Total de peças e total geral de cada conserto, calculado na hora.
-- Serve para consertos em aberto; nos concluídos vale conserto.valor_total.
CREATE VIEW vw_conserto_totais AS
SELECT c.id AS conserto_id,
       c.situacao,
       c.mao_de_obra,
       COALESCE(SUM(i.quantidade * i.preco_unitario), 0)::NUMERIC(12,2) AS total_pecas,
       (COALESCE(SUM(i.quantidade * i.preco_unitario), 0) + c.mao_de_obra)::NUMERIC(12,2) AS total
  FROM conserto c
  LEFT JOIN item_conserto i ON i.conserto_id = c.id
 GROUP BY c.id;

-- Histórico exibido na tela "Histórico do estoque" (mais recente primeiro)
CREATE VIEW vw_historico_estoque AS
SELECT m.id,
       m.data_hora,
       m.tipo,
       p.nome AS nome_peca,
       m.quantidade,
       m.motivo,
       m.conserto_id
  FROM movimentacao_estoque m
  JOIN peca p ON p.id = m.peca_id
 ORDER BY m.data_hora DESC, m.id DESC;

-- Indicadores da página inicial (uma única linha).
-- Faturamento conta só os Concluídos; Cancelado não entra.
-- O valor do estoque usa o preço de CUSTO e inclui peças inativas.
CREATE VIEW vw_resumo_oficina AS
SELECT (SELECT COUNT(*) FROM conserto)                               AS total_consertos,
       (SELECT COUNT(*) FROM conserto WHERE situacao = 'Pendente')    AS pendentes,
       (SELECT COUNT(*) FROM conserto WHERE situacao = 'Em execução') AS em_execucao,
       (SELECT COUNT(*) FROM conserto WHERE situacao = 'Concluído')   AS concluidos,
       COALESCE((SELECT SUM(valor_total) FROM conserto
                  WHERE situacao = 'Concluído'), 0)                   AS faturamento,
       COALESCE((SELECT SUM(quantidade * preco_custo) FROM peca), 0)  AS valor_estoque,
       (SELECT COUNT(*) FROM conserto WHERE situacao = 'Cancelado')   AS cancelados;