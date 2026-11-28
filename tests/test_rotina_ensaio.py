"""Testa o ensaio da semana inteira: segunda a sexta ensaiadas alimentam o resumo de domingo, também em ensaio.
Consome o mundo falso de test_rotina (registro SQLite real em tmp_path); nada pré-preenchido como PUBLICADO.
"""
from datetime import timedelta

import preparo
from test_rotina import DOMINGO, RESUMO, SEGUNDA, ModeloFalso, em, mundo, rodar  # noqa: F401


class ModeloDeQuatroItens(ModeloFalso):
    """A rede falsa repete na sexta a matéria de segunda (o ensaio não marca matéria como usada): a semana tem
    quatro, e o resumo escolhe as quatro."""

    def responder(self, sistema, usuario, esquema):
        resposta = super().responder(sistema, usuario, esquema)
        if "itens" in esquema["properties"]:
            resposta = {**resposta, "itens": [{"indice": i, "titulo": item["titulo"]}
                                              for i, item in enumerate(RESUMO["itens"])]}
        return resposta


def ensaiar_a_semana(mundo, deps):
    for n in range(5):
        dia = SEGUNDA + timedelta(days=n)
        mundo.rede.momento = em(dia, 6)
        rodar(deps, em(dia, 8), em(dia, 12))
        assert mundo.dia(dia)["estado"] == "ENSAIADO"


def test_domingo_do_ensaio_resume_os_dias_ensaiados(mundo):
    mundo.ensaio, mundo.modelo = True, ModeloDeQuatroItens()
    deps = mundo.deps()
    ensaiar_a_semana(mundo, deps)
    rodar(deps, em(DOMINGO, 8), em(DOMINGO, 12))
    dia = mundo.dia(DOMINGO)
    assert dia["tipo"] == "resumo" and dia["estado"] == "ENSAIADO"
    assert mundo.artigo.publicados[-1]["rascunho"] is True


def test_semana_do_ensaio_nao_repete_materia_entre_os_dias(mundo):
    mundo.ensaio = True
    deps = mundo.deps()
    ensaiar_a_semana(mundo, deps)
    urls = [n["url"] for n in preparo.semana(DOMINGO, mundo.registro, ensaio=True)]
    assert len(urls) == len(set(urls)) == 4


def test_fora_do_ensaio_dia_ensaiado_continua_fora_do_resumo(mundo):
    mundo.ensaio = True
    ensaiar_a_semana(mundo, mundo.deps())
    mundo.ensaio = False
    rodar(mundo.deps(), em(DOMINGO, 8))
    assert mundo.dia(DOMINGO)["tipo"] == "perene"
