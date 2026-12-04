# 🔧 Sistema de Gerenciamento de Oficina Mecânica

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-Web-000000?logo=flask&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-11%2B-4169E1?logo=postgresql&logoColor=white)
![psycopg2](https://img.shields.io/badge/psycopg2-pool%20de%20conex%C3%B5es-336791)

---

## 📑 Sumário

1. [Descrição do projeto](#1-descrição-do-projeto)
2. [Dependências do projeto](#2-dependências-do-projeto)
3. [Criação do banco de dados](#3-procedimento-de-criação-do-banco-de-dados)
4. [Ordem de execução dos scripts SQL](#4-ordem-de-execução-dos-scripts-sql)
5. [Configuração das variáveis de ambiente](#5-configuração-das-variáveis-de-ambiente)
6. [Inicialização do Flask](#6-comando-de-inicialização-do-flask)
7. [Guia do usuário](#7-guia-do-usuário-funcionalidades)
8. [Arquitetura e modelo de dados](#8-arquitetura-e-modelo-de-dados)

---

## 1. Descrição do projeto

Sistema web para controle de **atendimentos (consertos)**, **inventário de peças** e **histórico de movimentações de estoque** de uma oficina mecânica. Foi pensado para atendentes e mecânicos que hoje anotam os consertos em papel e controlam as peças de cabeça, o que causa peça faltando, valor errado e nenhum registro do que foi usado em cada veículo.

A aplicação é feita em **Flask** (rotas, validações e interface web) e usa **PostgreSQL** como banco de dados. As regras de negócio mais sensíveis (baixa e estorno de estoque, fechamento de valores, bloqueio de consertos encerrados) ficam **dentro do próprio banco**, por meio de *triggers*, garantindo a integridade dos dados independentemente de quem acessa o banco.

### Estrutura de diretórios

```text
SA-RICARDO-GRUBER/
├── banco_de_dados/
│   ├── estrutura.sql          # DDL: tabelas, índices, triggers e views
│   └── crud.sql               # Referência parametrizada das operações SQL (CRUD)
├── codigo/
│   └── app.py                 # Aplicação Flask: validações, modelos (dataclass),
│                              # pool de conexões e rotas web
├── interface/
│   └── templates/
│       ├── index.html
│       ├── cadastrar.html
│       ├── consertos.html
│       ├── detalhe.html
│       ├── editar_conserto.html
│       ├── estoque.html
│       ├── historico.html
│       └── static/
│           ├── style.css
│           └── estoque.js
├── documentos/
│   └── SA_INTEGRAL.md
├── Comentários.md
├── .gitignore
└── README.md
```

| Arquivo | Descrição |
|---|---|
| `banco_de_dados/estrutura.sql` | Cria as tabelas `peca`, `conserto`, `item_conserto`, `comentario_conserto` e `movimentacao_estoque`, os índices, as *triggers* de regras de negócio e as *views* `vw_conserto_totais`, `vw_historico_estoque` e `vw_resumo_oficina`. |
| `banco_de_dados/crud.sql` | Catálogo de comandos SQL parametrizados (`INSERT`, `SELECT`, `UPDATE`, `DELETE`). É apenas referência: nem todos os comandos são usados pelo app (por exemplo, excluir comentário e excluir conserto). |
| `codigo/app.py` | Aplicação principal: validações, modelos, pool de conexões e rotas. |
| `interface/templates/` | Páginas HTML (Jinja2) e a pasta `static/` com CSS e JavaScript. |

### Como funciona a integração Flask + Triggers PostgreSQL

O `app.py` recebe as requisições, valida os dados e envia ao PostgreSQL os comandos SQL (cada parâmetro do `crud.sql` vira um `%s` do `psycopg2`). Quando necessário, vários comandos são executados **na mesma transação**.

Em seguida, as *triggers* do banco aplicam automaticamente as regras de negócio:

- **Adicionar uma peça a um conserto** baixa o estoque automaticamente e registra uma **Saída** em `movimentacao_estoque`.
- **Remover uma peça de um conserto** (ou **cancelar** um conserto em aberto) **estorna** as quantidades ao estoque, registra a **Entrada** correspondente e **reativa a peça** caso ela tenha sido inativada.
- **Concluir um conserto** calcula e grava automaticamente o `valor_total` (peças + mão de obra).
- Consertos **`Concluído`** ou **`Cancelado`** tornam-se **imutáveis**: ficam bloqueados contra edição e contra novos itens ou comentários. O banco também impede a exclusão de um conserto **concluído** (o app, porém, não oferece exclusão de conserto).
- **Peças com histórico não sofrem `DELETE` físico**: a exclusão é lógica (`ativo = false`).

> ℹ️ Operações que **não** são automáticas e que o `app.py` grava junto em `movimentacao_estoque`: cadastro, reposição, edição de quantidade e exclusão de peça.

---

## 2. Dependências do projeto

- **Python** 3.10 ou superior (o código usa a sintaxe `int | None`)
- **PostgreSQL** 11 ou superior
- Bibliotecas Python: **`Flask`** e **`psycopg2-binary`** (ou `psycopg2`)

> TODO: o projeto não tem `requirements.txt`. Crie-o com `pip freeze > requirements.txt` para fixar as versões usadas.

### Ambiente virtual e instalação

**Linux / macOS**

```bash
python3 -m venv venv
source venv/bin/activate
pip install Flask psycopg2-binary
```

**Windows (PowerShell)**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install Flask psycopg2-binary
```

---

## 3. Procedimento de criação do banco de dados

Crie um banco chamado **`oficina`** com codificação **UTF8**. O `estrutura.sql` cria apenas as tabelas, não o banco.

**Opção 1 – `createdb`**

```bash
createdb -U postgres -E UTF8 -T template0 oficina
```

**Opção 2 – `psql`**

```bash
psql -U postgres
```

```sql
CREATE DATABASE oficina ENCODING 'UTF8' TEMPLATE template0;
\q
```

Confirme que o banco foi criado:

```bash
psql -U postgres -l
```

> Em alguns sistemas, `ENCODING 'UTF8'` com `template0` é necessário para evitar conflito de *locale*. Se a sua instalação já usa UTF8 por padrão, o comando simples `createdb -U postgres oficina` também funciona. Também é possível criar o banco pelo pgAdmin.

---

## 4. Ordem de execução dos scripts SQL

### ✅ Execute **somente** `estrutura.sql`

Na raiz do projeto:

```bash
psql -U postgres -d oficina -f banco_de_dados/estrutura.sql
```

Esse único script cria, **na ordem correta**: tabelas → índices → *triggers* → *views*.

> ⚠️ O script **não é idempotente** (usa `CREATE TABLE` sem `IF NOT EXISTS`). Para recomeçar do zero, apague e recrie o banco:
>
> ```bash
> dropdb -U postgres oficina
> createdb -U postgres -E UTF8 -T template0 oficina
> psql -U postgres -d oficina -f banco_de_dados/estrutura.sql
> ```

### 🚫 **Não** execute `crud.sql` em lote

O arquivo `banco_de_dados/crud.sql` é um **catálogo de consultas parametrizadas** de referência: os valores aparecem como `:parametro` (por exemplo, `:nome`, `:quantidade`, `:conserto_id`). Rodá-lo inteiro apenas causaria erros. Use-o para consulta e estudo; no `app.py`, cada parâmetro é enviado como `%s` pelo `psycopg2`.

Para testar um comando manualmente no `psql`:

```sql
\set termo 'Filtro'
SELECT id, nome, quantidade, preco_venda
  FROM peca
 WHERE nome ILIKE '%' || :'termo' || '%' AND ativo;
```

---

## 5. Configuração das variáveis de ambiente

O `app.py` lê as variáveis do ambiente do sistema (não há `.env` nem `.env.example`; TODO: criar um `.env.example`). Há duas formas de configurar a conexão com o banco.

### Opção A – URL única

| Variável | Exemplo |
|---|---|
| `DATABASE_URL` | `postgresql://usuario:senha@localhost:5432/oficina` |

Se `DATABASE_URL` estiver definida, as variáveis `DB_*` são ignoradas.

### Opção B – Variáveis separadas

| Variável | Padrão | Descrição |
|---|---|---|
| `DB_HOST` | `localhost` | Servidor do banco |
| `DB_PORT` | `5432` | Porta |
| `DB_NAME` | `oficina` | Nome do banco |
| `DB_USER` | `postgres` | Usuário |
| `DB_PASSWORD` | `SUA_SENHA` (texto de exemplo no código) | Senha do usuário |

> 🔐 **Atenção:** se `DB_PASSWORD` não for definida, o `app.py` usa o valor `SUA_SENHA` como senha. Defina a variável de ambiente ou substitua esse valor no código pela senha do seu PostgreSQL. Não publique senhas reais no repositório.

### Variável opcional

| Variável | Padrão | Descrição |
|---|---|---|
| `FLASK_SECRET_KEY` | `oficina-dev-key` | Chave usada para sessões e mensagens `flash`. **Troque em produção.** |

### Exemplos de exportação

**Linux / macOS (`bash`)**

```bash
# Opção A
export DATABASE_URL="postgresql://postgres:minha_senha@localhost:5432/oficina"

# Opção B
export DB_HOST="localhost"
export DB_PORT="5432"
export DB_NAME="oficina"
export DB_USER="postgres"
export DB_PASSWORD="minha_senha"

# Opcional
export FLASK_SECRET_KEY="uma-chave-secreta-forte"
```

**Windows (PowerShell)**

```powershell
# Opção A
$env:DATABASE_URL = "postgresql://postgres:minha_senha@localhost:5432/oficina"

# Opção B
$env:DB_HOST = "localhost"
$env:DB_PORT = "5432"
$env:DB_NAME = "oficina"
$env:DB_USER = "postgres"
$env:DB_PASSWORD = "minha_senha"

# Opcional
$env:FLASK_SECRET_KEY = "uma-chave-secreta-forte"
```

> As variáveis valem apenas para o terminal em que foram definidas.

---

## 6. Comando de inicialização do Flask

Com o ambiente virtual ativado e as variáveis configuradas, **a partir da raiz do projeto**:

```bash
python codigo/app.py
```

Acesse no navegador: **<http://127.0.0.1:5000>** (porta padrão do Flask; o código não define outra).

O servidor sobe com `debug=True` e sem recarregamento automático.

> Se o PostgreSQL estiver desligado ou as credenciais estiverem incorretas **ao iniciar**, a aplicação não sobe e mostra no terminal a mensagem de erro de conexão. Se o banco ficar indisponível **durante o uso**, a página exibe **"Banco de dados indisponível"** (HTTP 503).

---

## 7. Guia do usuário (funcionalidades)

| Página | Rota |
|---|---|
| Dashboard | `/` |
| Cadastrar conserto | `/cadastrar` |
| Listar e pesquisar consertos | `/consertos` |
| Detalhes do conserto | `/consertos/<id>` |
| Editar conserto | `/consertos/<id>/editar` |
| Estoque | `/estoque` |
| Histórico de movimentações | `/historico` |

### 📊 Dashboard (`/`)

Painel com os indicadores gerais da oficina:

- **Total de consertos** cadastrados e quantos estão **Pendentes**, **Em execução** e **Concluídos**;
- **Faturamento** dos consertos concluídos;
- **Valor de custo do estoque** (quantidade × preço de custo das peças).

Mais quatro atalhos levam às páginas principais.

### 📝 Cadastrar conserto (`/cadastrar`)

Registre um novo atendimento informando **cliente**, **veículo** (modelo/placa) e **mecânico**. Para o problema, escolha uma opção da lista de **problemas comuns** (por exemplo, "Motor não liga", "Problema nos freios") ou escolha "Outro problema" e informe uma **descrição personalizada**.

O conserto nasce com a situação **Pendente**.

### 🔍 Listar e pesquisar consertos (`/consertos`)

- **Busca textual** por cliente, veículo, mecânico, problema ou situação, **sem distinção de maiúsculas/minúsculas nem de acentos**;
- **Filtro por situação**: `Pendente`, `Em execução`, `Concluído`, `Cancelado`;
- A busca e o filtro podem ser combinados.

### 🛠️ Gerenciar detalhes do conserto (`/consertos/<id>` e `/consertos/<id>/editar`)

Na página de detalhes você pode:

- **Deixar o conserto em execução**: passa de `Pendente` para `Em execução` (isso também ocorre ao usar a primeira peça);
- **Adicionar peças**: o estoque é baixado automaticamente e o preço de venda da época é gravado no item;
- **Remover peças**: o estoque é estornado automaticamente (e a peça é reativada, se estava excluída);
- **Registrar comentários** do mecânico responsável, exibidos do mais recente para o mais antigo;
- **Editar os dados cadastrais** (cliente, veículo, mecânico, problema e mão de obra) em `/editar`;
- **Cancelar** o conserto, com confirmação: todas as peças voltam ao estoque;
- **Concluir** o conserto informando o valor da **mão de obra** (obrigatório): o `valor_total` (peças + mão de obra) é calculado e gravado.

> 🔒 Consertos **Concluídos** ou **Cancelados** ficam bloqueados contra alterações (edição, peças e comentários).

### 📦 Gerenciamento de estoque (`/estoque`)

- **Cadastrar nova peça** (nome, quantidade, preço de custo e preço de venda), com **Entrada** inicial registrada no histórico;
- **Reposição automática**: ao cadastrar um nome que já existe (sem diferenciar maiúsculas), a quantidade é somada ao estoque, os preços são atualizados e, se a peça estava excluída, ela é **reativada**;
- **Edição na própria linha da tabela**: ao alterar a quantidade, a diferença é registrada automaticamente como **Entrada** (aumento) ou **Saída** (redução). Mudar apenas nome ou preço não gera movimentação, e itens de consertos antigos mantêm o preço da época;
- **Exclusão lógica**: a peça é inativada (`ativo = false`) e a baixa do saldo restante é registrada no histórico;
- Peças com quantidade zero recebem o aviso **"Sem estoque"**.

### 🕒 Histórico de movimentações (`/historico`)

Auditoria cronológica (mais recentes primeiro) de **todas as entradas e saídas** de peças, com data/hora, tipo, quantidade, motivo e link para o conserto relacionado, quando houver.

---

## 8. Arquitetura e modelo de dados

O `app.py` concentra três camadas: rotas Flask, a classe `Oficina` (validações e regras de negócio) e o acesso ao PostgreSQL via `psycopg2`, com pool de conexões. As regras de estoque ficam nas *triggers* do banco; o Python apenas insere e atualiza os registros.

```mermaid
flowchart LR
    A[Navegador] -->|HTTP| B[Rotas Flask]
    B --> C[Classe Oficina<br/>validações e regras]
    C -->|psycopg2<br/>pool de conexões| D[(PostgreSQL)]
    B -->|Jinja2| E[Templates HTML]
    D --- F[Triggers e views<br/>estoque, totais, resumo]
```

| Tabela | Guarda |
|---|---|
| `peca` | Peças do estoque, com preços e o campo `ativo` (exclusão lógica) |
| `conserto` | Atendimentos, situação, mão de obra e `valor_total` (preenchido ao concluir) |
| `item_conserto` | Peças usadas em cada conserto, com o preço de venda da época |
| `comentario_conserto` | Comentários do mecânico |
| `movimentacao_estoque` | Histórico de entradas e saídas de peças |

### Rotas e ações

Não há API JSON: todas as rotas devolvem páginas HTML.

| Rota | Métodos | Detalhe |
|---|---|---|
| `/` | GET | Indicadores |
| `/cadastrar` | GET, POST | Cadastro de conserto |
| `/consertos` | GET | Aceita `?q=` (busca) e `?situacao=` (filtro) |
| `/consertos/<id>` | GET, POST | O POST recebe o campo `acao`: `usar_peca`, `remover_peca`, `comentar`, `manter`, `concluir` ou `cancelar` |
| `/consertos/<id>/editar` | GET, POST | Edição de conserto ativo |
| `/estoque` | GET, POST | O POST recebe `acao`: `adicionar` (padrão), `editar_peca` ou `excluir_peca` |
| `/historico` | GET | Movimentações do estoque |

---

## 🧩 Resumo rápido

```bash
# 1. Ambiente
python -m venv venv && source venv/bin/activate
pip install Flask psycopg2-binary

# 2. Banco
createdb -U postgres -E UTF8 -T template0 oficina
psql -U postgres -d oficina -f banco_de_dados/estrutura.sql

# 3. Configuração
export DATABASE_URL="postgresql://postgres:minha_senha@localhost:5432/oficina"

# 4. Execução
python codigo/app.py   # http://127.0.0.1:5000
```