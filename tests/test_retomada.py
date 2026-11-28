"""Testa a retomada de um dia de pauta sensível (banco antigo sem a marca, reinício perto do corte e fechamento no
corte) e o reinício no meio de uma troca de pauta. Consome rotina, retomada e aprovacao com as dependências falsas
de test_rotina; nenhuma rede.
"""
import sqlite3
from datetime import timedelta

import pytest

import aprovacao
import retomada
from telegram import ResultadoEnvio
from test_rotina import (SEGUNDA, Desligado, em, mensagem, mundo, passo, rodar,  # noqa: F401 (fixture)
                         toque)


def dia_sensivel(mundo):
    mundo.modelo.pauta_sensivel = True
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["sensivel"] == 1


def test_banco_antigo_sem_a_marca_nao_publica_em_silencio_as_12(mundo):
    """Dia preparado antes da marca existir: a coluna volta nula da migração, e nulo vale sensível."""
    passo(em(SEGUNDA, 8), mundo.deps())
    conexao = sqlite3.connect(mundo.pasta / "registro.db")
    for coluna in ("sensivel", "motivo_sensivel", "lembretes_dados"):
        conexao.execute(f"ALTER TABLE dias DROP COLUMN {coluna}")
    conexao.commit()
    conexao.close()
    deps = mundo.deps()  # reabre: a migração devolve as colunas, vazias
    assert mundo.dia(SEGUNDA)["sensivel"] is None and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 30))
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 13), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO"


def test_reinicio_as_12h30_com_aprovacao_publica_na_hora(mundo):
    dia_sensivel(mundo)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    passo(em(SEGUNDA, 12, 30), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_reinicio_as_12h30_sem_aprovacao_nao_publica(mundo):
    dia_sensivel(mundo)
    rodar(mundo.deps(), em(SEGUNDA, 12, 30), em(SEGUNDA, 12, 45))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"


def test_reinicio_as_13h05_fecha_sem_aprovacao_com_o_motivo_tecnico(mundo):
    dia_sensivel(mundo)
    passo(em(SEGUNDA, 13, 5), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_APROVACAO" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou(aprovacao.TEXTO_SEM_APROVACAO)
    assert mundo.telegram.avisou(retomada.TEXTO_VOLTOU_DEPOIS_DO_CORTE)


def test_telegram_ilegivel_no_corte_fecha_sem_aprovacao_com_o_motivo_tecnico(mundo):
    dia_sensivel(mundo)
    deps = mundo.deps()
    passo(em(SEGUNDA, 12, 50), deps)
    mundo.telegram.leituras_que_falham = 100
    passo(em(SEGUNDA, 13), deps)
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_APROVACAO"
    assert any(aprovacao.TEXTO_SEM_APROVACAO in t and retomada.TEXTO_SEM_LEITURA in t
               for t in mundo.telegram.textos + mundo.email.enviados)


def test_dia_comum_com_telegram_ilegivel_no_corte_continua_sem_post(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    deps = mundo.deps()
    mundo.telegram.leituras_que_falham = 100
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 13))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


# ---------- reinício no meio de uma troca de pauta: como o refazimento interrompido, nada publica

def morrer_no_meio_da_troca(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.erro_ao_gerar = Desligado()
    mundo.telegram.chegar(toque("trocar", SEGUNDA))
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 9), deps)
    mundo.video.erro_ao_gerar = None
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "REFAZENDO" and dia["acao_em_curso"] == retomada.ACAO_TROCAR


@pytest.mark.parametrize("sensivel", [False, True])
def test_reinicio_no_meio_da_troca_fecha_o_dia_sem_post_e_nada_publica(mundo, sensivel):
    mundo.modelo.pauta_sensivel = sensivel
    morrer_no_meio_da_troca(mundo)
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 9, 5), em(SEGUNDA, 12), em(SEGUNDA, 12, 30))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and dia["acao_em_curso"] is None and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou(retomada.MOTIVO_TROCA_INTERROMPIDA) and mundo.telegram.previas_enviadas == 1


def test_reinicio_no_meio_da_troca_nao_repete_a_troca(mundo):
    morrer_no_meio_da_troca(mundo)
    chamadas = len(mundo.modelo.chamadas)
    passo(em(SEGUNDA, 9, 5), mundo.deps())
    assert len(mundo.modelo.chamadas) == chamadas and len(mundo.video.gerados) == 1


def test_previa_incerta_da_pauta_trocada_nao_usa_o_texto_do_video_refeito():
    """Rodada 1 (M5): a da pauta trocada é reenviada; o texto do refeito (sai 15 minutos depois) não vale para ela."""
    assert retomada.TEXTO_PREVIA_INCERTA_REFEITA in retomada.texto_previa_incerta(1)
    assert retomada.TEXTO_PREVIA_INCERTA_REFEITA not in retomada.texto_previa_incerta(0, trocas=1)


# ---------- rodada 1: prévia incerta da pauta trocada (C1) e troca sem ação anunciada (I1)

def _morrer_no_envio_da_versao(mundo, versao):
    enviar = mundo.telegram.enviar_previa

    def envio(*argumentos, **nomeados):
        if nomeados.get("versao") == versao:
            mundo.telegram.enviar_previa = enviar  # morre uma vez só
            raise Desligado()
        return enviar(*argumentos, **nomeados)

    mundo.telegram.enviar_previa = envio


def reinicio_no_envio_da_pauta_trocada(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    _morrer_no_envio_da_versao(mundo, 2)
    mundo.telegram.chegar(toque("trocar", SEGUNDA))
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 11, 40), deps)
    assert mundo.dia(SEGUNDA)["acao_em_curso"] == retomada.ACAO_PREVIA
    return mundo.deps()


def test_reinicio_no_envio_da_pauta_trocada_reenvia_e_so_publica_15_minutos_depois_da_entrega(mundo):
    deps = reinicio_no_envio_da_pauta_trocada(mundo)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)]  # o primeiro reenvio também falha
    passo(em(SEGUNDA, 11, 50), deps)
    assert mundo.telegram.avisou(retomada.TEXTO_PREVIA_INCERTA_TROCA)
    assert mundo.dia(SEGUNDA)["previa_enviada"] == 0  # incerta não vale como entrega
    passo(em(SEGUNDA, 11, 53), deps)  # reenvio, 3 minutos depois, agora entregue
    assert [p["versao"] for p in mundo.telegram.previas] == [1, 2, 2]
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 7))
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 8), deps)
    assert mundo.buffer.vezes == 1


def test_reinicio_no_envio_da_pauta_trocada_sem_entrega_confirmada_fecha_no_corte(mundo):
    deps = reinicio_no_envio_da_pauta_trocada(mundo)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 80
    rodar(deps, *[em(SEGUNDA, 11, 50) + timedelta(minutes=3 * i) for i in range(25)])
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert any(aprovacao.TEXTO_PAUTA_NOVA_NAO_CHEGOU in t for t in mundo.email.enviados)


def test_reinicio_no_envio_da_pauta_trocada_aprovar_da_versao_nova_vale_como_entrega(mundo):
    deps = reinicio_no_envio_da_pauta_trocada(mundo)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 80
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2, versao=2))
    rodar(deps, em(SEGUNDA, 11, 50), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_texto_da_previa_incerta_da_pauta_trocada_diz_o_que_acontece():
    texto = retomada.texto_previa_incerta(0, trocas=1)
    assert texto.startswith(retomada.TEXTO_PREVIA_INCERTA_TROCA)
    assert "reenvi" in texto and "13h" in texto
    assert retomada.TEXTO_PREVIA_INCERTA_AJUSTE not in texto and "depois desta mensagem" not in texto


def test_dia_sem_troca_continua_tratando_a_previa_incerta_como_entregue(mundo):
    deps = mundo.deps()
    _morrer_no_envio_da_versao(mundo, 1)
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 8), deps)
    deps = mundo.deps()
    passo(em(SEGUNDA, 9), deps)
    assert mundo.telegram.avisou(retomada.TEXTO_PREVIA_INCERTA)
    rodar(deps, em(SEGUNDA, 10), em(SEGUNDA, 12))
    assert mundo.telegram.previas_enviadas == 0 and mundo.buffer.vezes == 1  # sem reenvio, como antes


def test_ajuste_sem_troca_continua_tratando_a_refeita_incerta_como_entregue(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    _morrer_no_envio_da_versao(mundo, 2)
    mundo.telegram.chegar(mensagem("encurte", uid=1, quando=em(SEGUNDA, 9)))
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 9), deps)
    mundo.registro.gravar_cursor_telegram(2)  # o texto já foi tratado; só a prévia ficou no meio
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 9, 5), em(SEGUNDA, 12))
    assert mundo.telegram.previas_enviadas == 1 and mundo.buffer.vezes == 1  # a v2 incerta não é reenviada


def test_reinicio_no_aviso_da_troca_fecha_o_dia_na_hora(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.morrer_no_texto_com = aprovacao.TEXTO_TROCA_RECEBIDA
    mundo.telegram.chegar(toque("trocar", SEGUNDA))
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 9), deps)
    assert mundo.dia(SEGUNDA)["acao_em_curso"] == retomada.ACAO_TROCAR  # anunciada antes do aviso
    passo(em(SEGUNDA, 9, 1), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and dia["acao_em_curso"] is None
    assert mundo.telegram.avisou(retomada.MOTIVO_TROCA_INTERROMPIDA) and mundo.buffer.vezes == 0


@pytest.mark.parametrize("trocando, motivo", [(1, retomada.MOTIVO_TROCA_INTERROMPIDA),
                                              (0, retomada.MOTIVO_REFAZER_INTERROMPIDO)])
def test_refazendo_sem_acao_anunciada_fecha_na_hora_com_a_mensagem_certa(mundo, trocando, motivo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.registro.gravar_dia(SEGUNDA, estado="REFAZENDO", trocando=trocando, acao_em_curso=None)
    passo(em(SEGUNDA, 9), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.telegram.avisou(motivo)
