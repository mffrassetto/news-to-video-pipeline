"""Narração das cenas: monta o texto falado, pede a fala à ElevenLabs e mede cada bloco.
Consome Roteiro e Resumo (modelos.py), config.py (voz, pronúncia, teto) e mixagem.py (duração real do mp3).
Expõe textos_das_cenas, texto_falado, duracoes_das_cenas, ClienteElevenLabs, Fala, FalhaDaFala,
Narracao, NarracaoFalhou e narrar.
"""
import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import requests

import config
import mixagem
from modelos import Resumo, Roteiro
from video import DURACOES, FPS

_FIM_DE_FRASE = (".", "!", "?", "…", ":")
# Endereço é só o que tem esquema, "www." ou caminho ("mffwebagency.com.br/blog"); a tela mostra, a fala não lê.
# Domínio nu fica e é falado: "Booking.com", "Character.ai" e "Open.AI" são nomes de empresa, sujeito da frase.
# O endereço termina antes da pontuação que o segue, que é da frase; o último rótulo do domínio com caminho é de
# letras ("3.5/10" é nota, não endereço).
_FIM_DO_ENDERECO = r"""[^\s.,;:!?…)»"']"""
_URL = re.compile(rf"(?:https?://|www\.)\S*{_FIM_DO_ENDERECO}"
                  rf"|\b(?:[\w-]+\.)+[a-z]{{2,}}/(?:\S*{_FIM_DO_ENDERECO})?", re.IGNORECASE)
_ESPACO_ANTES_DA_PONTUACAO = re.compile(r"\s+([.,;:!?…])")
_HASHTAG = re.compile(r"#(?!\d)\w+")
_RANKING = re.compile(r"#(\d+)")
_PREFIXO_FONTE = "Fonte:"
_E_COMERCIAL = re.compile(r"\s*&\s*")
_SIGLA_SEM_VOGAL = re.compile(r"\b[B-DF-HJ-NP-TV-Z]{2,%d}\b" % config.MAX_LETRAS_DE_SIGLA)
# Chave mais longa primeiro: "mffwebagency" tem de vencer "MFF" se um dia o dicionário ganhar prefixos.
# Fronteira por lookaround, não \b: "U.S." termina em ponto, onde \b falha; e "$" fecha a palavra para "US$" ficar.
# Hífen seguido de letra ("UK-based") entra no casamento: _falada o troca por espaço.
_PRONUNCIA = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(c) for c in sorted(config.PRONUNCIA, key=len, reverse=True))
    + r")(?:-(?=[A-Za-z])|(?![\w$]))")


class FalhaDaFala(Exception):
    """Uma chamada de fala que não deu. `repetivel`: vale tentar de novo (rede, 429, 5xx).
    A mensagem não traz o texto enviado nem a chave."""

    def __init__(self, motivo: str, repetivel: bool = False):
        super().__init__(motivo)
        self.repetivel = repetivel


class NarracaoFalhou(Exception):
    """A narração do dia não saiu (falha da fala ou teto de duração); o dia segue só com a trilha.
    `caracteres` é o que já foi cobrado até aqui."""

    def __init__(self, motivo: str, caracteres: int):
        super().__init__(motivo)
        self.caracteres = caracteres


@dataclass(frozen=True)
class Fala:
    audio: bytes
    caracteres: int


@dataclass(frozen=True)
class Narracao:
    arquivos: tuple[Path, ...]
    duracoes_cenas: tuple[float, ...]
    velocidade: float
    caracteres: int  # cobrados nesta narração, somando as velocidades tentadas


@dataclass
class _Gasto:
    caracteres: int = 0


# ---------- o que é falado

def textos_das_cenas(peca: Roteiro | Resumo) -> list[list[str]]:
    """Os trechos falados de cada cena: a linha principal (config.CAMPOS_FALADOS). Sem texto novo do
    modelo; rótulos do molde, veículo, contador e URL ficam de fora."""
    campos_por_cena = config.CAMPOS_FALADOS["resumo" if isinstance(peca, Resumo) else "roteiro"]
    return [[trecho for campo in campos for trecho in _valores(peca, campo)] for campos in campos_por_cena]


_CAMPO_COM_INDICE = re.compile(r"(?P<nome>\w+)(?:\[(?P<item>\d+)\])?(?:\.(?P<parte>\d+))?")


def _valores(peca: Roteiro | Resumo, campo: str) -> list[str]:
    """Resolve a notação de config.CAMPOS_FALADOS em trechos de texto."""
    if campo.startswith("="):
        return [campo[1:]]
    achado = _CAMPO_COM_INDICE.fullmatch(campo)
    valor = getattr(peca, achado["nome"])
    if achado["item"] is not None:
        valor = valor[int(achado["item"])]
    if achado["parte"] is None:
        return [valor]
    parte = int(achado["parte"])
    return [valor[parte]] if achado["item"] is not None else [item[parte] for item in valor]


def _limpar(trecho: str) -> str:
    if trecho.startswith(_PREFIXO_FONTE):
        return ""
    # "#1" é ranking, não hashtag: vira "número 1" para a frase não perder o sentido. O endereço sai antes, com o
    # "#1" que for dele.
    sem_endereco = " ".join(_HASHTAG.sub("", _RANKING.sub(r"número \1", _URL.sub("", trecho))).split())
    return _ESPACO_ANTES_DA_PONTUACAO.sub(r"\1", sem_endereco)


def _com_ponto(trecho: str) -> str:
    # O ponto dá a pausa de fim de frase ao título e ao termo, que na tela não têm pontuação.
    return trecho if trecho.endswith(_FIM_DE_FRASE) else trecho + "."


def _falada(achado: re.Match) -> str:
    """A pronúncia da sigla. O hífen de "U.S.-based" vira espaço, para a fala não ler "Estados Unidos-based". O ponto de
    "U.S." fica quando a palavra seguinte abre uma frase em português: "nos U.S. Depois veio" mantém a pausa."""
    fala = config.PRONUNCIA[achado.group(1)]
    proxima = achado.string[achado.end():].split(maxsplit=1)[:1]
    fecha_a_frase = achado.group(1).endswith(".") and bool(proxima) and proxima[0] in config.INICIOS_DE_FRASE
    return fala + ("." if fecha_a_frase else "") + (" " if achado.group().endswith("-") else "")


def texto_falado(trechos: list[str]) -> str:
    """O texto de uma cena como vai à fala: sem URL, hashtag nem "Fonte:", com a pronúncia das siglas."""
    limpos = [t for t in map(_limpar, trechos) if t]
    # A pronúncia vem antes do ponto final do trecho: "U.S." no fim do trecho perde o ponto da sigla e ganha o da frase.
    texto = " ".join(_com_ponto(_PRONUNCIA.sub(_falada, trecho)) for trecho in limpos)
    texto = _E_COMERCIAL.sub(" e ", texto)
    return _SIGLA_SEM_VOGAL.sub(lambda m: " ".join(m.group()), texto)


# ---------- duração

def _em_quadros(segundos: float) -> float:
    # A captura desenha round(duração * FPS) quadros; fechar em quadro inteiro mantém tela e áudio no mesmo fim.
    # O 1e-6 evita que 5,4 s * 30 = 162,00000000000003 vire 163 quadros.
    return round(math.ceil(segundos * FPS - 1e-6) / FPS, 4)


def duracoes_das_cenas(molde: tuple[float, ...], falas_s: tuple[float, ...]) -> tuple[float, ...]:
    """Cada cena dura o maior entre o tempo do molde e a fala mais a folga; só fica mais tempo parada."""
    return tuple(max(tempo, _em_quadros(fala + config.FOLGA_APOS_FALA_S))
                 for tempo, fala in zip(molde, falas_s, strict=True))


# ---------- cliente da ElevenLabs

class ClienteElevenLabs:
    def __init__(self, chave: str, http=requests):
        self._chave, self._http = chave, http

    def __repr__(self) -> str:
        return "ClienteElevenLabs()"  # a chave nunca aparece, nem em traceback

    def falar(self, texto: str, velocidade: float, anterior: str = "", proximo: str = "") -> Fala:
        try:
            resposta = self._http.post(
                f"{config.URL_FALA}/{config.VOZ_ID}", params={"output_format": config.FORMATO_FALA},
                headers={"xi-api-key": self._chave}, json=_corpo(texto, velocidade, anterior, proximo),
                timeout=config.TIMEOUT_FALA_S)
        except requests.RequestException:
            raise FalhaDaFala("erro de rede", repetivel=True) from None
        if resposta.status_code == 429 or resposta.status_code >= 500:
            raise FalhaDaFala(f"ElevenLabs respondeu {resposta.status_code}", repetivel=True)
        if resposta.status_code >= 400:
            raise FalhaDaFala(f"ElevenLabs recusou o pedido ({resposta.status_code})")
        if not resposta.headers.get("content-type", "").startswith("audio/"):
            raise FalhaDaFala("a resposta da ElevenLabs não veio em áudio")
        return Fala(resposta.content, _custo(resposta, texto))


def _custo(resposta, texto: str) -> int:
    """Caracteres cobrados pelo cabeçalho; sem ele, ou ilegível, o melhor palpite é o texto enviado."""
    try:
        return int(resposta.headers["character-cost"])
    except (KeyError, ValueError):
        return len(texto)


def _corpo(texto: str, velocidade: float, anterior: str, proximo: str) -> dict:
    corpo = {"text": texto, "model_id": config.MODELO_VOZ, "language_code": config.IDIOMA_VOZ}
    # O verificado em 2026-11-22 não manda voice_settings; só o acrescentamos quando a velocidade muda.
    if velocidade != 1.0:
        corpo["voice_settings"] = {"speed": velocidade}
    if anterior:
        corpo["previous_text"] = anterior
    if proximo:
        corpo["next_text"] = proximo
    return corpo


# ---------- blocos e escada de velocidade

def _arquivo_do_bloco(pasta: Path, numero: int, velocidade: float, *textos: str) -> Path:
    # O hash cobre tudo que muda o áudio: refazer o dia reaproveita o mp3 igual sem cobrar de novo.
    impressao = "|".join([config.VOZ_ID, config.MODELO_VOZ, str(velocidade), *textos])
    return pasta / f"cena{numero}-{hashlib.sha1(impressao.encode()).hexdigest()[:10]}.mp3"


def _falar_com_repeticao(cliente, texto: str, velocidade: float, anterior: str, proximo: str) -> Fala:
    """Uma repetição, só para falha de rede; mais do que isso é gastar a espera da dona."""
    try:
        return cliente.falar(texto, velocidade, anterior, proximo)
    except FalhaDaFala as erro:
        if not erro.repetivel:
            raise
    return cliente.falar(texto, velocidade, anterior, proximo)


def _gerar_bloco(falados: list[str], numero: int, velocidade: float, cliente, pasta: Path,
                 gasto: _Gasto) -> Path:
    texto = falados[numero]
    anterior = falados[numero - 1] if numero else ""
    proximo = falados[numero + 1] if numero + 1 < len(falados) else ""
    arquivo = _arquivo_do_bloco(pasta, numero + 1, velocidade, texto, anterior, proximo)
    if arquivo.exists():
        return arquivo
    try:
        fala = _falar_com_repeticao(cliente, texto, velocidade, anterior, proximo)
    except FalhaDaFala as erro:
        raise NarracaoFalhou(f"a fala falhou no bloco {numero + 1} de {len(falados)} ({erro})",
                             gasto.caracteres) from None
    gasto.caracteres += fala.caracteres
    parcial = arquivo.with_suffix(".mp3.tmp")  # só o arquivo inteiro vira cache: queda no meio não o corrompe
    parcial.write_bytes(fala.audio)
    parcial.replace(arquivo)
    return arquivo


def _gerar_lote(falados: list[str], velocidade: float, cliente, pasta: Path,
                gasto: _Gasto) -> tuple[list[Path], tuple[float, ...]]:
    arquivos = [_gerar_bloco(falados, n, velocidade, cliente, pasta, gasto) for n in range(len(falados))]
    try:
        return arquivos, tuple(mixagem.duracao_do_arquivo(a) for a in arquivos)
    except mixagem.FalhaMixagem as erro:
        raise NarracaoFalhou(f"não consegui medir a fala ({erro})", gasto.caracteres) from None


def velocidade_inicial(cenas: list[list[str]]) -> float:
    """A primeira velocidade em que a estimativa (caracteres pela taxa medida) cabe no teto; se nenhuma
    cabe, a mais rápida, que ainda vale uma tentativa real. Evita gerar a fala em velocidade que
    já se sabe que estoura."""
    caracteres = [len(texto_falado(trechos)) for trechos in cenas]
    for velocidade in config.VELOCIDADES_DA_FALA:
        falas = tuple(c / (config.CARACTERES_POR_SEGUNDO * velocidade) for c in caracteres)
        if sum(duracoes_das_cenas(DURACOES, falas)) <= config.TETO_VIDEO_S:
            return velocidade
    return config.VELOCIDADES_DA_FALA[-1]


def narrar(cenas: list[list[str]], cliente, pasta: Path) -> Narracao:
    """Fala de cada cena em bloco próprio, medida depois de pronta (nunca estimada). Se a soma
    passa do teto, regera o lote mais rápido; esgotadas as velocidades, NarracaoFalhou."""
    pasta.mkdir(parents=True, exist_ok=True)
    falados = [texto_falado(trechos) for trechos in cenas]
    gasto = _Gasto()
    for velocidade in (v for v in config.VELOCIDADES_DA_FALA if v >= velocidade_inicial(cenas)):
        arquivos, falas_s = _gerar_lote(falados, velocidade, cliente, pasta, gasto)
        duracoes = duracoes_das_cenas(DURACOES, falas_s)
        if sum(duracoes) <= config.TETO_VIDEO_S:
            return Narracao(tuple(arquivos), duracoes, velocidade, gasto.caracteres)
    raise NarracaoFalhou(f"a fala passou de {config.TETO_VIDEO_S:.0f} s mesmo a {velocidade}x",
                         gasto.caracteres)
