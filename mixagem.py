"""Mistura fala e trilha num vídeo mudo com o ffmpeg e mede duração e volume de arquivos de áudio.
Consome o ffmpeg e o ffprobe do PATH e as constantes de áudio de config.py; não fala com a rede.
Expõe FalhaMixagem, trilha_da_categoria, sondar, misturar, duracao_do_arquivo, duracao_do_video,
duracoes_dos_fluxos e medir_volume.
"""
import json
import re
import subprocess
from pathlib import Path

import config

# Teto de uma mistura: ela leva segundos; passar disto é ffmpeg travado.
TEMPO_LIMITE_S = 120
# Picos de -2 dBFS: soma de fala e trilha não pode cortar. `level=0` porque o alimiter, por padrão,
# renormaliza a saída de volta a 0 dB (medido: pico em -0,4 dB mesmo com limite em -1 dBFS).
LIMITE_DE_PICO = 0.8
LOUDNESS_DA_FALA = "loudnorm=I=-16:TP=-1.5:LRA=11"
TAXA_DE_AMOSTRAGEM = 44100


class FalhaMixagem(RuntimeError):
    """Mídia ausente, ilegível ou ffmpeg que falhou. A mensagem nunca traz texto de matéria."""


def trilha_da_categoria(categoria: str, pasta: Path = config.PASTA_TRILHAS) -> Path | None:
    """trilhas/<categoria>.mp3, com queda para o padrão; None se nenhum dos dois existe."""
    for nome in (categoria, config.TRILHA_PADRAO):
        arquivo = pasta / f"{nome}.mp3"
        if arquivo.exists():
            return arquivo
    return None


def _rodar(comando: list[str]) -> str:
    try:
        resultado = subprocess.run(comando, capture_output=True, text=True, timeout=TEMPO_LIMITE_S)
    except (OSError, subprocess.TimeoutExpired) as erro:
        raise FalhaMixagem(f"{comando[0]} não rodou ({type(erro).__name__})") from None
    if resultado.returncode != 0:
        ultima = (resultado.stderr.strip().splitlines() or ["sem mensagem"])[-1]
        raise FalhaMixagem(f"{comando[0]} falhou (código {resultado.returncode}): {ultima}")
    return resultado.stdout + resultado.stderr


def sondar(arquivo: Path, entradas: str, fluxo: str | None = None) -> dict:
    """O ffprobe em JSON, o único lugar que o chama (vídeo.py também lê por aqui)."""
    comando = ["ffprobe", "-v", "error", "-of", "json", "-show_entries", entradas]
    if fluxo:
        comando += ["-select_streams", fluxo]
    try:
        return json.loads(_rodar([*comando, str(arquivo)]))
    except ValueError:
        raise FalhaMixagem(f"o ffprobe devolveu algo ilegível para {arquivo.name}") from None


def _fluxos(arquivo: Path) -> list[tuple[str, float]]:
    """(tipo, duração) de cada fluxo. Sonda sem tipo ou duração é falha, não KeyError: quem chama
    só espera FalhaMixagem."""
    try:
        return [(f["codec_type"], float(f["duration"]))
                for f in sondar(arquivo, "stream=codec_type,duration")["streams"]]
    except (KeyError, TypeError, ValueError):
        raise FalhaMixagem(f"não consegui ler os fluxos de {arquivo.name}") from None


def duracao_do_arquivo(arquivo: Path) -> float:
    """Duração real do primeiro fluxo de áudio; a fala nunca tem o tempo estimado."""
    for tipo, duracao in _fluxos(arquivo):
        if tipo == "audio":
            return duracao
    raise FalhaMixagem(f"{arquivo.name} não tem fluxo de áudio com duração")


def duracoes_dos_fluxos(arquivo: Path) -> dict[str, float | None]:
    """Duração do fluxo de vídeo e do de áudio (None se faltar). Por fluxo, não a do contêiner,
    que é a do mais longo e esconderia um áudio curto."""
    duracoes: dict[str, float | None] = {"video": None, "audio": None}
    for tipo, duracao in _fluxos(arquivo):
        if tipo in duracoes and duracoes[tipo] is None:
            duracoes[tipo] = duracao
    return duracoes


def duracao_do_video(arquivo: Path) -> float:
    duracao = duracoes_dos_fluxos(arquivo)["video"]
    if duracao is None:
        raise FalhaMixagem(f"{arquivo.name} não tem fluxo de vídeo")
    return duracao


def medir_volume(arquivo: Path) -> tuple[float, float]:
    """(volume médio, pico) em dB do áudio, pelo volumedetect."""
    saida = _rodar(["ffmpeg", "-nostdin", "-v", "info", "-i", str(arquivo), "-vn",
                    "-af", "volumedetect", "-f", "null", "-"])
    medidas = {nome: float(valor) for nome, valor in
               re.findall(r"(mean_volume|max_volume): (-?[\d.]+) dB", saida)}
    if len(medidas) != 2:
        raise FalhaMixagem(f"não consegui medir o volume de {arquivo.name}")
    return medidas["mean_volume"], medidas["max_volume"]


def _filtro_da_fala(duracoes: tuple[float, ...]) -> str:
    """Cada bloco é completado com silêncio até o fim da sua cena, então a concatenação
    já nasce alinhada às telas; a normalização vem depois, sobre a fala inteira."""
    blocos = [f"[{n + 1}:a]aresample={TAXA_DE_AMOSTRAGEM},aformat=channel_layouts=stereo,"
              f"apad=whole_dur={duracao}[b{n}]" for n, duracao in enumerate(duracoes)]
    entradas = "".join(f"[b{n}]" for n in range(len(duracoes)))
    return (";".join(blocos) + f";{entradas}concat=n={len(duracoes)}:v=0:a=1,"
            f"{LOUDNESS_DA_FALA},aresample={TAXA_DE_AMOSTRAGEM}[fala]")


def _filtro_da_trilha(indice: int, duracao_s: float, volume: float) -> str:
    # volume ANTES de afade: a ordem inversa já produziu silêncio total (-91 dB) sem erro no log.
    return (f"[{indice}:a]aresample={TAXA_DE_AMOSTRAGEM},aformat=channel_layouts=stereo,"
            f"atrim=duration={duracao_s},volume={volume},"
            f"afade=t=out:st={max(duracao_s - config.FADE_FINAL_S, 0)}:d={config.FADE_FINAL_S}[trilha]")


def _filtros(duracao_s: float, duracoes: tuple[float, ...], falas: list[Path] | None) -> str:
    if not falas:
        return (_filtro_da_trilha(1, duracao_s, config.VOLUME_TRILHA_SOZINHA)
                + f";[trilha]alimiter=limit={LIMITE_DE_PICO}:level=0[saida]")
    return (_filtro_da_fala(duracoes) + ";"
            + _filtro_da_trilha(len(falas) + 1, duracao_s, config.VOLUME_TRILHA_SOB_FALA)
            + f";[fala][trilha]amix=inputs=2:duration=first:normalize=0,alimiter=limit={LIMITE_DE_PICO}:level=0[saida]")


def misturar(mudo: Path, destino: Path, trilha: Path, duracoes: tuple[float, ...],
             falas: list[Path] | None) -> Path:
    """Coloca no vídeo mudo a trilha (repetida até cobrir, fade de 1 s no fim) e, se houver,
    a fala por cena. O vídeo é copiado sem recodificar; o áudio sai AAC estéreo com a duração dele.
    Grava num arquivo ao lado e só o troca pelo destino quando termina: falha nunca deixa vídeo parcial."""
    duracao_s = duracao_do_video(mudo)
    parcial = destino.with_name(f"{destino.stem}.parcial{destino.suffix}")
    entradas = [arg for fala in falas or [] for arg in ("-i", str(fala))]
    # A trilha entra por último e em laço infinito; `-map [saida]` só pega o áudio, então a capa
    # embutida no mp3 (um fluxo de vídeo) nunca chega ao resultado.
    comando = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(mudo), *entradas,
               "-stream_loop", "-1", "-i", str(trilha),
               "-filter_complex", _filtros(duracao_s, duracoes, falas),
               "-map", "0:v", "-map", "[saida]", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "192k", "-ar", str(TAXA_DE_AMOSTRAGEM), "-ac", "2",
               "-t", str(duracao_s), "-movflags", "+faststart", str(parcial)]
    try:
        _rodar(comando)
        parcial.replace(destino)
    finally:
        parcial.unlink(missing_ok=True)
    return destino
