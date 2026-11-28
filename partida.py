"""Conferência de partida: o que falta para a rotina subir (arquivos fora do git, programas, Chrome e ambiente).
Consome config (versões mínimas, variáveis obrigatórias, pasta de trilhas), video (navegador, abrir_em_branco) e o PATH.
Expõe conferir: a lista do que falta, uma linha por problema, vazia quando tudo está no lugar. Sem rede.
Nenhuma linha traz o valor de uma variável de ambiente (nem o CHROME_PATH): só o nome.
"""
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Mapping

import config
import video
from modelos import FalhaPrevista, texto_da_falha

log = logging.getLogger("rotina")

# Um programa que não responde à versão neste tempo está quebrado; a partida não espera mais.
TEMPO_LIMITE_S = 20
_VERSAO_DO_NODE = re.compile(r"^v(\d+)\.(\d+)")
# "ffmpeg version 4.4.2-0ubuntu", "ffmpeg version n7.1", "ffmpeg version 7.0.2-static".
_VERSAO_DO_FFMPEG = re.compile(r"^ffmpeg version n?(\d+)\.(\d+)")
# Build git ("N-112233-gabc", "git-2024-...") ou nightly (data): não traz número de versão, e costuma ser mais novo que o mínimo.
_BUILD_DO_FFMPEG = re.compile(r"^ffmpeg version (?:N-\d+|git-|\d{4}-\d{2}-\d{2})")


def _executar(comando: list[str]) -> str | None:
    """A saída de `comando`, ou None se o programa não existe ou não respondeu."""
    try:
        return subprocess.run(comando, capture_output=True, text=True, timeout=TEMPO_LIMITE_S).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def _termos(arquivo: Path) -> list[str]:
    # Sem o arquivo a trava de termos passaria tudo em silêncio: a lista vazia não é "nada proibido".
    if arquivo.is_dir():
        # O Docker cria uma pasta no lugar de um arquivo de montagem que não existia no host.
        return [f"{arquivo} é uma pasta, não um arquivo (o Docker a cria quando o arquivo não existe no servidor): "
                "apague a pasta e crie o arquivo de termos proibidos antes de subir"]
    if not arquivo.exists():
        return [f"o arquivo de termos proibidos não existe: {arquivo}"]
    if not arquivo.read_text(encoding="utf-8").strip():
        return [f"o arquivo de termos proibidos está vazio: {arquivo}"]
    return []


def _chrome(ambiente: Mapping[str, str]) -> list[str]:
    try:
        caminho = video.navegador(ambiente)
    except FalhaPrevista as erro:
        return [str(erro)]
    # O caminho é configuração da máquina: a mensagem diz onde olhar, sem repeti-lo.
    return [] if Path(caminho).exists() else ["o Chrome não foi encontrado no caminho configurado em CHROME_PATH"]


def _chrome_abre(abrir: Callable[[], None]) -> list[str]:
    try:
        abrir()
    except FalhaPrevista as erro:
        return [f"o Chrome não abriu ({texto_da_falha(erro)}); "
                "no contêiner provavelmente falta --no-sandbox em CHROME_ARGS"]
    return []


def _versao(nome: str, saida: str | None, padrao: re.Pattern, minima: tuple[int, int],
            build: re.Pattern | None = None) -> list[str]:
    if saida is None:
        return [f"{nome} não encontrado no PATH"]
    achada = padrao.match(saida.strip())
    if not achada and build and build.match(saida.strip()):
        log.warning("%s de build de desenvolvimento: versão não conferida (o mínimo é %d.%d)", nome, *minima)
        return []
    if not achada:
        return [f"não consegui ler a versão do {nome}; é preciso {nome} {minima[0]}.{minima[1]} ou mais novo"]
    versao = (int(achada.group(1)), int(achada.group(2)))
    if versao < minima:
        return [f"{nome} {versao[0]}.{versao[1]} é antigo; é preciso {minima[0]}.{minima[1]} ou mais novo"]
    return []


def _node(executar: Callable[[list[str]], str | None]) -> list[str]:
    return _versao("node", executar(["node", "--version"]), _VERSAO_DO_NODE, config.NODE_MINIMO)


def _ffmpeg(executar: Callable[[list[str]], str | None]) -> list[str]:
    problemas = _versao("ffmpeg", executar(["ffmpeg", "-version"]), _VERSAO_DO_FFMPEG, config.FFMPEG_MINIMO,
                        _BUILD_DO_FFMPEG)
    # O ffprobe vem no mesmo pacote do ffmpeg; basta existir.
    if executar(["ffprobe", "-version"]) is None:
        problemas.append("ffprobe não encontrado no PATH")
    return problemas


def _trilhas(pasta: Path) -> list[str]:
    return [] if any(pasta.glob("*.mp3")) else [f"a pasta {pasta} não tem nenhum mp3 (o áudio está ligado)"]


def conferir(variaveis: tuple[str, ...], arquivo_termos: Path, audio_ligado: bool, *,
             pasta_trilhas: Path = config.PASTA_TRILHAS, ambiente: Mapping[str, str] = os.environ,
             executar: Callable[[list[str]], str | None] = _executar,
             abrir_chrome: Callable[[], None] = video.abrir_em_branco) -> list[str]:
    """Tudo o que falta, de uma vez: quem opera conserta numa passada, não numa por partida. O Chrome só é aberto
    se ele e o node estão no lugar: sem eles a abertura falharia por outro motivo e repetiria o problema."""
    do_chrome, do_node = _chrome(ambiente), _node(executar)
    problemas = _termos(arquivo_termos) + do_chrome + do_node + _ffmpeg(executar)
    if not (do_chrome or do_node):
        problemas += _chrome_abre(abrir_chrome)
    if audio_ligado:
        problemas += _trilhas(pasta_trilhas)
    return problemas + [f"variável de ambiente vazia: {nome}" for nome in variaveis if not ambiente.get(nome)]
