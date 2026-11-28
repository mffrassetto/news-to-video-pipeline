"""Pauta sensível (spec 5.4): a rede de palavras, a soma dela com a marca do modelo e a leitura da marca gravada.
Consome config (PALAVRAS_SENSIVEIS, CARACTERES_DA_REDE) e travas.palavras; pura, sem rede nem modelo.
Expõe Marca, SEM_MARCA, os MOTIVO_*, motivo_da_rede, marcar (notícia: modelo OU rede), marcar_resumo (sensível se
algum item for), subir (a marca de uma versão nova nunca desce) e marca_do_dia (o único lugar que lê a marca do
registro: ausente vale sensível, salvo no perene).
"""
import unicodedata
from dataclasses import dataclass

import config
from travas import palavras

MOTIVO_SEM_RESPOSTA_DO_MODELO = "o modelo não disse se a pauta é sensível; na dúvida, é"
MOTIVO_SEM_MARCA_GRAVADA = "o dia não tem a marca de pauta sensível gravada; na dúvida, é"
MOTIVO_GRAVADO_SEM_TEXTO = "marcada como sensível no preparo"
_RADICAL = "*"


@dataclass(frozen=True)
class Marca:
    sensivel: bool
    motivo: str | None


SEM_MARCA = Marca(False, None)


def _sem_acento(palavra: str) -> str:
    decomposta = unicodedata.normalize("NFKD", palavra)
    return "".join(c for c in decomposta if not unicodedata.combining(c))


def _casa(palavra: str, entrada: str) -> bool:
    if entrada.endswith(_RADICAL):
        return palavra.startswith(entrada[:-1])
    return palavra == entrada


def _primeira_sensivel(texto: str) -> str | None:
    """A primeira palavra do texto que está na rede, com o acento dela, para a dona reconhecer."""
    achadas = palavras(texto)
    # Entrada com espaço ("recall of") casa duas palavras seguidas; as demais, uma.
    for palavra, seguinte in zip(achadas, [*achadas[1:], ""]):
        for candidata in (palavra, f"{palavra} {seguinte}"):
            if any(_casa(_sem_acento(candidata), entrada) for entrada in config.PALAVRAS_SENSIVEIS):
                return candidata
    return None


def _comeco(texto: str) -> str:
    """Os primeiros config.CARACTERES_DA_REDE caracteres, sem a palavra que o corte partiria ao meio («O sec» de
    «século» casava a sigla SEC)."""
    limite = config.CARACTERES_DA_REDE
    if len(texto) <= limite or texto[limite].isspace():
        return texto[:limite]
    return texto[:limite].rsplit(None, 1)[0] if " " in texto[:limite].strip() else ""


def motivo_da_rede(titulo: str, texto: str) -> str | None:
    """Por que a rede marca a matéria (a palavra e onde ela está), ou None. O título é conferido primeiro; do texto,
    só o começo (config.CARACTERES_DA_REDE), onde mora o centro da notícia."""
    for onde, conteudo in (("título", titulo), ("começo da matéria", _comeco(texto or ""))):
        achada = _primeira_sensivel(conteudo or "")
        if achada:
            return f"a palavra «{achada}» está no {onde}"
    return None


def marcar(sensivel_do_modelo: bool | None, motivo_do_modelo: str | None, titulo: str, texto: str) -> Marca:
    """Notícia: sensível se o modelo disse que sim, se não respondeu (None) ou se a rede achou palavra."""
    motivos = []
    if sensivel_do_modelo is None:
        motivos.append(MOTIVO_SEM_RESPOSTA_DO_MODELO)
    elif sensivel_do_modelo:
        motivos.append(motivo_do_modelo or "o modelo marcou a pauta como sensível")
    da_rede = motivo_da_rede(titulo, texto)
    if da_rede:
        motivos.append(da_rede)
    return Marca(True, "; ".join(motivos)) if motivos else SEM_MARCA


def marcar_resumo(itens: list[dict]) -> Marca:
    """Resumo de domingo: sensível se algum item for, pela marca gravada no dia dele ou pela rede no texto (um dia
    gravado antes de a marca existir não escapa)."""
    motivos = []
    for item in itens:
        gravada = _marca_gravada(item.get("sensivel"), item.get("motivo_sensivel"), "noticia")
        motivo = gravada.motivo or motivo_da_rede(item["titulo"], item.get("texto") or "")
        if motivo:
            motivos.append(f"item «{item['titulo']}»: {motivo}")
    return Marca(True, "; ".join(motivos)) if motivos else SEM_MARCA


def subir(anterior: Marca, nova: Marca) -> Marca:
    """A marca de uma versão refeita: só sobe. Uma prévia sensível já mostrada não vira comum porque a versão nova
    tirou o item; a nova, se sensível, traz o motivo dos itens que ela tem."""
    return nova if nova.sensivel or not anterior.sensivel else anterior


def _marca_gravada(sensivel, motivo: str | None, tipo: str | None) -> Marca:
    if sensivel is None:
        # Banco antigo, dia preparado antes da marca existir, escrita que esqueceu a coluna: falha para o lado seguro.
        return SEM_MARCA if tipo == "perene" else Marca(True, MOTIVO_SEM_MARCA_GRAVADA)
    return Marca(True, motivo or MOTIVO_GRAVADO_SEM_TEXTO) if sensivel else SEM_MARCA


def marca_do_dia(dia: dict) -> Marca:
    """A marca de um dia do registro (ou de uma amostra): a máquina, a prévia, a retomada e a pausa leem daqui."""
    return _marca_gravada(dia.get("sensivel"), dia.get("motivo_sensivel"), dia.get("tipo"))
