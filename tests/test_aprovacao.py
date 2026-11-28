"""Testa a máquina de estados da aprovação: uma linha da tabela do spec por teste, mais bordas e propriedades.
Consome aprovacao.py e config.py; não usa relógio, rede nem banco.
"""
from dataclasses import replace
import itertools
from datetime import date, datetime, timedelta, timezone

import pytest

import aprovacao
import config
from aprovacao import (
    Aprovar, Avisar, EnviarPrevia, EnvioFalhou, Publicar, PublicacaoFalhou, PublicacaoOk,
    Pausar, PreparoFalhou, PreparoOk, PreviaEnviada, Refazer, RefeitoOk, RefeitoReprovado, Relogio,
    Situacao, Texto, Vetar, proximo,
)


def _as(hora: int, minuto: int = 0) -> datetime:
    return datetime(2026, 11, 23, hora, minuto, tzinfo=config.FUSO)


def _s(estado, **campos) -> Situacao:
    return Situacao(estado, **campos)


def _rodar(situacao, evento, agora, dias=0):
    return proximo(situacao, evento, agora, dias)


def _tipos(acoes):
    return [type(a) for a in acoes]


CORTE = datetime.combine(date(2026, 11, 23), config.HORA_CORTE_PUBLICACAO, config.FUSO)
FIM_DA_JANELA = CORTE + timedelta(minutes=config.MINUTOS_DE_TOLERANCIA_DO_CORTE)
ESPERA = timedelta(minutes=config.MINUTOS_DE_ESPERA_APOS_REFAZER)


def test_preparando_preparo_ok_vai_para_aguardando_e_envia_previa():
    nova, acoes = _rodar(_s("PREPARANDO"), PreparoOk(), _as(8))
    assert nova.estado == "AGUARDANDO"
    assert nova.previa_enviada is False
    assert nova.ultima_tentativa_envio == _as(8)
    assert acoes == [EnviarPrevia()]


def test_previa_enviada_marca_enviada_sem_acao():
    nova, acoes = _rodar(_s("AGUARDANDO"), PreviaEnviada(), _as(8))
    assert (nova.estado, nova.previa_enviada, acoes) == ("AGUARDANDO", True, [])


def test_aprovar_vai_para_aprovado_e_confirma():
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Aprovar(), _as(9))
    assert nova.estado == "APROVADO"
    assert acoes == [Avisar(aprovacao.TEXTO_APROVADO)]


def test_confirmacao_de_aprovacao_cita_a_hora_da_config():
    assert f"{config.HORA_PUBLICACAO.hour}h" in aprovacao.TEXTO_APROVADO


def test_vetar_vai_para_sem_post_e_avisa():
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Vetar(), _as(9))
    assert nova.estado == "SEM_POST"
    assert acoes == [Avisar(aprovacao.TEXTO_VETADO)]


def test_texto_dentro_do_limite_refaz_e_confirma():
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Texto("troque a capa"), _as(9))
    assert nova.estado == "REFAZENDO"
    assert acoes == [Refazer("troque a capa"), Avisar(aprovacao.TEXTO_AJUSTE_RECEBIDO)]


def test_refeito_ok_volta_a_aguardando_com_mais_um_refazimento_e_reenvia():
    nova, acoes = _rodar(_s("REFAZENDO", refazimentos=1, previa_enviada=True), RefeitoOk(), _as(10))
    assert (nova.estado, nova.refazimentos, nova.previa_enviada) == ("AGUARDANDO", 2, False)
    assert nova.ultima_tentativa_envio == _as(10)
    assert acoes == [EnviarPrevia()]


def test_refeito_reprovado_encerra_com_os_motivos():
    nova, acoes = _rodar(_s("REFAZENDO"), RefeitoReprovado(["sem imagem", "texto longo"]), _as(10))
    assert nova.estado == "SEM_POST"
    assert len(acoes) == 1 and "sem imagem" in acoes[0].texto and "texto longo" in acoes[0].texto


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_texto_apos_o_maximo_de_refazimentos_e_recusado_sem_mudar_nada(estado):
    s = _s(estado, refazimentos=config.MAX_REFAZIMENTOS, previa_enviada=True)
    nova, acoes = _rodar(s, Texto("mais um"), _as(10))
    assert nova == s
    assert acoes == [Avisar(aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE)]
    assert "duas vezes" in aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE


@pytest.mark.parametrize("hora", [(11, 50), (12, 20), (12, 59)])
def test_texto_e_aceito_a_qualquer_hora_antes_do_corte(hora):
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Texto("ajuste"), _as(*hora))
    assert nova.estado == "REFAZENDO" and _tipos(acoes) == [Refazer, Avisar]


def test_texto_no_corte_nao_publica_versao_contestada():
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Texto("ajuste"), CORTE)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_AJUSTE_NO_CORTE)]


def test_hora_e_comparada_no_fuso_do_projeto_e_nao_em_utc():
    # 15:00 UTC = 12:00 em São Paulo: já é hora de publicar.
    utc = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
    _, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Relogio(), utc)
    assert acoes == [Publicar()]


def test_aguardando_com_previa_publica_as_12():
    nova, acoes = _rodar(_s("AGUARDANDO", previa_enviada=True), Relogio(), _as(12))
    assert acoes == [Publicar()]
    assert nova.estado == "AGUARDANDO" and nova.publicacao_pedida is True


def test_aprovado_as_1159_nao_faz_nada():
    nova, acoes = _rodar(_s("APROVADO", previa_enviada=True), Relogio(), _as(11, 59))
    assert (nova.estado, acoes) == ("APROVADO", [])


def test_aprovado_as_12_publica():
    nova, acoes = _rodar(_s("APROVADO", previa_enviada=True), Relogio(), _as(12))
    assert acoes == [Publicar()]
    assert nova.estado == "APROVADO" and nova.publicacao_pedida is True


def test_texto_em_aprovado_desfaz_a_aprovacao():
    nova, acoes = _rodar(_s("APROVADO", previa_enviada=True), Texto("ajuste"), _as(10))
    assert nova.estado == "REFAZENDO"
    assert _tipos(acoes) == [Refazer, Avisar]


def test_relogio_reenvia_previa_apos_15_minutos():
    ultima = _as(8)
    s = _s("AGUARDANDO", ultima_tentativa_envio=ultima)
    agora = ultima + timedelta(minutes=config.MINUTOS_REENVIO)
    nova, acoes = _rodar(s, Relogio(), agora)
    assert acoes == [EnviarPrevia()]
    assert nova.ultima_tentativa_envio == agora


def test_relogio_nao_reenvia_antes_de_15_minutos():
    ultima = _as(8)
    s = _s("AGUARDANDO", ultima_tentativa_envio=ultima)
    nova, acoes = _rodar(s, Relogio(), ultima + timedelta(minutes=config.MINUTOS_REENVIO - 1))
    assert (nova, acoes) == (s, [])


def test_relogio_envia_na_primeira_vez_sem_tentativa_anterior():
    _, acoes = _rodar(_s("AGUARDANDO"), Relogio(), _as(8))
    assert acoes == [EnviarPrevia()]


def test_envio_falhou_avisa_por_email_so_na_primeira_vez_do_dia():
    s = _s("AGUARDANDO")
    s, primeira = _rodar(s, EnvioFalhou(), _as(8))
    s, segunda = _rodar(s, EnvioFalhou(), _as(8, 20))
    assert _tipos(primeira) == [Avisar] and primeira[0].por_email is True
    assert segunda == []


def test_sem_previa_as_12_no_primeiro_dia_publica_e_avisa_por_email():
    nova, acoes = _rodar(_s("AGUARDANDO"), Relogio(), _as(12), dias=0)
    assert nova.estado == "AGUARDANDO"
    assert _tipos(acoes) == [Publicar, Avisar] and acoes[1].por_email is True


def test_sem_previa_as_12_no_segundo_dia_publica_pausa_e_mantem_o_estado():
    nova, acoes = _rodar(_s("AGUARDANDO"), Relogio(), _as(12), dias=1)
    assert (nova.estado, nova.publicacao_pedida) == ("AGUARDANDO", True)
    assert _tipos(acoes) == [Publicar, Pausar, Avisar] and acoes[2].por_email is True
    assert "publicado mesmo assim" in acoes[2].texto


def test_publicacao_ok_depois_da_pausa_vira_publicado_sem_perder_o_pedido_de_pausa():
    # A pausa é gravada pelo orquestrador ao receber Pausar(), não pelo estado do dia.
    nova, acoes = _rodar(_s("AGUARDANDO"), Relogio(), _as(12), dias=1)
    final, _ = _rodar(nova, PublicacaoOk(), _as(12, 1))
    assert final.estado == "PUBLICADO" and Pausar() in acoes


def test_previa_refeita_que_nao_chegou_nao_publica_ao_meio_dia_e_reenvia_a_cada_3_minutos():
    s = _s("AGUARDANDO", refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(11, 58))
    nova, acoes = _rodar(s, Relogio(), _as(12), dias=5)
    assert (nova, acoes) == (s, [])
    nova, acoes = _rodar(s, Relogio(), _as(12, 1), dias=5)
    assert acoes == [EnviarPrevia()] and nova.publicacao_pedida is False


def test_previa_refeita_que_nunca_chega_publica_no_corte_sem_pausar_e_avisa_por_email():
    s = _s("AGUARDANDO", refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(12, 58))
    nova, acoes = _rodar(s, Relogio(), CORTE, dias=5)
    assert nova.publicacao_pedida is True and Pausar() not in acoes
    assert acoes == [Publicar(), Avisar(aprovacao.TEXTO_PREVIA_REFEITA_NAO_CHEGOU, por_email=True)]


def test_alguma_previa_enviada_nunca_volta_a_false():
    s, _ = _rodar(_s("AGUARDANDO"), PreviaEnviada(), _as(8))
    s, _ = _rodar(s, Texto("ajuste"), _as(9))
    s, _ = _rodar(s, RefeitoOk(), _as(10))
    assert (s.previa_enviada, s.alguma_previa_enviada) == (False, True)


@pytest.mark.parametrize("evento", [Aprovar(), Vetar(), Texto("x"), Relogio(), PreparoOk(), EnvioFalhou()])
def test_pausada_ignora_tudo(evento):
    s = _s("PAUSADA")
    assert _rodar(s, evento, _as(12)) == (s, [])


@pytest.mark.parametrize("estado", ["REFAZENDO", "PREPARANDO"])
def test_refazendo_e_preparando_esperam_ate_o_corte(estado):
    s = _s(estado)
    assert _rodar(s, Relogio(), _as(12, 30)) == (s, [])


def test_refazendo_no_corte_encerra_sem_post():
    nova, acoes = _rodar(_s("REFAZENDO"), Relogio(), CORTE)
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_REFAZENDO_NO_CORTE)]


def test_preparando_no_corte_encerra_sem_post():
    nova, acoes = _rodar(_s("PREPARANDO"), Relogio(), CORTE)
    assert nova.estado == "SEM_POST"
    assert acoes == [Avisar(aprovacao.TEXTO_PREPARANDO_NO_CORTE)]


def test_preparando_antes_das_12_nao_faz_nada():
    s = _s("PREPARANDO")
    assert _rodar(s, Relogio(), _as(11, 59)) == (s, [])


def test_agora_sem_fuso_levanta_value_error():
    with pytest.raises(ValueError, match="fuso"):
        proximo(_s("AGUARDANDO"), Relogio(), datetime(2026, 11, 23, 12, 0), 0)




def test_preparo_falhou_encerra_com_os_motivos():
    nova, acoes = _rodar(_s("PREPARANDO"), PreparoFalhou(["sem notícia"]), _as(8))
    assert nova.estado == "SEM_POST"
    assert "sem notícia" in acoes[0].texto


@pytest.mark.parametrize("estado", ["PREPARANDO", "AGUARDANDO", "APROVADO", "REFAZENDO", "PAUSADA"])
def test_publicacao_ok_publica_de_qualquer_estado(estado):
    nova, acoes = _rodar(_s(estado), PublicacaoOk(), _as(12))
    assert (nova.estado, acoes) == ("PUBLICADO", [])


@pytest.mark.parametrize("estado", ["PREPARANDO", "AGUARDANDO", "APROVADO", "REFAZENDO", "PAUSADA"])
def test_publicacao_falhou_encerra_citando_o_motivo(estado):
    nova, acoes = _rodar(_s(estado), PublicacaoFalhou("token vencido"), _as(12))
    assert nova.estado == "SEM_POST"
    assert "token vencido" in acoes[0].texto


@pytest.mark.parametrize("estado", ["PUBLICADO", "SEM_POST"])
@pytest.mark.parametrize("evento", [Aprovar(), Vetar(), Texto("x"), Relogio()])
def test_publicado_e_sem_post_nao_mudam(estado, evento):
    s = _s(estado)
    assert _rodar(s, evento, _as(12)) == (s, [])


# --- decisões que o spec não trazia na tabela ---

def test_relogio_nao_repete_publicar_enquanto_a_publicacao_esta_pedida():
    s, _ = _rodar(_s("AGUARDANDO", previa_enviada=True), Relogio(), _as(12))
    assert _rodar(s, Relogio(), _as(12, 1))[1] == []


@pytest.mark.parametrize("evento", [Aprovar(), Vetar(), Texto("x")])
@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
def test_com_publicacao_pedida_so_avisa_que_ja_esta_publicando(estado, evento):
    s = _s(estado, previa_enviada=True, publicacao_pedida=True)
    assert _rodar(s, evento, _as(12, 1)) == (s, [Avisar(aprovacao.TEXTO_JA_PUBLICANDO)])


def test_aprovar_repetido_em_aprovado_e_idempotente():
    s = _s("APROVADO", previa_enviada=True)
    assert _rodar(s, Aprovar(), _as(9)) == (s, [])


def test_vetar_repetido_em_sem_post_e_idempotente():
    s = _s("SEM_POST")
    assert _rodar(s, Vetar(), _as(9)) == (s, [])


def test_vetar_em_aprovado_e_honrado():
    nova, acoes = _rodar(_s("APROVADO", previa_enviada=True), Vetar(), _as(10))
    assert nova.estado == "SEM_POST"
    assert acoes == [Avisar(aprovacao.TEXTO_VETADO)]


@pytest.mark.parametrize("evento", [Aprovar(), Vetar(), Texto("x")])
def test_resposta_antes_de_existir_previa_avisa_e_nao_muda(evento):
    s = _s("PREPARANDO")
    assert _rodar(s, evento, _as(7)) == (s, [Avisar(aprovacao.TEXTO_SEM_PREVIA)])


def test_aprovar_durante_refazimento_avisa_e_nao_muda():
    s = _s("REFAZENDO")
    assert _rodar(s, Aprovar(), _as(10)) == (s, [Avisar(aprovacao.TEXTO_REFAZENDO)])


def test_texto_durante_refazimento_diz_que_o_pedido_nao_foi_registrado():
    s = _s("REFAZENDO")
    _, acoes = _rodar(s, Texto("outro"), _as(10))
    assert "NÃO foi registrado" in acoes[0].texto and "nova prévia" in acoes[0].texto


def test_vetar_durante_refazimento_e_honrado():
    nova, _ = _rodar(_s("REFAZENDO"), Vetar(), _as(10))
    assert nova.estado == "SEM_POST"


def test_proximo_nao_altera_a_situacao_recebida():
    s = _s("AGUARDANDO", previa_enviada=True)
    antes = replace(s)
    _rodar(s, Aprovar(), _as(9))
    assert s == antes


# --- espera depois de refazer (9b) ---

def _refeita_entregue_as(hora, minuto):
    s = _s("AGUARDANDO", refazimentos=1, alguma_previa_enviada=True)
    return _rodar(s, PreviaEnviada(), _as(hora, minuto))[0]


def test_previa_refeita_entregue_marca_a_espera_a_partir_da_chegada():
    s = _refeita_entregue_as(11, 55)
    assert s.previa_enviada is True and s.publicar_a_partir_de == _as(11, 55) + ESPERA


def test_primeira_previa_nao_cria_espera():
    s, _ = _rodar(_s("AGUARDANDO"), PreviaEnviada(), _as(8))
    assert s.publicar_a_partir_de is None


def test_previa_enviada_repetida_nao_empurra_a_espera():
    s = _refeita_entregue_as(11, 55)
    assert _rodar(s, PreviaEnviada(), _as(12, 5))[0] == s


def test_ajuste_as_11h50_publica_so_ao_fim_da_espera():
    s = _refeita_entregue_as(11, 55)
    assert _rodar(s, Relogio(), _as(12))[1] == []
    assert _rodar(s, Relogio(), _as(12, 9))[1] == []
    assert _rodar(s, Relogio(), _as(12, 10))[1] == [Publicar()]


def test_aprovar_durante_a_espera_publica_as_12():
    s, _ = _rodar(_refeita_entregue_as(11, 55), Aprovar(), _as(11, 57))
    assert s.estado == "APROVADO" and s.publicar_a_partir_de is None
    assert _rodar(s, Relogio(), _as(12))[1] == [Publicar()]


def test_espera_que_termina_antes_das_12_publica_as_12():
    s = _refeita_entregue_as(9, 0)
    assert _rodar(s, Relogio(), _as(11, 59))[1] == []
    assert _rodar(s, Relogio(), _as(12))[1] == [Publicar()]


def test_vetar_durante_a_espera_nao_publica():
    s, acoes = _rodar(_refeita_entregue_as(12, 0), Vetar(), _as(12, 5))
    assert s.estado == "SEM_POST" and Publicar() not in acoes


def test_ajuste_durante_a_espera_e_aceito_e_a_nova_espera_conta_da_nova_previa():
    s = _refeita_entregue_as(12, 0)
    s, acoes = _rodar(s, Texto("mais curto"), _as(12, 20))
    assert s.estado == "REFAZENDO" and _tipos(acoes) == [Refazer, Avisar]
    s, _ = _rodar(s, RefeitoOk(), _as(12, 25))
    assert s.publicar_a_partir_de is None and s.previa_enviada is False
    s, _ = _rodar(s, PreviaEnviada(), _as(12, 27))
    assert s.publicar_a_partir_de == _as(12, 27) + ESPERA
    assert _rodar(s, Relogio(), _as(12, 41))[1] == []
    assert _rodar(s, Relogio(), _as(12, 42))[1] == [Publicar()]


def test_no_corte_publica_mesmo_com_a_espera_correndo():
    s = _refeita_entregue_as(12, 55)
    assert _rodar(s, Relogio(), CORTE)[1] == [Publicar()]


def test_previa_refeita_que_chega_na_terceira_tentativa_conta_a_espera_da_chegada():
    s, acoes = _rodar(_s("REFAZENDO", previa_enviada=True, alguma_previa_enviada=True), RefeitoOk(), _as(11, 50))
    assert acoes == [EnviarPrevia()]
    s, _ = _rodar(s, EnvioFalhou(), _as(11, 50))
    s, acoes = _rodar(s, Relogio(), _as(11, 53))
    assert acoes == [EnviarPrevia()]
    s, _ = _rodar(s, EnvioFalhou(), _as(11, 53))
    s, acoes = _rodar(s, Relogio(), _as(11, 56))
    assert acoes == [EnviarPrevia()]
    s, _ = _rodar(s, PreviaEnviada(), _as(11, 56))
    assert s.publicar_a_partir_de == _as(11, 56) + ESPERA
    assert _rodar(s, Relogio(), _as(12, 10))[1] == []
    assert _rodar(s, Relogio(), _as(12, 11))[1] == [Publicar()]


# --- janela do corte e aprovado com refeita pendente (9b, rodada 1) ---

def test_dentro_da_janela_do_corte_ainda_publica():
    s = _s("AGUARDANDO", previa_enviada=True, alguma_previa_enviada=True)
    assert _rodar(s, Relogio(), FIM_DA_JANELA - timedelta(minutes=1))[1] == [Publicar()]


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO"])
@pytest.mark.parametrize("minutos_depois", [0, 120])
def test_do_fim_da_janela_em_diante_nada_publica_e_o_dia_fecha(estado, minutos_depois):
    s = _s(estado, previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Relogio(), FIM_DA_JANELA + timedelta(minutes=minutos_depois))
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_PASSOU_DA_JANELA)]


def test_sem_previa_nenhuma_fora_da_janela_tambem_fecha_sem_publicar():
    nova, acoes = _rodar(_s("AGUARDANDO"), Relogio(), _as(15))
    assert nova.estado == "SEM_POST" and Publicar() not in acoes


def test_aprovado_com_refeita_pendente_segue_as_regras_da_refeita():
    s = _s("APROVADO", refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(11, 58))
    assert _rodar(s, Relogio(), _as(12)) == (s, [])
    assert _rodar(s, Relogio(), _as(12, 1))[1] == [EnviarPrevia()]
    nova, acoes = _rodar(s, Relogio(), CORTE)
    assert acoes == [Publicar(), Avisar(aprovacao.TEXTO_PREVIA_REFEITA_NAO_CHEGOU, por_email=True)]


def test_aprovado_recebe_a_previa_refeita_e_espera():
    s = _s("APROVADO", refazimentos=1, alguma_previa_enviada=True)
    nova, _ = _rodar(s, PreviaEnviada(), _as(11, 55))
    assert nova.estado == "APROVADO" and nova.publicar_a_partir_de == _as(11, 55) + ESPERA


# --- propriedades ---

ESTADOS = ["PREPARANDO", "AGUARDANDO", "APROVADO", "REFAZENDO", "PUBLICADO", "SEM_POST", "PAUSADA"]
EVENTOS = [
    PreparoOk(), PreviaEnviada(), EnvioFalhou(), Aprovar(), Vetar(), Texto("x"), RefeitoOk(),
    RefeitoReprovado(["m"]), Relogio(), PreparoFalhou(["m"]), PublicacaoOk(), PublicacaoFalhou("m"),
]
HORAS = [_as(7), _as(11, 30), _as(12), _as(12, 10), CORTE, CORTE + timedelta(minutes=5), FIM_DA_JANELA, _as(15)]
ESPERAS = [None, _as(12, 5)]  # sem espera; espera que termina às 12h05


COMBINACOES = list(itertools.product(ESTADOS, EVENTOS, HORAS, (False, True), (False, True), (False, True),
                                     (0, 1), ESPERAS))


def _id(c):
    estado, evento, agora, pedida, previa, alguma, dias, espera = c
    return (f"{estado}-{type(evento).__name__}-{agora:%H%M}-pedida{pedida}-previa{previa}-alguma{alguma}"
            f"-dias{dias}-espera{espera and f'{espera:%H%M}'}")


@pytest.mark.parametrize("c", COMBINACOES, ids=_id)
def test_invariantes_de_publicacao(c):
    estado, evento, agora, pedida, previa, alguma, dias, espera = c
    s = _s(estado, previa_enviada=previa, alguma_previa_enviada=alguma, publicacao_pedida=pedida,
           publicar_a_partir_de=espera)
    _conferir_invariantes(s, evento, agora, dias)


def _conferir_invariantes(s, evento, agora, dias):
    nova, acoes = proximo(s, evento, agora, dias)
    if Publicar() not in acoes:
        return
    assert s.estado in ("AGUARDANDO", "APROVADO")
    assert s.publicacao_pedida is False
    assert agora.time() >= config.HORA_PUBLICACAO
    assert nova.publicacao_pedida is True
    no_corte = agora.time() >= config.HORA_CORTE_PUBLICACAO
    # Nunca do fim da janela do corte em diante.
    assert agora < FIM_DA_JANELA
    # Nunca antes do fim da espera, exceto no corte.
    assert s.publicar_a_partir_de is None or agora >= s.publicar_a_partir_de or no_corte
    # Com a prévia refeita pendente, só no corte (em AGUARDANDO e em APROVADO).
    assert s.previa_enviada or not s.alguma_previa_enviada or no_corte


# Variação das regras novas: refazimentos, última tentativa de envio e espera que passa do corte.
EVENTOS_DO_ATRASO = [Relogio(), PreviaEnviada(), EnvioFalhou(), Aprovar(), Vetar(), Texto("x"), RefeitoOk()]
ESPERAS_DO_ATRASO = [None, _as(12, 5), CORTE + timedelta(minutes=5)]
COMBINACOES_DO_ATRASO = list(itertools.product(
    ESTADOS, EVENTOS_DO_ATRASO, HORAS, (False, True), (False, True), (0, 1, 2), (None, _as(11, 58)),
    ESPERAS_DO_ATRASO))


def _id_atraso(c):
    estado, evento, agora, previa, alguma, refeitos, ultima, espera = c
    return (f"{estado}-{type(evento).__name__}-{agora:%H%M}-previa{previa}-alguma{alguma}-refeitos{refeitos}"
            f"-ultima{ultima and f'{ultima:%H%M}'}-espera{espera and f'{espera:%H%M}'}")


@pytest.mark.parametrize("c", COMBINACOES_DO_ATRASO, ids=_id_atraso)
def test_invariantes_do_atraso(c):
    estado, evento, agora, previa, alguma, refeitos, ultima, espera = c
    s = _s(estado, previa_enviada=previa, alguma_previa_enviada=alguma, refazimentos=refeitos,
           ultima_tentativa_envio=ultima, publicar_a_partir_de=espera)
    _conferir_invariantes(s, evento, agora, 0)


# --- pauta sensível: só publica com Aprovar (spec 5.4, decisão de 2026-11-23) ---
# Cada transição que hoje publica por silêncio tem aqui o par sensível, que não publica.

def _sens(estado="AGUARDANDO", **campos) -> Situacao:
    return _s(estado, sensivel=True, **campos)


def _publica(acoes) -> bool:
    return Publicar() in acoes


def test_sensivel_par_de_aguardando_com_previa_publica_as_12():
    nova, acoes = _rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Relogio(), _as(12))
    assert not _publica(acoes) and nova.estado == "AGUARDANDO" and nova.publicacao_pedida is False


def test_sensivel_par_de_hora_comparada_no_fuso():
    utc = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
    assert not _publica(_rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Relogio(), utc)[1])


@pytest.mark.parametrize("dias", [0, 1])
def test_sensivel_par_de_sem_previa_as_12_nao_publica_nem_pausa_e_segue_tentando_enviar(dias):
    s = _sens(ultima_tentativa_envio=_as(11, 40))
    nova, acoes = _rodar(s, Relogio(), _as(12), dias=dias)
    assert acoes == [EnviarPrevia()] and nova.publicacao_pedida is False


def test_sensivel_par_de_refeita_que_nunca_chega_no_corte_fica_sem_aprovacao():
    s = _sens(refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(12, 58))
    nova, acoes = _rodar(s, Relogio(), CORTE, dias=5)
    assert not _publica(acoes) and Pausar() not in acoes
    assert nova.estado == "SEM_APROVACAO" and acoes == [Avisar(aprovacao.TEXTO_SEM_APROVACAO)]


def _sensivel_refeita_entregue_as(hora, minuto):
    s = _sens(refazimentos=1, alguma_previa_enviada=True)
    return _rodar(s, PreviaEnviada(), _as(hora, minuto))[0]


def test_sensivel_par_de_espera_cumprida_nao_publica():
    s = _sensivel_refeita_entregue_as(11, 55)
    assert not _publica(_rodar(s, Relogio(), _as(12, 10))[1])
    assert not _publica(_rodar(_sensivel_refeita_entregue_as(9, 0), Relogio(), _as(12))[1])


def test_sensivel_par_de_espera_correndo_no_corte_fica_sem_aprovacao():
    nova, acoes = _rodar(_sensivel_refeita_entregue_as(12, 55), Relogio(), CORTE)
    assert nova.estado == "SEM_APROVACAO" and not _publica(acoes)


def test_sensivel_par_de_ajuste_durante_a_espera_nao_publica_ao_fim_da_nova_espera():
    s, _ = _rodar(_sensivel_refeita_entregue_as(12, 0), Texto("mais curto"), _as(12, 20))
    s, _ = _rodar(s, RefeitoOk(), _as(12, 25))
    s, _ = _rodar(s, PreviaEnviada(), _as(12, 27))
    assert not _publica(_rodar(s, Relogio(), _as(12, 42))[1])


def test_sensivel_par_de_refeita_na_terceira_tentativa_nao_publica():
    s = _sens("REFAZENDO", previa_enviada=True, alguma_previa_enviada=True)
    s, _ = _rodar(s, RefeitoOk(), _as(11, 50))
    s, _ = _rodar(s, PreviaEnviada(), _as(11, 56))
    assert not _publica(_rodar(s, Relogio(), _as(12, 11))[1])


def test_sensivel_par_de_dentro_da_janela_do_corte_fica_sem_aprovacao():
    s = _sens(previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Relogio(), FIM_DA_JANELA - timedelta(minutes=1))
    assert nova.estado == "SEM_APROVACAO" and not _publica(acoes)


def test_sensivel_par_de_aprovado_com_refeita_pendente_nao_publica_no_corte():
    s = _sens("APROVADO", refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(12, 58))
    nova, acoes = _rodar(s, Relogio(), CORTE)
    assert not _publica(acoes) and nova.estado == "SEM_APROVACAO"


def test_sensivel_par_do_terceiro_pedido_recusado_diz_que_so_sai_com_aprovar_e_nao_publica():
    s = _sens(refazimentos=config.MAX_REFAZIMENTOS, previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Texto("mais um"), _as(10))
    assert nova == s and acoes == [Avisar(aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE_SENSIVEL)]
    assert aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE in aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE_SENSIVEL
    assert "Aprovar" in aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE_SENSIVEL
    assert not _publica(_rodar(s, Relogio(), _as(12))[1])


def test_sensivel_aprovado_que_recebe_o_terceiro_pedido_fica_aprovado_com_o_texto_comum():
    s = _sens("APROVADO", refazimentos=config.MAX_REFAZIMENTOS, previa_enviada=True, alguma_previa_enviada=True)
    assert _rodar(s, Texto("mais um"), _as(10)) == (s, [Avisar(aprovacao.TEXTO_AJUSTE_RECUSADO_LIMITE)])


def test_sensivel_aprovado_antes_das_12_publica_as_12():
    s, acoes = _rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Aprovar(), _as(9))
    assert s.estado == "APROVADO" and acoes == [Avisar(aprovacao.TEXTO_APROVADO)]
    assert _rodar(s, Relogio(), _as(11, 59))[1] == []
    assert _rodar(s, Relogio(), _as(12))[1] == [Publicar()]


@pytest.mark.parametrize("hora", [(12, 0), (12, 30), (12, 59)])
def test_sensivel_aprovado_entre_12_e_13_publica_na_hora(hora):
    s, acoes = _rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Aprovar(), _as(*hora))
    assert s.estado == "APROVADO" and acoes == [Avisar(aprovacao.TEXTO_APROVADO_NA_HORA)]
    assert _rodar(s, Relogio(), _as(*hora))[1] == [Publicar()]


def test_aprovacao_depois_das_12_diz_que_publica_agora_e_nao_ao_meio_dia():
    assert "12h" not in aprovacao.TEXTO_APROVADO_NA_HORA and "agora" in aprovacao.TEXTO_APROVADO_NA_HORA


@pytest.mark.parametrize("minutos", [0, 5])
def test_sensivel_aprovar_depois_das_13_nao_aprova_e_o_dia_fica_sem_aprovacao(minutos):
    s = _sens(previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Aprovar(), CORTE + timedelta(minutes=minutos))
    assert nova.estado == "SEM_APROVACAO" and acoes == [Avisar(aprovacao.TEXTO_SEM_APROVACAO)]


def test_sensivel_aprovado_ainda_publica_na_tolerancia_do_corte_e_nunca_depois():
    s = _sens("APROVADO", previa_enviada=True, alguma_previa_enviada=True)
    assert _rodar(s, Relogio(), CORTE + timedelta(minutes=5))[1] == [Publicar()]
    nova, acoes = _rodar(s, Relogio(), FIM_DA_JANELA)
    assert nova.estado == "SEM_POST" and not _publica(acoes)


def test_texto_do_dia_sem_aprovacao_e_o_do_spec():
    assert aprovacao.TEXTO_SEM_APROVACAO == (
        "Hoje não publiquei: a pauta era sensível e a prévia ficou sem aprovação até as 13h.")


def test_sem_aprovacao_e_um_estado_proprio_e_inerte():
    s = _sens("SEM_APROVACAO")
    for evento in (Aprovar(), Vetar(), Texto("x"), Relogio(), PreviaEnviada()):
        assert _rodar(s, evento, _as(14)) == (s, [])


def test_sensivel_refeita_exige_novo_aprovar_sem_a_saida_pelos_15_minutos():
    s, _ = _rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Aprovar(), _as(9))
    s, _ = _rodar(s, Texto("troque a capa"), _as(10))
    s, _ = _rodar(s, RefeitoOk(), _as(10, 5))
    s, _ = _rodar(s, PreviaEnviada(), _as(10, 6))
    assert s.estado == "AGUARDANDO"
    assert not _publica(_rodar(s, Relogio(), _as(12, 30))[1])
    s, _ = _rodar(s, Aprovar(), _as(12, 31))
    assert _rodar(s, Relogio(), _as(12, 31))[1] == [Publicar()]


@pytest.mark.parametrize("estado", ["AGUARDANDO", "APROVADO", "REFAZENDO"])
def test_sensivel_vetar_continua_valendo(estado):
    nova, acoes = _rodar(_sens(estado, previa_enviada=True, alguma_previa_enviada=True), Vetar(), _as(10))
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_VETADO)]


def test_sensivel_envio_que_falha_avisa_por_email_que_a_pauta_e_sensivel():
    _, acoes = _rodar(_sens(), EnvioFalhou(), _as(8))
    assert acoes[0].por_email is True and aprovacao.TEXTO_AVISO_SENSIVEL in acoes[0].texto
    _, comuns = _rodar(_s("AGUARDANDO"), EnvioFalhou(), _as(8))
    assert aprovacao.TEXTO_AVISO_SENSIVEL not in comuns[0].texto


# --- lembretes às 11h e às 12h, um por horário ---

def _lembrete():
    return Avisar(aprovacao.TEXTO_LEMBRETE_SENSIVEL)


def test_lembretes_as_11h_e_as_12h_um_por_horario():
    s = _sens(previa_enviada=True, alguma_previa_enviada=True)
    s, acoes = _rodar(s, Relogio(), _as(10, 59))
    assert acoes == []
    s, acoes = _rodar(s, Relogio(), _as(11))
    assert acoes == [_lembrete()] and s.lembretes_dados == 1
    s, acoes = _rodar(s, Relogio(), _as(11, 30))
    assert acoes == []
    s, acoes = _rodar(s, Relogio(), _as(12))
    assert acoes == [_lembrete()] and s.lembretes_dados == 2
    assert _rodar(s, Relogio(), _as(12, 30))[1] == []


def test_maquina_que_so_acorda_depois_das_12_da_um_lembrete_so():
    s, acoes = _rodar(_sens(previa_enviada=True, alguma_previa_enviada=True), Relogio(), _as(12, 10))
    assert acoes == [_lembrete()] and s.lembretes_dados == 2


def test_lembrete_dado_nao_se_repete_com_a_situacao_restaurada():
    """A contagem vai para o registro antes do aviso sair: um reinício não repete o lembrete."""
    s = _sens(previa_enviada=True, alguma_previa_enviada=True, lembretes_dados=1)
    assert _rodar(s, Relogio(), _as(11, 45))[1] == []


@pytest.mark.parametrize("situacao", [
    _sens("APROVADO", previa_enviada=True, alguma_previa_enviada=True),  # já respondeu
    _s("AGUARDANDO", previa_enviada=True, alguma_previa_enviada=True),   # dia comum
])
def test_sem_lembrete_para_quem_ja_aprovou_nem_em_dia_comum(situacao):
    assert Avisar(aprovacao.TEXTO_LEMBRETE_SENSIVEL) not in _rodar(situacao, Relogio(), _as(11))[1]


def test_lembrete_explica_a_regra_e_o_corte():
    assert "Aprovar" in aprovacao.TEXTO_LEMBRETE_SENSIVEL and "13h" in aprovacao.TEXTO_LEMBRETE_SENSIVEL


def test_previa_sensivel_ainda_nao_entregue_nao_recebe_lembrete_e_segue_o_reenvio():
    s = _sens(ultima_tentativa_envio=_as(10, 30))
    assert _rodar(s, Relogio(), _as(11))[1] == [EnviarPrevia()]


# --- propriedade: em pauta sensível, Publicar só com Aprovar da versão em vigor ---

# Rodada 1: SEM_APROVACAO nos estados, 11h nas horas, lembretes dados e hora da entrega variando. Saíram o que não
# muda Publicar nem lembrete: a última tentativa de envio (só o reenvio), Vetar e EnvioFalhou (nunca publicam nem
# lembram), o refazimento intermediário (1 age como 2, salvo no texto da recusa, coberto à parte) e a prévia
# enviada sem nenhuma prévia no dia (combinação impossível).
ESTADOS_SENSIVEIS = [*ESTADOS, "SEM_APROVACAO"]
HORAS_SENSIVEIS = sorted({*HORAS, _as(11)})
EVENTOS_SENSIVEIS = [Relogio(), PreviaEnviada(), Aprovar(), Texto("x"), RefeitoOk()]
PREVIAS = [(False, False), (False, True), (True, True)]  # (prévia em vigor entregue, alguma prévia hoje)
COMBINACOES_SENSIVEIS = list(itertools.product(
    ESTADOS_SENSIVEIS, EVENTOS_SENSIVEIS, HORAS_SENSIVEIS, PREVIAS, (0, 2), ESPERAS, (0, 1, 2), (None, _as(11, 20))))


def _id_sensivel(c):
    estado, evento, agora, (previa, alguma), refeitos, espera, lembretes, entregue = c
    return (f"{estado}-{type(evento).__name__}-{agora:%H%M}-previa{previa}-alguma{alguma}-refeitos{refeitos}"
            f"-espera{espera and f'{espera:%H%M}'}-lembretes{lembretes}-entregue{entregue and f'{entregue:%H%M}'}")


@pytest.mark.parametrize("c", COMBINACOES_SENSIVEIS, ids=_id_sensivel)
def test_invariantes_da_pauta_sensivel(c):
    estado, evento, agora, (previa, alguma), refeitos, espera, lembretes, entregue = c
    s = _sens(estado, previa_enviada=previa, alguma_previa_enviada=alguma, refazimentos=refeitos,
              publicar_a_partir_de=espera, lembretes_dados=lembretes, versao_entregue_em=entregue)
    nova, acoes = proximo(s, evento, agora, 1)
    _conferir_invariantes(s, evento, agora, 1)
    assert Pausar() not in acoes
    assert nova.sensivel is True
    if _publica(acoes):
        assert s.estado == "APROVADO" and not (s.alguma_previa_enviada and not s.previa_enviada)
    if Avisar(aprovacao.TEXTO_LEMBRETE_SENSIVEL) in acoes:
        # Só de horário que passou depois da entrega da versão em vigor, e nunca repetido.
        assert entregue is None or any(entregue.time() < h <= agora.time() for h in config.HORAS_DOS_LEMBRETES)
        assert nova.lembretes_dados > lembretes



# --- rodada 1: a resposta ao Aprovar diz o que vai acontecer; lembrete só depois da entrega ---

def test_aprovar_no_fim_da_janela_nao_diz_que_publica_e_fecha_o_dia():
    s = _s("AGUARDANDO", previa_enviada=True, alguma_previa_enviada=True)
    nova, acoes = _rodar(s, Aprovar(), _as(13, 12))
    assert nova.estado == "SEM_POST" and acoes == [Avisar(aprovacao.TEXTO_PASSOU_DA_JANELA)]


def test_aprovar_com_refeita_ainda_nao_confirmada_vale_como_entrega_e_publica_como_diz():
    """O botão é da versão em vigor (o orquestrador confere): se ela tocou, a prévia chegou."""
    s = _s("AGUARDANDO", refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(12, 20))
    nova, acoes = _rodar(s, Aprovar(), _as(12, 25))
    assert acoes == [Avisar(aprovacao.TEXTO_APROVADO_NA_HORA)] and nova.previa_enviada is True
    assert _rodar(nova, Relogio(), _as(12, 25))[1] == [Publicar()]


def test_sensivel_aprovar_com_refeita_nao_confirmada_tambem_publica_como_diz():
    s = _sens(refazimentos=1, alguma_previa_enviada=True, ultima_tentativa_envio=_as(11, 20))
    nova, acoes = _rodar(s, Aprovar(), _as(11, 25))
    assert acoes == [Avisar(aprovacao.TEXTO_APROVADO)]
    assert _rodar(nova, Relogio(), _as(12))[1] == [Publicar()]


def test_previa_entregue_marca_a_hora_da_entrega_da_versao():
    nova, _ = _rodar(_sens(), PreviaEnviada(), _as(11, 20))
    assert nova.versao_entregue_em == _as(11, 20)


def test_previa_entregue_as_11h20_nao_recebe_o_lembrete_das_11h():
    s, _ = _rodar(_sens(), PreviaEnviada(), _as(11, 20))
    s, acoes = _rodar(s, Relogio(), _as(11, 20))
    assert acoes == [] and s.lembretes_dados == 1
    s, acoes = _rodar(s, Relogio(), _as(12))
    assert acoes == [Avisar(aprovacao.TEXTO_LEMBRETE_SENSIVEL)]


def test_refeita_entregue_as_12h05_nao_recebe_o_lembrete_das_12h():
    s = _sens(refazimentos=1, alguma_previa_enviada=True, lembretes_dados=1)
    s, _ = _rodar(s, PreviaEnviada(), _as(12, 5))
    assert _rodar(s, Relogio(), _as(12, 6))[1] == []
