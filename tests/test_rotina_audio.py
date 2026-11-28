"""Testa, no laço, que a conferência de antes de publicar exige do vídeo narrado o mesmo que o preparo exigiu, e que
o refazimento reaproveita a fala já paga. Consome o mundo falso de test_rotina, com audio.aplicar trocado por um que
finge a fala ou com um narrador que conta as falas; sem rede.
"""
import shutil
from dataclasses import replace

import pytest

import audio
import config
import narracao
from test_rotina import SEGUNDA, em, mensagem, mundo, rodar  # noqa: F401

PLANEJADA_S = 43.2
EXIGENCIAS_DA_FALA = {"duracao_esperada_s": PLANEJADA_S, "audio": True}


@pytest.fixture
def narrado(mundo, monkeypatch):
    """O dia sai com fala e trilha, 43,2 s planejados: acima da faixa do vídeo mudo (20 a 35 s)."""
    def aplicar(plano, mudo, destino, categoria):
        shutil.copyfile(mudo, destino)
        return audio.ResultadoDoAudio(audio.MODO_FALA_E_TRILHA, None, 900, PLANEJADA_S, PLANEJADA_S)

    monkeypatch.setattr(audio, "aplicar", aplicar)
    return replace(mundo.deps(), audio_ligado=True)


def test_registro_guarda_a_duracao_planejada_da_versao(mundo, narrado):
    rodar(narrado, em(SEGUNDA, 8))
    dia = mundo.dia(SEGUNDA)
    assert dia["audio_modo"] == audio.MODO_FALA_E_TRILHA and dia["video_planejado_s"] == PLANEJADA_S


def test_video_narrado_aprovado_publica_ao_meio_dia_com_as_mesmas_exigencias_do_preparo(mundo, narrado):
    rodar(narrado, em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.video.exigencias == [EXIGENCIAS_DA_FALA, EXIGENCIAS_DA_FALA]
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_dia_narrado_por_versao_antiga_sem_duracao_planejada_confere_pela_final_gravada(mundo, narrado):
    rodar(narrado, em(SEGUNDA, 8))
    mundo.registro.gravar_dia(SEGUNDA, video_planejado_s=None)  # preparado quando a coluna ainda não existia
    rodar(narrado, em(SEGUNDA, 12))
    assert mundo.video.exigencias[-1] == EXIGENCIAS_DA_FALA and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_video_narrado_com_audio_adulterado_e_reprovado_antes_de_publicar(mundo, narrado):
    rodar(narrado, em(SEGUNDA, 8))
    mundo.video.motivos_com_audio = ["sem fluxo de áudio"]  # o arquivo perdeu o som depois da prévia
    rodar(narrado, em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou("sem fluxo de áudio")


def test_video_mudo_confere_sem_exigencia_de_audio_nas_duas_vezes(mundo):
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.video.exigencias == [{}, {}] and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


class NarradorContador:
    def __init__(self):
        self.falas = 0

    def falar(self, texto, velocidade, anterior="", proximo=""):
        self.falas += 1
        return narracao.Fala(b"mp3", len(texto))


def test_refazimento_reaproveita_a_fala_ja_paga_no_mesmo_dia(mundo):
    narrador = NarradorContador()
    deps = replace(mundo.deps(), audio_ligado=True, narrador=narrador)
    rodar(deps, em(SEGUNDA, 8))
    pagas = narrador.falas
    assert pagas == len(config.CAMPOS_FALADOS["roteiro"])
    mundo.telegram.chegar(mensagem("só troque a música"))  # o modelo falso devolve o mesmo texto falado
    rodar(deps, em(SEGUNDA, 9))
    assert mundo.dia(SEGUNDA)["refazimentos"] == 1 and narrador.falas == pagas
