"""Testa, no laço, o botão "Trocar pauta": outra notícia, o perene de reserva, nada disponível, os limites, a
versão antiga, a troca depois de Aprovar, perto do corte, ensaio, sábado, domingo, o registro e o teto do dia.
Consome o mundo falso de test_rotina (registro SQLite real em tmp_path); nenhuma rede, Chrome ou modelo real.
"""
import json
from dataclasses import replace
from datetime import timedelta

import pytest
import requests

import aprovacao
import config
import fidelidade
import preparo
import reparo
import rotina
import roteiro
import travas
from modelo_teimoso import ClienteTeimoso
from modelos import FalhaPrevista
from registro import RECUSA_TROCADA, abrir
from telegram import ResultadoEnvio
from test_rotina import (ARTIGO_BLOG, DOMINGO, ROTEIRO, SABADO, SEGUNDA, URL_BLOG, em, mensagem,  # noqa: F401
                         mundo, passo, preencher_semana, rodar, toque)
from test_rotina_preparo import ModeloQueReprovaANoticia


def trocar(mundo, deps, quando, versao=1, uid=1):
    mundo.telegram.chegar(toque("trocar", quando.date(), uid=uid, versao=versao))
    passo(quando, deps)


def segunda_com_previa(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    return deps, mundo.dia(SEGUNDA)


# ---------- a troca

def test_troca_escolhe_outra_noticia_do_mesmo_tema_e_manda_a_versao_2(mundo):
    deps, antes = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    dia = mundo.dia(SEGUNDA)
    assert dia["url"] != antes["url"] and dia["tema"] == "ia" and dia["tipo"] == "noticia"
    assert (dia["estado"], dia["trocas"], dia["refazimentos"]) == ("AGUARDANDO", 1, 0)
    assert [p["versao"] for p in mundo.telegram.previas] == [1, 2]
    assert mundo.telegram.previas[1]["trocar_pauta"] is True
    assert dia["url"] in mundo.telegram.previas[1]["texto"]
    assert mundo.telegram.toques == [("toque-1", "")]
    assert mundo.telegram.avisou(aprovacao.TEXTO_TROCA_RECEBIDA)


def test_a_confirmacao_sai_antes_da_nova_previa(mundo):
    deps, _ = segunda_com_previa(mundo)
    enviar = mundo.telegram.enviar_previa
    textos_antes_da_previa = []

    def enviar_contando(*argumentos, **nomeados):
        textos_antes_da_previa.append(list(mundo.telegram.textos))
        return enviar(*argumentos, **nomeados)

    mundo.telegram.enviar_previa = enviar_contando
    trocar(mundo, deps, em(SEGUNDA, 9))
    assert textos_antes_da_previa == [[aprovacao.TEXTO_TROCA_RECEBIDA]]


def test_noticia_trocada_vira_recusa_e_entra_no_historico_do_dia(mundo):
    deps, antes = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    dia = mundo.dia(SEGUNDA)
    assert json.loads(dia["pautas_trocadas"]) == [
        {"url": antes["url"], "titulo": antes["titulo"], "veiculo": antes["veiculo"], "versao": 1}]
    assert mundo.registro.url_indisponivel(antes["url"], SEGUNDA + timedelta(days=config.DIAS_DE_RECUSA_DA_NOTICIA))
    assert not mundo.registro.url_indisponivel(antes["url"], SEGUNDA + timedelta(days=8))


def test_silencio_publica_a_pauta_nova_ao_meio_dia(mundo):
    deps, antes = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    rodar(deps, em(SEGUNDA, 12))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1
    assert all(dia["url"] in texto and antes["url"] not in texto
               for texto in mundo.buffer.publicacoes[0]["legendas"].values())


def test_segunda_troca_nao_repete_nenhuma_recusada(mundo):
    deps, primeira = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    segunda = mundo.dia(SEGUNDA)
    trocar(mundo, deps, em(SEGUNDA, 9, 30), versao=2, uid=2)
    terceira = mundo.dia(SEGUNDA)
    assert len({primeira["url"], segunda["url"], terceira["url"]}) == 3
    assert terceira["trocas"] == 2 and mundo.telegram.previas[-1]["versao"] == 3


def test_troca_sem_outra_noticia_cai_no_perene_de_reserva_e_a_previa_diz(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    trocar(mundo, deps, em(SEGUNDA, 9))
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and dia["url"] == ARTIGO_BLOG["link"] and dia["sensivel"] == 0
    assert dia["motivo_reserva"] == preparo.TEXTO_RESERVA_DA_TROCA
    assert mundo.telegram.previas[-1]["texto"].startswith(preparo.TEXTO_RESERVA_DA_TROCA)


def test_troca_para_noticia_reprovada_nas_travas_cai_na_reserva_com_o_motivo(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.modelo = ModeloQueReprovaANoticia()
    deps = replace(deps, cliente_modelo=mundo.modelo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and "99" in dia["motivo_reserva"]
    assert mundo.telegram.previas[-1]["texto"].startswith("Conteúdo de reserva")


def test_troca_sem_nada_disponivel_fecha_o_dia_com_o_motivo(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    mundo.rede.fila = []
    trocar(mundo, deps, em(SEGUNDA, 9))
    rodar(deps, em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou("Não consegui trocar a pauta") and mundo.telegram.avisou("nenhum artigo do blog")
    assert mundo.telegram.previas_enviadas == 1


def test_terceira_troca_e_recusada_e_a_ultima_previa_publica(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    trocar(mundo, deps, em(SEGUNDA, 9, 30), versao=2, uid=2)
    ultima = mundo.dia(SEGUNDA)
    trocar(mundo, deps, em(SEGUNDA, 10), versao=3, uid=3)
    dia = mundo.dia(SEGUNDA)
    assert (dia["estado"], dia["trocas"], dia["url"]) == ("AGUARDANDO", 2, ultima["url"])
    assert mundo.telegram.avisou(aprovacao.TEXTO_TROCA_RECUSADA_LIMITE) and mundo.telegram.previas_enviadas == 3
    rodar(deps, em(SEGUNDA, 12))
    assert mundo.buffer.vezes == 1 and mundo.dia(SEGUNDA)["url"] == ultima["url"]


def test_trocas_e_ajustes_tem_limites_separados(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    mundo.telegram.chegar(mensagem("encurte a capa", uid=2, quando=em(SEGUNDA, 9, 10)))
    passo(em(SEGUNDA, 9, 10), deps)
    trocar(mundo, deps, em(SEGUNDA, 9, 20), versao=3, uid=3)
    dia = mundo.dia(SEGUNDA)
    assert (dia["trocas"], dia["refazimentos"]) == (2, 1)
    assert [p["versao"] for p in mundo.telegram.previas] == [1, 2, 3, 4]


def test_troca_de_previa_ja_substituida_e_recusada(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    trocar(mundo, deps, em(SEGUNDA, 9, 30), versao=1, uid=2)
    assert mundo.telegram.toques[-1] == ("toque-2", rotina.TEXTO_PREVIA_SUBSTITUIDA)
    assert mundo.dia(SEGUNDA)["trocas"] == 1 and mundo.telegram.previas_enviadas == 2


def test_vetar_de_previa_antiga_continua_valendo_depois_da_troca(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=2, versao=1))
    rodar(deps, em(SEGUNDA, 9, 30), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


def test_troca_depois_de_aprovar_derruba_a_aprovacao(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    passo(em(SEGUNDA, 9), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "APROVADO"
    trocar(mundo, deps, em(SEGUNDA, 11, 55), uid=2)
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 5))
    assert mundo.buffer.vezes == 0  # a espera de 15 minutos conta da entrega da prévia nova
    passo(em(SEGUNDA, 12, 10), deps)
    assert mundo.buffer.vezes == 1


# ---------- pauta sensível: a marca é da pauta nova

def test_pauta_nova_sensivel_exige_aprovar_da_versao_nova(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    passo(em(SEGUNDA, 9), deps)
    mundo.modelo.pauta_sensivel = True
    trocar(mundo, deps, em(SEGUNDA, 10), uid=2)
    dia = mundo.dia(SEGUNDA)
    assert dia["sensivel"] == 1 and mundo.telegram.previas[-1]["texto"].startswith(aprovacao.TEXTO_PAUTA_SENSIVEL)
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 13))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO" and mundo.buffer.vezes == 0


def test_pauta_nova_sensivel_aprovada_publica(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.modelo.pauta_sensivel = True
    trocar(mundo, deps, em(SEGUNDA, 10))
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2, versao=2))
    rodar(deps, em(SEGUNDA, 10, 30), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_pauta_sensivel_trocada_por_uma_comum_volta_a_publicar_em_silencio(mundo):
    mundo.modelo.pauta_sensivel = True
    deps, antes = segunda_com_previa(mundo)
    assert antes["sensivel"] == 1
    mundo.modelo.pauta_sensivel = False
    trocar(mundo, deps, em(SEGUNDA, 10))
    dia = mundo.dia(SEGUNDA)
    assert dia["sensivel"] == 0 and dia["motivo_sensivel"] is None
    rodar(deps, em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_reserva_da_troca_nunca_e_sensivel(mundo):
    mundo.modelo.pauta_sensivel = True
    deps, _ = segunda_com_previa(mundo)
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    trocar(mundo, deps, em(SEGUNDA, 10))
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and dia["sensivel"] == 0


# ---------- perto do corte

def test_troca_as_12h50_que_fica_pronta_antes_das_13h_sem_aprovar_fecha_no_corte(mundo):
    """Rodada 1 (M1): a espera de 15 minutos da pauta trocada corre inteira; passando das 13h, só com Aprovar."""
    deps, _ = segunda_com_previa(mundo)
    mundo.video.minutos_por_video = 5
    trocar(mundo, deps, em(SEGUNDA, 12, 50))
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.telegram.previas_enviadas == 2
    rodar(deps, em(SEGUNDA, 12, 58), em(SEGUNDA, 13), em(SEGUNDA, 13, 9))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.telegram.avisou(aprovacao.TEXTO_TROCA_SEM_TEMPO_DE_ESPERA)


def test_troca_as_12h50_aprovada_antes_das_13h_publica(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.video.minutos_por_video = 5
    trocar(mundo, deps, em(SEGUNDA, 12, 50))
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2, versao=2))
    passo(em(SEGUNDA, 12, 58), deps)
    assert mundo.buffer.vezes == 1 and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_troca_as_12h59_nao_publica_um_minuto_depois_da_previa(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 12, 59))
    rodar(deps, em(SEGUNDA, 13), em(SEGUNDA, 13, 5))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_troca_as_12h40_ainda_publica_no_silencio_as_12h55(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 12, 40))
    passo(em(SEGUNDA, 12, 54), deps)
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 55), deps)
    assert mundo.buffer.vezes == 1


def test_troca_as_12h50_que_so_fica_pronta_depois_das_13h_fecha_sem_post(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.video.minutos_por_video = 15
    trocar(mundo, deps, em(SEGUNDA, 12, 50))
    rodar(deps, em(SEGUNDA, 13, 6), em(SEGUNDA, 13, 8))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou(aprovacao.TEXTO_TROCA_NAO_TERMINOU) and mundo.telegram.previas_enviadas == 1


def test_troca_lida_as_13h05_fecha_sem_post_e_nao_publica_a_recusada(mundo):
    deps, antes = segunda_com_previa(mundo)
    passo(em(SEGUNDA, 11, 59), deps)
    trocar(mundo, deps, em(SEGUNDA, 13, 5))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou(aprovacao.TEXTO_TROCA_NO_CORTE) and mundo.telegram.previas_enviadas == 1
    assert mundo.registro.url_indisponivel(antes["url"], SEGUNDA + timedelta(days=1))


def test_previa_da_pauta_nova_que_nunca_chega_nao_publica(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 80
    trocar(mundo, deps, em(SEGUNDA, 11))
    rodar(deps, *[em(SEGUNDA, 11) + timedelta(minutes=3 * i) for i in range(1, 41)])
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert any(aprovacao.TEXTO_PAUTA_NOVA_NAO_CHEGOU in t for t in mundo.email.enviados)


# ---------- ensaio, sábado e domingo

def test_troca_em_ensaio_grava_a_recusa_so_para_o_ensaio(mundo):
    mundo.ensaio = True
    deps, antes = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    assert mundo.dia(SEGUNDA)["url"] != antes["url"]
    banco = mundo.pasta / "registro.db"
    assert abrir(banco, ensaio=True).url_indisponivel(antes["url"], SEGUNDA)
    assert not abrir(banco, ensaio=False).url_indisponivel(antes["url"], SEGUNDA)
    rodar(deps, em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "ENSAIADO" and mundo.buffer.publicacoes[0]["ensaio"] is True


def test_sabado_troca_para_o_proximo_artigo_e_o_descartado_sai_da_fila(mundo):
    outro = {**ARTIGO_BLOG, "id": 2, "link": f"{URL_BLOG}/outro-artigo/", "title": {"rendered": "Outro"}}
    mundo.rede.fila = [ARTIGO_BLOG, outro]
    deps = mundo.deps()
    passo(em(SABADO, 8), deps)
    assert mundo.dia(SABADO)["url"] == ARTIGO_BLOG["link"]
    trocar(mundo, deps, em(SABADO, 9))
    dia = mundo.dia(SABADO)
    assert dia["url"] == outro["link"] and dia["tipo"] == "perene" and dia["motivo_reserva"] is None
    assert ARTIGO_BLOG["link"] in mundo.registro.artigos_fora_da_fila()
    assert RECUSA_TROCADA == "trocada"


def test_domingo_nao_tem_o_botao_e_o_toque_e_recusado(mundo):
    preencher_semana(mundo)
    deps = mundo.deps()
    passo(em(DOMINGO, 8), deps)
    assert mundo.telegram.previas[0]["trocar_pauta"] is False
    trocar(mundo, deps, em(DOMINGO, 9))
    assert mundo.telegram.toques == [("toque-1", rotina.TEXTO_SEM_TROCA_NO_RESUMO)]
    dia = mundo.dia(DOMINGO)
    assert dia["estado"] == "AGUARDANDO" and (dia["trocas"] or 0) == 0 and mundo.telegram.previas_enviadas == 1


def test_dia_de_semana_leva_o_botao(mundo):
    segunda_com_previa(mundo)
    assert mundo.telegram.previas[0]["trocar_pauta"] is True


# ---------- custo: a troca é um preparo completo, com os tetos que já existem

def _pior_caso_do_preparo(monkeypatch):
    """O pior caso de um preparo (ver test_rotina_preparo): 3 escolhas em cada tema, a notícia lida no teto e
    reprovada, e o perene de reserva também no teto. Devolve o modelo e o teto do roteiro."""
    candidatas = {tema: [preparo.Noticia(f"https://noticia.exemplo/{tema}/{i}", "t", "r", "V", tema, em(SEGUNDA, 6))
                         for i in range(preparo.MAX_MATERIAS_ILEGIVEIS)] for tema in preparo.TEMAS}
    monkeypatch.setattr(preparo.coleta, "candidatas", lambda tema, *_: list(candidatas[tema]))
    legivel = candidatas[preparo.TEMAS[-1]][-1].url
    ler_de_verdade = preparo.coleta.baixar_texto

    def baixar_texto(url, baixar):
        if url.startswith("https://noticia.exemplo/") and url != legivel:
            raise requests.ConnectionError("fora do ar")
        return ler_de_verdade(url, baixar)

    monkeypatch.setattr(preparo.coleta, "baixar_texto", baixar_texto)
    pior = {**ROTEIRO, "fazer_passos": ["Teste a ferramenta"] * travas.PASSOS[1]}
    noticia = preparo.Noticia("https://blog/x", "t", "", "V", "ia", em(SEGUNDA, 6))
    campos = fidelidade.campos_conferidos(travas.textos_do_modelo(
        roteiro._montar_roteiro({**pior, "veiculo": "V"}, noticia, "perene")))
    por_tentativa = (1 + roteiro.RODADAS_DE_REPARO + len(campos)
                     + reparo.REPAROS_POR_TENTATIVA * (1 + len(campos)))
    return ClienteTeimoso(pior), config.TENTATIVAS_DE_ROTEIRO * por_tentativa


def test_teto_de_chamadas_ao_modelo_no_dia_com_duas_trocas_e_dois_refazimentos(mundo, monkeypatch):
    """Uma tentativa de troca custa no máximo um preparo inteiro (484), e cada troca tem até TENTATIVAS_DA_TROCA
    delas (rodada 1); um refazimento custa um roteiro (236). O dia: até MAX_TENTATIVAS_DE_PREPARO preparos,
    MAX_TROCAS_DE_PAUTA trocas e MAX_REFAZIMENTOS refazimentos."""
    modelo, teto_do_roteiro = _pior_caso_do_preparo(monkeypatch)
    deps = replace(mundo.deps(), cliente_modelo=modelo)
    with pytest.raises(preparo.DiaSemConteudo):
        preparo.montar_troca(SEGUNDA, em(SEGUNDA, 9), deps)
    por_troca = modelo.chamadas
    assert por_troca == len(preparo.TEMAS) * preparo.MAX_MATERIAS_ILEGIVEIS + 2 * teto_do_roteiro == 484
    # O refazimento no pior caso: o roteiro inteiro no teto, sobre a matéria que o preparo leu.
    texto = preparo.coleta.baixar_texto(ARTIGO_BLOG["link"], mundo.rede)
    dia = {"tipo": "perene", "url": ARTIGO_BLOG["link"], "titulo": "t", "veiculo": "V", "tema": None,
           "publicada_em": em(SEGUNDA, 6).isoformat(), "texto_fonte": texto}
    modelo.chamadas = 0
    with pytest.raises(preparo.DiaSemConteudo):
        preparo.reescrever(SEGUNDA, dia, "encurte", deps)
    assert modelo.chamadas == teto_do_roteiro == 236
    teto_do_dia = (config.MAX_TENTATIVAS_DE_PREPARO * por_troca
                   + config.MAX_TROCAS_DE_PAUTA * config.TENTATIVAS_DA_TROCA * por_troca
                   + config.MAX_REFAZIMENTOS * teto_do_roteiro)
    assert teto_do_dia == 3 * 484 + 2 * 2 * 484 + 2 * 236 == 3860


# ---------- registro

def test_registro_guarda_o_contador_de_trocas_que_sobrevive_a_reinicio(mundo):
    deps, _ = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    deps = mundo.deps()  # reinício
    trocar(mundo, deps, em(SEGUNDA, 9, 30), versao=2, uid=2)
    trocar(mundo, mundo.deps(), em(SEGUNDA, 10), versao=3, uid=3)
    assert mundo.dia(SEGUNDA)["trocas"] == 2 and mundo.telegram.avisou(aprovacao.TEXTO_TROCA_RECUSADA_LIMITE)
    assert len(json.loads(mundo.dia(SEGUNDA)["pautas_trocadas"])) == 2


# ---------- rodada 1: veto de versão antiga, erro passageiro

def test_vetar_v1_depois_da_troca_para_o_perene_nao_tira_o_artigo_da_fila(mundo):
    """M2: o veto encerra o dia, mas a recusa "vetado" é da pauta da versão vetada, não da nova, que ela não viu."""
    deps, antes = segunda_com_previa(mundo)
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    trocar(mundo, deps, em(SEGUNDA, 9))
    assert mundo.dia(SEGUNDA)["url"] == ARTIGO_BLOG["link"]
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=2, versao=1))
    rodar(deps, em(SEGUNDA, 9, 30), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert ARTIGO_BLOG["link"] not in mundo.registro.artigos_fora_da_fila()
    assert recusas(mundo) == {(antes["url"], "trocada"), (antes["url"], "vetado")}


def test_vetar_da_versao_em_vigor_depois_da_troca_recusa_a_pauta_nova(mundo):
    deps, antes = segunda_com_previa(mundo)
    trocar(mundo, deps, em(SEGUNDA, 9))
    nova = mundo.dia(SEGUNDA)["url"]
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=2, versao=2))
    passo(em(SEGUNDA, 9, 30), deps)
    assert recusas(mundo) == {(antes["url"], "trocada"), (nova, "vetado")}


def test_vetar_de_versao_refeita_depois_de_duas_trocas_acha_a_pauta_daquela_versao(mundo):
    deps, primeira = segunda_com_previa(mundo)
    mundo.telegram.chegar(mensagem("encurte", uid=1, quando=em(SEGUNDA, 8, 30)))
    passo(em(SEGUNDA, 8, 30), deps)  # v2: a mesma pauta refeita
    trocar(mundo, deps, em(SEGUNDA, 9), versao=2, uid=2)  # v3: segunda pauta
    segunda = mundo.dia(SEGUNDA)["url"]
    trocar(mundo, deps, em(SEGUNDA, 9, 30), versao=3, uid=3)  # v4: terceira pauta
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=4, versao=2))
    passo(em(SEGUNDA, 10), deps)
    assert (primeira["url"], "vetado") in recusas(mundo) and (segunda, "vetado") not in recusas(mundo)


def recusas(mundo):
    return {tuple(linha) for linha in mundo.registro._conexao.execute("SELECT url, motivo FROM recusas")}


def _falhar_uma_vez(mundo, erro):
    gerar = mundo.video.gerar
    falhas = [erro]

    def gerar_ou_falhar(*argumentos):
        if falhas:
            raise falhas.pop()
        return gerar(*argumentos)

    mundo.video.gerar = gerar_ou_falhar


@pytest.mark.parametrize("erro", [RuntimeError("chrome tropeçou"), FalhaPrevista("o Chrome não abriu")],
                         ids=["inesperado", "previsto"])
def test_erro_passageiro_na_troca_repete_uma_vez_sem_chamar_o_modelo_de_novo(mundo, erro):
    """M4: a segunda tentativa reaproveita o roteiro já escrito; o contador do preparo não muda."""
    deps, antes = segunda_com_previa(mundo)
    chamadas = len(mundo.modelo.chamadas)
    trocar(mundo, deps, em(SEGUNDA, 9, 30))
    por_troca = len(mundo.modelo.chamadas) - chamadas
    _falhar_uma_vez(mundo, erro)
    chamadas = len(mundo.modelo.chamadas)
    trocar(mundo, deps, em(SEGUNDA, 10), versao=2, uid=2)
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["trocas"] == 2 and mundo.telegram.previas_enviadas == 3
    assert len(mundo.modelo.chamadas) - chamadas == por_troca and (dia["falhas_de_preparo"] or 0) == 0


def test_erro_que_se_repete_na_troca_fecha_o_dia_com_o_motivo(mundo):
    deps, _ = segunda_com_previa(mundo)
    mundo.video.erro_ao_gerar = RuntimeError("chrome")
    trocar(mundo, deps, em(SEGUNDA, 9))
    assert len(mundo.video.gerados) == 1  # só o vídeo da manhã
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.telegram.avisou("Não consegui trocar a pauta")
    assert mundo.telegram.avisou("erro inesperado (RuntimeError)")


def test_erro_no_meio_da_escolha_repete_a_escolha(mundo):
    deps, antes = segunda_com_previa(mundo)
    responder = mundo.modelo.responder
    falhas = [RuntimeError("API fora")]

    def responder_ou_falhar(*argumentos):
        if falhas:
            raise falhas.pop()
        return responder(*argumentos)

    mundo.modelo.responder = responder_ou_falhar
    trocar(mundo, deps, em(SEGUNDA, 9))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["trocas"] == 1 and dia["url"] != antes["url"]
