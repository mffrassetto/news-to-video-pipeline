"""Decide o áudio do dia (fala e trilha, só trilha ou nenhum) e o aplica ao vídeo mudo.
Consome narracao (fala), mixagem (trilha e mistura), config e as deps do preparo (narrador, audio_ligado).
Expõe PlanoDeAudio, ResultadoDoAudio, os MODO_*, NOME_MUDO, PASTA_DA_FALA, planejar, destino_da_captura, aplicar
e exigencias_de_conferencia.
"""
import logging
from dataclasses import dataclass
from pathlib import Path

import config
import mixagem
import narracao
from modelos import descrever_erro
from narracao import NarracaoFalhou
from video import DURACOES

log = logging.getLogger("rotina")
MODO_FALA_E_TRILHA = "fala+trilha"
MODO_TRILHA = "trilha"
MODO_NENHUM = "nenhum"
MODO_DESLIGADO = "desligado"
NOME_MUDO = "video-mudo.mp4"
PASTA_DA_FALA = "fala"
_MODOS_COM_AUDIO = (MODO_FALA_E_TRILHA, MODO_TRILHA)


@dataclass(frozen=True)
class PlanoDeAudio:
    ligado: bool
    duracoes: tuple[float, ...]  # das cenas: as do molde, ou as que a fala pediu
    narracao: narracao.Narracao | None
    motivo: str | None  # por que a fala não veio, se não veio
    caracteres: int


@dataclass(frozen=True)
class ResultadoDoAudio:
    modo: str
    motivo: str | None  # texto para a dona na prévia; None quando tudo saiu como previsto
    caracteres: int
    duracao_s: float  # medida no arquivo final (a planejada, se não deu para medir)
    planejada_s: float  # a soma das durações das cenas: o que a conferência exige do arquivo


def planejar(peca, pasta_da_fala: Path, deps) -> PlanoDeAudio:
    """Gera a fala (se der) e diz quanto cada cena dura. Falha da fala nunca sobe: vira só trilha.
    `pasta_da_fala` é o cache dos blocos: a mesma para todas as versões do dia (preparo.pasta_da_fala)."""
    if not deps.audio_ligado:
        return PlanoDeAudio(False, DURACOES, None, None, 0)
    if deps.narrador is None:
        return PlanoDeAudio(True, DURACOES, None, "a chave da ElevenLabs não está configurada", 0)
    try:
        narrada = narracao.narrar(narracao.textos_das_cenas(peca), deps.narrador, pasta_da_fala)
    except NarracaoFalhou as erro:
        return PlanoDeAudio(True, DURACOES, None, str(erro), erro.caracteres)
    except Exception as erro:  # o áudio nunca derruba o dia; só a classe vai ao motivo, nunca o texto
        log.warning("fala falhou: %s", descrever_erro(erro))
        return PlanoDeAudio(True, DURACOES, None, f"erro inesperado na fala ({type(erro).__name__})", 0)
    return PlanoDeAudio(True, narrada.duracoes_cenas, narrada, None, narrada.caracteres)


def destino_da_captura(plano: PlanoDeAudio, destino: Path) -> Path:
    """Com áudio, a captura grava um vídeo mudo ao lado; sem áudio (AUDIO=0) grava direto no destino."""
    return destino.parent / NOME_MUDO if plano.ligado else destino


def aplicar(plano: PlanoDeAudio, mudo: Path, destino: Path, categoria: str) -> ResultadoDoAudio:
    """Põe o áudio no vídeo mudo. Cada degrau de queda mantém um vídeo válido em `destino`."""
    planejada_s = round(sum(plano.duracoes), 2)
    if not plano.ligado:
        return ResultadoDoAudio(MODO_DESLIGADO, None, 0, _medida(destino, planejada_s), planejada_s)
    resultado = _misturar(plano, mudo, destino, categoria, planejada_s)
    if resultado.motivo:
        log.warning("áudio fora do previsto: %s", resultado.motivo)
    return resultado


def _misturar(plano: PlanoDeAudio, mudo: Path, destino: Path, categoria: str,
              planejada_s: float) -> ResultadoDoAudio:
    trilha = mixagem.trilha_da_categoria(categoria)
    if trilha is None:
        return _sem_audio(plano, mudo, destino, planejada_s, "a trilha não existe em trilhas/")
    falas = list(plano.narracao.arquivos) if plano.narracao else None
    try:
        mixagem.misturar(mudo, destino, trilha, plano.duracoes, falas)
    except mixagem.FalhaMixagem as erro:
        return _sem_audio(plano, mudo, destino, planejada_s, f"a mixagem falhou ({erro})")
    except Exception as erro:  # idem: só a classe, a mensagem pode trazer caminho ou conteúdo
        log.warning("mixagem falhou: %s", descrever_erro(erro))
        return _sem_audio(plano, mudo, destino, planejada_s, f"a mixagem falhou ({type(erro).__name__})")
    mudo.unlink(missing_ok=True)
    duracao_s = _medida(destino, planejada_s)
    if falas:
        return ResultadoDoAudio(MODO_FALA_E_TRILHA, None, plano.caracteres, duracao_s, planejada_s)
    return ResultadoDoAudio(MODO_TRILHA, f"só trilha: {plano.motivo}", plano.caracteres, duracao_s, planejada_s)


def _medida(arquivo: Path, planejada_s: float) -> float:
    """A duração que está no arquivo; se o ffprobe não a der, a planejada (o registro não trava o dia)."""
    try:
        return round(mixagem.duracao_do_video(arquivo), 2)
    except mixagem.FalhaMixagem:
        return planejada_s


def _sem_audio(plano: PlanoDeAudio, mudo: Path, destino: Path, planejada_s: float,
               motivo: str) -> ResultadoDoAudio:
    mudo.replace(destino)  # também apaga qualquer pedaço que a mixagem tenha deixado no destino
    motivos = [m for m in (plano.motivo, motivo) if m]
    return ResultadoDoAudio(MODO_NENHUM, f"sem áudio: {'; '.join(motivos)}", plano.caracteres,
                            _medida(destino, planejada_s), planejada_s)


def exigencias_de_conferencia(modo: str | None, planejada_s: float | None, final_s: float | None = None) -> dict:
    """Argumentos extras de video.conferir, do modo e da duração planejada da versão: o preparo os tira do
    resultado, a publicação do registro, e as duas conferências exigem o mesmo. Desligado (ou dia gravado antes do
    áudio existir, sem modo) confere como sempre (20 a 35 s, sem áudio). `final_s` é a reserva de um dia narrado
    preparado por versão antiga, sem duração planejada: sem ela a faixa do vídeo mudo reprovaria a narração."""
    if modo in (None, MODO_DESLIGADO):
        return {}
    return {"duracao_esperada_s": planejada_s if planejada_s is not None else final_s,
            "audio": modo in _MODOS_COM_AUDIO}
