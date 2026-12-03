# Devolutiva formativa — B4 da SA e revisão da avaliação anterior

**Estudante:** Ricardo Gruber  
**Turma:** Rio Negrinho — Tarde  
**Unidade Curricular:** Programação de Aplicativos  
**Projeto:** Sistema de gerenciamento de oficina mecânica  
**Atividade:** Banco de dados e operações CRUD  
**Referência da revisão:** 02/12/2026  
**Arquivos analisados:** `codigo/app.py`, `banco_de_dados/estrutura.sql`, `banco_de_dados/crud.sql` e histórico de commits

## O que você já conseguiu desenvolver

Ricardo, nesta avaliação, foram analisadas tanto a implementação do banco de dados quanto as alterações realizadas após a devolutiva anterior.

Seu sistema passou por uma mudança importante na arquitetura de armazenamento, substituindo os arquivos JSON pelo PostgreSQL.

O ponto que mais se destaca nesta versão é a decisão de transferir determinadas regras de negócio para o próprio banco, principalmente as operações relacionadas ao controle de estoque e ao gerenciamento dos consertos.

Pontos positivos identificados:

- Integração da aplicação Python com PostgreSQL.
- Utilização da biblioteca `psycopg2`.
- Criação de cinco tabelas relacionadas.
- Organização dos comandos SQL em arquivos específicos.
- Implementação das quatro operações CRUD.
- Utilização de triggers.
- Utilização de views para consulta de informações.
- Utilização de pool de conexões.
- Tratamento de transações com commit e rollback.
- Utilização de consultas parametrizadas.
- Tratamento de exceções específicas do PostgreSQL.
- Utilização de `Decimal` para manipulação de valores monetários.
- Integração entre banco de dados, regras de negócio e interface Flask.

## Estrutura do banco de dados

Foram identificadas as seguintes entidades:

| Tabela | Responsabilidade |
|---|---|
| `peca` | Armazenamento das peças e quantidades disponíveis |
| `conserto` | Registro dos atendimentos da oficina |
| `item_conserto` | Relacionamento entre consertos e peças utilizadas |
| `comentario_conserto` | Registro de observações dos mecânicos |
| `movimentacao_estoque` | Histórico das alterações no estoque |

A separação das entidades permite evitar a repetição desnecessária de informações e representar diferentes etapas do funcionamento da oficina.

## Comparação com a devolutiva anterior

### 1. Persistência das informações — ATENDIDO

O commit `62b94e8a`, publicado em 02/12/2026, apresenta a integração com PostgreSQL.

O sistema deixou de depender dos arquivos JSON como principal mecanismo de armazenamento.

### 2. Validação das informações — EVOLUÇÃO IDENTIFICADA

O código apresenta validações específicas para textos, valores inteiros e valores monetários.

Também existem mecanismos para transformar erros do PostgreSQL em mensagens relacionadas às operações do sistema.

### 3. Organização das regras de negócio — EVOLUÇÃO IDENTIFICADA

A classe `Oficina` concentra diferentes operações, enquanto o banco passou a controlar determinadas regras relacionadas ao estoque.

A utilização de triggers reduz a necessidade de repetir essas operações em diferentes funções Python.

### 4. Testes em ambiente limpo — A DEMONSTRAR

Embora a estrutura esteja presente no código, ainda é necessário demonstrar a execução completa em uma base de teste configurada do início.

## Revisão solicitada — Avaliação anterior

Após sua solicitação de revisão, também foram analisadas as alterações relacionadas à etapa de desenvolvimento da interface funcional.

Essa revisão foi realizada separadamente da avaliação de banco de dados.

A implementação do PostgreSQL, por si só, não foi utilizada como justificativa para a revisão da atividade anterior.

### Histórico das alterações identificadas

| Data | Commit | Alteração |
|---|---|---|
| 21/11/2026 | `0244cfe6` | Segurança dos dados armazenados e melhoria da busca |
| 21/11/2026 | `15d13a271` | Validação de preços e organização dos comentários |
| 24/11/2026 | `4b57d358` | Aviso ao concluir conserto sem informar mão de obra |
| 25/11/2026 | `f45df553` | Inclusão de funcionalidades de edição e exclusão/cancelamento |
| 25/11/2026 | `9d4b6850` | Separação do JavaScript da página de estoque |
| 26/11/2026 | `458a9300` | Inclusão de mensagens e melhorias nas ações de exclusão |

### 5. Validação dos valores — EVOLUÇÃO IDENTIFICADA

As alterações acrescentaram verificações e mensagens que orientam o usuário durante operações inválidas.

Um exemplo é a tentativa de concluir um conserto sem informar o valor correspondente à mão de obra.

### 6. Edição e exclusão — EVOLUÇÃO IDENTIFICADA

Foram adicionadas funcionalidades relacionadas à edição dos registros e ao gerenciamento de consertos cancelados.

Essas alterações ampliam as possibilidades de interação com a aplicação.

### 7. Organização do JavaScript — EVOLUÇÃO IDENTIFICADA

O código JavaScript relacionado ao estoque foi separado do template HTML.

Essa organização facilita a manutenção da interface e reduz a concentração de responsabilidades em um único arquivo.

### Resultado da revisão

As alterações identificadas representam evolução em relação à versão analisada anteriormente.

Os ajustes de edição, exclusão, mensagens de validação e organização do JavaScript constituem melhorias relevantes para a atividade de interface funcional.

Dessa forma, a solicitação de revisão foi considerada pertinente.

Para consolidar essa revisão, recomenda-se demonstrar as funcionalidades corrigidas e registrar os resultados dos testes.

---

## Correções e oportunidades de melhoria — B4

### 8. Testar o consumo simultâneo de peças

O banco utiliza mecanismos de travamento para controlar operações que modificam o estoque.

Esse recurso é importante em situações nas quais dois mecânicos tentam utilizar uma mesma peça.

Exemplo:

- Existe apenas uma unidade de determinada peça.
- Dois atendimentos tentam utilizar essa unidade.

Somente uma das operações deve ser concluída.

A outra precisa ser rejeitada sem comprometer o estoque.

### 9. Preservar os consertos concluídos

O esquema apresenta regras destinadas a impedir alterações indevidas em consertos concluídos ou cancelados.

É necessário testar diferentes operações após o encerramento de um atendimento:

- Inclusão de peças.
- Remoção de peças.
- Alteração da mão de obra.
- Alteração da situação.
- Modificação do valor final.

O banco deve preservar as informações conforme as regras estabelecidas.

### 10. Demonstrar o funcionamento das triggers

As triggers representam um recurso que ultrapassa a implementação básica das operações CRUD.

Entretanto, é fundamental compreender quando cada trigger é executada e quais informações ela modifica.

Na apresentação, procure demonstrar:

1. O estoque inicial de uma peça.
2. A inclusão da peça em um conserto.
3. A baixa automática do estoque.
4. O cancelamento do atendimento.
5. A devolução das unidades ao estoque.

Explique quais ações são executadas pelo Python e quais são realizadas pelo PostgreSQL.

### 11. Documentar a instalação do PostgreSQL

A aplicação depende de uma base configurada antes da abertura do pool de conexões.

O README deve apresentar:

- Dependências do projeto.
- Procedimento de criação do banco.
- Ordem de execução dos scripts.
- Configuração das variáveis de ambiente.
- Comando de inicialização do Flask.
- Instruções para utilização das funcionalidades.

Não publique credenciais reais de acesso ao PostgreSQL.

### 12. Ampliar os testes automatizados

O projeto apresenta regras que envolvem diferentes entidades.

Procure criar testes específicos para:

- Quantidades inválidas.
- Estoque insuficiente.
- Identificadores inexistentes.
- Cancelamento de consertos.
- Conclusão de atendimentos.
- Falhas durante transações.
- Operações simultâneas.
- Persistência após reiniciar a aplicação.

## Testes recomendados

| Teste | Resultado esperado |
|---|---|
| Cadastrar peça com estoque de 3 unidades | O estoque inicial apresenta 3 unidades |
| Abrir um novo conserto | O estoque permanece inalterado |
| Utilizar 2 unidades da peça | O estoque passa para 1 unidade |
| Tentar utilizar outras 2 unidades | A operação é rejeitada |
| Cancelar o conserto | As peças retornam ao estoque conforme a regra |
| Concluir conserto e tentar editá-lo | O banco protege o registro finalizado |
| Tentar concluir sem informar mão de obra | A aplicação apresenta a mensagem de validação |
| Simular operações simultâneas | O estoque não apresenta quantidade negativa |
| Reiniciar a aplicação | Os registros permanecem disponíveis |
| Consultar as views | Os indicadores correspondem aos registros armazenados |

## Prioridades para a próxima versão

- [ ] Demonstrar o funcionamento das triggers.
- [ ] Testar as operações de cancelamento.
- [ ] Demonstrar o controle de operações simultâneas.
- [ ] Conferir as transações e o rollback.
- [ ] Documentar a instalação em ambiente limpo.
- [ ] Demonstrar as correções relacionadas à interface.
- [ ] Explicar a divisão de responsabilidades entre Flask, Python e PostgreSQL.

## Mensagem final

Ricardo, as alterações realizadas desde a avaliação anterior mostram uma evolução importante na estrutura da aplicação.

Você não apenas acrescentou comandos SQL, mas passou a utilizar o próprio banco de dados para representar e proteger determinadas regras de negócio.

A implementação de triggers, transações, views e validações apresenta conceitos que ultrapassam os requisitos fundamentais da atividade.

Na apresentação final, procure demonstrar principalmente sua compreensão desses recursos.

É importante conseguir explicar por que determinada regra está implementada no PostgreSQL, enquanto outra permanece no Python, e como essas duas camadas trabalham juntas.

Continue priorizando a documentação, os testes e a capacidade de reproduzir o funcionamento da aplicação em um ambiente novo.
