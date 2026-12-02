
"""
Sistema de oficina mecânica
Lógica em Python, persistência em PostgreSQL (psycopg2) e interface web com Flask.

O banco é criado com banco_de_dados/estrutura.sql. As regras de estoque
(baixa, devolução, cancelamento, valor final do conserto) ficam nas triggers
desse arquivo; o Python só insere e atualiza os registros.

Configuração da conexão (variáveis de ambiente):
- DATABASE_URL  -> ex.: postgresql://usuario:senha@localhost:5432/oficina
  ou, separadamente:
- DB_HOST (localhost), DB_PORT (5432), DB_NAME (oficina),
  DB_USER (postgres) e DB_PASSWORD.
"""
# ---------------------------------------------------------------------------
# IMPORTAÇÕES
# ---------------------------------------------------------------------------
from collections import defaultdict
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from pathlib import Path
import atexit
import os
import unicodedata
from flask import Flask, flash, redirect, render_template, request, url_for
from markupsafe import escape
import psycopg2
from psycopg2 import errors, pool
from psycopg2.extras import RealDictCursor

# ---------------------------------------------------------------------------
# CONFIGURAÇÕES GERAIS
# ---------------------------------------------------------------------------
CENTAVO = Decimal("0.01")
ID_MAXIMO = 2_147_483_647  # limite do INTEGER do PostgreSQL
LIMITE_TEXTO = 120         # VARCHAR(120): cliente, veículo, mecânico, peça
LIMITE_MOTIVO = 200        # VARCHAR(200): motivo da movimentação
BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = BASE_DIR / "interface" / "templates"
STATIC_DIR = TEMPLATE_DIR / "static"

PROBLEMAS_COMUNS = [
    "Motor não liga",
    "Motor falhando ou perdendo potência",
    "Superaquecimento do motor",
    "Barulho ou problema na suspensão",
    "Problema nos freios",
    "Embreagem com defeito",
    "Dificuldade para trocar as marchas",
    "Bateria descarregando ou não dando partida",
    "Vazamento de óleo ou outro fluido",
    "Problema elétrico ou nas luzes",
]

# ---------------------------------------------------------------------------
# EXCEÇÕES ESPECÍFICAS
# ---------------------------------------------------------------------------
class ErroOficina(Exception):
    """Erro esperado nas operações do sistema."""


class DadoInvalido(ErroOficina):
    """Representa um dado informado pelo usuário que não passou na validação."""


class RegistroNaoEncontrado(ErroOficina):
    """Indica que um conserto ou uma peça não foi localizado."""


class OperacaoNaoPermitida(ErroOficina):
    """Indica que uma ação não é válida para o estado atual do registro."""


class ErroArmazenamento(ErroOficina):
    """Indica falha de comunicação com o banco de dados."""


# ---------------------------------------------------------------------------
# VALIDAÇÕES E FORMATAÇÃO
# ---------------------------------------------------------------------------
def validar_texto(valor: str, campo: str, limite: int | None = None) -> str:
    """
    Verifica se um campo de texto foi preenchido corretamente.
    Remove espaços desnecessários das extremidades e, se informado,
    confere o tamanho máximo aceito pela coluna do banco.
    """
    if not isinstance(valor, str) or not valor.strip():
        raise DadoInvalido(f"{campo} é obrigatório.")
    valor = valor.strip()
    if limite is not None and len(valor) > limite:
        raise DadoInvalido(f"{campo} deve ter no máximo {limite} caracteres.")
    return valor


def normalizar_texto(texto: str) -> str:
    """
    Prepara um texto para comparações em buscas, ignorando maiúsculas e acentos.
    """
    decomposto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in decomposto if unicodedata.category(c) != "Mn")


def validar_inteiro_positivo(valor: int, campo: str = "Quantidade") -> int:
    """Garante que a quantidade informada seja um inteiro maior que zero."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise DadoInvalido(f"{campo} deve ser um inteiro maior que zero.")
    return valor


def validar_inteiro_nao_negativo(valor: int, campo: str = "Quantidade") -> int:
    """Garante que a quantidade informada seja um inteiro maior ou igual a zero."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise DadoInvalido(f"{campo} deve ser um número inteiro não negativo.")
    return valor


def validar_dinheiro(
    valor: object, campo: str = "Valor", permitir_zero: bool = True
) -> Decimal:
    """
    Valida valores monetários e converte o resultado para Decimal.
    Aceita vírgula ou ponto como separador decimal.
    """
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise DadoInvalido(f"{campo} inválido.")
    if not numero.is_finite():
        raise DadoInvalido(f"{campo} deve ser um número finito.")
    if numero < 0 or (not permitir_zero and numero == 0):
        regra = "maior que zero" if not permitir_zero else "não negativo"
        raise DadoInvalido(f"{campo} deve ser {regra}.")
    try:
        return numero.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise DadoInvalido(
            f"{campo} inválido ou fora do limite aceito."
        ) from None


def formatar_moeda(valor: Decimal) -> str:
    """Converte um valor Decimal para o formato monetário brasileiro."""
    texto = f"{Decimal(valor):,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_decimal_input(valor: Decimal) -> str:
    """Formata um valor Decimal com vírgula para preenchimento em inputs HTML."""
    return f"{Decimal(valor):.2f}".replace(".", ",")


# ---------------------------------------------------------------------------
# MODELOS
# ---------------------------------------------------------------------------
class SituacaoConserto(Enum):
    PENDENTE = "Pendente"
    EM_EXECUCAO = "Em execução"
    CONCLUIDO = "Concluído"
    CANCELADO = "Cancelado"


@dataclass
class Peca:
    """Representa uma peça cadastrada no estoque."""
    id: int
    nome: str
    quantidade: int
    preco_custo: Decimal
    preco_venda: Decimal

    @property
    def valor_em_estoque(self) -> Decimal:
        """Calcula o valor de custo das unidades disponíveis."""
        return self.preco_custo * self.quantidade


@dataclass
class ItemUsado:
    """
    Registra uma peça utilizada em determinado conserto.
    O preço unitário é armazenado no momento da utilização para preservar
    o histórico financeiro dos consertos anteriores.
    """
    peca_id: int
    nome: str
    quantidade: int
    preco_unitario: Decimal
    id: int | None = None  # id da linha em item_conserto

    @property
    def subtotal(self) -> Decimal:
        """Calcula o valor total das unidades utilizadas."""
        return self.preco_unitario * self.quantidade


@dataclass
class ComentarioMecanico:
    """Armazena uma observação feita pelo mecânico."""
    mecanico: str
    texto: str
    data: datetime = field(default_factory=datetime.now)


@dataclass
class Conserto:
    """Representa um atendimento realizado pela oficina."""
    id: int
    cliente: str
    veiculo: str
    problema: str
    mecanico: str
    data_entrada: datetime = field(default_factory=datetime.now)
    pecas_usadas: list[ItemUsado] = field(default_factory=list)
    mao_de_obra: Decimal = Decimal("0.00")
    situacao: SituacaoConserto = SituacaoConserto.PENDENTE
    data_conclusao: datetime | None = None
    comentarios: list[ComentarioMecanico] = field(default_factory=list)
    valor_total: Decimal | None = None  # gravado pelo banco ao concluir

    @property
    def total_pecas(self) -> Decimal:
        """Soma os valores de todas as peças utilizadas."""
        return sum(
            (item.subtotal for item in self.pecas_usadas),
            Decimal("0.00")
        )

    @property
    def total(self) -> Decimal:
        """
        Valor total do conserto, incluindo a mão de obra. Nos concluídos vale
        o valor gravado pelo banco; nos demais, é calculado na hora.
        """
        if self.valor_total is not None:
            return self.valor_total
        return self.total_pecas + self.mao_de_obra


@dataclass
class MovimentacaoEstoque:
    """Registra uma movimentação (entrada, saída, edição ou exclusão) de peças."""
    peca_id: int
    nome_peca: str
    tipo: str
    quantidade: int
    motivo: str
    data: datetime = field(default_factory=datetime.now)
    conserto_id: int | None = None


# ---------------------------------------------------------------------------
# CONEXÃO COM O POSTGRESQL
# ---------------------------------------------------------------------------
def configuracao_banco() -> dict:
    """
    Monta os parâmetros de conexão a partir de variáveis de ambiente.
    Use DATABASE_URL (ex.: postgresql://usuario:senha@localhost:5432/oficina)
    ou DB_HOST, DB_PORT, DB_NAME, DB_USER e DB_PASSWORD.
    """
    config = {"client_encoding": "UTF8"}
    url = os.environ.get("DATABASE_URL")
    if url:
        config["dsn"] = url
        return config
    config.update(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ.get("DB_NAME", "oficina"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ.get("DB_PASSWORD","SUA_SENHA"), # Coloque a senha do Banco de Dados no lugar do "SUA_SENHA"
    )
    return config

def traduzir_erro_banco(erro: psycopg2.Error) -> ErroOficina:
    """
    Converte um erro do PostgreSQL em uma exceção do sistema, para que as
    rotas continuem mostrando mensagens amigáveis com flash().
    """
    if isinstance(erro, errors.RaiseException):
        # RAISE EXCEPTION das triggers do estrutura.sql (regras de negócio)
        return OperacaoNaoPermitida(erro.diag.message_primary or str(erro))
    if isinstance(erro, errors.UniqueViolation):
        return DadoInvalido("Já existe uma peça cadastrada com este nome.")
    if isinstance(erro, errors.ForeignKeyViolation):
        return RegistroNaoEncontrado("Registro relacionado não encontrado.")
    if isinstance(
        erro,
        (
            errors.CheckViolation,
            errors.NotNullViolation,
            errors.StringDataRightTruncation,
            errors.NumericValueOutOfRange,
        ),
    ):
        return DadoInvalido("Valor fora dos limites aceitos pelo banco de dados.")
    return ErroArmazenamento(f"Erro no banco de dados: {erro}")


def _checar_id(valor: int, mensagem: str) -> None:
    """Evita consultar o banco com um id impossível (fora do INTEGER)."""
    if not 0 < valor <= ID_MAXIMO:
        raise RegistroNaoEncontrado(mensagem)


def _truncar(texto: str, limite: int) -> str:
    """Corta o texto para caber na coluna do banco."""
    return texto if len(texto) <= limite else texto[: limite - 3] + "..."


def _peca_de_linha(linha: dict) -> Peca:
    """Converte uma linha da tabela peca em um objeto Peca."""
    return Peca(
        id=linha["id"],
        nome=linha["nome"],
        quantidade=linha["quantidade"],
        preco_custo=linha["preco_custo"],
        preco_venda=linha["preco_venda"],
    )


SQL_PECA = "SELECT id, nome, quantidade, preco_custo, preco_venda FROM peca"
SQL_CONSERTO = (
    "SELECT id, cliente, veiculo, mecanico, problema, situacao, mao_de_obra, "
    "valor_total, data_entrada, data_conclusao FROM conserto"
)


# ---------------------------------------------------------------------------
# REGRAS DE NEGÓCIO
# ---------------------------------------------------------------------------
class Oficina:
    """
    Centraliza as operações da oficina, com os dados guardados no PostgreSQL.
    As regras de estoque (baixa, devolução, cancelamento e valor final do
    conserto) são aplicadas pelas triggers do estrutura.sql: o Python apenas
    insere/atualiza os registros e não mexe no estoque nesses casos.
    """

    def __init__(self, config: dict | None = None) -> None:
        """Abre o conjunto de conexões com o banco."""
        try:
            self._pool = pool.ThreadedConnectionPool(
                1, 10, **(config or configuracao_banco())
            )
        except (psycopg2.Error, UnicodeDecodeError) as erro:
            raise ErroArmazenamento(
                "Não foi possível conectar ao PostgreSQL. Confira se o servidor "
                "está ligado e se DATABASE_URL (ou DB_HOST, DB_PORT, DB_NAME, "
                "DB_USER e DB_PASSWORD) estão corretos."
            ) from erro

    def fechar(self) -> None:
        """Encerra todas as conexões com o banco."""
        self._pool.closeall()

    # -----------------------------------------------------------------------
    # ACESSO AO BANCO
    # -----------------------------------------------------------------------
    @contextmanager
    def _cursor(self):
        """
        Entrega um cursor dentro de uma transação: confirma (commit) se tudo
        der certo e desfaz (rollback) se qualquer passo falhar.
        """
        try:
            conexao = self._pool.getconn()
        except psycopg2.Error as erro:
            raise traduzir_erro_banco(erro) from erro
        try:
            with conexao.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
            conexao.commit()
        except psycopg2.Error as erro:
            with suppress(psycopg2.Error):
                conexao.rollback()
            raise traduzir_erro_banco(erro) from erro
        except BaseException:
            with suppress(psycopg2.Error):
                conexao.rollback()
            raise
        finally:
            self._pool.putconn(conexao)

    def _travar_conserto(self, cur, conserto_id: int) -> SituacaoConserto:
        """Trava o conserto até o fim da transação e devolve sua situação."""
        _checar_id(conserto_id, "Conserto não encontrado.")
        cur.execute(
            "SELECT situacao FROM conserto WHERE id = %s FOR UPDATE",
            (conserto_id,),
        )
        linha = cur.fetchone()
        if linha is None:
            raise RegistroNaoEncontrado("Conserto não encontrado.")
        return SituacaoConserto(linha["situacao"])

    def _montar_consertos(self, cur, linhas: list[dict]) -> list[Conserto]:
        """Completa as linhas de conserto com peças usadas e comentários."""
        if not linhas:
            return []
        ids = [linha["id"] for linha in linhas]
        itens: dict[int, list[ItemUsado]] = defaultdict(list)
        cur.execute(
            "SELECT i.id, i.conserto_id, i.peca_id, p.nome, i.quantidade, "
            "i.preco_unitario FROM item_conserto i "
            "JOIN peca p ON p.id = i.peca_id "
            "WHERE i.conserto_id = ANY(%s) ORDER BY i.id",
            (ids,),
        )
        for i in cur.fetchall():
            itens[i["conserto_id"]].append(
                ItemUsado(
                    peca_id=i["peca_id"],
                    nome=i["nome"],
                    quantidade=i["quantidade"],
                    preco_unitario=i["preco_unitario"],
                    id=i["id"],
                )
            )
        comentarios: dict[int, list[ComentarioMecanico]] = defaultdict(list)
        cur.execute(
            "SELECT conserto_id, mecanico, texto, data_hora "
            "FROM comentario_conserto WHERE conserto_id = ANY(%s) "
            "ORDER BY data_hora, id",
            (ids,),
        )
        for m in cur.fetchall():
            comentarios[m["conserto_id"]].append(
                ComentarioMecanico(
                    mecanico=m["mecanico"], texto=m["texto"], data=m["data_hora"]
                )
            )
        return [
            Conserto(
                id=linha["id"],
                cliente=linha["cliente"],
                veiculo=linha["veiculo"],
                problema=linha["problema"],
                mecanico=linha["mecanico"],
                data_entrada=linha["data_entrada"],
                pecas_usadas=itens[linha["id"]],
                mao_de_obra=linha["mao_de_obra"],
                situacao=SituacaoConserto(linha["situacao"]),
                data_conclusao=linha["data_conclusao"],
                comentarios=comentarios[linha["id"]],
                valor_total=linha["valor_total"],
            )
            for linha in linhas
        ]

    def _carregar_conserto(self, cur, conserto_id: int) -> Conserto:
        """Lê um conserto completo dentro de uma transação já aberta."""
        _checar_id(conserto_id, "Conserto não encontrado.")
        cur.execute(SQL_CONSERTO + " WHERE id = %s", (conserto_id,))
        consertos = self._montar_consertos(cur, cur.fetchall())
        if not consertos:
            raise RegistroNaoEncontrado("Conserto não encontrado.")
        return consertos[0]

    # -----------------------------------------------------------------------
    # BUSCAS
    # -----------------------------------------------------------------------
    def buscar_conserto_por_id(self, conserto_id: int) -> Conserto:
        """Localiza um conserto pelo seu identificador."""
        with self._cursor() as cur:
            return self._carregar_conserto(cur, conserto_id)

    def buscar_peca_por_id(self, peca_id: int) -> Peca:
        """Localiza uma peça ativa pelo seu identificador."""
        _checar_id(peca_id, "Peça não encontrada.")
        with self._cursor() as cur:
            cur.execute(SQL_PECA + " WHERE id = %s AND ativo", (peca_id,))
            linha = cur.fetchone()
        if linha is None:
            raise RegistroNaoEncontrado("Peça não encontrada.")
        return _peca_de_linha(linha)

    def buscar_consertos_por_texto(self, texto: str) -> list[Conserto]:
        """Pesquisa consertos por cliente, veículo, mecânico, problema ou situação."""
        termo = normalizar_texto(validar_texto(texto, "Busca"))
        return [
            c for c in self.listar_consertos()
            if any(
                termo in normalizar_texto(campo)
                for campo in (
                    c.cliente,
                    c.veiculo,
                    c.mecanico,
                    c.problema,
                    c.situacao.value,
                )
            )
        ]

    # -----------------------------------------------------------------------
    # CONSULTAS
    # -----------------------------------------------------------------------
    def listar_consertos(
        self, situacao: SituacaoConserto | None = None
    ) -> list[Conserto]:
        """Lista todos os consertos ou filtra por situação."""
        with self._cursor() as cur:
            if situacao is None:
                cur.execute(SQL_CONSERTO + " ORDER BY id")
            else:
                cur.execute(
                    SQL_CONSERTO + " WHERE situacao = %s ORDER BY id",
                    (situacao.value,),
                )
            return self._montar_consertos(cur, cur.fetchall())

    def listar_pecas(self) -> list[Peca]:
        """Lista as peças ativas do estoque."""
        with self._cursor() as cur:
            cur.execute(SQL_PECA + " WHERE ativo ORDER BY id")
            return [_peca_de_linha(linha) for linha in cur.fetchall()]

    @property
    def estoque(self) -> list[Peca]:
        """Peças ativas do estoque (lidas do banco a cada acesso)."""
        return self.listar_pecas()

    def listar_movimentacoes(self) -> list[MovimentacaoEstoque]:
        """Lista o histórico do estoque, da movimentação mais recente para a mais antiga."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT m.peca_id, p.nome AS nome_peca, m.tipo, m.quantidade, "
                "m.motivo, m.data_hora, m.conserto_id "
                "FROM movimentacao_estoque m JOIN peca p ON p.id = m.peca_id "
                "ORDER BY m.data_hora DESC, m.id DESC"
            )
            return [
                MovimentacaoEstoque(
                    peca_id=m["peca_id"],
                    nome_peca=m["nome_peca"],
                    tipo=m["tipo"],
                    quantidade=m["quantidade"],
                    motivo=m["motivo"],
                    data=m["data_hora"],
                    conserto_id=m["conserto_id"],
                )
                for m in cur.fetchall()
            ]

    def obter_resumo(self) -> dict:
        """Lê os indicadores da página inicial (view vw_resumo_oficina)."""
        with self._cursor() as cur:
            cur.execute("SELECT * FROM vw_resumo_oficina")
            return dict(cur.fetchone())

    def calcular_valor_em_estoque(self) -> Decimal:
        """Calcula o valor total de custo das peças disponíveis."""
        return Decimal(self.obter_resumo()["valor_estoque"])

    def calcular_faturamento(self) -> Decimal:
        """Calcula o faturamento dos consertos concluídos."""
        return Decimal(self.obter_resumo()["faturamento"])

    # -----------------------------------------------------------------------
    # CONSERTOS
    # -----------------------------------------------------------------------
    def cadastrar_conserto(
        self, cliente: str, veiculo: str, problema: str, mecanico: str
    ) -> Conserto:
        """Cadastra um novo atendimento com situação pendente."""
        dados = (
            validar_texto(cliente, "Cliente", LIMITE_TEXTO),
            validar_texto(veiculo, "Veículo", LIMITE_TEXTO),
            validar_texto(problema, "Problema"),
            validar_texto(mecanico, "Mecânico", LIMITE_TEXTO),
        )
        with self._cursor() as cur:
            cur.execute(
                "INSERT INTO conserto (cliente, veiculo, problema, mecanico) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                dados,
            )
            return self._carregar_conserto(cur, cur.fetchone()["id"])

    def iniciar_conserto(self, conserto_id: int) -> Conserto:
        """Altera a situação de um conserto pendente para em execução."""
        with self._cursor() as cur:
            if self._travar_conserto(cur, conserto_id) != SituacaoConserto.PENDENTE:
                raise OperacaoNaoPermitida(
                    "Somente um conserto pendente pode ser iniciado."
                )
            cur.execute(
                "UPDATE conserto SET situacao = %s WHERE id = %s",
                (SituacaoConserto.EM_EXECUCAO.value, conserto_id),
            )
            return self._carregar_conserto(cur, conserto_id)

    def editar_conserto(
        self,
        conserto_id: int,
        cliente: str,
        veiculo: str,
        mecanico: str,
        problema: str,
        mao_de_obra: object,
    ) -> Conserto:
        """
        Atualiza os dados cadastrais e a mão de obra de um conserto ativo.
        Não altera peças utilizadas nem movimentações anteriores do estoque.
        """
        with self._cursor() as cur:
            if self._travar_conserto(cur, conserto_id) in (
                SituacaoConserto.CONCLUIDO,
                SituacaoConserto.CANCELADO,
            ):
                raise OperacaoNaoPermitida(
                    "Não é possível editar um conserto concluído ou cancelado."
                )
            cliente_val = validar_texto(cliente, "Nome do cliente", LIMITE_TEXTO)
            veiculo_val = validar_texto(veiculo, "Nome do veículo", LIMITE_TEXTO)
            mecanico_val = validar_texto(mecanico, "Nome do mecânico", LIMITE_TEXTO)
            problema_val = validar_texto(problema, "Descrição do problema")
            mao_de_obra_val = validar_dinheiro(mao_de_obra, "Valor da mão de obra")
            cur.execute(
                "UPDATE conserto SET cliente = %s, veiculo = %s, mecanico = %s, "
                "problema = %s, mao_de_obra = %s WHERE id = %s",
                (
                    cliente_val,
                    veiculo_val,
                    mecanico_val,
                    problema_val,
                    mao_de_obra_val,
                    conserto_id,
                ),
            )
            return self._carregar_conserto(cur, conserto_id)

    def cancelar_conserto(self, conserto_id: int) -> Conserto:
        """
        Cancela um conserto ativo. A trigger do banco devolve ao estoque todas
        as peças utilizadas e registra cada devolução no histórico.
        """
        with self._cursor() as cur:
            situacao = self._travar_conserto(cur, conserto_id)
            if situacao == SituacaoConserto.CONCLUIDO:
                raise OperacaoNaoPermitida(
                    "Não é possível cancelar um conserto que já está concluído."
                )
            if situacao == SituacaoConserto.CANCELADO:
                raise OperacaoNaoPermitida("Este conserto já está cancelado.")
            # Peça excluída (inativa) volta a aparecer no estoque ao receber
            # a devolução, como acontecia quando o sistema usava JSON.
            cur.execute(
                "UPDATE peca SET ativo = true WHERE NOT ativo AND id IN "
                "(SELECT peca_id FROM item_conserto WHERE conserto_id = %s)",
                (conserto_id,),
            )
            cur.execute(
                "UPDATE conserto SET situacao = %s WHERE id = %s",
                (SituacaoConserto.CANCELADO.value, conserto_id),
            )
            return self._carregar_conserto(cur, conserto_id)

    def adicionar_comentario(
        self, conserto_id: int, mecanico: str, texto: str
    ) -> Conserto:
        """Registra uma observação no histórico do conserto ativo."""
        with self._cursor() as cur:
            if self._travar_conserto(cur, conserto_id) in (
                SituacaoConserto.CONCLUIDO,
                SituacaoConserto.CANCELADO,
            ):
                raise OperacaoNaoPermitida(
                    "Não é possível comentar um conserto concluído ou cancelado."
                )
            mecanico = validar_texto(mecanico, "Mecânico", LIMITE_TEXTO)
            texto = validar_texto(texto, "Comentário")
            cur.execute(
                "INSERT INTO comentario_conserto (conserto_id, mecanico, texto) "
                "VALUES (%s, %s, %s)",
                (conserto_id, mecanico, texto),
            )
            return self._carregar_conserto(cur, conserto_id)

    def concluir_conserto(
        self, conserto_id: int, mao_de_obra: Decimal
    ) -> Conserto:
        """
        Finaliza um conserto ativo e registra o valor da mão de obra.
        O valor_total (peças + mão de obra) é gravado pela trigger do banco.
        """
        valor_mao_de_obra = validar_dinheiro(mao_de_obra, "Mão de obra")
        with self._cursor() as cur:
            if self._travar_conserto(cur, conserto_id) not in (
                SituacaoConserto.PENDENTE,
                SituacaoConserto.EM_EXECUCAO,
            ):
                raise OperacaoNaoPermitida("Este conserto não pode ser concluído.")
            cur.execute(
                "UPDATE conserto SET mao_de_obra = %s, situacao = %s, "
                "data_conclusao = now() WHERE id = %s",
                (valor_mao_de_obra, SituacaoConserto.CONCLUIDO.value, conserto_id),
            )
            return self._carregar_conserto(cur, conserto_id)

    # -----------------------------------------------------------------------
    # ESTOQUE
    # -----------------------------------------------------------------------
    def adicionar_peca(
        self,
        nome: str,
        quantidade: int,
        preco_custo: Decimal,
        preco_venda: Decimal | None = None,
    ) -> Peca:
        """Adiciona uma peça ao estoque ou soma unidades a uma peça existente."""
        nome = validar_texto(nome, "Nome da peça", LIMITE_TEXTO)
        quantidade = validar_inteiro_positivo(quantidade)
        custo = validar_dinheiro(preco_custo, "Preço de custo")
        venda = validar_dinheiro(
            custo if preco_venda is None else preco_venda, "Preço de venda"
        )
        with self._cursor() as cur:
            cur.execute(
                "SELECT id, ativo FROM peca WHERE lower(nome) = lower(%s) FOR UPDATE",
                (nome,),
            )
            existente = cur.fetchone()
            if existente:
                motivo = (
                    "Reposição de estoque"
                    if existente["ativo"]
                    else "Reativação da peça e reposição de estoque"
                )
                cur.execute(
                    "UPDATE peca SET quantidade = quantidade + %s, "
                    "preco_custo = %s, preco_venda = %s, ativo = true "
                    "WHERE id = %s RETURNING id, nome, quantidade, "
                    "preco_custo, preco_venda",
                    (quantidade, custo, venda, existente["id"]),
                )
            else:
                motivo = "Cadastro inicial"
                cur.execute(
                    "INSERT INTO peca (nome, quantidade, preco_custo, preco_venda) "
                    "VALUES (%s, %s, %s, %s) RETURNING id, nome, quantidade, "
                    "preco_custo, preco_venda",
                    (nome, quantidade, custo, venda),
                )
            peca = _peca_de_linha(cur.fetchone())
            cur.execute(
                "INSERT INTO movimentacao_estoque "
                "(peca_id, tipo, quantidade, motivo) VALUES (%s, 'Entrada', %s, %s)",
                (peca.id, quantidade, motivo),
            )
            return peca

    def editar_peca(
        self,
        peca_id: int,
        nome: str,
        quantidade: int,
        preco_custo: object,
        preco_venda: object,
    ) -> Peca:
        """
        Edita os dados de uma peça no cadastro do estoque. Quando a quantidade
        muda, registra no histórico a entrada ou a saída da diferença.
        Não altera os preços ou nomes de peças já registradas em consertos.
        """
        _checar_id(peca_id, "Peça não encontrada.")
        nome_val = validar_texto(nome, "Nome da peça", LIMITE_TEXTO)
        qtd_val = validar_inteiro_nao_negativo(quantidade, "Quantidade em estoque")
        custo_val = validar_dinheiro(preco_custo, "Preço de custo")
        venda_val = validar_dinheiro(preco_venda, "Preço de venda")
        with self._cursor() as cur:
            cur.execute(SQL_PECA + " WHERE id = %s AND ativo FOR UPDATE", (peca_id,))
            linha = cur.fetchone()
            if linha is None:
                raise RegistroNaoEncontrado("Peça não encontrada.")
            peca = _peca_de_linha(linha)
            cur.execute(
                "SELECT nome, ativo FROM peca WHERE id <> %s "
                "AND lower(nome) = lower(%s)",
                (peca_id, nome_val),
            )
            outra = cur.fetchone()
            if outra and outra["ativo"]:
                raise DadoInvalido(
                    f"Já existe outra peça cadastrada com o nome '{outra['nome']}'."
                )
            if outra:
                raise DadoInvalido(
                    f"O nome '{outra['nome']}' pertence a uma peça excluída. "
                    "Cadastre-a em 'Adicionar peça' para reativá-la ou "
                    "escolha outro nome."
                )
            alteracoes = []
            if peca.nome != nome_val:
                alteracoes.append(f"Nome: '{peca.nome}' -> '{nome_val}'")
            if peca.quantidade != qtd_val:
                alteracoes.append(f"Qtd.: {peca.quantidade} -> {qtd_val}")
            if peca.preco_custo != custo_val:
                alteracoes.append(
                    f"Custo: {formatar_moeda(peca.preco_custo)} -> "
                    f"{formatar_moeda(custo_val)}"
                )
            if peca.preco_venda != venda_val:
                alteracoes.append(
                    f"Venda: {formatar_moeda(peca.preco_venda)} -> "
                    f"{formatar_moeda(venda_val)}"
                )
            if not alteracoes:
                return peca
            cur.execute(
                "UPDATE peca SET nome = %s, quantidade = %s, preco_custo = %s, "
                "preco_venda = %s WHERE id = %s",
                (nome_val, qtd_val, custo_val, venda_val, peca_id),
            )
            diferenca = qtd_val - peca.quantidade
            if diferenca != 0:
                # A tabela só aceita 'Entrada' e 'Saída'; mudanças só de nome
                # ou preço não geram movimentação.
                cur.execute(
                    "INSERT INTO movimentacao_estoque "
                    "(peca_id, tipo, quantidade, motivo) VALUES (%s, %s, %s, %s)",
                    (
                        peca_id,
                        "Entrada" if diferenca > 0 else "Saída",
                        abs(diferenca),
                        _truncar(
                            "Edição de cadastro no estoque ("
                            + "; ".join(alteracoes) + ")",
                            LIMITE_MOTIVO,
                        ),
                    ),
                )
            peca.nome = nome_val
            peca.quantidade = qtd_val
            peca.preco_custo = custo_val
            peca.preco_venda = venda_val
            return peca

    def excluir_peca(self, peca_id: int) -> Peca:
        """
        Exclui uma peça do estoque. Como ela tem histórico, a exclusão é lógica
        (ativo = false): o saldo restante vira uma saída no histórico e os
        registros de consertos anteriores permanecem intactos.
        """
        _checar_id(peca_id, "Peça não encontrada.")
        with self._cursor() as cur:
            cur.execute(SQL_PECA + " WHERE id = %s AND ativo FOR UPDATE", (peca_id,))
            linha = cur.fetchone()
            if linha is None:
                raise RegistroNaoEncontrado("Peça não encontrada.")
            peca = _peca_de_linha(linha)
            cur.execute(
                "UPDATE peca SET ativo = false, quantidade = 0 WHERE id = %s",
                (peca_id,),
            )
            if peca.quantidade > 0:
                motivo = (
                    f"Exclusão de peça do estoque (ID #{peca.id} · "
                    f"Custo: {formatar_moeda(peca.preco_custo)} · "
                    f"Venda: {formatar_moeda(peca.preco_venda)} · "
                    f"Baixa de {peca.quantidade} un. em estoque)"
                )
                cur.execute(
                    "INSERT INTO movimentacao_estoque "
                    "(peca_id, tipo, quantidade, motivo) VALUES (%s, 'Saída', %s, %s)",
                    (peca_id, peca.quantidade, _truncar(motivo, LIMITE_MOTIVO)),
                )
            return peca

    def usar_peca(
        self, conserto_id: int, peca_id: int, quantidade: int
    ) -> ItemUsado:
        """
        Registra a utilização de uma peça em um conserto ativo.
        A baixa do estoque e a movimentação são feitas pela trigger do banco.
        """
        _checar_id(peca_id, "Peça não encontrada.")
        quantidade = validar_inteiro_positivo(quantidade)
        with self._cursor() as cur:
            situacao = self._travar_conserto(cur, conserto_id)
            cur.execute(SQL_PECA + " WHERE id = %s AND ativo FOR UPDATE", (peca_id,))
            linha = cur.fetchone()
            if linha is None:
                raise RegistroNaoEncontrado("Peça não encontrada.")
            peca = _peca_de_linha(linha)
            if situacao not in (
                SituacaoConserto.PENDENTE,
                SituacaoConserto.EM_EXECUCAO,
            ):
                raise OperacaoNaoPermitida(
                    "Não é possível alterar as peças deste conserto."
                )
            if peca.quantidade < quantidade:
                raise OperacaoNaoPermitida(
                    f"Estoque insuficiente. Quantidade disponível: {peca.quantidade}."
                )
            cur.execute(
                "INSERT INTO item_conserto "
                "(conserto_id, peca_id, quantidade, preco_unitario) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (conserto_id, peca.id, quantidade, peca.preco_venda),
            )
            item_id = cur.fetchone()["id"]
            cur.execute(
                "UPDATE conserto SET situacao = %s WHERE id = %s AND situacao = %s",
                (
                    SituacaoConserto.EM_EXECUCAO.value,
                    conserto_id,
                    SituacaoConserto.PENDENTE.value,
                ),
            )
            return ItemUsado(
                peca_id=peca.id,
                nome=peca.nome,
                quantidade=quantidade,
                preco_unitario=peca.preco_venda,
                id=item_id,
            )

    def remover_peca_conserto(
        self, conserto_id: int, item_id: int
    ) -> ItemUsado:
        """
        Remove uma peça utilizada de um conserto ativo, identificada pelo id
        da linha em item_conserto. A trigger do banco devolve a quantidade ao
        estoque e registra a entrada no histórico.
        """
        _checar_id(item_id, "Item de peça não encontrado neste conserto.")
        with self._cursor() as cur:
            if self._travar_conserto(cur, conserto_id) not in (
                SituacaoConserto.PENDENTE,
                SituacaoConserto.EM_EXECUCAO,
            ):
                raise OperacaoNaoPermitida(
                    "Não é possível alterar as peças de um conserto concluído "
                    "ou cancelado."
                )
            cur.execute(
                "SELECT i.id, i.peca_id, p.nome, i.quantidade, i.preco_unitario "
                "FROM item_conserto i JOIN peca p ON p.id = i.peca_id "
                "WHERE i.id = %s AND i.conserto_id = %s",
                (item_id, conserto_id),
            )
            i = cur.fetchone()
            if i is None:
                raise RegistroNaoEncontrado(
                    "Item de peça não encontrado neste conserto."
                )
            # Peça excluída (inativa) volta a aparecer no estoque ao receber
            # a devolução.
            cur.execute(
                "UPDATE peca SET ativo = true WHERE id = %s AND NOT ativo",
                (i["peca_id"],),
            )
            cur.execute("DELETE FROM item_conserto WHERE id = %s", (i["id"],))
            return ItemUsado(
                peca_id=i["peca_id"],
                nome=i["nome"],
                quantidade=i["quantidade"],
                preco_unitario=i["preco_unitario"],
                id=i["id"],
            )


# ---------------------------------------------------------------------------
# APLICAÇÃO WEB (FLASK)
# ---------------------------------------------------------------------------
def criar_app() -> Flask:
    """Cria e configura a aplicação Flask."""
    app = Flask(
        __name__,
        template_folder=str(TEMPLATE_DIR),
        static_folder=str(STATIC_DIR),
    )
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "oficina-dev-key")
    oficina = Oficina()
    atexit.register(oficina.fechar)

    @app.errorhandler(ErroArmazenamento)
    def banco_indisponivel(erro):
        """Mostra uma mensagem simples quando o banco não responde."""
        return (
            f"<h1>Banco de dados indisponível</h1><p>{escape(str(erro))}</p>",
            503,
        )

    # -----------------------------------------------------------------------
    # PÁGINA INICIAL
    # -----------------------------------------------------------------------
    @app.route("/")
    def index():
        """Exibe o painel principal com os indicadores da oficina."""
        dados = oficina.obter_resumo()
        resumo = {
            "total_consertos": dados["total_consertos"],
            "pendentes": dados["pendentes"],
            "em_execucao": dados["em_execucao"],
            "concluidos": dados["concluidos"],
            "cancelados": dados["cancelados"],
            "faturamento": formatar_moeda(dados["faturamento"]),
            "valor_estoque": formatar_moeda(dados["valor_estoque"]),
        }
        return render_template("index.html", resumo=resumo)

    # -----------------------------------------------------------------------
    # CADASTRO DE CONSERTOS
    # -----------------------------------------------------------------------
    @app.route("/cadastrar", methods=["GET", "POST"])
    def cadastrar():
        """Exibe o formulário e processa novos cadastros."""
        if request.method == "POST":
            cliente = request.form.get("cliente", "")
            veiculo = request.form.get("veiculo", "")
            mecanico = request.form.get("mecanico", "")
            problema_sel = request.form.get("problema", "").strip()
            problema_outro = request.form.get("problema_outro", "")
            problema = problema_outro if problema_sel == "outro" else problema_sel
            try:
                conserto = oficina.cadastrar_conserto(
                    cliente, veiculo, problema, mecanico
                )
                flash(
                    f"Conserto #{conserto.id:04d} cadastrado com sucesso.",
                    "sucesso"
                )
                return redirect(
                    url_for("detalhe_conserto", conserto_id=conserto.id)
                )
            except ErroOficina as erro:
                flash(str(erro), "erro")
                return render_template(
                    "cadastrar.html",
                    problemas=PROBLEMAS_COMUNS,
                    form_dados={
                        "cliente": cliente,
                        "veiculo": veiculo,
                        "mecanico": mecanico,
                        "problema": problema_sel,
                        "problema_outro": problema_outro,
                    },
                )
        return render_template("cadastrar.html", problemas=PROBLEMAS_COMUNS)

    # -----------------------------------------------------------------------
    # LISTAGEM E PESQUISA DE CONSERTOS
    # -----------------------------------------------------------------------
    @app.route("/consertos")
    def listar_consertos():
        """Exibe os consertos e permite pesquisar e filtrar os registros."""
        termo = request.args.get("q", "").strip()
        situacao_filtro = request.args.get("situacao", "").strip()
        try:
            if termo:
                consertos = oficina.buscar_consertos_por_texto(termo)
                if situacao_filtro:
                    situacao_enum = SituacaoConserto(situacao_filtro)
                    consertos = [
                        c for c in consertos
                        if c.situacao == situacao_enum
                    ]
            elif situacao_filtro:
                situacao_enum = SituacaoConserto(situacao_filtro)
                consertos = oficina.listar_consertos(situacao_enum)
            else:
                consertos = oficina.listar_consertos()
        except (ErroOficina, ValueError) as erro:
            flash(str(erro), "erro")
            consertos = oficina.listar_consertos()
        return render_template(
            "consertos.html",
            consertos=consertos,
            termo=termo,
            situacao_filtro=situacao_filtro,
            situacoes=list(SituacaoConserto),
        )

    # -----------------------------------------------------------------------
    # DETALHES E GERENCIAMENTO DE UM CONSERTO
    # -----------------------------------------------------------------------
    @app.route("/consertos/<int:conserto_id>", methods=["GET", "POST"])
    def detalhe_conserto(conserto_id: int):
        """Exibe os detalhes de um atendimento e processa suas operações."""
        try:
            conserto = oficina.buscar_conserto_por_id(conserto_id)
        except RegistroNaoEncontrado as erro:
            flash(str(erro), "erro")
            return redirect(url_for("listar_consertos"))

        if request.method == "POST":
            acao = request.form.get("acao", "").strip()
            try:
                if acao == "usar_peca":
                    peca_id = int(request.form.get("peca", "0"))
                    quantidade = int(request.form.get("quantidade", "0"))
                    item = oficina.usar_peca(conserto_id, peca_id, quantidade)
                    flash(
                        f"Peça registrada: {item.nome} x{item.quantidade} "
                        f"({formatar_moeda(item.subtotal)}).",
                        "sucesso",
                    )
                elif acao == "remover_peca":
                    item_id = int(request.form.get("item_id", "0"))
                    item_removido = oficina.remover_peca_conserto(
                        conserto_id, item_id
                    )
                    flash(
                        f"Peça '{item_removido.nome}' (x{item_removido.quantidade}) "
                        "removida do conserto e devolvida ao estoque.",
                        "sucesso",
                    )
                elif acao == "comentar":
                    texto = request.form.get("comentario", "")
                    oficina.adicionar_comentario(
                        conserto_id, conserto.mecanico, texto
                    )
                    flash("Comentário salvo.", "sucesso")
                elif acao == "manter":
                    if conserto.situacao in (
                        SituacaoConserto.CONCLUIDO,
                        SituacaoConserto.CANCELADO,
                    ):
                        flash(
                            "Um conserto concluído ou cancelado não pode ser "
                            "mantido em execução.",
                            "erro",
                        )
                    else:
                        if conserto.situacao == SituacaoConserto.PENDENTE:
                            oficina.iniciar_conserto(conserto_id)
                        flash("Conserto mantido em execução.", "sucesso")
                elif acao == "concluir":
                    texto_mao_de_obra = request.form.get("mao_de_obra", "").strip()
                    if not texto_mao_de_obra:
                        raise DadoInvalido(
                            "Informe o valor da mão de obra para concluir o conserto."
                        )
                    mao_de_obra = validar_dinheiro(texto_mao_de_obra, "Mão de obra")
                    oficina.concluir_conserto(conserto_id, mao_de_obra)
                    flash("Conserto concluído com sucesso.", "sucesso")
                elif acao == "cancelar":
                    qtd_itens = len(conserto.pecas_usadas)
                    oficina.cancelar_conserto(conserto_id)
                    if qtd_itens > 0:
                        flash(
                            f"Conserto #{conserto.id:04d} cancelado e peças devolvidas ao estoque.",
                            "sucesso",
                        )
                    else:
                        flash(
                            f"Conserto #{conserto.id:04d} cancelado com sucesso.",
                            "sucesso",
                        )
                else:
                    flash("Ação inválida.", "erro")
            except ValueError:
                flash("Informe valores numéricos válidos.", "erro")
            except ErroOficina as erro:
                flash(str(erro), "erro")

            return redirect(
                url_for("detalhe_conserto", conserto_id=conserto_id)
            )

        return render_template(
            "detalhe.html",
            conserto=conserto,
            estoque=oficina.estoque,
            formatar_moeda=formatar_moeda,
        )

    # -----------------------------------------------------------------------
    # EDIÇÃO DE CONSERTO
    # -----------------------------------------------------------------------
    @app.route("/consertos/<int:conserto_id>/editar", methods=["GET", "POST"])
    def editar_conserto(conserto_id: int):
        """Exibe o formulário e processa a edição de um conserto ativo."""
        try:
            conserto = oficina.buscar_conserto_por_id(conserto_id)
        except RegistroNaoEncontrado as erro:
            flash(str(erro), "erro")
            return redirect(url_for("listar_consertos"))

        if conserto.situacao in (
            SituacaoConserto.CONCLUIDO,
            SituacaoConserto.CANCELADO,
        ):
            flash(
                "Não é possível editar um conserto concluído ou cancelado.",
                "erro",
            )
            return redirect(url_for("detalhe_conserto", conserto_id=conserto_id))

        if request.method == "POST":
            cliente = request.form.get("cliente", "")
            veiculo = request.form.get("veiculo", "")
            mecanico = request.form.get("mecanico", "")
            problema = request.form.get("problema", "")
            mao_de_obra = request.form.get("mao_de_obra", "")
            try:
                oficina.editar_conserto(
                    conserto_id=conserto_id,
                    cliente=cliente,
                    veiculo=veiculo,
                    mecanico=mecanico,
                    problema=problema,
                    mao_de_obra=mao_de_obra,
                )
                flash(
                    f"Conserto #{conserto.id:04d} atualizado com sucesso.",
                    "sucesso",
                )
                return redirect(
                    url_for("detalhe_conserto", conserto_id=conserto_id)
                )
            except ErroOficina as erro:
                flash(str(erro), "erro")
                return render_template(
                    "editar_conserto.html",
                    conserto=conserto,
                    form_dados={
                        "cliente": cliente,
                        "veiculo": veiculo,
                        "mecanico": mecanico,
                        "problema": problema,
                        "mao_de_obra": mao_de_obra,
                    },
                )

        return render_template(
            "editar_conserto.html",
            conserto=conserto,
            form_dados={
                "cliente": conserto.cliente,
                "veiculo": conserto.veiculo,
                "mecanico": conserto.mecanico,
                "problema": conserto.problema,
                "mao_de_obra": formatar_decimal_input(conserto.mao_de_obra),
            },
        )

    # -----------------------------------------------------------------------
    # GERENCIAMENTO DO ESTOQUE
    # -----------------------------------------------------------------------
    @app.route("/estoque", methods=["GET", "POST"])
    def estoque():
        """
        Exibe o estoque e processa entrada, edição inline e exclusão de peças.
        """
        edicao_erro = None

        if request.method == "POST":
            acao = request.form.get("acao", "adicionar").strip()

            if acao == "editar_peca":
                peca_id_str = request.form.get("peca_id", "0")
                nome = request.form.get("nome", "")
                qtd_str = request.form.get("quantidade", "")
                custo_str = request.form.get("custo", "")
                venda_str = request.form.get("venda", "")
                erros_campos = {}

                try:
                    peca_id = int(peca_id_str)
                except ValueError:
                    flash("Identificador de peça inválido.", "erro")
                    return redirect(url_for("estoque"))

                if not nome.strip():
                    erros_campos["nome"] = "Nome da peça é obrigatório."

                quantidade = None
                try:
                    if not qtd_str.strip() or "." in qtd_str or "," in qtd_str:
                        raise ValueError()
                    quantidade = validar_inteiro_nao_negativo(
                        int(qtd_str.strip()), "Quantidade"
                    )
                except (ValueError, DadoInvalido):
                    erros_campos["quantidade"] = "Informe um inteiro >= 0."

                custo = None
                try:
                    custo = validar_dinheiro(custo_str, "Preço de custo")
                except DadoInvalido as e:
                    erros_campos["custo"] = str(e)

                venda = None
                try:
                    venda = validar_dinheiro(venda_str, "Preço de venda")
                except DadoInvalido as e:
                    erros_campos["venda"] = str(e)

                if not erros_campos:
                    try:
                        peca = oficina.editar_peca(
                            peca_id, nome, quantidade, custo, venda
                        )
                        flash(
                            f"Peça '{peca.nome}' atualizada com sucesso.",
                            "sucesso",
                        )
                        return redirect(url_for("estoque"))
                    except DadoInvalido as erro:
                        erros_campos["nome"] = str(erro)
                    except ErroOficina as erro:
                        flash(str(erro), "erro")
                        return redirect(url_for("estoque"))

                flash("Corrija os campos destacados na edição da peça.", "erro")
                edicao_erro = {
                    "peca_id": peca_id,
                    "nome": nome,
                    "quantidade": qtd_str,
                    "custo": custo_str,
                    "venda": venda_str,
                    "erros": erros_campos,
                }

            elif acao == "excluir_peca":
                try:
                    peca_id = int(request.form.get("peca_id", "0"))
                    peca_removida = oficina.excluir_peca(peca_id)
                    flash(
                        f"Peça '{peca_removida.nome}' excluída do estoque.",
                        "sucesso",
                    )
                except ValueError:
                    flash("Identificador de peça inválido.", "erro")
                except ErroOficina as erro:
                    flash(str(erro), "erro")
                return redirect(url_for("estoque"))

            else:
                nome = request.form.get("nome", "")
                try:
                    quantidade = int(request.form.get("quantidade", "0"))
                    custo = validar_dinheiro(
                        request.form.get("custo", ""), "Preço de custo"
                    )
                    venda = validar_dinheiro(
                        request.form.get("venda", ""), "Preço de venda"
                    )
                    peca = oficina.adicionar_peca(nome, quantidade, custo, venda)
                    flash(
                        f"Estoque atualizado: {peca.nome} "
                        f"({peca.quantidade} un.).",
                        "sucesso",
                    )
                    return redirect(url_for("estoque"))
                except ValueError:
                    flash("Quantidade deve ser um número inteiro válido.", "erro")
                except ErroOficina as erro:
                    flash(str(erro), "erro")

        return render_template(
            "estoque.html",
            pecas=oficina.estoque,
            valor_estoque=formatar_moeda(oficina.calcular_valor_em_estoque()),
            formatar_moeda=formatar_moeda,
            formatar_decimal_input=formatar_decimal_input,
            edicao_erro=edicao_erro,
        )

    # -----------------------------------------------------------------------
    # HISTÓRICO DE MOVIMENTAÇÕES
    # -----------------------------------------------------------------------
    @app.route("/historico")
    def historico():
        """Exibe as movimentações do estoque da mais recente para a mais antiga."""
        movimentacoes = oficina.listar_movimentacoes()
        return render_template("historico.html", movimentacoes=movimentacoes)

    return app


# ---------------------------------------------------------------------------
# INICIALIZAÇÃO DA APLICAÇÃO
# ---------------------------------------------------------------------------
app = criar_app()

if __name__ == "__main__":
    app.run(debug=True, use_reloader=False)