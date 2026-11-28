"""Testa o botão "Trocar pauta" na máquina de estados: cada transição nova, o par sensível de cada uma e as
propriedades (Publicar só em estado aprovado ou liberado, nunca com a prévia da pauta nova pendente).
Consome aprovacao.py e config.py; não usa relógio, rede nem banco.
"""
import itertools
from datetime import timedelta

import pytest

import aprovacao
import config
from aprovacao import (Aprovar, Avisar, EnviarPrevia, EscolherOutraPauta, PreviaEnviada, Publicar, Refazer,
                       RefeitoOk, RefeitoReprovado, Relogio, Situacao, Texto, TrocarPauta, Vetar, proximo)
from test_aprovacao import CORTE, ESPERA, ESPERAS, ESTADOS, FIM_DA_JANELA, HORAS_SENSIVEIS, PREVIAS, _as


def _s(estado="AGUARDANDO", **campos) -> Situacao:
    return Situacao(estado, previa_enviada=True, alguma_previa_enviada=True, **campos)


def _rodar(situacao, evento, agora):
    return proximo(situacao, evento, agora, 0)


ACOES_DA_TROCA = [Avisar(aprovacao.TEXTO_TROCA_RECEBIDA), EscolherOutraPauta()]


# ---------- pedido de troca

@pytest.mark.parametrize("sensivel", [False, True])
@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_trocar_pauta_vai_para_o_refazimento_confirma_antes_e_pede_outra_pauta(estado, sensivel):
    nova, acoes = _rodar(_s(estado, sensivel=sensivel, publicar_a_partir_de=_as(12, 5)), TrocarPauta(), _as(9))
    assert nova.estado == "REFAZENDO" and nova.trocando is True
    assert nova.publicar_a_partir_de is None and nova.trocas == 0 and nova.refazimentos == 0
    assert acoes == ACOES_DA_TROCA


def test_texto_da_confirmacao_e_o_combinado():
    assert aprovacao.TEXTO_TROCA_RECEBIDA == "Trocando a pauta. Mando a nova prévia em alguns minutos."


def test_trocar_pauta_vale_como_entrega_da_previa_que_ela_tocou():
    """Sem isto, uma primeira prévia de entrega incerta deixava a pauta nova sair ao meio-dia sem ela ver."""
    s = Situacao("AGUARDANDO", previa_enviada=False, alguma_previa_enviada=False)
    nova, _ = _rodar(s, TrocarPauta(), _as(9))
    assert nova.alguma_previa_enviada is True


@pytest.mark.parametrize("hora", [(11, 50), (12, 20), (12, 59)])
def test_trocar_pauta_e_aceito_a_qualquer_hora_antes_do_corte(hora):
    nova, acoes = _rodar(_s(), TrocarPauta(), _as(*hora))
    assert nova.estado == "REFAZENDO" and acoes == ACOES_DA_TROCA


@pytest.mark.parametrize("sensivel", [False, True])
@pytest.mark.parametrize("agora", [CORTE, CORTE + timedelta(minutes=5), FIM_DA_JANELA])
def test_trocar_pauta_no_corte_fecha_o_dia_sem_post(agora, sensivel):
    nova, acoes = _rodar(_s(sensivel=sensivel), TrocarPauta(), agora)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_TROCA_NO_CORTE)]


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_terceira_troca_e_recusada_sem_mudar_nada(estado):
    s = _s(estado, trocas=config.MAX_TROCAS_DE_PAUTA)
    nova, acoes = _rodar(s, TrocarPauta(), _as(10))
    assert nova == s
    assert acoes == [Avisar(aprovacao.TEXTO_TROCA_RECUSADA_LIMITE)]
    assert aprovacao.TEXTO_TROCA_RECUSADA_LIMITE == ("Já troquei a pauta duas vezes hoje. Vale a última prévia que "
                                                     "você recebeu.")


def test_sensivel_par_da_terceira_troca_recusada_diz_que_so_sai_com_aprovar():
    s = _s(sensivel=True, trocas=config.MAX_TROCAS_DE_PAUTA)
    nova, acoes = _rodar(s, TrocarPauta(), _as(10))
    assert nova == s and acoes == [Avisar(aprovacao.TEXTO_TROCA_RECUSADA_LIMITE_SENSIVEL)]
    assert aprovacao.TEXTO_TROCA_RECUSADA_LIMITE in aprovacao.TEXTO_TROCA_RECUSADA_LIMITE_SENSIVEL
    assert "Aprovar" in aprovacao.TEXTO_TROCA_RECUSADA_LIMITE_SENSIVEL


def test_sensivel_aprovado_que_recebe_a_terceira_troca_fica_aprovado_com_o_texto_comum():
    s = _s("APROVADO", sensivel=True, trocas=config.MAX_TROCAS_DE_PAUTA)
    assert _rodar(s, TrocarPauta(), _as(10)) == (s, [Avisar(aprovacao.TEXTO_TROCA_RECUSADA_LIMITE)])


def test_trocas_e_refazimentos_tem_limites_separados():
    s = _s(refazimentos=config.MAX_REFAZIMENTOS)
    assert _rodar(s, TrocarPauta(), _as(10))[0].estado == "REFAZENDO"
    s = _s(trocas=config.MAX_TROCAS_DE_PAUTA)
    assert _rodar(s, Texto("x"), _as(10))[0].estado == "REFAZENDO"


@pytest.mark.parametrize("trocando", [False, True])
def test_trocar_pauta_durante_um_refazimento_ou_troca_so_responde_a_espera(trocando):
    s = Situacao("REFAZENDO", trocando=trocando)
    texto = aprovacao.TEXTO_TROCANDO if trocando else aprovacao.TEXTO_REFAZENDO
    assert _rodar(s, TrocarPauta(), _as(10)) == (s, [Avisar(texto)])


@pytest.mark.parametrize("evento", [Aprovar(), Texto("x"), TrocarPauta()])
def test_resposta_durante_a_troca_fala_da_troca_e_nao_de_video_refeito(evento):
    s = Situacao("REFAZENDO", trocando=True)
    assert _rodar(s, evento, _as(10)) == (s, [Avisar(aprovacao.TEXTO_TROCANDO)])
    assert "trocando a pauta" in aprovacao.TEXTO_TROCANDO and "refeito" not in aprovacao.TEXTO_TROCANDO


def test_trocar_pauta_antes_de_existir_previa_avisa_e_nao_muda():
    s = Situacao("PREPARANDO")
    assert _rodar(s, TrocarPauta(), _as(8)) == (s, [Avisar(aprovacao.TEXTO_SEM_PREVIA)])


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_trocar_pauta_com_a_publicacao_pedida_so_avisa_que_ja_esta_publicando(estado):
    s = _s(estado, publicacao_pedida=True)
    assert _rodar(s, TrocarPauta(), _as(12, 1)) == (s, [Avisar(aprovacao.TEXTO_JA_PUBLICANDO)])


@pytest.mark.parametrize("estado", ["PUBLICADO", "SEM_POST", "PAUSADA", "SEM_APROVACAO"])
def test_dia_encerrado_ignora_a_troca(estado):
    s = Situacao(estado)
    assert _rodar(s, TrocarPauta(), _as(10)) == (s, [])


# ---------- resultado da troca: o mesmo fluxo do refazimento

def test_troca_pronta_volta_a_aguardando_com_mais_uma_troca_e_envia_a_previa():
    s = Situacao("REFAZENDO", trocando=True, refazimentos=1, previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, RefeitoOk(), _as(10))
    assert (nova.estado, nova.trocas, nova.refazimentos, nova.trocando) == ("AGUARDANDO", 1, 1, False)
    assert nova.previa_enviada is False and nova.ultima_tentativa_envio == _as(10)
    assert acoes == [EnviarPrevia()]


def test_refazimento_pronto_nao_conta_como_troca():
    nova, _ = _rodar(Situacao("REFAZENDO", trocas=1), RefeitoOk(), _as(10))
    assert (nova.trocas, nova.refazimentos) == (1, 1)


def test_troca_que_nao_deu_certo_fecha_o_dia_com_os_motivos():
    nova, acoes = _rodar(Situacao("REFAZENDO", trocando=True), RefeitoReprovado(["sem artigo"]), _as(10))
    assert nova.estado == "SEM_POST"
    assert acoes == [Avisar(aprovacao.TEXTO_TROCA_FALHOU.format(motivos="sem artigo"))]


def test_versao_conta_refazimentos_e_trocas():
    assert aprovacao.versao(Situacao("AGUARDANDO")) == 1
    assert aprovacao.versao(Situacao("AGUARDANDO", refazimentos=2, trocas=1)) == 4


def _trocada_entregue_as(hora, minuto, **campos):
    s = Situacao("AGUARDANDO", trocas=1, alguma_previa_enviada=True, **campos)
    return _rodar(s, PreviaEnviada(), _as(hora, minuto))[0]


def test_previa_da_pauta_nova_entregue_marca_a_espera_a_partir_da_chegada():
    s = _trocada_entregue_as(11, 50)
    assert s.publicar_a_partir_de == _as(11, 50) + ESPERA


def test_previa_da_pauta_nova_que_nao_chegou_e_reenviada_a_cada_3_minutos():
    s = Situacao("AGUARDANDO", trocas=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(11, 57))
    assert _rodar(s, Relogio(), _as(12))[1] == [EnviarPrevia()]


def test_troca_pela_manha_publica_ao_meio_dia_em_silencio():
    s = _trocada_entregue_as(9, 0)
    assert _rodar(s, Relogio(), _as(11, 59))[1] == []
    assert _rodar(s, Relogio(), _as(12))[1] == [Publicar()]


def test_troca_as_11h55_publica_so_ao_fim_da_espera():
    s = _trocada_entregue_as(11, 55)
    assert _rodar(s, Relogio(), _as(12, 9))[1] == []
    assert _rodar(s, Relogio(), _as(12, 10))[1] == [Publicar()]


def test_troca_que_chega_as_12h55_nao_tem_a_espera_cortada_e_sem_aprovar_fecha_no_corte():
    """Rodada 1 (M1): a espera da pauta trocada corre inteira; terminando depois das 13h, só sai com Aprovar."""
    s = _trocada_entregue_as(12, 55)
    assert _rodar(s, Relogio(), _as(12, 59))[1] == []
    nova, acoes = _rodar(s, Relogio(), CORTE)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_TROCA_SEM_TEMPO_DE_ESPERA)]


def test_troca_que_chega_as_12h55_aprovada_antes_das_13h_publica():
    s = _rodar(_trocada_entregue_as(12, 55), Aprovar(versao=2), _as(12, 57))[0]
    assert _rodar(s, Relogio(), _as(12, 57))[1] == [Publicar()]


@pytest.mark.parametrize("minutos", [0, 5])
def test_troca_com_espera_pendente_aprovada_depois_das_13h_nao_publica(minutos):
    s = _trocada_entregue_as(12, 55)
    nova, acoes = _rodar(s, Aprovar(versao=2), CORTE + timedelta(minutes=minutos))
    assert nova.estado == "SEM_POST" and Publicar() not in acoes
    assert acoes == [Avisar(aprovacao.TEXTO_TROCA_SEM_TEMPO_DE_ESPERA)]


def test_troca_que_chega_as_12h45_publica_as_13h_no_fim_da_espera():
    s = _trocada_entregue_as(12, 45)
    assert _rodar(s, Relogio(), _as(12, 59))[1] == []
    assert _rodar(s, Relogio(), CORTE)[1] == [Publicar()]


def test_refeito_sem_troca_continua_com_a_espera_cortada_no_corte():
    s = Situacao("AGUARDANDO", refazimentos=1, alguma_previa_enviada=True)
    s = _rodar(s, PreviaEnviada(), _as(12, 55))[0]
    assert _rodar(s, Relogio(), CORTE)[1] == [Publicar()]


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_previa_da_pauta_nova_que_nunca_chega_nao_publica_no_corte(estado):
    """Diferente do vídeo refeito da mesma notícia: a pauta nova ela nunca viu."""
    s = Situacao(estado, trocas=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(12, 58))
    nova, acoes = _rodar(s, Relogio(), CORTE)
    assert nova.estado == "SEM_POST" and Publicar() not in acoes
    assert acoes == [Avisar(aprovacao.TEXTO_PAUTA_NOVA_NAO_CHEGOU, por_email=True)]


def test_troca_em_dia_aprovado_derruba_a_aprovacao_e_a_nova_segue_a_espera():
    s = _s("APROVADO")
    s = _rodar(s, TrocarPauta(), _as(11, 55))[0]
    s = _rodar(s, RefeitoOk(), _as(11, 58))[0]
    assert s.estado == "AGUARDANDO"
    s = _rodar(s, PreviaEnviada(), _as(11, 58))[0]
    assert _rodar(s, Relogio(), _as(12))[1] == []
    assert _rodar(s, Relogio(), _as(11, 58) + ESPERA)[1] == [Publicar()]


def test_vetar_durante_a_troca_e_honrado():
    nova, acoes = _rodar(Situacao("REFAZENDO", trocando=True), Vetar(), _as(10))
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_VETADO)]


def test_troca_ainda_em_curso_no_corte_fecha_o_dia():
    nova, acoes = _rodar(Situacao("REFAZENDO", trocando=True), Relogio(), CORTE)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_TROCA_NAO_TERMINOU)]
    assert aprovacao.TEXTO_TROCA_NAO_TERMINOU == "A troca de pauta não terminou até as 13h. Hoje não sai post."


def test_refazimento_em_curso_no_corte_continua_com_o_texto_do_video_refeito():
    nova, acoes = _rodar(Situacao("REFAZENDO"), Relogio(), CORTE)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_REFAZENDO_NO_CORTE)]


def test_ajuste_continua_confirmando_depois_de_refazer():
    """O ajuste não mudou: a ordem das ações dele é a de antes."""
    _, acoes = _rodar(_s(), Texto("x"), _as(10))
    assert acoes == [Refazer("x"), Avisar(aprovacao.TEXTO_AJUSTE_RECEBIDO)]


# ---------- par sensível: a pauta nova sensível só sai com Aprovar da versão nova

def test_sensivel_par_da_troca_pela_manha_nao_publica_em_silencio():
    s = _trocada_entregue_as(9, 0, sensivel=True)
    assert Publicar() not in _rodar(s, Relogio(), _as(12))[1]
    nova, _ = _rodar(s, Relogio(), CORTE)
    assert nova.estado == "SEM_APROVACAO"


def test_sensivel_par_da_troca_aprovada_publica_ao_meio_dia():
    s = _rodar(_trocada_entregue_as(9, 0, sensivel=True), Aprovar(), _as(9, 30))[0]
    assert _rodar(s, Relogio(), _as(12))[1] == [Publicar()]


def test_sensivel_par_da_troca_em_dia_aprovado_exige_novo_aprovar():
    s = _rodar(_s("APROVADO", sensivel=True), TrocarPauta(), _as(10))[0]
    s = _rodar(s, RefeitoOk(), _as(10, 5))[0]
    s = _rodar(s, PreviaEnviada(), _as(10, 5))[0]
    assert s.estado == "AGUARDANDO"
    assert Publicar() not in _rodar(s, Relogio(), _as(12, 30))[1]


def test_sensivel_par_da_previa_que_nunca_chega_fica_sem_aprovacao():
    s = Situacao("AGUARDANDO", sensivel=True, trocas=1, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Relogio(), CORTE)
    assert nova.estado == "SEM_APROVACAO" and Publicar() not in acoes


def test_sensivel_par_da_troca_que_nao_deu_certo_fecha_sem_post():
    s = Situacao("REFAZENDO", trocando=True, sensivel=True)
    assert _rodar(s, RefeitoReprovado(["m"]), _as(10))[0].estado == "SEM_POST"


# ---------- propriedades com o evento novo

EVENTOS_DA_TROCA = [TrocarPauta(), Relogio(), PreviaEnviada(), Aprovar(), RefeitoOk()]
ESTADOS_DA_TROCA = [*ESTADOS, "SEM_APROVACAO"]
# Rodada 1: a espera que termina depois do corte entra, para a regra de que a da pauta trocada nunca é cortada.
ESPERAS_DA_TROCA = [*ESPERAS, CORTE + timedelta(minutes=5)]
# Uma troca em curso com o limite já cheio não existe: a do limite é recusada antes de começar.
COMBINACOES_DA_TROCA = [c for c in itertools.product(
    ESTADOS_DA_TROCA, EVENTOS_DA_TROCA, HORAS_SENSIVEIS, PREVIAS, (0, 1, config.MAX_TROCAS_DE_PAUTA), (False, True),
    (False, True), ESPERAS_DA_TROCA) if not (c[5] and c[4] >= config.MAX_TROCAS_DE_PAUTA)]


def _id_troca(c):
    estado, evento, agora, (previa, alguma), trocas, trocando, sensivel, espera = c
    return (f"{estado}-{type(evento).__name__}-{agora:%H%M}-previa{previa}-alguma{alguma}-trocas{trocas}"
            f"-trocando{trocando}-sensivel{sensivel}-espera{espera and f'{espera:%H%M}'}")


@pytest.mark.parametrize("c", COMBINACOES_DA_TROCA, ids=_id_troca)
def test_invariantes_da_troca(c):
    estado, evento, agora, (previa, alguma), trocas, trocando, sensivel, espera = c
    s = Situacao(estado, previa_enviada=previa, alguma_previa_enviada=alguma, trocas=trocas, trocando=trocando,
                 sensivel=sensivel, publicar_a_partir_de=espera)
    nova, acoes = proximo(s, evento, agora, 0)
    publica = Publicar() in acoes
    if publica:
        assert s.estado in ("AGUARDANDO", "APROVADO") and not s.publicacao_pedida
        assert config.HORA_PUBLICACAO <= agora.time() and agora < FIM_DA_JANELA
        # A pauta nova só sai com a prévia dela entregue e a espera inteira; a sensível, só aprovada.
        assert not (s.trocas and s.alguma_previa_enviada and not s.previa_enviada)
        assert not s.trocas or s.publicar_a_partir_de is None or agora >= s.publicar_a_partir_de
        assert not s.sensivel or s.estado == "APROVADO"
    assert nova.trocas <= config.MAX_TROCAS_DE_PAUTA and nova.trocas - s.trocas in (0, 1)
    if nova.trocas > s.trocas:
        assert s.estado == "REFAZENDO" and s.trocando and isinstance(evento, RefeitoOk)
        assert nova.refazimentos == s.refazimentos and nova.previa_enviada is False
    if EscolherOutraPauta() in acoes:
        assert isinstance(evento, TrocarPauta) and not publica
        assert s.estado in ("AGUARDANDO", "APROVADO") and s.trocas < config.MAX_TROCAS_DE_PAUTA
        assert agora.time() < config.HORA_CORTE_PUBLICACAO
        assert nova.estado == "REFAZENDO" and nova.trocando and nova.alguma_previa_enviada
    if isinstance(evento, TrocarPauta):
        assert not publica and nova.sensivel == s.sensivel
