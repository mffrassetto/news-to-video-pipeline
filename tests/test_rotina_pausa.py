"""Testa a rotina pausada: uma mensagem por dia às 8h, sem repetir no reinício, e a despausa no dia seguinte.
Consome o mundo falso de test_rotina (registro SQLite real em tmp_path); nenhuma rede.
"""
from datetime import timedelta

import rotina
from telegram import ResultadoEnvio
from test_rotina import SEGUNDA, em, mundo, rodar  # noqa: F401

TERCA, QUARTA = SEGUNDA + timedelta(days=1), SEGUNDA + timedelta(days=2)
LEMBRETE = "A rotina está pausada desde 23/11. Para voltar: `python -m rotina despausar`."


def pausar_na_segunda(mundo):
    """Domingo e segunda sem prévia: a segunda publica às 12h e pausa a rotina."""
    domingo = SEGUNDA - timedelta(days=1)
    mundo.registro.gravar_dia(domingo, estado="SEM_POST", sensivel=0, previa_tentada_em=em(domingo, 8).isoformat())
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 20
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.registro.pausada()
    mundo.telegram.resultados_de_envio = []


def lembretes(mundo):
    return sum(LEMBRETE == t for t in mundo.telegram.textos)


def test_pausada_manda_uma_mensagem_por_dia_as_8h(mundo):
    pausar_na_segunda(mundo)
    rodar(mundo.deps(), em(SEGUNDA, 14), em(TERCA, 7, 30), em(TERCA, 7, 55))
    assert lembretes(mundo) == 0
    rodar(mundo.deps(), em(TERCA, 8), em(TERCA, 9))
    assert lembretes(mundo) == 1 and mundo.dia(TERCA)["estado"] == "PAUSADA"
    rodar(mundo.deps(), em(TERCA, 10))  # reinício no mesmo dia
    assert lembretes(mundo) == 1
    rodar(mundo.deps(), em(QUARTA, 8))
    assert lembretes(mundo) == 2


def test_despausar_no_meio_do_dia_vale_a_partir_do_dia_seguinte(mundo):
    pausar_na_segunda(mundo)
    rodar(mundo.deps(), em(TERCA, 8))
    rotina.despausar(mundo.registro)
    chamadas = len(mundo.modelo.chamadas)
    rodar(mundo.deps(), em(TERCA, 9), em(TERCA, 12))
    assert mundo.dia(TERCA)["estado"] == "PAUSADA" and len(mundo.modelo.chamadas) == chamadas
    mundo.rede.momento = em(QUARTA, 6)
    rodar(mundo.deps(), em(QUARTA, 8))
    assert mundo.dia(QUARTA)["estado"] == "AGUARDANDO" and lembretes(mundo) == 1
