"""Testa o gravador de chamadas da amostra: cada chamada ao modelo com tipo, tempo e resposta, e os motivos de
cada tentativa na ordem em que aconteceram. Consome chamadas.py com cliente falso; nenhuma rede.
"""
import json

import pytest

from chamadas import GravadorDeChamadas


class Cliente:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.tokens_usados = 7

    def responder(self, sistema, usuario, esquema):
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def esquema(*propriedades):
    return {"type": "object", "properties": {p: {"type": "string"} for p in propriedades}}


def cronometro():
    instantes = iter(range(0, 1000, 2))
    return lambda: next(instantes)


def test_cada_chamada_tem_tipo_tempo_e_resposta_e_o_juiz_o_campo():
    gravador = GravadorDeChamadas(Cliente([{"indice": 0}, {"campo": "legenda"}, {"campo_0": "x"}, {"rotulo": "r"}]),
                                  cronometro())
    gravador.responder("s", "u", esquema("indice", "nenhuma_serve"))
    gravador.responder("s", "u", {"properties": {"campo": {"enum": ["legenda"]}, "trechos_materia": {}}})
    gravador.responder("s", "u", esquema("campo_0"))
    gravador.responder("s", "u", esquema("rotulo"))
    tipos = [(c["tipo"], c.get("campo")) for c in gravador.dados()["chamadas"]]
    assert tipos == [("escolha", None), ("juiz", "legenda"), ("reparo", None), ("escrita", None)]
    assert all(c["segundos"] == 2 for c in gravador.dados()["chamadas"])
    assert gravador.dados()["chamadas"][0]["resposta"] == {"indice": 0}


def test_motivos_de_cada_tentativa_ficam_na_ordem_entre_as_chamadas():
    gravador = GravadorDeChamadas(Cliente([{"rotulo": "a"}, {"rotulo": "b"}]), cronometro())
    gravador.responder("s", "u", esquema("rotulo"))
    gravador.anotar_tentativa(["fidelidade: legenda sem trecho"])
    gravador.responder("s", "u", esquema("rotulo"))
    gravador.anotar_tentativa([])
    dados = gravador.dados()
    assert [c["tipo"] for c in dados["chamadas"]] == ["escrita", "tentativa", "escrita", "tentativa"]
    assert dados["chamadas"][1] == {"tipo": "tentativa", "numero": 1, "motivos": ["fidelidade: legenda sem trecho"]}
    assert dados["chamadas"][3]["numero"] == 2 and dados["chamadas"][3]["motivos"] == []


def test_resumo_conta_as_chamadas_por_tipo_e_o_tempo():
    gravador = GravadorDeChamadas(Cliente([{"indice": 0}, {"rotulo": "a"}]), cronometro())
    gravador.responder("s", "u", esquema("nenhuma_serve"))
    gravador.responder("s", "u", esquema("rotulo"))
    assert gravador.dados()["total"] == {"chamadas": 2, "escolha": 1, "escrita": 1, "segundos": 4}


def test_falha_da_chamada_fica_gravada_com_o_tipo_do_erro_e_sobe():
    gravador = GravadorDeChamadas(Cliente([TimeoutError("mensagem com segredo")]), cronometro())
    with pytest.raises(TimeoutError):
        gravador.responder("s", "u", esquema("rotulo"))
    chamada = gravador.dados()["chamadas"][0]
    assert chamada["erro"] == "TimeoutError" and "segredo" not in json.dumps(gravador.dados())


def test_grava_o_arquivo_e_repassa_os_tokens_do_cliente(tmp_path):
    gravador = GravadorDeChamadas(Cliente([{"rotulo": "ç"}]), cronometro())
    gravador.responder("s", "u", esquema("rotulo"))
    assert gravador.tokens_usados == 7
    gravador.gravar(tmp_path / "chamadas.json")
    assert json.loads((tmp_path / "chamadas.json").read_text(encoding="utf-8"))["chamadas"][0]["resposta"] == {
        "rotulo": "ç"}


def test_reparo_dirigido_tem_tipo_proprio_e_os_campos_reparados_ficam_anotados_e_contados():
    gravador = GravadorDeChamadas(Cliente([{"corrigido_0": "x"}, {"corrigido_0": "y"}]), cronometro())
    gravador.responder("s", "u", esquema("corrigido_0"))
    gravador.anotar_reparo(["legenda"])
    gravador.responder("s", "u", esquema("corrigido_0"))
    gravador.anotar_reparo(["legenda", "capa_titulo"])
    dados = gravador.dados()
    assert [c["tipo"] for c in dados["chamadas"]] == ["reescrita", "reparo_dirigido", "reescrita", "reparo_dirigido"]
    assert dados["chamadas"][1] == {"tipo": "reparo_dirigido", "campos": ["legenda"]}
    assert dados["reparos_por_campo"] == {"legenda": 2, "capa_titulo": 1}
