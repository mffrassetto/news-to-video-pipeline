"""Gera o vídeo vertical, a capa 16:9 e confere as travas técnicas do resultado.
Consome Roteiro e Resumo (modelos.py), os moldes Jinja2 em moldes/, captura.mjs
(Node + Chrome em CHROME_PATH), ffprobe e mixagem.py (conferência do áudio).
Expõe DURACOES, html_do_roteiro, html_do_resumo, navegador, gerar, gerar_capa, abrir_em_branco e conferir.
"""
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import config
import mixagem
from modelos import FalhaPrevista, Resumo, Roteiro
from travas import QTD_ITENS_RESUMO

RAIZ = config.RAIZ
MOLDES = RAIZ / "moldes"
CAPTURA = RAIZ / "captura.mjs"
CHROME_MACOS = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# Notícia e resumo usam as mesmas seis telas: capa e chamada curtas, miolo mais longo.
DURACOES = (3.2, 4.8, 4.8, 4.8, 4.8, 3.2)
QTD_TELAS = len(DURACOES)
LARGURA, ALTURA, FPS = 1080, 1920, 30
DURACAO_MIN_S, DURACAO_MAX_S = 20.0, 35.0
CAPA_MEDIDA = "1200x675"
# O relatório de estouro fica ao lado do mp4; conferir() o recebe pelo caminho.
NOME_RELATORIO = "relatorio.json"
# Um vídeo leva cerca de dois minutos; o triplo disso já indica Chrome ou ffmpeg travado.
TEMPO_LIMITE_S = 600
# Abrir o Chrome numa página vazia leva segundos; mais que isto é Chrome que não sobe (a partida não espera o vídeo).
TEMPO_DA_ABERTURA_S = 30
PAGINA_EM_BRANCO = "<!doctype html><meta charset=utf-8><title>partida</title><body></body>"
MEDIDA_DA_ABERTURA = "16x16"

# autoescape: título, fato e passos vêm do modelo e entram na página como texto, nunca como HTML.
# StrictUndefined: variável faltando no molde falha alto em vez de sumir da tela.
_ambiente = Environment(loader=FileSystemLoader(MOLDES), autoescape=True,
                        undefined=StrictUndefined, keep_trailing_newline=True)


def html_do_roteiro(roteiro: Roteiro, duracoes: tuple[float, ...] = DURACOES) -> str:
    return _ambiente.get_template("video.html.j2").render(r=roteiro, duracoes=duracoes)


def html_do_resumo(resumo: Resumo, duracoes: tuple[float, ...] = DURACOES) -> str:
    if len(resumo.itens) != QTD_ITENS_RESUMO:
        raise ValueError(f"resumo precisa de exatamente {QTD_ITENS_RESUMO} itens, veio {len(resumo.itens)}")
    return _ambiente.get_template("resumo.html.j2").render(
        r=resumo, duracoes=duracoes, chamada=config.CHAMADA_LINK_NA_BIO)


def navegador(ambiente=os.environ) -> str:
    """O executável do Chrome: CHROME_PATH, ou o do macOS da máquina de desenvolvimento."""
    caminho = ambiente.get("CHROME_PATH")
    if not caminho and CHROME_MACOS.exists():
        caminho = str(CHROME_MACOS)
    if not caminho:
        raise FalhaPrevista("Chrome não encontrado: defina a variável CHROME_PATH")
    return caminho


def _rodar_captura(argumentos: list[str], tempo_limite_s: int = TEMPO_LIMITE_S) -> None:
    ambiente = {**os.environ, "CHROME_PATH": navegador()}
    try:
        resultado = subprocess.run(["node", str(CAPTURA), *argumentos], cwd=RAIZ, env=ambiente,
                                   capture_output=True, text=True, timeout=tempo_limite_s)
    except subprocess.TimeoutExpired as erro:
        raise FalhaPrevista(f"captura.mjs passou de {tempo_limite_s} s e foi interrompido") from erro
    if resultado.returncode != 0:
        raise FalhaPrevista(f"captura.mjs falhou (código {resultado.returncode}): "
                           f"{resultado.stderr.strip() or resultado.stdout.strip()}")


@contextmanager
def _pagina_temporaria(html: str):
    """Monta página e fonte numa pasta temporária (a fonte é relativa nos moldes) e a apaga ao sair.
    Fora de moldes/ de propósito: a pasta é versionada e pode ser só de leitura no contêiner."""
    with tempfile.TemporaryDirectory(prefix="video_") as nome:
        pasta = Path(nome)
        shutil.copytree(MOLDES / "fontes", pasta / "fontes")
        pagina = pasta / "pagina.html"
        pagina.write_text(html, encoding="utf-8")
        yield pagina


def gerar(html: str, destino: Path) -> Path:
    """Captura o HTML quadro a quadro e devolve o mp4; o relatório de estouro fica ao lado dele."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with _pagina_temporaria(html) as pagina:
        quadros = pagina.parent / "quadros"
        _rodar_captura([str(pagina), str(destino), str(quadros), str(destino.parent / NOME_RELATORIO)])
    return destino


def gerar_capa(titulo: str, rotulo: str, destino: Path) -> Path:
    html = _ambiente.get_template("capa.html.j2").render(titulo=titulo, rotulo=rotulo)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with _pagina_temporaria(html) as pagina:
        _rodar_captura([str(pagina), "--imagem", CAPA_MEDIDA, str(destino)])
    return destino


def abrir_em_branco() -> None:
    """Abre o Chrome como a produção abre (mesmos CHROME_PATH e CHROME_ARGS) e fotografa uma página vazia, para a
    partida descobrir na hora, e não às 7h30, um Chrome que não sobe no contêiner."""
    with _pagina_temporaria(PAGINA_EM_BRANCO) as pagina:
        _rodar_captura([str(pagina), "--imagem", MEDIDA_DA_ABERTURA, str(pagina.parent / "teste.jpg")],
                       TEMPO_DA_ABERTURA_S)


def _sondar(mp4: Path) -> dict:
    dados = mixagem.sondar(mp4, "stream=width,height,r_frame_rate:format=duration", fluxo="v:0")
    return {**dados["streams"][0], "duration": float(dados["format"]["duration"])}


def _taxa(fracao: str) -> float:
    numerador, _, denominador = fracao.partition("/")
    return float(numerador) / float(denominador or 1)


def _motivos_tecnicos(sonda: dict, esperada_s: float | None = None) -> list[str]:
    """Formato e duração. Sem duração esperada vale a faixa fixa do vídeo mudo; com ela (fala), a duração
    tem de ser a planejada, com um quadro de tolerância, e nunca passar do teto."""
    motivos = []
    if (sonda["width"], sonda["height"]) != (LARGURA, ALTURA):
        motivos.append(f"tamanho {sonda['width']}x{sonda['height']}, esperado {LARGURA}x{ALTURA}")
    if abs(_taxa(sonda["r_frame_rate"]) - FPS) > 0.01:
        motivos.append(f"taxa de quadros {sonda['r_frame_rate']}, esperado {FPS} fps")
    return motivos + _motivos_de_duracao(sonda["duration"], esperada_s)


def _motivos_de_duracao(duracao: float, esperada_s: float | None) -> list[str]:
    if esperada_s is None:
        if DURACAO_MIN_S <= duracao <= DURACAO_MAX_S:
            return []
        return [f"duração {duracao:.1f} s, esperado de {DURACAO_MIN_S:.0f} a {DURACAO_MAX_S:.0f} s"]
    if duracao > config.TETO_VIDEO_S:
        return [f"duração {duracao:.1f} s, acima do teto de {config.TETO_VIDEO_S:.0f} s"]
    if abs(duracao - esperada_s) > 1 / FPS + 1e-3:
        return [f"duração {duracao:.2f} s, a planejada era {esperada_s:.2f} s (tolerância de um quadro)"]
    return []


def _ler_relatorio(relatorio: Path) -> list[dict] | None:
    """O relatório de estouro, ou None se faltar, estiver ilegível ou não tiver uma entrada por tela."""
    try:
        telas = json.loads(relatorio.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    formato_ok = (isinstance(telas, list) and len(telas) == QTD_TELAS
                  and all(isinstance(t, dict) and isinstance(t.get("estoura"), bool) for t in telas))
    return telas if formato_ok else None


def _motivos_do_audio(mp4: Path) -> list[str]:
    """Fluxo de áudio presente, com a duração do vídeo e sem ser silêncio. Falha ao medir reprova o vídeo."""
    try:
        duracoes = mixagem.duracoes_dos_fluxos(mp4)
        if duracoes["audio"] is None:
            return ["sem fluxo de áudio"]
        motivos = []
        if abs(duracoes["audio"] - duracoes["video"]) > config.TOLERANCIA_AUDIO_S:
            motivos.append(f"duração do áudio {duracoes['audio']:.2f} s, a do vídeo {duracoes['video']:.2f} s")
        if mixagem.medir_volume(mp4)[0] <= config.VOLUME_MINIMO_DB:
            motivos.append(f"áudio em silêncio (volume médio abaixo de {config.VOLUME_MINIMO_DB:.0f} dB)")
    except mixagem.FalhaMixagem as erro:
        return [f"não consegui medir o áudio ({erro})"]
    return motivos


def conferir(mp4: Path, relatorio: Path, *, duracao_esperada_s: float | None = None,
             audio: bool = False) -> list[str]:
    """Motivos de reprovação do vídeo (formato, duração, texto fora da área segura e, se esperado, o áudio);
    vazio = aprovado. `duracao_esperada_s` só com fala: a duração passa de 25,6 s e vem do cálculo."""
    try:
        motivos = _motivos_tecnicos(_sondar(mp4), duracao_esperada_s)
    except (mixagem.FalhaMixagem, KeyError, IndexError, ValueError) as erro:
        motivos = [f"não consegui ler o vídeo ({erro})"]
    if audio:
        motivos += _motivos_do_audio(mp4)
    telas = _ler_relatorio(relatorio)
    if telas is None:
        return motivos + [f"relatório de estouro ausente, ilegível ou sem as {QTD_TELAS} telas"]
    return motivos + [f"tela {n}: o texto estoura a área segura"
                      for n, tela in enumerate(telas, start=1) if tela["estoura"]]
