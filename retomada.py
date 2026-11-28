"""Recupera o dia depois de uma interrupção e fecha os dias que não podem seguir o fluxo normal.
Consome o registro, publicacao, pauta, avisos e config; não chama a aprovação: devolve o Desfecho que o orquestrador
aplica, ou grava o estado final dos fechamentos por horário. Expõe ESTADOS_FINAIS, as ACAO_*, acao_interrompida,
texto_previa_incerta, mensagem_de_publicacao_pendente, encerrar_dias_vencidos, avisar_lacunas e os fechar_*.
"""
import json
import logging
from datetime import date, datetime, timedelta

import avisos
import config
import pauta
import publicacao
from aprovacao import (TEXTO_AVISO_SENSIVEL, TEXTO_PREPARANDO_NO_CORTE, TEXTO_SEM_APROVACAO, PreviaEnviada,
                       PublicacaoFalhou, PublicacaoOk, RefeitoReprovado)
from publicacao import Desfecho
from registro import RECUSA_SEM_APROVACAO

log = logging.getLogger("rotina")

ESTADO_ENSAIADO = "ENSAIADO"
ESTADOS_FINAIS = ("PUBLICADO", "SEM_POST", "PAUSADA", ESTADO_ENSAIADO, "SEM_APROVACAO")
ESTADOS_ABERTOS_NO_CORTE = ("AGUARDANDO", "APROVADO", "REFAZENDO", "PREPARANDO")
ACAO_PREVIA, ACAO_REFAZER, ACAO_TROCAR = "previa", "refazer", "trocar"
# O Telegram confirmou a entrega e o registro dela ainda não terminou: a retomada só conclui, sem aviso.
ACAO_PREVIA_ENTREGUE = "previa_entregue"


_CORTE = config.hora_em_texto(config.HORA_CORTE_PUBLICACAO)

TEXTO_PREVIA_INCERTA = "O programa reiniciou enquanto enviava a prévia e não sei se ela chegou. Não vou reenviar."
TEXTO_PREVIA_INCERTA_PRIMEIRA = (f"Sem resposta, o vídeo sai às {config.hora_em_texto(config.HORA_PUBLICACAO)}.")
TEXTO_PREVIA_INCERTA_REFEITA = (
    f"Sem resposta, o vídeo refeito sai {config.MINUTOS_DE_ESPERA_APOS_REFAZER} minutos depois desta mensagem, "
    f"e no máximo às {_CORTE}. Para não publicar, use o botão Vetar de uma prévia anterior de hoje."
)
TEXTO_PREVIA_INCERTA_TROCA = ("O programa reiniciou enquanto enviava a prévia da pauta nova e não sei se ela chegou. "
                              "Vou reenviar.")
TEXTO_PREVIA_INCERTA_TROCA_REGRA = (
    f"A pauta nova só sai {config.MINUTOS_DE_ESPERA_APOS_REFAZER} minutos depois de a prévia chegar; se ela não "
    f"chegar até as {_CORTE}, hoje não sai post."
)
TEXTO_PREVIA_INCERTA_AJUSTE = ("Se ela não chegou e você quiser mudar algo, mande um texto com o pedido de ajuste "
                               "e eu gero uma prévia nova.")
TEXTO_INICIO_TARDE = (f"A rotina só começou depois das {config.hora_em_texto(config.HORA_LIMITE_PREPARO)}, sem "
                      "tempo para você ver a prévia. Hoje não sai post.")
TEXTO_SEM_LEITURA = f"Não consegui ler suas respostas no Telegram até as {_CORTE}. Hoje não sai post."
TEXTO_VOLTOU_DEPOIS_DO_CORTE = f"A rotina voltou depois do horário de corte ({_CORTE}). Hoje não sai post."
TEXTO_DIA_VENCIDO = "O dia {data} ficou sem post: ele não foi concluído (a rotina parou ou não conseguiu seguir)."
TEXTO_DIA_VENCIDO_BUFFER = (" A publicação no Buffer foi tentada sem resultado registrado; confira no Buffer se o "
                            "vídeo saiu.")
TEXTO_DIA_VENCIDO_PUBLICADO = ("O dia {data} foi publicado em {redes}, mas o registro não tinha sido concluído. "
                               "Corrigido.")
TEXTO_DIA_VENCIDO_ENSAIADO = ("O ensaio do dia {data} chegou ao Buffer em {redes} (rascunhos, nada foi ao ar), "
                              "mas o registro não tinha sido concluído. Corrigido.")
TEXTO_DIA_VENCIDO_ARTIGO = " O artigo do blog pode já estar no ar; confira."
TEXTO_LACUNAS = "A rotina não registrou nada nestes dias, e neles não saiu post: {datas}."
MOTIVO_REFAZER_INTERROMPIDO = "o refazimento foi interrompido"
MOTIVO_TROCA_INTERROMPIDA = "a troca de pauta foi interrompida"
# Versão nova interrompida (vídeo refeito ou pauta trocada): nunca repete, o dia fecha sem post.
MOTIVOS_DA_VERSAO_NOVA = {ACAO_REFAZER: MOTIVO_REFAZER_INTERROMPIDO, ACAO_TROCAR: MOTIVO_TROCA_INTERROMPIDA}
MOTIVO_ANTES_DO_BUFFER = "a publicação foi interrompida antes de chamar o Buffer; nada foi publicado nas redes"
MOTIVO_ARTIGO_TALVEZ_NO_AR = " (o artigo do blog pode já estar no ar)"
MOTIVO_BUFFER_SEM_RESULTADO = ("a publicação no Buffer foi interrompida sem resultado registrado e o vídeo pode "
                               "ter saído; confira no Buffer")
MOTIVOS_DAS_ACOES = {
    publicacao.ACAO_ARTIGO: "a publicação do artigo foi interrompida; confira no blog se ele saiu. "
                            "O vídeo não foi publicado",
    publicacao.ACAO_HOSPEDAGEM: "a hospedagem do vídeo foi interrompida; nada foi publicado nas redes",
    publicacao.ACAO_BUFFER: MOTIVO_BUFFER_SEM_RESULTADO,
}


# ---------- ação interrompida e publicação parada

def acao_interrompida(data: date, deps, causa: str | None = None) -> Desfecho | None:
    """O processo morreu (ou uma exceção escapou) no meio de algo. Nunca repete: devolve o desfecho incerto.
    Cobre a ação anunciada em `acao_em_curso` e a publicação pedida que ficou sem desfecho."""
    dia = deps.registro.dia(data)
    if not dia:
        return None
    acao = dia["acao_em_curso"]
    if acao:
        log.warning("%s: ação interrompida (%s)", data, acao)
        if dia["estado"] in ESTADOS_FINAIS:
            deps.registro.gravar_dia(data, acao_em_curso=None)
            return None
        # A marca fica até o orquestrador aplicar o desfecho (ver rotina._aplicar_retomada).
        return _desfecho_da_acao(data, acao, dia, deps, causa)
    if dia["estado"] == "REFAZENDO":
        # REFAZENDO sem ação anunciada: morreu entre gravar o estado e anunciar a ação. Fecha agora, não às 13h.
        acao = ACAO_TROCAR if dia["trocando"] else ACAO_REFAZER
        log.warning("%s: versão nova interrompida antes de anunciada (%s)", data, acao)
        return Desfecho(RefeitoReprovado([_com_causa(MOTIVOS_DA_VERSAO_NOVA[acao], causa)]))
    if dia["publicacao_pedida"] and dia["estado"] in ("AGUARDANDO", "APROVADO"):
        log.warning("%s: publicação pedida sem desfecho", data)
        return _publicacao_parada(data, dia, deps, causa)
    return None


def texto_previa_incerta(refazimentos: int, sensivel: bool = False, trocas: int = 0) -> str:
    """Certo para a primeira prévia, para a refeita, para a da pauta trocada (que é reenviada: ver
    _desfecho_da_acao) e para a pauta sensível, que nunca sai sem Aprovar: o horário vem das regras de config."""
    if trocas:
        return " ".join([TEXTO_PREVIA_INCERTA_TROCA,
                         TEXTO_AVISO_SENSIVEL if sensivel else TEXTO_PREVIA_INCERTA_TROCA_REGRA])
    if sensivel:
        sem_resposta = TEXTO_AVISO_SENSIVEL
    else:
        sem_resposta = TEXTO_PREVIA_INCERTA_PRIMEIRA if refazimentos == 0 else TEXTO_PREVIA_INCERTA_REFEITA
    partes = [TEXTO_PREVIA_INCERTA, sem_resposta]
    if refazimentos < config.MAX_REFAZIMENTOS:
        partes.append(TEXTO_PREVIA_INCERTA_AJUSTE)
    return " ".join(partes)


def mensagem_de_publicacao_pendente(data: date, deps) -> str | None:
    """Publicação registrada cuja mensagem à dona não saiu (morte entre os dois): devolve a mensagem."""
    dia = deps.registro.dia(data)
    if (not dia or dia["estado"] not in ("PUBLICADO", ESTADO_ENSAIADO) or dia["mensagem_publicacao_enviada_em"]
            or not json.loads(dia["redes_feitas"] or "{}")):
        return None
    return publicacao.mensagem_do_dia(dia, deps.ensaio)


def _com_causa(motivo: str, causa: str | None) -> str:
    return f"{motivo} ({causa})" if causa else motivo


def _desfecho_da_acao(data: date, acao: str, dia: dict, deps, causa: str | None) -> Desfecho:
    if acao == ACAO_PREVIA:
        trocas = dia["trocas"] or 0
        texto = texto_previa_incerta(dia["refazimentos"] or 0, pauta.marca_do_dia(dia).sensivel, trocas)
        # Depois de uma troca, a pauta em vigor ela pode nunca ter visto: a incerta não vale como entrega, e a
        # máquina reenvia (a prévia pode chegar duas vezes, com os mesmos botões). Sem troca, vale como entregue.
        return Desfecho(None if trocas else PreviaEnviada(), texto, por_email=True)
    if acao == ACAO_PREVIA_ENTREGUE:
        return Desfecho(PreviaEnviada())
    if acao in MOTIVOS_DA_VERSAO_NOVA:
        return Desfecho(RefeitoReprovado([_com_causa(MOTIVOS_DA_VERSAO_NOVA[acao], causa)]))
    if acao == publicacao.ACAO_BUFFER:
        _marcar_talvez_no_ar(data, dia, deps)
    return _falha(data, deps, _com_causa(MOTIVOS_DAS_ACOES[acao], causa))


def _publicacao_parada(data: date, dia: dict, deps, causa: str | None) -> Desfecho:
    feitas = json.loads(dia["redes_feitas"] or "{}")
    if feitas:
        # A mensagem de depois de publicar é a mesma de sempre, montada com o que o registro guardou.
        return Desfecho(PublicacaoOk(), publicacao.mensagem_do_dia(dia, deps.ensaio))
    if dia["publicacao_tentada_em"]:
        _marcar_talvez_no_ar(data, dia, deps)
        return _falha(data, deps, _com_causa(MOTIVO_BUFFER_SEM_RESULTADO, causa))
    motivo = MOTIVO_ANTES_DO_BUFFER
    if _artigo_talvez_no_ar(dia, deps.ensaio):
        motivo += MOTIVO_ARTIGO_TALVEZ_NO_AR
    return _falha(data, deps, _com_causa(motivo, causa))


def _falha(data: date, deps, motivo: str) -> Desfecho:
    deps.registro.gravar_dia(data, detalhe=motivo)
    return Desfecho(PublicacaoFalhou(motivo))


def _marcar_talvez_no_ar(data: date, dia: dict, deps) -> None:
    # A marca só sobe: baixá-la deixaria uma notícia talvez publicada ser escolhida de novo.
    deps.registro.gravar_dia(data, talvez_no_ar=max(dia["talvez_no_ar"] or 0, int(not deps.ensaio)))


# ---------- dias anteriores

def encerrar_dias_vencidos(hoje: date, deps) -> None:
    """Dia anterior sem estado final é encerrado: publicado se o Buffer registrou rede feita, senão sem post."""
    for data in deps.registro.dias_em_aberto(hoje, ESTADOS_FINAIS):
        dia = deps.registro.dia(data)
        feitas = json.loads(dia["redes_feitas"] or "{}")
        if feitas:
            estado, modelo = ((ESTADO_ENSAIADO, TEXTO_DIA_VENCIDO_ENSAIADO) if deps.ensaio
                              else ("PUBLICADO", TEXTO_DIA_VENCIDO_PUBLICADO))
            deps.registro.gravar_dia(data, estado=estado, acao_em_curso=None)
            texto = modelo.format(data=data.isoformat(), redes=", ".join(sorted(feitas)))
        else:
            tentada = bool(dia["publicacao_tentada_em"]) or dia["acao_em_curso"] == publicacao.ACAO_BUFFER
            texto = TEXTO_DIA_VENCIDO.format(data=data.isoformat()) + (TEXTO_DIA_VENCIDO_BUFFER if tentada else "")
            if _artigo_talvez_no_ar(dia, deps.ensaio):
                texto += TEXTO_DIA_VENCIDO_ARTIGO
            if tentada:
                _marcar_talvez_no_ar(data, dia, deps)
            deps.registro.gravar_dia(data, estado="SEM_POST", acao_em_curso=None, detalhe=texto)
        log.warning("%s: dia vencido encerrado", data)
        avisos.avisar(texto, True, deps.telegram, deps.email)


def _artigo_talvez_no_ar(dia: dict, ensaio: bool) -> bool:
    # No ensaio o artigo é rascunho: nunca está no ar. O link do artigo de domingo só é gravado depois
    # que o WordPress o aceitou.
    if ensaio:
        return False
    return dia["acao_em_curso"] == publicacao.ACAO_ARTIGO or bool(dia["tipo"] == "resumo" and dia["artigo_url"])


def avisar_lacunas(hoje: date, deps) -> None:
    """Na partida: dias de calendário sem nenhum registro desde o último dia gravado viram um aviso só,
    uma vez por dia (reinícios no mesmo dia não repetem)."""
    ultimo = deps.registro.ultimo_dia_antes(hoje)
    if ultimo is None or deps.registro.avisado_hoje("lacunas", hoje):
        return
    faltando = [ultimo + timedelta(days=n) for n in range(1, (hoje - ultimo).days)]
    if faltando:
        datas = ", ".join(d.isoformat() for d in faltando)
        log.warning("dias sem registro: %d", len(faltando))
        deps.registro.marcar_avisado("lacunas", hoje)
        avisos.avisar(TEXTO_LACUNAS.format(datas=datas), True, deps.telegram, deps.email)


# ---------- fechamentos por horário (regras do orquestrador, não da aprovação)

def fechar_inicio_tarde(data: date, deps) -> None:
    _fechar(data, deps, TEXTO_INICIO_TARDE, tipo=config.tipo_do_dia(data))


def _aberto_no_corte(data: date, agora: datetime, deps) -> dict | None:
    dia = deps.registro.dia(data)
    if (not dia or agora.astimezone(config.FUSO).time() < config.HORA_CORTE_PUBLICACAO
            or dia["estado"] not in ESTADOS_ABERTOS_NO_CORTE or dia["publicacao_pedida"]):
        return None
    return dia


def fechar_se_voltou_depois_do_corte(data: date, agora: datetime, deps) -> None:
    """Rotina fora do ar no corte: o processo que nasce depois dele não publica o dia, nem com leitura fresca.
    Roda antes do Relogio; a máquina, sozinha, publicaria."""
    corte = datetime.combine(data, config.HORA_CORTE_PUBLICACAO, config.FUSO)
    dia = _aberto_no_corte(data, agora, deps)
    if deps.iniciado_em is not None and deps.iniciado_em >= corte and dia:
        _fechar_no_corte(data, dia, deps, TEXTO_VOLTOU_DEPOIS_DO_CORTE)


def fechar_no_corte(data: date, agora: datetime, deps) -> None:
    """Depois do Relogio: o que a máquina deixou aberto no corte é porque o Relogio não pôde ser entregue
    (Telegram ilegível). Fecha sem post, com a causa no aviso."""
    dia = _aberto_no_corte(data, agora, deps)
    if dia is None:
        return
    texto = TEXTO_SEM_LEITURA if dia["estado"] in ("AGUARDANDO", "APROVADO") else TEXTO_PREPARANDO_NO_CORTE
    _fechar_no_corte(data, dia, deps, texto)


def _fechar_no_corte(data: date, dia: dict, deps, causa: str) -> None:
    """Pauta sensível que chega ao corte sem Aprovar fecha como a máquina fecharia (SEM_APROVACAO), com a causa
    técnica junto; aprovada, ou em dia comum, o dia ficou sem post pela causa técnica só."""
    if dia["estado"] == "AGUARDANDO" and pauta.marca_do_dia(dia).sensivel:
        _fechar(data, deps, f"{TEXTO_SEM_APROVACAO} {causa}", estado="SEM_APROVACAO")
        deps.registro.recusar_dia(data, RECUSA_SEM_APROVACAO)
    else:
        _fechar(data, deps, causa)


def _fechar(data: date, deps, texto: str, estado: str = "SEM_POST", **campos) -> None:
    deps.registro.gravar_dia(data, estado=estado, detalhe=texto, **campos)
    log.warning("%s: dia fechado sem post (%s)", data, texto)
    avisos.avisar(texto, True, deps.telegram, deps.email)
