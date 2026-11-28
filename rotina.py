"""Orquestra o dia: traduz relógio, Telegram e resultados em eventos de aprovacao.proximo e executa as ações.
Consome aprovacao, preparo, publicacao, retomada, telegram, avisos e o registro; efeito externo só pelas deps.
Expõe Deps, RotinaJaRodando, passo, pausa_do_laco, servir, travar_instancia e despausar.
A linha de comando (`python -m rotina ...`) e a montagem das deps reais ficam em cli.py.
"""
import fcntl
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, get_args

import aprovacao
import avisos
import config
import preparo
import montagem
import pauta
import publicacao
import retomada
import telegram as telegram_mod
from aprovacao import (Avisar, EnviarPrevia, EnvioFalhou, EscolherOutraPauta, Pausar, PreparoFalhou, PreparoOk,
                       PreviaEnviada, PublicacaoFalhou, PublicacaoOk, Publicar, Refazer, Relogio,
                       Aprovar, Situacao, Texto, TrocarPauta, Vetar)
from artigo_do_blog import artigo_completo
from modelos import Resumo, causa_da_falha, descrever_erro
from registro import RECUSA_SEM_APROVACAO, RECUSA_VETADO, Registro

log = logging.getLogger("rotina")

RAIZ = config.RAIZ
ARQUIVO_TERMOS = RAIZ / "termos-proibidos.txt"
NOME_TRAVA = "rotina.lock"

PAUSA_DO_LACO_S = 5
# getUpdates segura a conexão por ~25 s; voltar vazio em menos de 1 s, duas vezes, é falha de rede.
LIMITE_LEITURA_RAPIDA_S = 1.0
LEITURAS_VAZIAS_PARA_ESPERAR = 2
# getUpdates entrega no máximo 100 por vez; depois de uma parada a fila pode ser maior. Limita o passo.
MAX_LEITURAS_POR_PASSO = 20
ESPERA_APOS_FALHA_DE_REDE_S = 60
# Um preparo interrompido (contêiner caiu no meio) é refeito uma vez; na segunda, o dia fica sem post.
MAX_PREPAROS = 2

# Só estes estados recebem eventos; dia encerrado não volta à máquina (a conferência assíncrona é à parte).
ESTADOS_EM_CURSO = frozenset(get_args(aprovacao.Estado)) - set(retomada.ESTADOS_FINAIS)

TEXTO_PREVIA_VENCIDA = "Esta prévia já venceu."
TEXTO_DIA_ENCERRADO = "O dia de hoje já foi encerrado."
TEXTO_PREVIA_SUBSTITUIDA = "Esta prévia foi substituída. Aguarde a nova."
TEXTO_SEM_TROCA_NO_RESUMO = "O resumo da semana não tem outra pauta para trocar."
TEXTO_SEM_PREVIA_ABERTA = "Não há prévia aberta para ajustar."
TEXTO_ARTIGO_NAO_ENVIADO = ("O vídeo de domingo chegou, mas não consegui mandar o texto do artigo na prévia. "
                            f"Sem resposta, artigo e vídeo saem às {config.hora_em_texto(config.HORA_PUBLICACAO)}.")
TEXTO_ARTIGO_NAO_ENVIADO_SENSIVEL = ("O vídeo de domingo chegou, mas não consegui mandar o texto do artigo na "
                                     f"prévia. {aprovacao.TEXTO_AVISO_SENSIVEL}")
TEXTO_PAUSADA_DESDE = "A rotina está pausada desde {desde}. Para voltar: `python -m rotina despausar`."
TEXTO_PAUSADA_SEM_DATA = "A rotina está pausada. Para voltar: `python -m rotina despausar`."
TEXTO_ERRO_NO_LACO = "A rotina encontrou um erro inesperado e segue tentando. Vale olhar o log do contêiner."
MOTIVO_PREPARO_INTERROMPIDO = "o preparo do vídeo foi interrompido duas vezes"
MOTIVO_PREPARO_TARDE = "o preparo foi interrompido e já não há tempo de refazer"
_LIMITE_TEXTO = config.hora_em_texto(config.HORA_LIMITE_PREPARO)
TEXTO_PREPARO_VAI_REPETIR = ("O preparo do vídeo de hoje falhou ({causa}). Vou tentar de novo em "
                             f"{config.MINUTOS_ENTRE_PREPAROS} minutos (no máximo {config.MAX_TENTATIVAS_DE_PREPARO} "
                             f"tentativas no dia, até as {_LIMITE_TEXTO}).")
MOTIVO_PREPARO_DESISTIU = "{causa} em {tentativas} tentativas"


class RotinaJaRodando(Exception):
    """Outro processo já serve a rotina com a mesma pasta de dados."""


@dataclass
class Deps:
    registro: Registro
    cliente_modelo: object
    telegram: object | None
    email: object | None
    buffer: object | None
    artigo: object | None
    hospedagem: object | None
    baixar: Callable[[str], bytes]
    video: object
    pasta_dados: Path
    ensaio: bool
    chat_id: int
    categoria_resumo: int
    # Fala da ElevenLabs; None sem chave. Com audio_ligado e sem narrador o dia sai só com a trilha.
    narrador: object | None = None
    audio_ligado: bool = False
    arquivo_termos: Path = ARQUIVO_TERMOS
    relogio: Callable[[], datetime] = lambda: datetime.now(config.FUSO)
    dormir: Callable[[float], None] = time.sleep
    cronometro: Callable[[], float] = time.monotonic
    # Leituras do Telegram seguidas que falharam ou voltaram vazias rápido demais; alonga a pausa do laço.
    vazios_rapidos: int = field(default=0)
    # Primeiro passo deste processo: distingue "voltou depois do corte" de "não conseguiu ler".
    iniciado_em: datetime | None = None
    # Um refazimento rodou neste passo: o resto do passo fica para o próximo, que lê o Telegram antes.
    refez_no_passo: bool = False


# ---------- Situacao <-> registro

def _data_hora(texto: str | None) -> datetime | None:
    # Gravado com isoformat() de um datetime com fuso: volta com o mesmo fuso.
    return datetime.fromisoformat(texto) if texto else None


def _situacao(dia: dict) -> Situacao:
    return Situacao(
        estado=dia["estado"], refazimentos=dia["refazimentos"] or 0,
        previa_enviada=bool(dia["previa_enviada"]),
        ultima_tentativa_envio=_data_hora(dia["ultima_tentativa_envio"]),
        publicacao_pedida=bool(dia["publicacao_pedida"]),
        alguma_previa_enviada=bool(dia["alguma_previa_enviada"]),
        falha_de_envio_avisada=bool(dia["falha_de_envio_avisada"]),
        publicar_a_partir_de=_data_hora(dia["publicar_a_partir_de"]),
        sensivel=pauta.marca_do_dia(dia).sensivel, lembretes_dados=dia["lembretes_dados"] or 0,
        versao_entregue_em=_data_hora(dia["versao_entregue_em"]),
        trocas=dia["trocas"] or 0, trocando=bool(dia["trocando"]),
    )


def _gravar_situacao(registro: Registro, data: date, situacao: Situacao) -> None:
    campos = {nome: valor.isoformat() if isinstance(valor, datetime) else valor
              for nome, valor in asdict(situacao).items()}
    registro.gravar_dia(data, **campos)


def _tratar(data: date, evento, agora: datetime, deps: Deps) -> None:
    """Alimenta a máquina, grava a nova situação ANTES de executar as ações, e executa."""
    dia = deps.registro.dia(data)
    if dia is None or dia["estado"] not in ESTADOS_EM_CURSO:
        return
    situacao = _situacao(dia)
    sem_envio = deps.registro.dias_seguidos_sem_envio(data - timedelta(days=1))
    nova, acoes = aprovacao.proximo(situacao, evento, agora, sem_envio)
    if nova != situacao:
        _gravar_situacao(deps.registro, data, nova)
        _registrar_recusa(data, situacao, nova, evento, deps)
    if EscolherOutraPauta() in acoes:
        # Anunciada já, com o estado: a confirmação que sai antes dela é rede (até 35 s), e um reinício ali sem o
        # anúncio deixaria o dia em REFAZENDO sem ninguém fazendo nada.
        deps.registro.gravar_dia(data, acao_em_curso=retomada.ACAO_TROCAR)
    for acao in acoes:
        log.info("%s: %s", data, type(acao).__name__)
        _EXECUTORES[type(acao)](acao, data, agora, deps)


def _registrar_recusa(data: date, antes: Situacao, depois: Situacao, evento, deps: Deps) -> None:
    """Vetado, trocado ou sem aprovação: a notícia não volta na coleta dos próximos dias, e o artigo perene vetado
    ou trocado nunca. A troca é gravada antes do preparo da pauta nova, que assim já não a escolhe; a recusada no
    corte também conta, porque ela a descartou."""
    if depois.estado == "SEM_APROVACAO" and antes.estado != "SEM_APROVACAO":
        deps.registro.recusar_dia(data, RECUSA_SEM_APROVACAO)
    elif isinstance(evento, Vetar) and depois.estado == "SEM_POST" and antes.estado != "SEM_POST":
        # A recusa é da pauta que a prévia vetada mostrava: a nova, de uma troca, ela pode nem ter visto.
        deps.registro.recusar_dia(data, RECUSA_VETADO, evento.versao)
    elif isinstance(evento, TrocarPauta) and depois.estado != antes.estado:
        # Só a troca aceita (REFAZENDO) ou a do corte (SEM_POST) mudam o estado; a do limite não.
        deps.registro.registrar_troca(data, aprovacao.versao(antes))


# ---------- executores das ações

def _avisar(acao: Avisar, data: date, agora: datetime, deps: Deps) -> None:
    avisos.avisar(acao.texto, acao.por_email, deps.telegram, deps.email)


def _pausar(acao: Pausar, data: date, agora: datetime, deps: Deps) -> None:
    deps.registro.gravar_pausa(True, desde=data)
    # Hoje ela já recebeu o aviso da pausa; a mensagem diária começa amanhã.
    deps.registro.marcar_avisado("pausada", data)


def _enviar_previa(acao: EnviarPrevia, data: date, agora: datetime, deps: Deps) -> None:
    dia = deps.registro.dia(data)
    peca = preparo.peca_de_json(dia["roteiro"])
    deps.registro.gravar_dia(data, acao_em_curso=retomada.ACAO_PREVIA,
                             previa_tentada_em=dia["previa_tentada_em"] or agora.isoformat())
    try:
        texto = preparo.texto_da_previa(peca, dia["artigo_url"], dia["audio_motivo"], pauta.marca_do_dia(dia).motivo,
                                        dia["motivo_reserva"])
        resultado = deps.telegram.enviar_previa(data, Path(dia["video"]), texto,
                                                video_ja_enviado=bool(dia["video_enviado"]),
                                                versao=_versao_atual(dia), trocar_pauta=not isinstance(peca, Resumo))
    except Exception as erro:
        log.warning("%s: prévia falhou: %s", data, descrever_erro(erro))
        resultado = telegram_mod.ResultadoEnvio(ok=False, video_enviado=bool(dia["video_enviado"]))
    deps.registro.gravar_dia(data, video_enviado=int(resultado.video_enviado))
    if resultado.incerto:
        deps.registro.gravar_dia(data, previa_talvez_entregue=1)
    if not resultado.ok:
        deps.registro.gravar_dia(data, acao_em_curso=None)
        _tratar(data, EnvioFalhou(), agora, deps)
        return
    # A marca só sai depois de a entrega estar registrada: morrer no meio não perde uma entrega confirmada,
    # e a retomada a conclui sem o aviso de prévia incerta.
    deps.registro.gravar_dia(data, acao_em_curso=retomada.ACAO_PREVIA_ENTREGUE)
    _previa_entregue(data, agora, deps)
    deps.registro.gravar_dia(data, acao_em_curso=None)
    if isinstance(peca, Resumo) and not deps.telegram.enviar_texto(artigo_completo(peca)):
        aviso = TEXTO_ARTIGO_NAO_ENVIADO_SENSIVEL if pauta.marca_do_dia(dia).sensivel else TEXTO_ARTIGO_NAO_ENVIADO
        avisos.avisar(aviso, True, deps.telegram, deps.email)


def _previa_entregue(data: date, agora: datetime, deps: Deps) -> None:
    # O momento real da entrega, não o início do passo: o preparo no mesmo passo leva minutos, e um texto
    # escrito antes da entrega não pode virar ajuste de uma prévia que ela ainda não viu.
    # A espera de 15 minutos também conta daqui: o envio (espera longa e upload) leva minutos.
    entregue = deps.relogio()
    if not deps.registro.dia(data)["previa_enviada_em"]:
        deps.registro.gravar_dia(data, previa_enviada_em=entregue.isoformat())
    _tratar(data, PreviaEnviada(), entregue, deps)


def _versao_atual(dia: dict) -> int:
    return aprovacao.versao(_situacao(dia))


def _refazer(acao: Refazer, data: date, agora: datetime, deps: Deps) -> None:
    _versao_nova(data, retomada.ACAO_REFAZER, lambda: montagem.novo_video(data, acao.ajuste, deps), deps)


def _escolher_outra_pauta(acao: EscolherOutraPauta, data: date, agora: datetime, deps: Deps) -> None:
    _versao_nova(data, retomada.ACAO_TROCAR, lambda: montagem.nova_pauta(data, deps), deps)


def _versao_nova(data: date, acao_em_curso: str, gerar: Callable[[], object], deps: Deps) -> None:
    """Refazimento e troca de pauta: anunciados antes (um reinício no meio fecha o dia, nunca repete) e entregues
    à máquina com a hora real."""
    deps.registro.gravar_dia(data, acao_em_curso=acao_em_curso)
    with montagem.contando_tokens(data, deps):
        evento = gerar()
    deps.registro.gravar_dia(data, acao_em_curso=None)
    # O refazimento leva minutos: a máquina recebe a hora real. O Relogio vem antes do resultado porque
    # o tempo passou com o dia em REFAZENDO; se o corte passou, é a máquina que encerra o dia.
    depois = deps.relogio()
    _tratar(data, Relogio(), depois, deps)
    _tratar(data, evento, depois, deps)
    # O passo termina aqui; o próximo lê o Telegram antes de qualquer outra coisa.
    deps.refez_no_passo = True


def _publicar(acao: Publicar, data: date, agora: datetime, deps: Deps) -> None:
    try:
        desfecho = publicacao.publicar(data, agora, deps)
    except Exception as erro:
        # Publicar já foi pedido: sem desfecho a máquina ficaria muda o resto do dia.
        causa = type(erro).__name__
        log.error("%s: publicação falhou: %s", data, descrever_erro(erro))
        desfecho = (retomada.acao_interrompida(data, deps, causa)
                    or publicacao.Desfecho(PublicacaoFalhou(f"erro inesperado ({causa})")))
        _aplicar_retomada(data, desfecho, agora, deps)
        return
    _aplicar(data, desfecho, agora, deps)


def _aplicar_retomada(data: date, desfecho: publicacao.Desfecho, agora: datetime, deps: Deps) -> None:
    """A marca da ação interrompida só sai depois de o desfecho estar aplicado: morrer aqui repete o desfecho,
    nunca a ação."""
    _aplicar(data, desfecho, agora, deps)
    deps.registro.gravar_dia(data, acao_em_curso=None)


def _aplicar(data: date, desfecho: publicacao.Desfecho, agora: datetime, deps: Deps) -> None:
    evento = desfecho.evento
    if isinstance(evento, PreviaEnviada):
        _previa_entregue(data, agora, deps)
    elif isinstance(evento, PublicacaoOk):
        deps.registro.gravar_dia(data, publicado_em=agora.isoformat())
        if deps.ensaio:
            # No ensaio nada foi ao ar: o dia vai direto a ENSAIADO, sem passar por PUBLICADO,
            # para nunca contar como notícia usada nem entrar no resumo.
            deps.registro.gravar_dia(data, estado=retomada.ESTADO_ENSAIADO)
        else:
            _tratar(data, evento, agora, deps)
        _enviar_mensagem_de_publicacao(data, desfecho.aviso, deps)
        return
    elif evento is not None:
        _tratar(data, evento, agora, deps)
    if desfecho.aviso:
        avisos.avisar(desfecho.aviso, desfecho.por_email, deps.telegram, deps.email)


def _enviar_mensagem_de_publicacao(data: date, texto: str, deps: Deps) -> None:
    """Gravada logo depois de sair: um reinício antes disso a reenvia uma vez, nunca a perde."""
    avisos.avisar(texto, False, deps.telegram, deps.email)
    deps.registro.gravar_dia(data, mensagem_publicacao_enviada_em=deps.relogio().isoformat())


_EXECUTORES = {
    Avisar: _avisar,
    Pausar: _pausar,
    EnviarPrevia: _enviar_previa,
    Refazer: _refazer,
    EscolherOutraPauta: _escolher_outra_pauta,
    Publicar: _publicar,
}


# ---------- preparo do dia

def _preparar_e_tratar(data: date, agora: datetime, deps: Deps) -> None:
    deps.registro.gravar_dia(data, preparo_retentar_em=None)
    try:
        montagem.preparar(data, deps, agora)
        evento = PreparoOk()
        # A falha de uma tentativa anterior não é mais o estado do dia.
        deps.registro.gravar_dia(data, detalhe=None)
    except preparo.DiaSemConteudo as erro:
        evento = PreparoFalhou(erro.motivos)
    except Exception as erro:
        log.warning("%s: preparo falhou: %s", data, descrever_erro(erro))
        evento = _repetir_ou_desistir(data, deps.relogio(), causa_da_falha(erro), deps)
        if evento is None:
            return
    if isinstance(evento, PreparoFalhou):
        deps.registro.gravar_dia(data, detalhe="; ".join(evento.motivos))
    # Com a hora do início do passo: pronta antes das 8h por ela, a prévia sai no passo seguinte, segundos depois.
    _tratar(data, evento, agora, deps)


def _repetir_ou_desistir(data: date, agora: datetime, causa: str, deps: Deps) -> PreparoFalhou | None:
    """Erro (rede, API do modelo, Chrome que tropeçou) pode passar sozinho; repetir custa pouco porque o roteiro já
    aprovado é reaproveitado: o dia fica em PREPARANDO e tenta de novo depois do
    intervalo, até MAX_TENTATIVAS_DE_PREPARO e enquanto der antes do limite. As falhas contam no registro, para o
    teto sobreviver a reinício. Só a primeira falha avisa; a desistência é o aviso da máquina."""
    falhas = (deps.registro.dia(data)["falhas_de_preparo"] or 0) + 1
    proxima = agora + timedelta(minutes=config.MINUTOS_ENTRE_PREPAROS)
    deps.registro.gravar_dia(data, falhas_de_preparo=falhas, detalhe=causa)
    if falhas >= config.MAX_TENTATIVAS_DE_PREPARO or _hora(proxima) >= config.HORA_LIMITE_PREPARO:
        return PreparoFalhou([MOTIVO_PREPARO_DESISTIU.format(causa=causa, tentativas=falhas)])
    deps.registro.gravar_dia(data, preparo_retentar_em=proxima.isoformat())
    if falhas == 1:
        avisos.avisar(TEXTO_PREPARO_VAI_REPETIR.format(causa=causa), False, deps.telegram, deps.email)
    return None


# ---------- uma volta do laço

def _lembrar_pausa(hoje: date, agora: datetime, deps: Deps) -> None:
    """Pausada, a rotina não fica muda: uma mensagem por dia, na hora da prévia. Marcada antes de sair, como o aviso
    de lacunas: um reinício não a repete."""
    if (not deps.registro.pausada() or _hora(agora) < config.HORA_PREVIA
            or deps.registro.avisado_hoje("pausada", hoje)):
        return
    deps.registro.marcar_avisado("pausada", hoje)
    desde = deps.registro.pausada_desde()
    texto = TEXTO_PAUSADA_DESDE.format(desde=desde.strftime("%d/%m")) if desde else TEXTO_PAUSADA_SEM_DATA
    avisos.avisar(texto, False, deps.telegram, deps.email)


def _hora(agora: datetime):
    return agora.astimezone(config.FUSO).time()


def _iniciar_dia(data: date, agora: datetime, deps: Deps) -> None:
    dia = deps.registro.dia(data)
    hora = _hora(agora)
    if hora < config.HORA_INICIO_PREPARO:
        return
    if dia is None:
        if deps.registro.pausada():
            log.info("%s: rotina pausada", data)
            deps.registro.gravar_dia(data, estado="PAUSADA", tipo=config.tipo_do_dia(data))
        elif hora >= config.HORA_LIMITE_PREPARO:
            retomada.fechar_inicio_tarde(data, deps)
        else:
            _preparar_e_tratar(data, agora, deps)
    elif dia["estado"] == "PREPARANDO" and hora < config.HORA_PUBLICACAO:
        _retomar_preparo(data, agora, dia, deps)


def _retomar_preparo(data: date, agora: datetime, dia: dict, deps: Deps) -> None:
    """O preparo normal termina no mesmo passo; aqui chegam o que espera nova tentativa depois de um erro e o que
    foi interrompido (o processo morreu no meio). Cada preparo soma uma versão e cada erro uma falha: a diferença
    são as interrupções."""
    retentar = _data_hora(dia["preparo_retentar_em"])
    if retentar is not None and agora < retentar:
        return
    motivo = None
    if retentar is None and (dia["versao"] or 0) - (dia["falhas_de_preparo"] or 0) >= MAX_PREPAROS:
        motivo = MOTIVO_PREPARO_INTERROMPIDO
    elif _hora(agora) >= config.HORA_LIMITE_PREPARO:
        motivo = MOTIVO_PREPARO_TARDE
    if motivo is None:
        _preparar_e_tratar(data, agora, deps)
        return
    deps.registro.gravar_dia(data, detalhe=motivo)
    _tratar(data, PreparoFalhou([motivo]), agora, deps)


def _ler_telegram(data: date, agora: datetime, deps: Deps) -> bool:
    """Lê até esvaziar a fila e devolve se ela foi lida inteira com sucesso. Uma falha devolve lista vazia,
    e um lote cheio pode esconder um veto mais adiante: em nenhum dos dois casos dá para publicar."""
    for _ in range(MAX_LEITURAS_POR_PASSO):
        lote = _ler_um_lote(data, agora, deps)
        if deps.refez_no_passo:
            return False
        if not lote.ok or lote.completo:
            return lote.ok
    return False


def _ler_um_lote(data: date, agora: datetime, deps: Deps):
    inicio = deps.cronometro()
    lote = deps.telegram.atualizacoes(deps.registro.cursor_telegram())
    rapida = not lote.atualizacoes and deps.cronometro() - inicio < LIMITE_LEITURA_RAPIDA_S
    deps.vazios_rapidos = deps.vazios_rapidos + 1 if (rapida or not lote.ok) else 0
    for atualizacao in lote.atualizacoes:
        _tratar_atualizacao(data, atualizacao, agora, deps)
        # Cursor a cada atualização: um reinício no meio do lote não repete o que já foi tratado.
        deps.registro.gravar_cursor_telegram(atualizacao["update_id"] + 1)
        if deps.refez_no_passo:
            break  # o resto da fila fica para o próximo passo, com o relógio atualizado
    return lote


def _tratar_atualizacao(data: date, atualizacao: dict, agora: datetime, deps: Deps) -> None:
    # O toque é avaliado em `agora`, o início do passo: o callback_query da Bot API não traz a hora do toque (o
    # `date` que vem é o da mensagem da prévia). Consequência: um Aprovar tocado até cerca de meio minuto depois
    # das 13h, lido num passo que começou antes, pode ser aceito (a espera longa do getUpdates é de 25 s).
    evento = telegram_mod.traduzir(atualizacao, deps.chat_id, data)
    dia = deps.registro.dia(data)
    recusa = _recusa_do_toque(evento, dia)
    toque = telegram_mod.id_do_toque(atualizacao)
    if toque:
        # Todo toque é respondido, senão o botão fica girando e ela toca de novo.
        deps.telegram.responder_toque(toque, recusa or "")
    if recusa:
        return
    if isinstance(evento, Texto) and not _ajuste_da_previa_aberta(atualizacao, dia):
        avisos.avisar(TEXTO_SEM_PREVIA_ABERTA, False, deps.telegram, deps.email)
        return
    log.info("%s: resposta recebida (%s)", data, type(evento).__name__)
    _tratar(data, evento, agora, deps)


def _recusa_do_toque(evento, dia: dict | None) -> str | None:
    """Por que a resposta não chega à máquina (o texto vai no toque), ou None. Aprovar ou Trocar pauta de uma prévia
    que não é a em vigor (ou sem versão) não vale: a dona não viu a nova. Vetar de qualquer versão vale: é o lado
    seguro. O resumo de domingo não leva o botão de troca; um toque nele (botão forjado) é recusado."""
    if evento is None:
        return TEXTO_PREVIA_VENCIDA
    if dia is None:
        return None
    if dia["estado"] in retomada.ESTADOS_FINAIS:
        return TEXTO_DIA_ENCERRADO
    if isinstance(evento, (Aprovar, TrocarPauta)) and evento.versao != _versao_atual(dia):
        return TEXTO_PREVIA_SUBSTITUIDA
    if isinstance(evento, TrocarPauta) and dia["tipo"] == "resumo":
        return TEXTO_SEM_TROCA_NO_RESUMO
    return None


def _ajuste_da_previa_aberta(atualizacao: dict, dia: dict | None) -> bool:
    """Texto só é pedido de ajuste se foi escrito depois da primeira prévia de hoje."""
    escrita = telegram_mod.momento_da_mensagem(atualizacao)
    enviada = dia["previa_enviada_em"] if dia else None
    return bool(escrita and enviada) and escrita >= datetime.fromisoformat(enviada)


def _relogio_liberado(data: date, agora: datetime, leitura_ok: bool, deps: Deps) -> bool:
    """Da hora de publicar em diante, só com a fila do Telegram lida inteira: um veto pode estar nela.
    Sem prévia confirmada nem envio incerto hoje não há botão vivo para vetar, e o spec publica assim."""
    if _hora(agora) < config.HORA_PUBLICACAO or leitura_ok:
        return True
    dia = deps.registro.dia(data)
    return dia is None or not (dia["alguma_previa_enviada"] or dia["previa_talvez_entregue"])


def _retomar_e_iniciar(hoje: date, agora: datetime, partida: bool, deps: Deps) -> None:
    retomada.encerrar_dias_vencidos(hoje, deps)
    if partida:
        retomada.avisar_lacunas(hoje, deps)
    desfecho = retomada.acao_interrompida(hoje, deps)
    if desfecho:
        _aplicar_retomada(hoje, desfecho, agora, deps)
    mensagem = retomada.mensagem_de_publicacao_pendente(hoje, deps)
    if mensagem:
        _enviar_mensagem_de_publicacao(hoje, mensagem, deps)
    _iniciar_dia(hoje, agora, deps)
    _lembrar_pausa(hoje, agora, deps)
    retomada.fechar_se_voltou_depois_do_corte(hoje, agora, deps)


def _ler_e_entregar_o_relogio(hoje: date, agora: datetime, deps: Deps) -> None:
    leitura_ok = _ler_telegram(hoje, agora, deps)
    if not deps.refez_no_passo and _relogio_liberado(hoje, agora, leitura_ok, deps):
        _tratar(hoje, Relogio(), agora, deps)


def passo(agora: datetime, deps: Deps) -> None:
    hoje = agora.astimezone(config.FUSO).date()
    partida = deps.iniciado_em is None
    if partida:
        deps.iniciado_em = agora
    deps.refez_no_passo = False
    try:
        _retomar_e_iniciar(hoje, agora, partida, deps)
        _ler_e_entregar_o_relogio(hoje, agora, deps)
    finally:
        # Depois do Relogio (a máquina decide o corte primeiro), e mesmo se a retomada ou a leitura quebrarem:
        # um erro que se repete a cada passo não pode segurar o dia aberto depois do corte.
        if not deps.refez_no_passo:
            retomada.fechar_no_corte(hoje, agora, deps)
    if deps.refez_no_passo:
        return
    aviso = publicacao.conferir_publicacao(hoje, agora, deps)
    if aviso:
        avisos.avisar(aviso, False, deps.telegram, deps.email)


def pausa_do_laco(deps: Deps) -> float:
    if deps.vazios_rapidos >= LEITURAS_VAZIAS_PARA_ESPERAR:
        return ESPERA_APOS_FALHA_DE_REDE_S
    return PAUSA_DO_LACO_S


def travar_instancia(pasta: Path):
    """Trava exclusiva em `pasta`: dois processos no mesmo registro publicariam em dobro.
    Devolve o arquivo aberto; a trava dura enquanto ele estiver aberto."""
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = open(pasta / NOME_TRAVA, "w")
    try:
        fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        arquivo.close()
        raise RotinaJaRodando(f"Outro processo já está servindo a rotina com a pasta {pasta}.") from None
    return arquivo


def servir(deps: Deps) -> None:
    with travar_instancia(deps.pasta_dados):
        log.info("rotina no ar (ensaio=%s)", deps.ensaio)
        while True:
            try:
                passo(deps.relogio(), deps)
            except Exception as erro:
                log.error("passo falhou: %s", descrever_erro(erro))
                _avisar_erro_do_laco(deps)
            deps.dormir(pausa_do_laco(deps))


def _avisar_erro_do_laco(deps: Deps) -> None:
    """Um e-mail por dia no máximo: o erro pode se repetir a cada volta."""
    hoje = deps.relogio().astimezone(config.FUSO).date()
    try:
        if deps.registro.avisado_hoje("erro_no_laco", hoje):
            return
        deps.registro.marcar_avisado("erro_no_laco", hoje)
        avisos.avisar(TEXTO_ERRO_NO_LACO, True, deps.telegram, deps.email)
    except Exception as erro:  # o próprio registro pode ser a parte quebrada
        log.error("aviso de erro do laço falhou: %s", descrever_erro(erro))


# ---------- despausa

def despausar(registro: Registro) -> None:
    registro.gravar_pausa(False)
    log.info("rotina despausada")


if __name__ == "__main__":
    # `python -m rotina` continua funcionando; a linha de comando mora em cli.py.
    import cli

    cli.main()
