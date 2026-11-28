"""Testa, no laço, que o refazimento não tira a exigência de Aprovar: a versão nova do resumo recalcula a pauta.
Consome o mundo falso de test_rotina (registro SQLite real em tmp_path); nenhuma rede, Chrome ou modelo real.
"""
import json
from datetime import timedelta

import aprovacao
from test_rotina import (DOMINGO, RESUMO, SEGUNDA, ModeloFalso, em, mensagem, mundo, passo,  # noqa: F401
                         preencher_semana, rodar, toque)

QUINTA = SEGUNDA + timedelta(days=3)
MOTIVO_DE_QUINTA = "acusação contra empresa com nome"


class ModeloQueTrocaItem(ModeloFalso):
    """Na v1 o resumo usa as notícias de segunda, terça, quarta e sexta (índices 0 a 2 e 4); pedido o ajuste,
    troca a de sexta pela de quinta (índice 3)."""

    def __init__(self):
        super().__init__()
        self.trocar = False

    def responder(self, sistema, usuario, esquema):
        resposta = super().responder(sistema, usuario, esquema)
        if "itens" in esquema["properties"] and self.trocar:
            resposta = {**resposta, "itens": [{"indice": 3, "titulo": "Quarta"}, *RESUMO["itens"][1:]]}
        return resposta


def domingo_com_quinta_sensivel(mundo):
    preencher_semana(mundo, 5)
    mundo.registro.gravar_dia(QUINTA, sensivel=1, motivo_sensivel=MOTIVO_DE_QUINTA)
    mundo.modelo = ModeloQueTrocaItem()
    return mundo.deps()


def test_resumo_refeito_que_ganha_item_sensivel_exige_aprovar_e_nao_publica_no_silencio(mundo):
    deps = domingo_com_quinta_sensivel(mundo)
    passo(em(DOMINGO, 8), deps)
    assert mundo.dia(DOMINGO)["sensivel"] == 0
    mundo.modelo.trocar = True
    mundo.telegram.chegar(mensagem("inclua a notícia de quinta", quando=em(DOMINGO, 9)))
    rodar(deps, em(DOMINGO, 9), em(DOMINGO, 9, 5))
    dia = mundo.dia(DOMINGO)
    assert "https://noticia.exemplo/s/3" in json.loads(dia["roteiro"])["fontes"]
    assert dia["sensivel"] == 1 and MOTIVO_DE_QUINTA in dia["motivo_sensivel"]
    assert mundo.telegram.previas[-1]["texto"].startswith(aprovacao.TEXTO_PAUTA_SENSIVEL)
    rodar(deps, em(DOMINGO, 12), em(DOMINGO, 13))
    assert mundo.dia(DOMINGO)["estado"] == "SEM_APROVACAO"
    assert mundo.buffer.vezes == 0 and mundo.artigo.publicados == []


def test_resumo_refeito_sensivel_aprovado_publica(mundo):
    deps = domingo_com_quinta_sensivel(mundo)
    passo(em(DOMINGO, 8), deps)
    mundo.modelo.trocar = True
    mundo.telegram.chegar(mensagem("inclua a notícia de quinta", quando=em(DOMINGO, 9)))
    rodar(deps, em(DOMINGO, 9), em(DOMINGO, 9, 5))
    mundo.telegram.chegar(toque("aprovar", DOMINGO, uid=2, versao=2))
    rodar(deps, em(DOMINGO, 9, 30), em(DOMINGO, 12))
    assert mundo.dia(DOMINGO)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_marca_do_resumo_so_sobe_quando_a_versao_nova_tira_o_item_sensivel(mundo):
    preencher_semana(mundo, 5)
    mundo.registro.gravar_dia(SEGUNDA + timedelta(days=4), sensivel=1, motivo_sensivel=MOTIVO_DE_QUINTA)
    mundo.modelo = ModeloQueTrocaItem()
    deps = mundo.deps()
    passo(em(DOMINGO, 8), deps)
    assert mundo.dia(DOMINGO)["sensivel"] == 1
    mundo.modelo.trocar = True  # tira o item de sexta (índice 4), sensível, e põe o de quinta, que não é
    mundo.telegram.chegar(mensagem("troque a primeira", quando=em(DOMINGO, 9)))
    rodar(deps, em(DOMINGO, 9), em(DOMINGO, 9, 5))
    dia = mundo.dia(DOMINGO)
    assert "https://noticia.exemplo/s/4" not in json.loads(dia["roteiro"])["fontes"]
    assert dia["sensivel"] == 1 and MOTIVO_DE_QUINTA in dia["motivo_sensivel"]


def test_refazimento_do_dia_comum_nunca_troca_de_noticia(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    antes = mundo.dia(SEGUNDA)
    mundo.telegram.chegar(mensagem("fale de outra notícia"))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 9, 5))
    depois = mundo.dia(SEGUNDA)
    assert depois["refazimentos"] == 1
    for campo in ("url", "titulo", "veiculo", "texto_fonte", "sensivel", "motivo_sensivel"):
        assert depois[campo] == antes[campo]
    assert json.loads(depois["roteiro"])["fontes"] == [antes["url"]]
