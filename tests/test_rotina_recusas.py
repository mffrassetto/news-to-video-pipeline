"""Testa que conteúdo vetado, sem aprovação ou reprovado no preparo não volta: notícia por 7 dias, artigo perene
vetado nunca, e artigo perene reprovado sai da fila depois de 2 tentativas em dias diferentes.
Recusa gravada em ensaio vale só para o ensaio: a produção não a vê.
Consome o mundo falso de test_rotina e o registro SQLite real em tmp_path; nenhuma rede.
"""
from datetime import timedelta

import pytest

import config
from registro import RECUSA_REPROVADO, RECUSA_VETADO, abrir
from test_rotina import (ARTIGO_BLOG, SABADO, SEGUNDA, URL_BLOG, em, mundo, rodar, toque)  # noqa: F401

TERCA = SEGUNDA + timedelta(days=1)


def segunda_e_terca_com_os_mesmos_feeds(mundo, deps, acao_da_segunda):
    """A segunda é preparada às 8h e acaba como `acao_da_segunda` decide; a terça lê os mesmos feeds de IA."""
    rodar(deps, em(SEGUNDA, 8))
    acao_da_segunda()
    segunda = mundo.dia(SEGUNDA)
    mundo.rede.temas, mundo.rede.momento = {"ia"}, em(TERCA, 6)
    rodar(deps, em(TERCA, 8))
    return segunda, mundo.dia(TERCA)


def test_noticia_vetada_nao_volta_no_dia_seguinte(mundo):
    deps = mundo.deps()

    def vetar():
        mundo.telegram.chegar(toque("vetar", SEGUNDA))
        rodar(deps, em(SEGUNDA, 9))

    segunda, terca = segunda_e_terca_com_os_mesmos_feeds(mundo, deps, vetar)
    assert segunda["estado"] == "SEM_POST" and terca["url"] != segunda["url"]


def test_noticia_sensivel_sem_aprovacao_nao_volta_no_dia_seguinte(mundo):
    mundo.modelo.pauta_sensivel = True
    deps = mundo.deps()
    segunda, terca = segunda_e_terca_com_os_mesmos_feeds(
        mundo, deps, lambda: rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 13)))
    assert segunda["estado"] == "SEM_APROVACAO" and terca["url"] != segunda["url"]


def test_noticia_com_preparo_reprovado_nao_volta_no_dia_seguinte(mundo):
    mundo.video.motivos = ["tela 3: o texto estoura a área segura"]
    deps = mundo.deps()

    def liberar_o_video():
        mundo.video.motivos = []

    segunda, terca = segunda_e_terca_com_os_mesmos_feeds(mundo, deps, liberar_o_video)
    assert segunda["estado"] == "SEM_POST" and terca["url"] != segunda["url"]


def test_publicacao_que_falha_nao_e_recusa_de_conteudo(mundo):
    mundo.hospedagem.erro = RuntimeError("fora do ar")
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    url = mundo.dia(SEGUNDA)["url"]
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and not mundo.registro.url_indisponivel(url, TERCA)


def test_recusa_da_noticia_vale_por_7_dias(tmp_path):
    registro = abrir(tmp_path / "r.db")
    registro.recusar("https://n/1", SEGUNDA, RECUSA_VETADO)
    ultimo = SEGUNDA + timedelta(days=config.DIAS_DE_RECUSA_DA_NOTICIA)
    assert registro.url_indisponivel("https://n/1", ultimo)
    assert not registro.url_indisponivel("https://n/1", ultimo + timedelta(days=1))
    assert not registro.url_indisponivel("https://n/2", SEGUNDA)


def sabado_seguinte(n):
    return SABADO + timedelta(days=7 * n)


def test_artigo_perene_vetado_nunca_mais_volta(mundo):
    deps = mundo.deps()
    rodar(deps, em(SABADO, 8))
    mundo.telegram.chegar(toque("vetar", SABADO))
    rodar(deps, em(SABADO, 9))
    mundo.rede.momento = em(sabado_seguinte(5), 6)
    rodar(deps, em(sabado_seguinte(5), 8))
    assert mundo.dia(sabado_seguinte(5))["estado"] == "SEM_POST"
    assert mundo.telegram.avisou("nenhum artigo do blog")


def test_artigo_perene_reprovado_sai_da_fila_na_segunda_tentativa_em_outro_dia(mundo):
    outro = {**ARTIGO_BLOG, "id": 2, "link": f"{URL_BLOG}/outro-artigo/"}
    mundo.rede.fila = [ARTIGO_BLOG, outro]
    mundo.video.motivos = ["tela 3: o texto estoura a área segura"]
    deps = mundo.deps()
    rodar(deps, em(SABADO, 8))
    assert mundo.dia(SABADO)["url"] == ARTIGO_BLOG["link"]
    segundo = sabado_seguinte(1)
    rodar(deps, em(segundo, 8))
    assert mundo.dia(segundo)["url"] == ARTIGO_BLOG["link"]  # uma reprovação só não tira da fila
    mundo.video.motivos = []
    terceiro = sabado_seguinte(2)
    rodar(deps, em(terceiro, 8))
    assert mundo.dia(terceiro)["url"] == outro["link"]


def test_duas_reprovacoes_no_mesmo_dia_contam_como_uma(tmp_path):
    registro = abrir(tmp_path / "r.db")
    for _ in range(2):
        registro.recusar("https://blog/a", SABADO, RECUSA_REPROVADO)
    assert registro.artigos_fora_da_fila() == set()
    registro.recusar("https://blog/a", SABADO + timedelta(days=7), RECUSA_REPROVADO)
    assert registro.artigos_fora_da_fila() == {"https://blog/a"}


def test_recusa_do_ensaio_vale_no_ensaio_e_a_producao_nao_a_ve(tmp_path):
    banco = tmp_path / "r.db"
    ensaio = abrir(banco, ensaio=True)
    ensaio.recusar("https://n/1", SEGUNDA, RECUSA_VETADO)
    ensaio.recusar("https://blog/a", SABADO, RECUSA_VETADO)
    assert ensaio.url_indisponivel("https://n/1", SEGUNDA)
    assert ensaio.artigos_fora_da_fila() == {"https://n/1", "https://blog/a"}
    producao = abrir(banco)
    assert not producao.url_indisponivel("https://n/1", SEGUNDA) and producao.artigos_fora_da_fila() == set()


def test_o_ensaio_ve_as_recusas_da_producao(tmp_path):
    banco = tmp_path / "r.db"
    abrir(banco).recusar("https://n/1", SEGUNDA, RECUSA_VETADO)
    assert abrir(banco, ensaio=True).url_indisponivel("https://n/1", SEGUNDA)


def test_veto_em_dia_de_ensaio_nao_tira_a_noticia_da_producao(mundo):
    mundo.ensaio = True
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 8))
    mundo.telegram.chegar(toque("vetar", SEGUNDA))
    rodar(deps, em(SEGUNDA, 9))
    url = mundo.dia(SEGUNDA)["url"]
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.registro.url_indisponivel(url, TERCA)
    assert not abrir(mundo.pasta / "registro.db").url_indisponivel(url, TERCA)


def test_reprovacao_em_dia_de_ensaio_nao_tira_o_artigo_da_fila_de_producao(mundo):
    mundo.ensaio = True
    mundo.video.motivos = ["tela 3: o texto estoura a área segura"]
    deps = mundo.deps()
    for n in range(2):  # duas reprovações em dias diferentes tirariam o artigo da fila
        rodar(deps, em(sabado_seguinte(n), 8))
    assert mundo.registro.artigos_fora_da_fila() == {ARTIGO_BLOG["link"]}
    assert abrir(mundo.pasta / "registro.db").artigos_fora_da_fila() == set()


@pytest.mark.parametrize("primeiro_em_ensaio", [True, False])
def test_mesma_recusa_do_ensaio_e_da_producao_a_producao_prevalece(tmp_path, primeiro_em_ensaio):
    banco = tmp_path / "r.db"
    abrir(banco, ensaio=primeiro_em_ensaio).recusar("https://n/1", SEGUNDA, RECUSA_VETADO)
    abrir(banco, ensaio=not primeiro_em_ensaio).recusar("https://n/1", SEGUNDA, RECUSA_VETADO)
    assert abrir(banco).url_indisponivel("https://n/1", SEGUNDA)
