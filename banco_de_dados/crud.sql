-- =====================================================================
-- SISTEMA DE OFICINA MECÂNICA – CRUD (PostgreSQL 11+)
--
-- Comandos de cadastro (CREATE), consulta (READ), atualização (UPDATE)
-- e exclusão (DELETE) sobre as tabelas do estrutura.sql.
-- Sem valores fixos: tudo que começa com ":" é um parâmetro.
--   Ex.: :nome, :quantidade, :conserto_id
-- No app.py, cada parâmetro vira um %s do psycopg2.
-- No psql, use  \set nome 'Filtro de Óleo'  e  :'nome'  para textos.
--
-- O QUE O BANCO FAZ SOZINHO (triggers do estrutura.sql)
--   * INSERT em item_conserto  -> baixa o estoque e grava a "Saída".
--   * DELETE em item_conserto  -> devolve ao estoque e grava a "Entrada".
--   * Cancelar um conserto     -> devolve todas as peças ao estoque.
--   * Concluir um conserto     -> preenche valor_total.
--   * Conserto Concluído/Cancelado fica protegido contra alterações.
--   O que NÃO é automático (precisa gravar movimentacao_estoque junto):
--   cadastro, reposição, ajuste e exclusão de peça.
--
-- REGRAS QUE O app.py APLICA (e que este arquivo repete)
--   * Cadastro de peça: o app procura o nome antes (2.2, busca por nome
--     com inativas). Não existe -> 1.1. Existe -> 3.1 (soma ao estoque,
--     atualiza preços e reativa a peça se ela estava excluída).
--   * Peça "excluída" (ativo = false) que recebe devolução ao cancelar um
--     conserto (3.7) ou ao remover um item (4.1) volta a ficar ativa.
--   * Edição de peça (3.2) pode mudar a quantidade; a diferença vira
--     Entrada ou Saída no histórico.
--   * Item de conserto é removido pelo id da linha (item_id), nunca pela
--     posição na lista.
--   Onde há mais de um comando numa mesma operação, execute todos na mesma
--   transação (no app.py, um único "with self._cursor()").
-- =====================================================================


-- =====================================================================
-- 1. CREATE (INSERT)
-- =====================================================================

-- 1.1 Cadastrar peça + registrar a "Entrada" inicial
WITH nova AS (
    INSERT INTO peca (nome, quantidade, preco_custo, preco_venda)
    VALUES (:nome, :quantidade, :preco_custo, :preco_venda)
    RETURNING id, quantidade
)
INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
SELECT id, 'Entrada', quantidade, 'Cadastro inicial'
  FROM nova;

-- 1.2 Cadastrar conserto (situacao 'Pendente', mao_de_obra 0 e data_entrada
--     agora são os valores padrão da tabela)
INSERT INTO conserto (cliente, veiculo, mecanico, problema)
VALUES (:cliente, :veiculo, :mecanico, :problema)
RETURNING id;

-- 1.3 Usar peça em um conserto (a trigger confere e baixa o estoque).
--     O preço de venda atual é copiado para preco_unitario.
INSERT INTO item_conserto (conserto_id, peca_id, quantidade, preco_unitario)
SELECT :conserto_id, p.id, :quantidade, p.preco_venda
  FROM peca p
 WHERE p.id = :peca_id AND p.ativo;

-- Ao usar a primeira peça, o sistema passa o conserto para "Em execução"
UPDATE conserto
   SET situacao = 'Em execução'
 WHERE id = :conserto_id AND situacao = 'Pendente';

-- 1.4 Comentário do mecânico
INSERT INTO comentario_conserto (conserto_id, mecanico, texto)
VALUES (:conserto_id, :mecanico, :texto);


-- =====================================================================
-- 2. READ (SELECT)
-- =====================================================================

-- 2.1 Peças ativas do estoque
SELECT id, nome, quantidade, preco_custo, preco_venda
  FROM peca
 WHERE ativo
 ORDER BY id;

-- 2.2 Uma peça pelo id / peças pelo nome
SELECT id, nome, quantidade, preco_custo, preco_venda
  FROM peca
 WHERE id = :peca_id AND ativo;

SELECT id, nome, quantidade, preco_venda
  FROM peca
 WHERE nome ILIKE '%' || :termo || '%' AND ativo;

-- Peça pelo nome exato, ativa ou não (usado antes de cadastrar/repor)
SELECT id, nome, ativo
  FROM peca
 WHERE lower(nome) = lower(:nome);

-- 2.3 Valor do estoque (custo x quantidade)
SELECT COALESCE(SUM(quantidade * preco_custo), 0) AS valor_estoque
  FROM peca;

-- 2.4 Listar consertos
SELECT id, cliente, veiculo, mecanico, problema, situacao, data_entrada
  FROM conserto
 ORDER BY id;

-- Filtrar por situação
SELECT id, cliente, veiculo, situacao
  FROM conserto
 WHERE situacao = :situacao
 ORDER BY id;

-- Pesquisar por texto (ILIKE ignora maiúsculas, mas não acentos;
-- para ignorar acentos: CREATE EXTENSION unaccent; e unaccent(campo))
SELECT id, cliente, veiculo, mecanico, problema, situacao
  FROM conserto
 WHERE cliente  ILIKE '%' || :termo || '%'
    OR veiculo  ILIKE '%' || :termo || '%'
    OR mecanico ILIKE '%' || :termo || '%'
    OR problema ILIKE '%' || :termo || '%'
    OR situacao ILIKE '%' || :termo || '%'
 ORDER BY id;

-- 2.5 Detalhe de um conserto com totais (concluído: valor_total gravado;
--     em aberto: calculado na hora)
SELECT c.id, c.cliente, c.veiculo, c.mecanico, c.problema, c.situacao,
       c.data_entrada, c.data_conclusao,
       t.total_pecas, t.mao_de_obra,
       COALESCE(c.valor_total, t.total) AS total
  FROM conserto c
  JOIN vw_conserto_totais t ON t.conserto_id = c.id
 WHERE c.id = :conserto_id;

-- 2.6 Peças usadas em um conserto, com subtotal
SELECT i.id AS item_id, p.nome, i.quantidade, i.preco_unitario,
       i.quantidade * i.preco_unitario AS subtotal
  FROM item_conserto i
  JOIN peca p ON p.id = i.peca_id
 WHERE i.conserto_id = :conserto_id
 ORDER BY i.id;

-- 2.7 Comentários de um conserto (mais recentes primeiro)
SELECT mecanico, texto, data_hora
  FROM comentario_conserto
 WHERE conserto_id = :conserto_id
 ORDER BY data_hora DESC, id DESC;

-- 2.8 Histórico do estoque (mais recente primeiro)
SELECT * FROM vw_historico_estoque;

-- Histórico de uma peça
SELECT m.data_hora, m.tipo, m.quantidade, m.motivo
  FROM movimentacao_estoque m
 WHERE m.peca_id = :peca_id
 ORDER BY m.data_hora DESC, m.id DESC;

-- 2.9 Indicadores da página inicial
SELECT * FROM vw_resumo_oficina;


-- =====================================================================
-- 3. UPDATE
-- =====================================================================

-- 3.1 Repor estoque (Entrada) de uma peça que já existe, procurada pelo
--     nome: soma a quantidade, atualiza os preços, reativa a peça se ela
--     estava excluída e registra a movimentação.
WITH antes AS (
    SELECT id, ativo
      FROM peca
     WHERE lower(nome) = lower(:nome)
       FOR UPDATE
), reposicao AS (
    UPDATE peca p
       SET quantidade  = p.quantidade + :quantidade,
           preco_custo = :preco_custo,
           preco_venda = :preco_venda,
           ativo       = true
      FROM antes
     WHERE p.id = antes.id
    RETURNING p.id, antes.ativo AS estava_ativa
)
INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
SELECT id, 'Entrada', :quantidade,
       CASE WHEN estava_ativa THEN 'Reposição de estoque'
            ELSE 'Reativação da peça e reposição de estoque' END
  FROM reposicao;

-- 3.2 Editar peça ativa (nome, quantidade e preços). Se a quantidade mudou,
--     a diferença vira 'Entrada' (aumentou) ou 'Saída' (diminuiu). Mudar só
--     nome ou preço não gera movimentação; itens de consertos antigos
--     mantêm o preço da época. Nome repetido é recusado pelo uq_peca_nome.
WITH antes AS (
    SELECT id, quantidade AS qtd_antes
      FROM peca
     WHERE id = :peca_id AND ativo
       FOR UPDATE
), alterada AS (
    UPDATE peca p
       SET nome        = :nome,
           quantidade  = :quantidade,
           preco_custo = :preco_custo,
           preco_venda = :preco_venda
      FROM antes
     WHERE p.id = antes.id
    RETURNING p.id, antes.qtd_antes, p.quantidade AS qtd_depois
)
INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
SELECT id,
       CASE WHEN qtd_depois > qtd_antes THEN 'Entrada' ELSE 'Saída' END,
       abs(qtd_depois - qtd_antes),
       'Edição de cadastro no estoque'
  FROM alterada
 WHERE qtd_depois <> qtd_antes;

-- 3.3 Ajuste de estoque para menos (Saída), por exemplo após contagem.
--     (O app faz isso pela edição da peça, comando 3.2.)
WITH ajuste AS (
    UPDATE peca
       SET quantidade = quantidade - :quantidade
     WHERE id = :peca_id AND quantidade >= :quantidade
    RETURNING id
)
INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
SELECT id, 'Saída', :quantidade, 'Ajuste de inventário'
  FROM ajuste;

-- 3.4 Editar conserto em aberto (Concluído/Cancelado é bloqueado)
UPDATE conserto
   SET cliente = :cliente, veiculo = :veiculo, mecanico = :mecanico,
       problema = :problema, mao_de_obra = :mao_de_obra
 WHERE id = :conserto_id;

-- 3.5 Iniciar conserto pendente
UPDATE conserto
   SET situacao = 'Em execução'
 WHERE id = :conserto_id AND situacao = 'Pendente';

-- 3.6 Concluir conserto (a trigger calcula o valor_total)
UPDATE conserto
   SET mao_de_obra    = :mao_de_obra,
       situacao       = 'Concluído',
       data_conclusao = now()
 WHERE id = :conserto_id
   AND situacao IN ('Pendente', 'Em execução');

-- 3.7 Cancelar conserto (a trigger devolve as peças ao estoque).
--     Antes, reativa as peças "excluídas" usadas no conserto, para que a
--     devolução volte a aparecer no estoque (igual ao app.py).
UPDATE peca
   SET ativo = true
 WHERE NOT ativo
   AND id IN (SELECT peca_id FROM item_conserto WHERE conserto_id = :conserto_id);

UPDATE conserto
   SET situacao = 'Cancelado'
 WHERE id = :conserto_id
   AND situacao IN ('Pendente', 'Em execução');


-- =====================================================================
-- 4. DELETE
-- =====================================================================

-- 4.1 Remover peça de um conserto em aberto, pelo id da linha (item_id).
--     Reativa a peça se ela estava excluída; a trigger devolve ao estoque.
--     Conferir o conserto_id evita apagar o item de outro conserto.
UPDATE peca
   SET ativo = true
 WHERE NOT ativo
   AND id = (SELECT peca_id FROM item_conserto
              WHERE id = :item_id AND conserto_id = :conserto_id);

DELETE FROM item_conserto
 WHERE id = :item_id AND conserto_id = :conserto_id;

-- 4.2 Excluir comentário (só de conserto em aberto)
DELETE FROM comentario_conserto
 WHERE id = :comentario_id;

-- 4.3 "Excluir" peça = inativar (peça com histórico não pode sofrer DELETE).
--     Um único comando: grava a baixa do saldo restante e inativa a peça,
--     sem precisar de BEGIN/COMMIT.
WITH antes AS (
    SELECT id, quantidade
      FROM peca
     WHERE id = :peca_id AND ativo
       FOR UPDATE
), baixa AS (
    INSERT INTO movimentacao_estoque (peca_id, tipo, quantidade, motivo)
    SELECT id, 'Saída', quantidade,
           'Exclusão de peça do estoque (ID #' || id
           || ' · Baixa de ' || quantidade || ' un. em estoque)'
      FROM antes
     WHERE quantidade > 0
)
UPDATE peca p
   SET ativo = false, quantidade = 0
  FROM antes
 WHERE p.id = antes.id;

-- 4.4 Excluir conserto Cancelado ou em aberto (itens e comentários saem em
--     cascata; Concluído é bloqueado; o histórico do estoque permanece)
DELETE FROM conserto
 WHERE id = :conserto_id
   AND situacao <> 'Concluído';

