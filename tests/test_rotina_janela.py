"""Testa que nada começa a publicar a partir das 13h10 pelo relógio real, mesmo com o passo começado antes.
Consome o mundo falso de test_rotina; a hospedagem e a conferência falsas fazem o relógio andar.
"""
from test_rotina import DOMINGO, SEGUNDA, em, mundo, passo, preencher_semana  # noqa: F401


def demorar(mundo, objeto, metodo, minutos):
    original = getattr(objeto, metodo)

    def lento(*argumentos, **nomeados):
        mundo.relogio.avancar(minutos)
        return original(*argumentos, **nomeados)

    setattr(objeto, metodo, lento)


def test_buffer_nao_e_chamado_se_a_hospedagem_terminou_depois_das_13h10(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    demorar(mundo, mundo.hospedagem, "enviar", 20)  # começa 12h55, termina 13h15
    passo(em(SEGUNDA, 12, 55), deps)
    dia = mundo.dia(SEGUNDA)
    assert mundo.buffer.vezes == 0 and dia["estado"] == "SEM_POST" and not dia["publicacao_tentada_em"]
    assert mundo.telegram.avisou("13h10")


def test_artigo_nao_e_publicado_se_as_travas_terminaram_depois_das_13h10(mundo):
    preencher_semana(mundo)
    deps = mundo.deps()
    passo(em(DOMINGO, 8), deps)
    demorar(mundo, mundo.video, "conferir", 20)
    passo(em(DOMINGO, 12, 55), deps)
    assert mundo.diario == [] and mundo.dia(DOMINGO)["estado"] == "SEM_POST"


def test_dentro_da_janela_publica_normalmente(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    demorar(mundo, mundo.hospedagem, "enviar", 5)
    passo(em(SEGUNDA, 13, 0), deps)
    assert mundo.buffer.vezes == 1 and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"
