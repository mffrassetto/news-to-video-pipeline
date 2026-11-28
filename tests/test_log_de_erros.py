"""Testa o que um erro deixa no log: a mensagem só da FalhaPrevista (texto nosso); das outras, tipo e pilha.
Consome modelos.descrever_erro, rotina e audio com as dependências falsas de test_rotina; nenhuma rede.
"""
import logging
from dataclasses import replace

import pytest

import rotina
from modelos import MAX_CARACTERES_DA_FALHA, FalhaPrevista, descrever_erro, texto_da_falha
from test_audio import ClienteFalso, MixagemFalsa, NarradorQueExplode, deps, gerar
from test_rotina import SEGUNDA, Desligado, em, mundo  # noqa: F401

SEGREDO = "trecho da matéria de terceiro"


def levantar(erro):
    try:
        raise erro
    except type(erro) as capturado:
        return capturado


def test_falha_prevista_vai_ao_log_com_a_mensagem():
    assert descrever_erro(levantar(FalhaPrevista("Chrome não encontrado"))) == "FalhaPrevista: Chrome não encontrado"


def test_outro_erro_vai_ao_log_com_tipo_e_pilha_sem_a_mensagem():
    texto = descrever_erro(levantar(ValueError(SEGREDO)))
    assert texto.startswith("ValueError") and "levantar" in texto and SEGREDO not in texto


def test_laco_loga_a_falha_prevista_inteira_e_o_resto_sem_mensagem(mundo, monkeypatch, caplog):
    erros = iter([FalhaPrevista("captura.mjs falhou (código 1)"), RuntimeError(SEGREDO)])

    def quebra(agora, deps_):
        raise next(erros)

    voltas = iter(range(2))

    def dormir(segundos):
        if next(voltas, None) is None:
            raise Desligado()

    monkeypatch.setattr(rotina, "passo", quebra)
    with caplog.at_level(logging.ERROR, logger="rotina"), pytest.raises(Desligado):
        rotina.servir(replace(mundo.deps(), relogio=lambda: em(SEGUNDA, 9), dormir=dormir))
    assert "captura.mjs falhou (código 1)" in caplog.text and "RuntimeError" in caplog.text
    assert "quebra" in caplog.text and SEGREDO not in caplog.text


def test_excecao_inesperada_na_fala_vai_ao_log_com_a_pilha_sem_a_mensagem(tmp_path, monkeypatch, caplog):
    MixagemFalsa(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="rotina"):
        gerar(tmp_path, deps(narrador=NarradorQueExplode(ValueError(SEGREDO))))
    assert "ValueError" in caplog.text and "falar" in caplog.text and SEGREDO not in caplog.text


def test_excecao_inesperada_na_mixagem_vai_ao_log_com_a_pilha_sem_a_mensagem(tmp_path, monkeypatch, caplog):
    MixagemFalsa(monkeypatch, erro=OSError(SEGREDO))
    with caplog.at_level(logging.WARNING, logger="rotina"):
        gerar(tmp_path, deps(narrador=ClienteFalso()))
    assert "OSError" in caplog.text and "Traceback" not in caplog.text and SEGREDO not in caplog.text
    assert "misturar" in caplog.text


def test_texto_da_falha_troca_caminhos_por_nomes_neutros():
    erro = FalhaPrevista("captura.mjs falhou: spawn /usr/lib/chromium/chromium EACCES em (/app/captura.mjs:12)")
    texto = texto_da_falha(erro)
    assert "/usr" not in texto and "/app" not in texto and "chromium EACCES" in texto and "captura.mjs:12" in texto


def test_texto_da_falha_corta_no_limite_unico():
    assert len(texto_da_falha(FalhaPrevista("x" * 5000))) == MAX_CARACTERES_DA_FALHA
