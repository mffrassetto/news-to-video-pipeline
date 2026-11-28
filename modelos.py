"""Tipos de dados compartilhados pela rotina diária de vídeo, e a forma única de um erro ir ao log.
Não consome nada; declara estruturas imutáveis.
Expõe Tema, TipoDia, Rede, Noticia, Roteiro, Resumo, FalhaPrevista, descrever_erro, texto_da_falha e causa_da_falha.
"""
import re
import traceback
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Tema = Literal["ia", "sites", "ecommerce", "tecnologia"]
TipoDia = Literal["noticia", "perene", "resumo"]
Rede = Literal["tiktok", "instagram", "facebook"]


class FalhaPrevista(RuntimeError):
    """Falha esperada do próprio projeto (configuração ausente, vídeo que não gerou): a linha de
    comando a resume em uma mensagem. Qualquer outro erro é bug e mantém o traceback."""


# Quanto de uma falha prevista vai a um aviso ou à conferência de partida: a saída de um programa pode ser longa.
MAX_CARACTERES_DA_FALHA = 200
_CAMINHO_DE_ARQUIVO = re.compile(r"(?:/[^\s:'\"()]+)+")


def texto_da_falha(erro: FalhaPrevista) -> str:
    """A mensagem de uma falha prevista para a dona e para a partida: cada caminho de arquivo vira só o nome do arquivo
    (a organização das pastas da máquina não vai a mensagem nenhuma) e o texto é cortado. Um lugar só."""
    texto = _CAMINHO_DE_ARQUIVO.sub(lambda achado: achado.group().rstrip("/").rsplit("/", 1)[-1] or "caminho",
                                    str(erro))
    return texto[:MAX_CARACTERES_DA_FALHA]


def causa_da_falha(erro: Exception) -> str:
    """O motivo de uma falha nos avisos à dona: da falha prevista, a mensagem (nossa, já sem caminhos); das demais,
    só o tipo, porque a mensagem de terceiros pode trazer URL ou segredo."""
    if isinstance(erro, FalhaPrevista):
        return texto_da_falha(erro)
    return f"erro inesperado ({type(erro).__name__})"


def descrever_erro(erro: BaseException) -> str:
    """O que um erro deixa no log. Da FalhaPrevista, a mensagem (texto nosso, sem dado de terceiro); das demais,
    o tipo e os quadros da pilha sem a mensagem, que pode carregar texto de matéria, de prompt ou cabeçalho."""
    if isinstance(erro, FalhaPrevista):
        return f"{type(erro).__name__}: {erro}"
    return f"{type(erro).__name__}\n" + "".join(traceback.format_tb(erro.__traceback__))


@dataclass(frozen=True)
class Noticia:
    url: str
    titulo: str
    resumo: str
    veiculo: str
    tema: Tema
    publicada_em: datetime


@dataclass(frozen=True)
class Roteiro:
    rotulo: str
    capa_titulo: str
    capa_apoio: str
    fato_titulo: str
    fato_texto: str
    veiculo: str
    contexto_titulo: str
    contexto_texto: str
    impacto_titulo: str
    impacto_itens: list[tuple[str, str]]
    fazer_titulo: str
    fazer_passos: list[str]
    chamada: str
    legenda: str
    hashtags: list[str]
    fontes: list[str]


@dataclass(frozen=True)
class Resumo:
    capa_titulo: str
    itens: list[tuple[str, str]]  # (veículo, título); exatamente quatro
    legenda: str
    hashtags: list[str]
    fontes: list[str]
    artigo_titulo: str
    artigo_descricao: str
    artigo_markdown: str
