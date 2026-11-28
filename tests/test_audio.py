"""Testa a escada de queda do áudio do dia ligada ao preparo do vídeo e a gravação no registro.
Consome preparo.gerar_video com vídeo, narrador e mixagem falsos; só o integracao fala com a ElevenLabs.
"""
import os
import re
from datetime import date
from types import SimpleNamespace

import pytest

import audio
import config
import mixagem
import montagem
import preparo
import video
from audio import (MODO_DESLIGADO, MODO_FALA_E_TRILHA, MODO_NENHUM, MODO_TRILHA, exigencias_de_conferencia)
from registro import abrir
from test_narracao import ClienteFalso
from test_video import ROTEIRO_OK, RESUMO_OK

DIA = date(2026, 11, 23)


class VideoFalso:
    def __init__(self):
        self.gerados, self.htmls, self.conferidos = [], [], []

    def gerar(self, html, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"mp4 mudo")
        self.gerados.append(destino)
        self.htmls.append(html)
        return destino

    def gerar_capa(self, titulo, rotulo, destino):
        destino.write_bytes(b"png")
        return destino

    def conferir(self, mp4, relatorio, **exigencias):
        self.conferidos.append(exigencias)
        return []


class MixagemFalsa:
    """Troca mixagem.misturar e trilha_da_categoria; registra o que a mistura recebeu."""

    def __init__(self, monkeypatch, trilha_existe=True, erro=None):
        self.chamadas, self.erro = [], erro
        monkeypatch.setattr(mixagem, "misturar", self.misturar)
        monkeypatch.setattr(mixagem, "trilha_da_categoria",
                            lambda categoria, pasta=None: self.trilha(categoria) if trilha_existe else None)

    def trilha(self, categoria):
        self.categoria = categoria
        return f"trilhas/{categoria}.mp3"

    def misturar(self, mudo, destino, trilha, duracoes, falas):
        self.chamadas.append({"trilha": trilha, "duracoes": duracoes, "falas": falas})
        if self.erro:
            raise self.erro
        destino.write_bytes(b"mp4 com audio")
        return destino


def deps(narrador=None, ligado=True):
    return SimpleNamespace(video=VideoFalso(), narrador=narrador, audio_ligado=ligado,
                           cronometro=iter(range(0, 1000, 10)).__next__)


def duracoes_do_html(html):
    return [float(d) for d in re.findall(r'data-duracao="([\d.]+)"', html)]


def gerar(tmp_path, d, peca=ROTEIRO_OK, categoria="ia"):
    return preparo.gerar_video(peca, tmp_path, d, categoria)


# ---------- AUDIO=0

def test_audio_desligado_reproduz_o_video_de_hoje(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)
    cliente = ClienteFalso()
    d = deps(narrador=cliente, ligado=False)
    gerado = gerar(tmp_path, d)
    assert d.video.gerados == [tmp_path / "video.mp4"] and gerado.mp4 == tmp_path / "video.mp4"
    assert duracoes_do_html(d.video.htmls[0]) == list(video.DURACOES)
    assert cliente.chamadas == [] and mixagem_falsa.chamadas == []
    assert d.video.conferidos == [{}]
    assert gerado.audio.modo == MODO_DESLIGADO and gerado.audio.motivo is None
    assert gerado.audio.duracao_s == pytest.approx(25.6)


# ---------- fala + trilha

def test_fala_e_trilha_sincroniza_as_cenas_com_a_fala_e_confere_com_audio(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)
    cliente = ClienteFalso(base_s=6.0)
    d = deps(narrador=cliente)
    gerado = gerar(tmp_path, d, categoria="ecommerce")
    esperado = duracoes_do_html(d.video.htmls[0])
    assert esperado == pytest.approx([6.4] * 6, abs=0.1)
    chamada = mixagem_falsa.chamadas[0]
    assert chamada["duracoes"] == pytest.approx(esperado, abs=1e-3) and len(chamada["falas"]) == 6
    assert mixagem_falsa.categoria == "ecommerce"
    assert d.video.gerados == [tmp_path / "video-mudo.mp4"]
    assert (tmp_path / "video.mp4").read_bytes() == b"mp4 com audio"
    assert not (tmp_path / "video-mudo.mp4").exists()
    assert d.video.conferidos == [{"duracao_esperada_s": gerado.audio.planejada_s, "audio": True}]
    assert gerado.audio.modo == MODO_FALA_E_TRILHA and gerado.audio.motivo is None
    assert gerado.audio.caracteres == sum(len(c["texto"]) for c in cliente.chamadas)
    assert gerado.audio.duracao_s == pytest.approx(sum(esperado), abs=0.01)


def test_resumo_tambem_recebe_fala_e_trilha(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)
    d = deps(narrador=ClienteFalso())
    gerado = gerar(tmp_path, d, peca=RESUMO_OK, categoria="resumo")
    assert gerado.audio.modo == MODO_FALA_E_TRILHA and mixagem_falsa.categoria == "resumo"
    assert gerado.capa == tmp_path / "capa.png"


# ---------- queda: só trilha

def test_fala_que_falha_no_bloco_3_vira_so_trilha_sem_vídeo_meio_narrado(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)
    cliente = ClienteFalso(falhas={3, 4})
    d = deps(narrador=cliente)
    gerado = gerar(tmp_path, d)
    chamada = mixagem_falsa.chamadas[0]
    assert chamada["falas"] is None, "nenhum bloco de fala pode entrar quando a fala não fechou"
    assert duracoes_do_html(d.video.htmls[0]) == list(video.DURACOES)
    assert gerado.audio.modo == MODO_TRILHA
    assert "bloco 3 de 6" in gerado.audio.motivo and gerado.audio.motivo.startswith("só trilha")
    assert gerado.audio.caracteres == sum(len(c["texto"]) for c in cliente.chamadas[:2])
    assert d.video.conferidos == [{"duracao_esperada_s": gerado.audio.planejada_s, "audio": True}]


def test_fala_acima_do_teto_vira_so_trilha_com_as_duracoes_originais(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)
    d = deps(narrador=ClienteFalso(base_s=9.0))
    gerado = gerar(tmp_path, d)
    assert gerado.audio.modo == MODO_TRILHA and f"{config.TETO_VIDEO_S:.0f} s" in gerado.audio.motivo
    assert mixagem_falsa.chamadas[0]["falas"] is None
    assert duracoes_do_html(d.video.htmls[0]) == list(video.DURACOES)
    assert gerado.audio.caracteres > 0  # as três velocidades foram cobradas


def test_sem_chave_da_elevenlabs_vira_so_trilha_com_motivo(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch)
    gerado = gerar(tmp_path, deps(narrador=None))
    assert gerado.audio.modo == MODO_TRILHA and "chave" in gerado.audio.motivo
    assert gerado.audio.caracteres == 0


def test_disco_que_nao_grava_a_fala_vira_so_trilha(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch)
    (tmp_path / "fala").write_bytes(b"arquivo no lugar da pasta")
    gerado = gerar(tmp_path, deps(narrador=ClienteFalso()))
    assert gerado.audio.modo == MODO_TRILHA and "fala" in gerado.audio.motivo


# ---------- queda: sem áudio

def test_trilha_ausente_vira_sem_audio_e_o_video_segue(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch, trilha_existe=False)
    d = deps(narrador=ClienteFalso())
    gerado = gerar(tmp_path, d)
    assert mixagem_falsa.chamadas == []
    assert gerado.audio.modo == MODO_NENHUM and "trilha" in gerado.audio.motivo
    assert (tmp_path / "video.mp4").read_bytes() == b"mp4 mudo"
    assert d.video.conferidos == [{"duracao_esperada_s": gerado.audio.planejada_s, "audio": False}]


def test_falha_na_mixagem_vira_sem_audio_com_o_motivo(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch, erro=mixagem.FalhaMixagem("ffmpeg falhou (código 1): erro"))
    gerado = gerar(tmp_path, deps(narrador=ClienteFalso()))
    assert gerado.audio.modo == MODO_NENHUM and "mixagem" in gerado.audio.motivo
    assert (tmp_path / "video.mp4").read_bytes() == b"mp4 mudo" and not (tmp_path / "video-mudo.mp4").exists()


def test_fala_que_falhou_e_trilha_ausente_somam_os_dois_motivos(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch, trilha_existe=False)
    gerado = gerar(tmp_path, deps(narrador=None))
    assert gerado.audio.modo == MODO_NENHUM
    assert "chave" in gerado.audio.motivo and "trilha" in gerado.audio.motivo


def test_exigencias_de_conferencia_por_modo():
    assert exigencias_de_conferencia(MODO_DESLIGADO, 30.0) == {}
    assert exigencias_de_conferencia(MODO_NENHUM, 30.0) == {"duracao_esperada_s": 30.0, "audio": False}
    assert exigencias_de_conferencia(MODO_TRILHA, 30.0) == {"duracao_esperada_s": 30.0, "audio": True}
    assert exigencias_de_conferencia(MODO_FALA_E_TRILHA, 43.2) == {"duracao_esperada_s": 43.2, "audio": True}


def test_duracao_planejada_nula_usa_a_final_gravada_como_reserva():
    assert exigencias_de_conferencia(MODO_FALA_E_TRILHA, None, 43.2) == {"duracao_esperada_s": 43.2, "audio": True}
    assert exigencias_de_conferencia(MODO_FALA_E_TRILHA, 40.0, 43.2) == {"duracao_esperada_s": 40.0, "audio": True}
    assert exigencias_de_conferencia(MODO_DESLIGADO, None, 43.2) == {}


def test_dia_gravado_antes_do_audio_existir_confere_como_video_mudo():
    assert exigencias_de_conferencia(None, None) == {}


# ---------- nenhuma exceção do áudio derruba o dia

class NarradorQueExplode:
    def __init__(self, erro):
        self.erro = erro

    def falar(self, *argumentos):
        raise self.erro


@pytest.mark.parametrize("erro", [ValueError("texto da matéria secreta"), KeyError("chave-secreta"),
                                   RuntimeError("x")])
def test_excecao_inesperada_na_fala_vira_so_trilha_com_a_classe_do_erro(tmp_path, monkeypatch, erro):
    MixagemFalsa(monkeypatch)
    gerado = gerar(tmp_path, deps(narrador=NarradorQueExplode(erro)))
    assert gerado.audio.modo == MODO_TRILHA and type(erro).__name__ in gerado.audio.motivo
    assert "secret" not in gerado.audio.motivo


@pytest.mark.parametrize("erro", [KeyError("duration"), ValueError("x"), OSError("disco"), RuntimeError("y")])
def test_excecao_inesperada_na_mixagem_vira_sem_audio_sem_video_parcial(tmp_path, monkeypatch, erro):
    mixagem_falsa = MixagemFalsa(monkeypatch, erro=erro)
    gerado = gerar(tmp_path, deps(narrador=ClienteFalso()))
    assert gerado.audio.modo == MODO_NENHUM and type(erro).__name__ in gerado.audio.motivo
    assert (tmp_path / "video.mp4").read_bytes() == b"mp4 mudo" and not (tmp_path / "video-mudo.mp4").exists()
    assert mixagem_falsa.chamadas


def test_destino_parcial_da_mixagem_que_falhou_e_substituido_pelo_video_mudo(tmp_path, monkeypatch):
    mixagem_falsa = MixagemFalsa(monkeypatch)

    def escreve_e_falha(mudo, destino, trilha, duracoes, falas):
        destino.write_bytes(b"pedaco")
        raise mixagem.FalhaMixagem("ffmpeg morreu")
    monkeypatch.setattr(mixagem, "misturar", escreve_e_falha)
    gerar(tmp_path, deps(narrador=ClienteFalso()))
    assert (tmp_path / "video.mp4").read_bytes() == b"mp4 mudo"
    assert mixagem_falsa.chamadas == []


def test_degrau_de_queda_vai_ao_log_sem_texto_de_materia(tmp_path, monkeypatch, caplog):
    MixagemFalsa(monkeypatch)
    with caplog.at_level("WARNING", logger="rotina"):
        gerar(tmp_path, deps(narrador=ClienteFalso(falhas={3, 4})))
    registros = [r.getMessage() for r in caplog.records]
    assert any("só trilha" in m and "bloco 3 de 6" in m for m in registros)
    assert not any(ROTEIRO_OK.capa_titulo in m for m in registros)


def test_duracao_registrada_e_a_medida_no_arquivo_e_cai_na_planejada_se_nao_der(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch)
    monkeypatch.setattr(mixagem, "duracao_do_video", lambda arquivo: 41.5)
    medida = gerar(tmp_path / "a", deps(narrador=ClienteFalso()))
    assert medida.audio.duracao_s == 41.5 and medida.audio.planejada_s != 41.5

    def ilegivel(arquivo):
        raise mixagem.FalhaMixagem("ilegível")
    monkeypatch.setattr(mixagem, "duracao_do_video", ilegivel)
    fallback = gerar(tmp_path / "b", deps(narrador=ClienteFalso()))
    assert fallback.audio.duracao_s == fallback.audio.planejada_s


# ---------- registro e prévia

def test_gravar_video_guarda_modo_motivo_caracteres_e_duracao_final(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch)
    registro = abrir(tmp_path / "registro.db")
    registro.gravar_dia(DIA, estado="PREPARANDO")  # o preparo sempre abre o dia antes de gravar o vídeo
    d = SimpleNamespace(registro=registro)
    gerado = gerar(tmp_path / "v1", deps(narrador=ClienteFalso(falhas={3, 4})))
    montagem.gravar_video(DIA, 1, gerado, d)
    dia = registro.dia(DIA)
    assert dia["audio_modo"] == MODO_TRILHA and "bloco 3" in dia["audio_motivo"]
    assert dia["audio_caracteres"] == gerado.audio.caracteres > 0
    assert dia["video_final_s"] == pytest.approx(25.6)


def test_caracteres_do_dia_somam_os_refazimentos_e_o_motivo_antigo_some(tmp_path, monkeypatch):
    MixagemFalsa(monkeypatch)
    registro = abrir(tmp_path / "registro.db")
    registro.gravar_dia(DIA, estado="PREPARANDO")  # o preparo sempre abre o dia antes de gravar o vídeo
    d = SimpleNamespace(registro=registro)
    primeiro = gerar(tmp_path / "v1", deps(narrador=ClienteFalso(falhas={3, 4})))
    segundo = gerar(tmp_path / "v2", deps(narrador=ClienteFalso()))
    montagem.gravar_video(DIA, 1, primeiro, d)
    montagem.gravar_video(DIA, 2, segundo, d)
    dia = registro.dia(DIA)
    assert dia["audio_caracteres"] == primeiro.audio.caracteres + segundo.audio.caracteres
    assert dia["audio_modo"] == MODO_FALA_E_TRILHA and dia["audio_motivo"] is None


def test_previa_mostra_o_motivo_da_queda_do_audio():
    sem = preparo.texto_da_previa(ROTEIRO_OK, None)
    com = preparo.texto_da_previa(ROTEIRO_OK, None, audio_motivo="só trilha: a fala falhou no bloco 3 de 6")
    assert com == sem + "\n\nÁudio: só trilha: a fala falhou no bloco 3 de 6"


# ---------- integração real (ElevenLabs e ffmpeg; centavos de gasto)

@pytest.mark.integracao
def test_fala_real_e_mixagem_real_geram_video_com_audio_dentro_da_conferencia(tmp_path):
    chave = os.environ.get("ELEVENLABS_API_KEY")
    trilha = config.PASTA_TRILHAS / "padrao.mp3"
    if not chave or not trilha.exists():
        pytest.skip("precisa de ELEVENLABS_API_KEY e trilhas/padrao.mp3")
    from narracao import ClienteElevenLabs, narrar
    from test_mixagem import video_mudo
    cenas = [["Teste de som."]] * 6
    resultado = narrar(cenas, ClienteElevenLabs(chave), tmp_path / "fala")
    mudo = video_mudo(tmp_path / "mudo.mp4", sum(resultado.duracoes_cenas))
    final = mixagem.misturar(mudo, tmp_path / "final.mp4", trilha, resultado.duracoes_cenas,
                             list(resultado.arquivos))
    fluxos = mixagem.duracoes_dos_fluxos(final)
    assert abs(fluxos["audio"] - fluxos["video"]) <= config.TOLERANCIA_AUDIO_S
    assert mixagem.medir_volume(final)[0] > config.VOLUME_MINIMO_DB
