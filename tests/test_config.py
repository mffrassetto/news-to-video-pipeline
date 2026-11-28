"""Testa a agenda semanal e a leitura de ambiente de config.py."""
from datetime import time, date

import pytest

import config
from config import ambiente, audio_ligado, categoria_da_trilha, tema_do_dia, tipo_do_dia


def test_semana_segue_o_spec():
    assert tema_do_dia(date(2026, 11, 23)) == "ia"          # segunda
    assert tema_do_dia(date(2026, 11, 24)) == "sites"
    assert tema_do_dia(date(2026, 11, 25)) == "ecommerce"
    assert tema_do_dia(date(2026, 11, 26)) == "tecnologia"
    assert tema_do_dia(date(2026, 11, 27)) == "ia"          # sexta
    assert tipo_do_dia(date(2026, 11, 28)) == "perene"      # sábado
    assert tipo_do_dia(date(2026, 11, 29)) == "resumo"      # domingo


def test_fim_de_semana_nao_tem_tema():
    assert tema_do_dia(date(2026, 11, 28)) is None
    assert tema_do_dia(date(2026, 11, 29)) is None


def test_dias_uteis_sao_noticia():
    assert tipo_do_dia(date(2026, 11, 23)) == "noticia"
    assert tipo_do_dia(date(2026, 11, 27)) == "noticia"


def test_ambiente_ausente_da_erro_que_nomeia_a_variavel(monkeypatch):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TELEGRAM_TOKEN"):
        ambiente("TELEGRAM_TOKEN")


def test_ambiente_vazio_conta_como_ausente(monkeypatch):
    monkeypatch.setenv("BUFFER_TOKEN", "")
    with pytest.raises(RuntimeError, match="BUFFER_TOKEN"):
        ambiente("BUFFER_TOKEN")


def test_ambiente_devolve_o_valor(monkeypatch):
    monkeypatch.setenv("BUFFER_TOKEN", "abc")
    assert ambiente("BUFFER_TOKEN") == "abc"


def test_modelo_vem_do_ambiente_quando_definido(monkeypatch):
    monkeypatch.setenv("MODELO", "outro-modelo")
    assert config.modelo() == "outro-modelo"


def test_modelo_cai_no_padrao_sem_ambiente(monkeypatch):
    monkeypatch.delenv("MODELO", raising=False)
    assert config.modelo() == config.MODELO_PADRAO


def test_constantes_do_spec():
    assert (config.HORA_PREVIA.hour, config.HORA_PUBLICACAO.hour) == (8, 12)
    assert not hasattr(config, "HORA_LIMITE_AJUSTE")
    assert (config.HORA_LIMITE_PREPARO, config.HORA_CORTE_PUBLICACAO) == (time(11, 0), time(13, 0))
    assert (config.MINUTOS_DE_ESPERA_APOS_REFAZER, config.MINUTOS_REENVIO_REFEITA) == (15, 3)
    assert config.MINUTOS_DE_TOLERANCIA_DO_CORTE == 10


def test_hora_em_texto_omite_minutos_zerados_e_mostra_os_demais():
    assert (config.hora_em_texto(time(12, 0)), config.hora_em_texto(time(11, 30))) == ("12h", "11h30")
    assert config.MAX_REFAZIMENTOS == 2
    assert config.MINUTOS_REENVIO == 15
    assert config.DIAS_SEM_ENVIO_PARA_PAUSAR == 2
    assert config.HORAS_MAX_NOTICIA == 48
    assert config.FUSO.key == "America/Sao_Paulo"


def test_categoria_da_trilha_usa_o_tema_so_na_noticia():
    assert categoria_da_trilha("noticia", "ia") == "ia"
    assert categoria_da_trilha("perene", None) == "perene"
    assert categoria_da_trilha("resumo", None) == "resumo"


def test_audio_vem_ligado_e_so_o_zero_desliga(monkeypatch):
    monkeypatch.delenv("AUDIO", raising=False)
    assert audio_ligado() is True
    monkeypatch.setenv("AUDIO", "0")
    assert audio_ligado() is False
    monkeypatch.setenv("AUDIO", "1")
    assert audio_ligado() is True


def test_pasta_de_dados_padrao_fica_ao_lado_do_codigo(monkeypatch):
    monkeypatch.delenv("PASTA_DADOS", raising=False)
    assert config.pasta_de_dados() == config.RAIZ / "dados"


def test_pasta_de_dados_vem_da_variavel_para_caber_num_volume(monkeypatch, tmp_path):
    monkeypatch.setenv("PASTA_DADOS", str(tmp_path / "volume"))
    assert config.pasta_de_dados() == tmp_path / "volume"
    monkeypatch.setenv("PASTA_DADOS", "")
    assert config.pasta_de_dados() == config.RAIZ / "dados"


def test_trilha_sob_a_fala_fica_em_14_por_cento_a_pedido_da_dona():
    assert config.VOLUME_TRILHA_SOB_FALA == 0.14
