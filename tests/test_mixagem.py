"""Testa a mixagem de fala e trilha com mídia sintética do ffmpeg (tons, quadro de cor); sem rede.
Consome mixagem.py; confere o resultado medido (duração, volume), nunca só o código de saída do ffmpeg.
"""
import subprocess
from pathlib import Path

import pytest

import config
import mixagem
from mixagem import FalhaMixagem


def ffmpeg(*argumentos) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *argumentos], check=True)


def tom(destino: Path, duracao_s: float, frequencia=440) -> Path:
    ffmpeg("-f", "lavfi", "-i", f"sine=frequency={frequencia}:duration={duracao_s}",
           "-ac", "2", "-ar", "44100", str(destino))
    return destino


def video_mudo(destino: Path, duracao_s: float) -> Path:
    ffmpeg("-f", "lavfi", "-i", f"color=c=black:s=320x568:r=30:d={duracao_s}",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(destino))
    return destino


def trilha_com_capa(destino: Path, duracao_s: float) -> Path:
    """mp3 com imagem embutida como fluxo de vídeo, como o padrao.mp3 real."""
    capa = destino.with_suffix(".jpg")
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.1", "-frames:v", "1", str(capa))
    ffmpeg("-f", "lavfi", "-i", f"sine=frequency=220:duration={duracao_s}", "-i", str(capa),
           "-map", "0:a", "-map", "1:v", "-c:a", "libmp3lame", "-c:v", "mjpeg",
           "-disposition:v", "attached_pic", str(destino))
    return destino


def trecho(origem: Path, inicio: float, duracao: float, destino: Path) -> Path:
    ffmpeg("-i", str(origem), "-vn", "-ss", str(inicio), "-t", str(duracao), str(destino))
    return destino


@pytest.fixture
def pasta(tmp_path):
    return tmp_path


def misturar(pasta, duracao_s=6.0, duracao_trilha=3.0, falas=True):
    mudo = video_mudo(pasta / "mudo.mp4", duracao_s)
    trilha = trilha_com_capa(pasta / "trilha.mp3", duracao_trilha)
    arquivos = [tom(pasta / f"f{n}.wav", 1.0, 300 + 50 * n) for n in range(2)] if falas else None
    mixagem.misturar(mudo, pasta / "final.mp4", trilha, duracoes=(3.0, 3.0), falas=arquivos)
    return pasta / "final.mp4"


def test_resultado_tem_video_h264_e_audio_aac_estereo(pasta):
    final = misturar(pasta)
    saida = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,channels,pix_fmt",
         "-of", "csv=p=0", str(final)], capture_output=True, text=True, check=True).stdout.split()
    assert sorted(saida) == ["aac,2", "h264,yuv420p"]


def test_audio_tem_a_duracao_do_video_mesmo_com_trilha_mais_curta(pasta):
    final = misturar(pasta, duracao_s=6.0, duracao_trilha=2.0)
    fluxos = mixagem.duracoes_dos_fluxos(final)
    assert fluxos["video"] == pytest.approx(6.0, abs=0.05)
    assert fluxos["audio"] == pytest.approx(fluxos["video"], abs=0.15)


def test_audio_tem_a_duracao_do_video_com_trilha_mais_longa(pasta):
    final = misturar(pasta, duracao_s=6.0, duracao_trilha=20.0)
    fluxos = mixagem.duracoes_dos_fluxos(final)
    assert fluxos["audio"] == pytest.approx(fluxos["video"], abs=0.15)


def test_trilha_longa_termina_em_fade_mas_nunca_em_silencio_total(pasta):
    final = misturar(pasta, duracao_s=6.0, duracao_trilha=20.0, falas=None)
    inicio, _ = mixagem.medir_volume(trecho(final, 0.5, 0.5, pasta / "ini.wav"))
    fim, _ = mixagem.medir_volume(trecho(final, 5.5, 0.5, pasta / "fim.wav"))
    assert inicio > -60, "o início ficou mudo: volume depois de afade zera o áudio"
    assert -60 < fim < inicio - 3, "o fim de 1 s deveria cair, sem zerar"


def test_trilha_curta_e_repetida_e_cobre_o_video_inteiro(pasta):
    final = misturar(pasta, duracao_s=6.0, duracao_trilha=1.5, falas=None)
    meio, _ = mixagem.medir_volume(trecho(final, 3.0, 1.0, pasta / "meio.wav"))
    assert meio > -60


def test_fala_fica_acima_da_trilha(pasta):
    (pasta / "com").mkdir()
    (pasta / "sem").mkdir()
    com_fala = mixagem.medir_volume(misturar(pasta / "com", falas=True))[0]
    so_trilha = mixagem.medir_volume(misturar(pasta / "sem", falas=False))[0]
    assert com_fala > so_trilha + 3


def test_so_trilha_usa_volume_proprio_e_passa_do_limite_de_silencio(pasta):
    media, _ = mixagem.medir_volume(misturar(pasta, falas=False))
    assert media > config.VOLUME_MINIMO_DB


def test_pico_do_resultado_nao_corta(pasta):
    _, pico = mixagem.medir_volume(misturar(pasta))
    assert pico < -1.0, "o limitador renormalizou a saída até perto de 0 dB"


def test_trilha_inexistente_levanta_falha_de_mixagem(pasta):
    mudo = video_mudo(pasta / "mudo.mp4", 3.0)
    with pytest.raises(FalhaMixagem):
        mixagem.misturar(mudo, pasta / "final.mp4", pasta / "nao-existe.mp3", duracoes=(3.0,), falas=None)


def test_video_ilegivel_levanta_falha_de_mixagem(pasta):
    (pasta / "mudo.mp4").write_bytes(b"video 0")
    trilha = tom(pasta / "t.wav", 2.0)
    with pytest.raises(FalhaMixagem):
        mixagem.misturar(pasta / "mudo.mp4", pasta / "final.mp4", trilha, duracoes=(3.0,), falas=None)


def test_trilha_da_categoria_cai_no_padrao(pasta):
    (pasta / "padrao.mp3").write_bytes(b"x")
    (pasta / "ia.mp3").write_bytes(b"x")
    assert mixagem.trilha_da_categoria("ia", pasta) == pasta / "ia.mp3"
    assert mixagem.trilha_da_categoria("sites", pasta) == pasta / "padrao.mp3"


def test_sem_trilha_nenhuma_devolve_none(pasta):
    assert mixagem.trilha_da_categoria("ia", pasta) is None


def test_duracao_do_arquivo_e_medida_nao_estimada(pasta):
    assert mixagem.duracao_do_arquivo(tom(pasta / "t.wav", 2.5)) == pytest.approx(2.5, abs=0.05)


def test_duracao_de_arquivo_corrompido_levanta_falha_de_mixagem(pasta):
    (pasta / "ruim.mp3").write_bytes(b"nao e audio")
    with pytest.raises(FalhaMixagem):
        mixagem.duracao_do_arquivo(pasta / "ruim.mp3")


def test_sem_fluxo_de_audio_a_duracao_do_audio_e_none(pasta):
    assert mixagem.duracoes_dos_fluxos(video_mudo(pasta / "mudo.mp4", 1.0))["audio"] is None


@pytest.mark.parametrize("saida", ['{"streams": [{"codec_type": "audio", "duration": "N/A"}]}',
                                   '{"streams": [{"duration": "3.0"}]}', '{"outra": 1}', "isto nao e json",
                                   '{"streams": [{"codec_type": "video"}]}'])
def test_sonda_malformada_vira_falha_de_mixagem_e_nunca_keyerror(monkeypatch, saida):
    monkeypatch.setattr(mixagem, "_rodar", lambda comando: saida)
    with pytest.raises(FalhaMixagem):
        mixagem.duracoes_dos_fluxos(Path("x.mp4"))
    with pytest.raises(FalhaMixagem):
        mixagem.duracao_do_arquivo(Path("x.mp3"))


def test_mixagem_que_falha_nao_deixa_arquivo_parcial(pasta):
    mudo = video_mudo(pasta / "mudo.mp4", 3.0)
    with pytest.raises(FalhaMixagem):
        mixagem.misturar(mudo, pasta / "final.mp4", pasta / "nao-existe.mp3", duracoes=(3.0,), falas=None)
    assert sorted(p.name for p in pasta.iterdir()) == ["mudo.mp4"]


def test_mixagem_que_da_certo_deixa_so_o_destino(pasta):
    misturar(pasta)
    assert not [p for p in pasta.iterdir() if "parcial" in p.name]


def test_sondar_e_um_lugar_so_para_video_e_audio(pasta):
    sonda = mixagem.sondar(video_mudo(pasta / "m.mp4", 1.0), "stream=width,height", fluxo="v:0")
    assert sonda["streams"][0]["width"] == 320
