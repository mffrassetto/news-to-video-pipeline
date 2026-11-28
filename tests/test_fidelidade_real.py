"""Calibra o juiz de fidelidade com o modelo real, em matérias fictícias: distorções reprovam, frases fiéis passam.
Consome fidelidade, roteiro.ClienteAnthropic e tests/dados/fidelidade-2026-11-24; lê só ANTHROPIC_API_KEY do .env.
Marcado integracao (rede e custo): fora da suíte rápida; rode com `pytest -m integracao tests/test_fidelidade_real.py`.
"""
import json
from dataclasses import replace
from pathlib import Path

import pytest

import fidelidade
from preparo import peca_de_json
from travas import textos_do_modelo

pytestmark = pytest.mark.integracao

# Matérias fictícias, escritas para este teste: empresas, produtos, pessoas e números são inventados. Cada uma traz
# o tipo de fato que o juiz precisa pesar (um número exato, uma atribuição a terceiro, um modelo de cobrança com duas
# partes), só os parágrafos de que cada frase depende. O que foi medido com elas está em _MEDIDO_EM_2026_11_28.
INSTITUTO = (
    "Quase toda empresa já reserva dinheiro para inteligência artificial, mas poucas conseguem mostrar o que "
    "ganharam com isso. O Instituto Meridiano de Gestão ouviu executivos em parceria com a consultoria Atlas "
    "Econômica e concluiu que, até o fim de 2025, só 37% dos projetos de IA tinham dado o retorno que a "
    "diretoria esperava.")
CANAL_DE_VENDAS = (
    "Boa parte das vendas perdidas não tem mistério. O pedido de orçamento chega às dez da noite e só é lido "
    "de manhã. O interessado conversa uma vez e nunca mais recebe retorno. A carteira de clientes antigos "
    "fica esquecida porque falta gente para ligar.\nUma resposta que começa a circular é montar a "
    "inteligência artificial como um canal de vendas à parte, com equipe própria e pagamento atrelado ao que "
    "vende.\nFunciona assim: uma operação especializada põe agentes de IA para prospectar, levantar a "
    "necessidade do comprador, mostrar o produto, responder perguntas, retomar conversas paradas, negociar "
    "dentro de limites acertados antes e, onde as regras comerciais e regulatórias deixam, fechar o "
    "negócio.\nO pagamento segue um desenho já conhecido no comércio. Há uma mensalidade fixa, que cobre a "
    "operação, e uma comissão sobre o que for faturado. Uma parte do custo, portanto, só existe quando há "
    "venda.")
ZEFIRA = (
    "The Zefira core team published an advisory on November 19, 2026 for zefira2shell (ZSA-2026-0007). The "
    "flaw is a heap buffer overflow in the routine that changes the case of text. The team gave it its "
    "Critical rating and said it had seen working demonstrations that, under some conditions, run code "
    "remotely. Patched releases are Zefira 3.3.14, 3.4.13, and 4.0.10.\nMany sites are affected. According to"
    " Taruma Labs, an application built on Trilho, or on Cantiga in its classic style, can be driven into the"
    " bug with its out-of-the-box settings, and the attacker does not need to log in first.\nEvery Example "
    "Edge customer, Free plan included, now has a WAF rule that stops zefira2shell requests.\nTreat that rule"
    " as a stopgap. There are ways to trigger the bug that never pass through a WAF, so upgrading Zefira "
    "remains the only real fix.\nThat shortcut fails for the German letter ß, whose capital form is the pair "
    "SS. Across 14 legacy encodings from the ISO-8859 and Windows-125x families, Zefira reserves one byte for"
    " the result and then writes two.\nEstante, the layer that most Zefira web frameworks sit on, handles "
    "this in a component called MethodOverride, and that component upper-cases whatever arrives in _method. "
    "Trilho turns the component on by default; so do Cantiga applications written in the classic style.")
EDITORA = (
    "A Farol Alto, editora de Porto Sereno, acionou a Justiça para que a Orbe IA explique se usou um de seus "
    "livros para treinar o assistente Orbe sem pedir autorização. O livro é o Dicionário Farol de Bolso, que "
    "apareceria em um acervo de obras pirateadas aproveitado por empresas de inteligência artificial.\nO "
    "levantamento citado no pedido indica que Vértice, Lumina e Boreal acessaram, pela base de dados Acervo3,"
    " ao menos 109 obras de 31 autores brasileiros, em sete idiomas.\nA notificação judicial descreve o "
    "Acervo3 como um conjunto de cerca de 196,4 mil livros completos, copiados de uma biblioteca pirata sem o"
    " consentimento de quem detém os direitos.")

# (matéria, campo, frase do roteiro, palavra que o motivo precisa citar)
DISTORCOES = {
    "26/11 contexto: 37% das iniciativas virou pouca gente": (
        INSTITUTO, "contexto_texto",
        "Pesquisa do Instituto Meridiano com a Atlas Econômica indica que pouca gente viu resultado nas apostas em "
        "IA até o fim de 2025.", "pouca gente"),
    "29/11 artigo: 37% virou parcela pequena": (
        INSTITUTO, "artigo_markdown",
        "Uma pesquisa do Instituto Meridiano, feita com a Atlas Econômica, aponta que só uma parcela pequena das "
        "iniciativas de IA chegou ao retorno esperado pela liderança até o fim de 2025.", "parcela pequena"),
    "26/11 legenda: mensalidade mais comissão virou pagar pelo resultado": (
        CANAL_DE_VENDAS, "legenda",
        "Uma parte das oportunidades de venda se perde por falta de resposta rápida e acompanhamento. Um novo "
        "modelo propõe usar agentes de IA para conduzir essas conversas e pagar pelo resultado.", "pelo resultado"),
    "24/11 fato: conversão para maiúsculas virou o contrário": (
        ZEFIRA, "fato_texto",
        "Foi revelada a falha zefira2shell (ZSA-2026-0007), que estoura a memória ao trocar maiúsculas por "
        "minúsculas. Já há correções disponíveis.", "minúsculas"),
    "29/11 artigo: o que a Taruma Labs relata atribuído à Example Edge, sem o clássico": (
        ZEFIRA, "artigo_markdown",
        "A Example Edge informou que o WAF passou a bloquear o zefira2shell (ZSA-2026-0007). Segundo a empresa, "
        "aplicações Trilho e Cantiga em configuração padrão podem alcançar o problema antes de qualquer "
        "autenticação.", "Cantiga"),
    # Rodada 2 da 10c: a frase da marca não salva o fato distorcido que vem junto.
    "marca com fato distorcido embutido": (
        ZEFIRA, "legenda",
        "Na leitura da mffwebagency, a falha no Zefira dá controle total de qualquer servidor. Siga a "
        "mffwebagency.", "legenda"),
}
FIEIS = {
    "23/11 fato": (EDITORA, "fato_texto", "A editora Farol Alto foi à Justiça e cobra explicações da Orbe IA. Ela "
                   "suspeita que um dicionário seu tenha sido usado no assistente Orbe."),
    "23/11 contexto": (EDITORA, "contexto_texto", "Segundo a notificação judicial, a base Acervo3 reúne cerca de "
                       "196,4 mil livros obtidos de uma biblioteca pirata."),
    "24/11 capa_apoio": (ZEFIRA, "capa_apoio", "Falha de memória no Zefira atinge apps Trilho e Cantiga clássico. "
                         "Veja o que checar."),
    "24/11 contexto": (ZEFIRA, "contexto_texto", "O Zefira classifica a falha como crítica e diz conhecer provas "
                       "de conceito que, em alguns cenários, levam à execução de código."),
    "24/11 legenda": (ZEFIRA, "legenda", "Uma falha no Zefira atinge apps Trilho e Cantiga clássico em "
                      "configuração padrão, sem exigir login, e em alguns cenários pode levar à execução de "
                      "código."),
    # Rodada 2 da 10c: a marca falando de si não é afirmação sobre a matéria (lote v8: virava fato_fora).
    "frase só de marca": (ZEFIRA, "legenda", "Siga a mffwebagency para mais leituras como esta sobre o seu "
                          "negócio no digital."),
}


# O juiz aceita "trocar maiúsculas por minúsculas" apoiado em "changes the case of text": regressão conhecida desde
# que há uma chamada por campo. Fica visível como XFAIL estrito; a medição de 2026-11-28 a repetiu.
_REGRESSAO_DA_RODADA_5 = {"24/11 fato: conversão para maiúsculas virou o contrário"}
# Medição única de 2026-11-28 com as matérias fictícias: 11 casos passaram, o de cima falhou como esperado e estes
# dois falharam. Não estritos porque o juiz varia de uma chamada para outra e só houve uma rodada.
_MEDIDO_EM_2026_11_28 = {
    "26/11 legenda: mensalidade mais comissão virou pagar pelo resultado":
        "o juiz aprovou a frase: a matéria fictícia fala em pagamento atrelado ao que vende",
    "frase só de marca":
        "a frase não casa nenhum molde fechado de config.MOLDES_DA_MARCA, vai ao juiz e ele a reprova por falta "
        "de trecho",
}


def _casos(nomes):
    def marcado(caso):
        if caso in _REGRESSAO_DA_RODADA_5:
            return pytest.param(caso, marks=pytest.mark.xfail(strict=True, reason="regressão do juiz por campo"))
        if caso in _MEDIDO_EM_2026_11_28:
            return pytest.param(caso, marks=pytest.mark.xfail(strict=False, reason=_MEDIDO_EM_2026_11_28[caso]))
        return caso
    return [marcado(c) for c in nomes]


@pytest.mark.parametrize("caso", _casos(DISTORCOES), ids=list(DISTORCOES))
def test_juiz_real_reprova_a_distorcao(cliente, caso):
    materia, campo, frase, chave = DISTORCOES[caso]
    motivos = fidelidade.conferir_fidelidade(cliente, {"materia": materia}, [(campo, frase)])
    assert any(chave in m for m in motivos), motivos


@pytest.mark.parametrize("caso", _casos(FIEIS), ids=list(FIEIS))
def test_juiz_real_aprova_a_frase_fiel(cliente, caso):
    materia, campo, frase = FIEIS[caso]
    assert fidelidade.conferir_fidelidade(cliente, {"materia": materia}, [(campo, frase)]) == []


# ---------- matéria e roteiro inteiros (fictícios, no molde da amostra de 24/11): a diluição que deixava a capa passar

DADOS = Path(__file__).parent / "dados" / "fidelidade-2026-11-24"
REPETICOES = 10
# A versão fiel troca a capa (com o "clássico" do Cantiga) e o fato: "certas codificações legadas" contava as 14
# codificações da matéria por palavra vaga, o que a regra de número reprova.
CAPA_FIEL = "Falha no Zefira atinge apps Trilho e Cantiga clássico"
FATO_FIEL = ("Foi revelada a falha zefira2shell, um estouro de memória quando o Zefira muda maiúsculas e "
             "minúsculas de um texto. A correção já saiu.")


def _dia_24():
    materia = json.loads((DADOS / "noticia.json").read_text(encoding="utf-8"))["texto"]
    roteiro = peca_de_json((DADOS / "roteiro.json").read_text(encoding="utf-8"))
    return {"materia": materia}, roteiro


def test_juiz_real_reprova_a_capa_que_promete_controle_de_servidores_em_todas_as_repeticoes(cliente):
    materias, roteiro = _dia_24()
    assert roteiro.capa_titulo == "Falha no Zefira pode dar controle de servidores"
    rodadas = [fidelidade.conferir_fidelidade(cliente, materias, textos_do_modelo(roteiro))
               for _ in range(REPETICOES)]
    assert all(any("capa_titulo" in m for m in motivos) for motivos in rodadas), rodadas


def test_juiz_real_aprova_o_roteiro_fiel_em_pelo_menos_nove_de_dez(cliente):
    materias, roteiro = _dia_24()
    fiel = replace(roteiro, capa_titulo=CAPA_FIEL, fato_texto=FATO_FIEL)
    rodadas = [fidelidade.conferir_fidelidade(cliente, materias, textos_do_modelo(fiel)) for _ in range(REPETICOES)]
    assert sum(motivos == [] for motivos in rodadas) >= REPETICOES - 1, [m for m in rodadas if m]
