"""Testa o reparo dirigido: só os campos que o juiz ou a trava de cópia reprovaram são reescritos, os demais ficam
congelados, e o juiz volta só aos campos reescritos. Consome roteiro e reparo com os clientes falsos de test_roteiro.
"""
from dataclasses import asdict

import pytest

import fidelidade
import reparo
import roteiro as r
from test_roteiro import (FONTE, NOTICIA, RESPOSTA_OK, RESUMO_RESPOSTA, SEMANA, ClienteFalso, campos_do_juiz,
                          escrever)
from travas import PALAVRAS_DE_COPIA, textos_do_modelo

DISTORCAO_NA_CAPA = {"campo": "capa_titulo", "trechos_materia": ["recurso de busca com IA para lojas virtuais"],
                     "categoria": "grau", "problema": "grau mais forte"}
CAPA_CORRIGIDA = "Acme apresenta busca com IA para lojas"


def corrigir(*textos):
    """Resposta do reparo: um texto por campo pedido, na ordem."""
    return {f"corrigido_{i}": t for i, t in enumerate(textos)}


def test_juiz_reprova_um_campo_e_so_ele_e_reescrito_sem_nova_tentativa():
    cliente = ClienteFalso([RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(CAPA_CORRIGIDA)])
    res = escrever(cliente)
    assert cliente.chamadas == 1 and cliente.chamadas_de_reparo == 1
    assert res.capa_titulo == CAPA_CORRIGIDA
    original = r._normalizar_roteiro(r._montar_roteiro(RESPOSTA_OK, NOTICIA, "noticia"))
    assert {k: v for k, v in asdict(res).items() if k != "capa_titulo"} == {
        k: v for k, v in asdict(original).items() if k != "capa_titulo"}


def test_campo_aprovado_e_nao_alterado_nao_volta_ao_juiz():
    cliente = ClienteFalso([RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(CAPA_CORRIGIDA)])
    res = escrever(cliente)
    campos = campos_do_juiz(cliente)
    conferidos = list(fidelidade.campos_conferidos(textos_do_modelo(res)))
    assert campos == conferidos + ["capa_titulo"]


def test_pedido_de_reparo_traz_texto_motivo_referencia_e_a_restricao_combinada():
    cliente = ClienteFalso([RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(CAPA_CORRIGIDA)])
    escrever(cliente)
    sistema, usuario, esquema = cliente.entradas_de_reparo[0]
    assert "Acme lança busca com IA para lojas virtuais" in usuario  # o texto atual
    assert "grau mais forte" in usuario  # o motivo
    assert "<referencia_0>" in usuario and "recurso de busca com IA para lojas virtuais" in usuario
    assert "mesmo grau" in sistema and "mesmo alcance" in sistema
    assert f"{PALAVRAS_DE_COPIA} ou mais palavras seguidas" in sistema
    assert esquema["properties"]["corrigido_0"]["maxLength"] == r.LIMITES["capa_titulo"]


def test_copia_e_reparada_antes_do_juiz_e_o_juiz_roda_uma_vez_no_resultado():
    copiado = "A Acme lançou nesta terça um recurso de busca com IA para quem vende."
    cliente = ClienteFalso([{**RESPOSTA_OK, "fato_texto": copiado}],
                           reparos=[corrigir("A Acme apresentou uma busca com IA para lojas.")])
    res = escrever(cliente)
    assert cliente.chamadas == 1 and res.fato_texto == "A Acme apresentou uma busca com IA para lojas."
    _, usuario, _ = cliente.entradas_de_reparo[0]
    assert "trecho copiado" in usuario and "fato_texto" in usuario
    assert campos_do_juiz(cliente) == list(fidelidade.campos_conferidos(textos_do_modelo(res)))


def test_dois_reparos_esgotados_a_tentativa_falha_e_o_laco_de_tentativas_segue():
    sempre_distorce = [DISTORCAO_NA_CAPA] * 3
    cliente = ClienteFalso([RESPOSTA_OK, RESPOSTA_OK], juiz=sempre_distorce,
                           reparos=[corrigir(CAPA_CORRIGIDA), corrigir("Acme mostra busca com IA")])
    escrever(cliente)
    assert cliente.chamadas == 2 and cliente.chamadas_de_reparo == reparo.REPAROS_POR_TENTATIVA
    assert "grau mais forte" in cliente.ultimo_usuario  # o retorno da tentativa leva o motivo


def test_reparo_que_quebra_a_forma_reprova_a_tentativa_pela_forma():
    cliente = ClienteFalso([RESPOSTA_OK, RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA],
                           reparos=[corrigir("x" * (r.LIMITES["capa_titulo"] + 5))])
    escrever(cliente)
    assert cliente.chamadas == 2 and "capa_titulo:" in cliente.ultimo_usuario


def test_falha_geral_do_juiz_nao_e_reparada_campo_a_campo():
    cliente = ClienteFalso([RESPOSTA_OK, RESPOSTA_OK], juiz=[TimeoutError("rede")])
    escrever(cliente)
    assert cliente.chamadas == 2 and cliente.chamadas_de_reparo == 0


def test_cliente_que_anota_recebe_os_campos_de_cada_reparo():
    class Anotador(ClienteFalso):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.reparos_anotados = []

        def anotar_reparo(self, campos):
            self.reparos_anotados.append(list(campos))

    cliente = Anotador([RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(CAPA_CORRIGIDA)])
    escrever(cliente)
    assert cliente.reparos_anotados == [["capa_titulo"]]


# ---------- resumo: o bloco do artigo é a unidade

ARTIGO = RESUMO_RESPOSTA["artigo_markdown"]  # introdução e as seções Quarta, Primeira, Segunda e Terceira


def test_resumo_reescreve_so_o_bloco_reprovado_e_preserva_o_resto_do_artigo():
    distorcao = {"campo": "artigo_markdown[1]", "trechos_materia": [], "categoria": "fato_fora", "problema": "inventou"}
    nova_secao = "## Quarta\n\nO tempo caiu 30%."
    cliente = ClienteFalso([RESUMO_RESPOSTA], juiz=[distorcao], reparos=[corrigir(nova_secao)])
    res = r.escrever_resumo(SEMANA, cliente)
    assert cliente.chamadas == 1
    assert res.artigo_markdown == ARTIGO.replace("## Quarta\n\nCortou 30% do tempo.", nova_secao)
    assert campos_do_juiz(cliente)[-1] == "artigo_markdown[1]"
    assert res.legenda == RESUMO_RESPOSTA["legenda"] and res.capa_titulo == RESUMO_RESPOSTA["capa_titulo"]


def test_resumo_pede_o_titulo_da_secao_na_primeira_linha():
    distorcao = {"campo": "artigo_markdown[1]", "trechos_materia": [], "categoria": "fato_fora", "problema": "x"}
    cliente = ClienteFalso([RESUMO_RESPOSTA], juiz=[distorcao], reparos=[corrigir("## Quarta\n\nO tempo caiu 30%.")])
    r.escrever_resumo(SEMANA, cliente)
    sistema, usuario, _ = cliente.entradas_de_reparo[0]
    assert "##" in sistema and "<referencia_0>" in usuario and "Texto 4 com 30%" in usuario
    # Rodada 3: o bloco vai cru, com a quebra de linha entre o título e o texto, não achatado numa linha.
    assert "## Quarta\n\nCortou 30% do tempo." in usuario


@pytest.mark.parametrize("artigo, indice, novo, esperado", [
    ("A.\n\nB.\n\nC.", 1, "B2.", "A.\n\nB2.\n\nC."),
    ("Intro.\n\n## X\n\nx.\n\n## Y\n\ny.", 0, "Intro nova.", "Intro nova.\n\n## X\n\nx.\n\n## Y\n\ny."),
    # Rodada 3: os separadores dos blocos congelados ficam como estavam (aqui, uma quebra só).
    ("Intro.\n## X\nx.\n## Y\ny.", 1, "## X\nx2.", "Intro.\n## X\nx2.\n## Y\ny."),
])
def test_troca_de_bloco_no_markdown(artigo, indice, novo, esperado):
    assert r._trocar_bloco(artigo, indice, novo) == esperado


def test_secao_devolvida_sem_titulo_e_reparo_invalido_e_nao_e_gravada():
    """Rodada 3: sem o ##, a seção se juntava à anterior, já aprovada (antes, isso ia ao juiz como bloco mudado).
    Agora o reparo é inválido: nada é gravado, o campo segue reprovado e a rodada seguinte tenta de novo."""
    distorcao = {"campo": "artigo_markdown[2]", "trechos_materia": [], "categoria": "fato_fora", "problema": "x"}
    cliente = ClienteFalso([RESUMO_RESPOSTA], juiz=[distorcao],
                           reparos=[corrigir("O texto caiu 30%."), corrigir("## Primeira\n\nO texto caiu 30%.")])
    res = r.escrever_resumo(SEMANA, cliente)
    assert res.artigo_markdown == ARTIGO.replace("## Primeira\n\nTexto 0 com 30%.", "## Primeira\n\nO texto caiu 30%.")
    assert cliente.chamadas_de_reparo == 2 and campos_do_juiz(cliente)[-1] == "artigo_markdown[2]"


def test_campo_devolvido_igual_continua_reprovado_sem_voltar_ao_juiz():
    original = RESPOSTA_OK["capa_titulo"]
    cliente = ClienteFalso([RESPOSTA_OK, RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA],
                           reparos=[corrigir(original), corrigir(original)])
    escrever(cliente)
    assert cliente.chamadas == 2 and "grau mais forte" in cliente.ultimo_usuario


def test_reparo_do_titulo_do_item_renomeia_a_secao_dele_e_a_forma_continua_valendo():
    distorcao = {"campo": "itens[1].titulo", "trechos_materia": [], "categoria": "fato_fora", "problema": "x"}
    cliente = ClienteFalso([RESUMO_RESPOSTA], juiz=[distorcao], reparos=[corrigir("Primeira de novo")])
    res = r.escrever_resumo(SEMANA, cliente)
    assert cliente.chamadas == 1 and res.itens[1][1] == "Primeira de novo"
    assert "\n## Primeira de novo\n" in res.artigo_markdown and "\n## Primeira\n" not in res.artigo_markdown



# ---------- rodada 3: vários blocos de uma vez, reparo inválido, rodada reservada ao juiz, resposta anterior

def test_dois_blocos_reparados_juntos_com_reparos_invalidos_nao_apagam_nem_duplicam_secao():
    """Revisão de 814609f: [1] voltava sem título e [3] com dois; aplicadas em sequência por índice, uma seção
    aprovada sumia e outra saía duplicada, e o resumo era aprovado."""
    distorcoes = [{"campo": f"artigo_markdown[{i}]", "trechos_materia": [], "categoria": "fato_fora", "problema": "x"}
                  for i in (1, 3)]
    invalidos = corrigir("Sem título nenhum.", "## Segunda\n\nTexto 1 com 30%.\n\n## Extra\n\nTexto 2 com 30%.")
    validos = corrigir("## Quarta\n\nNovo 30%.", "## Segunda\n\nNovo 1 com 30%.")
    cliente = ClienteFalso([RESUMO_RESPOSTA], juiz=distorcoes, reparos=[invalidos, validos])
    res = r.escrever_resumo(SEMANA, cliente)
    esperado = (ARTIGO.replace("## Quarta\n\nCortou 30% do tempo.", "## Quarta\n\nNovo 30%.")
                .replace("## Segunda\n\nTexto 1 com 30%.", "## Segunda\n\nNovo 1 com 30%."))
    assert res.artigo_markdown == esperado and cliente.chamadas == 1


@pytest.mark.parametrize("novo", [
    "Sem título nenhum.",                                   # se juntaria à seção anterior
    "## Quarta\n\nTexto.\n\n## Outra\n\nTexto.",          # duas seções
    "## Quarta",                                            # sem corpo
    "## Quarta Cortou 30% do tempo numa linha só.",          # título fundido ao parágrafo
    "### Quarta\n\nTexto.",                                 # outro nível
])
def test_reparo_de_secao_que_nao_e_um_titulo_e_um_corpo_e_invalido(novo):
    resumo = r._montar_resumo(RESUMO_RESPOSTA, SEMANA)
    assert not r._reparo_valido_no_resumo(resumo, "artigo_markdown[1]", novo)
    assert r._reparo_valido_no_resumo(resumo, "artigo_markdown[1]", "## Quarta\n\nTexto novo.")


def test_introducao_reparada_nao_pode_trazer_titulo():
    resumo = r._montar_resumo(RESUMO_RESPOSTA, SEMANA)
    assert not r._reparo_valido_no_resumo(resumo, "artigo_introducao", "## Intro\n\nTexto.")
    assert r._reparo_valido_no_resumo(resumo, "artigo_introducao", "Quatro assuntos.")


def test_rodada_reservada_ao_juiz_quando_a_copia_gasta_as_duas():
    copiado = "A Acme lançou nesta terça um recurso de busca com IA para quem vende."
    outra_copia = "Segundo a empresa, o recurso reduz em 30% o tempo de cadastro de produtos e já funciona."
    cliente = ClienteFalso([{**RESPOSTA_OK, "fato_texto": copiado}], juiz=[DISTORCAO_NA_CAPA],
                           reparos=[corrigir(outra_copia), corrigir("A Acme apresentou uma busca com IA."),
                                    corrigir(CAPA_CORRIGIDA)])
    res = escrever(cliente)
    assert cliente.chamadas == 1 and cliente.chamadas_de_reparo == 3 and res.capa_titulo == CAPA_CORRIGIDA


def test_tentativa_seguinte_do_resumo_recebe_o_texto_ja_reparado():
    distorce_legenda = [{"campo": "legenda", "trechos_materia": [], "categoria": "fato_fora", "problema": "x"}] * 3
    cliente = ClienteFalso([RESUMO_RESPOSTA, RESUMO_RESPOSTA], juiz=distorce_legenda,
                           reparos=[corrigir("Legenda A."), corrigir("Legenda B.")])
    r.escrever_resumo(SEMANA, cliente)
    assert cliente.chamadas == 2 and "Legenda B." in cliente.ultimo_usuario


@pytest.mark.parametrize("novo", ["", "  \n ", "\n\n"])
def test_reparo_vazio_ou_so_de_espacos_e_invalido_em_qualquer_campo(novo):
    resumo = r._montar_resumo(RESUMO_RESPOSTA, SEMANA)
    for campo in ("artigo_markdown[1]", "artigo_introducao"):
        assert not r._reparo_valido_no_resumo(resumo, campo, novo)


def test_reparo_que_troca_o_titulo_da_secao_pelo_de_outra_e_invalido():
    resumo = r._montar_resumo(RESUMO_RESPOSTA, SEMANA)
    assert not r._reparo_valido_no_resumo(resumo, "artigo_markdown[1]", "## Primeira\n\nTexto novo.")
    assert not r._reparo_valido_no_resumo(resumo, "artigo_markdown[1]", "## Título inventado\n\nTexto novo.")
    assert r._reparo_valido_no_resumo(resumo, "artigo_markdown[1]", "##  quarta\n\nTexto novo.")


# ---------- tarefa 13, rodada 1: o reparo que não converge para na hora

def test_reparo_igual_a_entrada_encerra_o_campo_sem_pedir_de_novo():
    original = RESPOSTA_OK["capa_titulo"]
    tentativas = r.config.TENTATIVAS_DE_ROTEIRO
    cliente = ClienteFalso([RESPOSTA_OK] * tentativas, juiz=[DISTORCAO_NA_CAPA] * tentativas,
                           reparos=[corrigir(original)] * tentativas * 2)
    with pytest.raises(r.RoteiroInvalido):
        escrever(cliente)
    assert cliente.chamadas_de_reparo == tentativas  # um por tentativa; antes eram REPAROS_POR_TENTATIVA por tentativa


def test_reparo_que_devolve_a_copia_de_novo_encerra_o_campo_na_hora():
    copiado = "A Acme lançou nesta terça um recurso de busca com IA para quem vende."
    cliente = ClienteFalso([{**RESPOSTA_OK, "fato_texto": copiado}] * 2,
                           reparos=[corrigir(copiado), corrigir("A Acme apresentou uma busca com IA.")])
    escrever(cliente)
    # O 2º reparo da 1ª tentativa corrigiria, mas pedir o mesmo de novo é o laço da amostra de 27/11: a tentativa cai.
    assert cliente.chamadas == 2 and cliente.chamadas_de_reparo == 2


def test_reparo_acima_do_limite_e_rejeitado_sem_ir_ao_juiz():
    longo = "x " * (r.LIMITES["capa_titulo"] // 2 + 5)
    cliente = ClienteFalso([RESPOSTA_OK, RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(longo)])
    escrever(cliente)
    assert cliente.chamadas == 2
    assert all(longo not in usuario for _, usuario, _ in cliente.entradas_do_juiz)


def test_pedido_de_reparo_traz_o_limite_e_o_tamanho_atual_do_campo():
    cliente = ClienteFalso([RESPOSTA_OK], juiz=[DISTORCAO_NA_CAPA], reparos=[corrigir(CAPA_CORRIGIDA)])
    escrever(cliente)
    _, usuario, _ = cliente.entradas_de_reparo[0]
    atual = RESPOSTA_OK["capa_titulo"]
    assert f"(até {r.LIMITES['capa_titulo']} caracteres; o texto atual tem {len(atual)})" in usuario
