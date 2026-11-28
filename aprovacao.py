"""Máquina de estados da aprovação: decide, de uma situação e um evento, a próxima situação e as ações.
Consome só config.py (horários, espera, corte e limites); sem relógio, rede nem banco: a hora chega em `agora`.
Expõe Estado, os eventos, as ações, Situacao, os textos à dona, versao() e proximo(). É a única dona das regras de
resposta, refazimento, troca de pauta, espera, corte e pauta sensível (só publica com Aprovar); o orquestrador só
fecha o dia que não pode rodar.
"""
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Callable, Literal

import config

# SEM_APROVACAO: pauta sensível sem "Aprovar" até o corte. Separado de SEM_POST (veto, falha) para o registro
# dizer por que o dia ficou sem post.
Estado = Literal["PREPARANDO", "AGUARDANDO", "APROVADO", "REFAZENDO", "PUBLICADO", "SEM_POST", "PAUSADA",
                 "SEM_APROVACAO"]


_HORA_PUBLICACAO_TEXTO = config.hora_em_texto(config.HORA_PUBLICACAO)
_HORA_CORTE_TEXTO = config.hora_em_texto(config.HORA_CORTE_PUBLICACAO)
_ESPERA_APOS_REFAZER = timedelta(minutes=config.MINUTOS_DE_ESPERA_APOS_REFAZER)
# Fim da janela do corte: daqui em diante nenhum Publicar sai, por nenhuma regra.
FIM_DA_JANELA_DO_CORTE = (datetime.combine(date.min, config.HORA_CORTE_PUBLICACAO)
                          + timedelta(minutes=config.MINUTOS_DE_TOLERANCIA_DO_CORTE)).time()

# Textos dirigidos à dona do projeto; ficam aqui para ter um lugar só por mensagem.
TEXTO_APROVADO = f"Aprovado. Publica às {_HORA_PUBLICACAO_TEXTO}."
TEXTO_APROVADO_NA_HORA = "Aprovado. Publicando agora."
TEXTO_VETADO = "Vetado. Hoje não sai post."
TEXTO_AJUSTE_RECEBIDO = "Pedido de ajuste recebido. Refazendo o vídeo."
TEXTO_AJUSTE_RECUSADO_LIMITE = "Já refiz o vídeo duas vezes hoje. Vale a última versão que você recebeu."
TEXTO_TROCA_RECEBIDA = "Trocando a pauta. Mando a nova prévia em alguns minutos."
TEXTO_TROCA_RECUSADA_LIMITE = "Já troquei a pauta duas vezes hoje. Vale a última prévia que você recebeu."
TEXTO_TROCA_NO_CORTE = (
    f"Passou das {_HORA_CORTE_TEXTO}: não há tempo de trocar a pauta, e não publico a que você recusou. "
    "Hoje não sai post."
)
TEXTO_TROCA_FALHOU = "Não consegui trocar a pauta. Hoje não sai post. Motivos: {motivos}."
TEXTO_TROCANDO = "Estou trocando a pauta. Seu novo pedido NÃO foi registrado: espere a nova prévia."
TEXTO_TROCA_NAO_TERMINOU = f"A troca de pauta não terminou até as {_HORA_CORTE_TEXTO}. Hoje não sai post."
TEXTO_TROCA_SEM_TEMPO_DE_ESPERA = (
    f"A prévia da pauta nova chegou tarde: os {config.MINUTOS_DE_ESPERA_APOS_REFAZER} minutos para você responder "
    f"passavam das {_HORA_CORTE_TEXTO}, e ela não foi aprovada a tempo. Não publico uma pauta sem esse tempo. "
    "Hoje não sai post."
)
TEXTO_PAUTA_NOVA_NAO_CHEGOU = (
    f"A prévia da pauta nova não chegou até as {_HORA_CORTE_TEXTO}. Não publico uma pauta que você não viu. "
    "Hoje não sai post."
)
TEXTO_AJUSTE_NO_CORTE = (
    f"Passou das {_HORA_CORTE_TEXTO}: não há tempo de refazer, e não publico uma versão contestada. "
    "Hoje não sai post."
)
TEXTO_SEM_PREVIA = "Ainda não existe prévia para responder. Aguarde o envio."
TEXTO_JA_PUBLICANDO = "O vídeo já está sendo publicado. Não dá mais para mudar."
TEXTO_REFAZENDO = (
    "O vídeo está sendo refeito. Seu novo pedido NÃO foi registrado: espere a nova prévia."
)
TEXTO_PREPARANDO_NO_CORTE = (
    f"O vídeo não ficou pronto até as {_HORA_CORTE_TEXTO}. Hoje não sai post."
)
TEXTO_PREVIA_REFEITA_NAO_CHEGOU = (
    f"A prévia refeita não chegou até as {_HORA_CORTE_TEXTO}. "
    "Publicando a versão refeita do vídeo mesmo assim."
)
TEXTO_REFEITO_REPROVADO = "Não consegui refazer o vídeo. Hoje não sai post. Motivos: {motivos}."
TEXTO_PASSOU_DA_JANELA = (
    f"Passou das {config.hora_em_texto(FIM_DA_JANELA_DO_CORTE)} e o vídeo não saiu a tempo. Hoje não sai post."
)
TEXTO_REFAZENDO_NO_CORTE = (
    f"O vídeo ainda estava sendo refeito às {_HORA_CORTE_TEXTO}. Hoje não sai post."
)
TEXTO_PREPARO_FALHOU = "Não consegui preparar o vídeo de hoje. Hoje não sai post. Motivos: {motivos}."
TEXTO_ENVIO_FALHOU = "Não consegui enviar a prévia. Vou tentar de novo a cada {minutos} minutos."
TEXTO_PUBLICA_SEM_PREVIA = (
    f"A prévia não chegou até as {_HORA_PUBLICACAO_TEXTO}. Publicando o vídeo mesmo assim."
)
TEXTO_PAUSADA = (
    f"A prévia falhou por {config.DIAS_SEM_ENVIO_PARA_PAUSAR} dias seguidos. "
    "Pausei a rotina até você retomar. O vídeo de hoje está sendo publicado mesmo assim."
)
TEXTO_PUBLICACAO_FALHOU = "Não consegui publicar o vídeo. Hoje não sai post. Motivo: {motivo}."
# Pauta sensível (spec 5.4).
TEXTO_PAUTA_SENSIVEL = "Pauta sensível: só publico com o seu Aprovar."
TEXTO_AVISO_SENSIVEL = "A pauta de hoje é sensível: sem o seu Aprovar, não publico."
TEXTO_SEM_APROVACAO = (
    f"Hoje não publiquei: a pauta era sensível e a prévia ficou sem aprovação até as {_HORA_CORTE_TEXTO}."
)
TEXTO_LEMBRETE_SENSIVEL = (
    f"Lembrete: a pauta de hoje é sensível e a prévia espera o seu Aprovar. Sem ele até as {_HORA_CORTE_TEXTO}, "
    "hoje não sai post."
)
_SO_SAI_COM_APROVAR = " Como a pauta é sensível, ela só sai com o seu Aprovar."
TEXTO_AJUSTE_RECUSADO_LIMITE_SENSIVEL = TEXTO_AJUSTE_RECUSADO_LIMITE + _SO_SAI_COM_APROVAR
TEXTO_TROCA_RECUSADA_LIMITE_SENSIVEL = TEXTO_TROCA_RECUSADA_LIMITE + _SO_SAI_COM_APROVAR


@dataclass(frozen=True)
class PreparoOk: ...


@dataclass(frozen=True)
class PreviaEnviada: ...


@dataclass(frozen=True)
class EnvioFalhou: ...


@dataclass(frozen=True)
class Aprovar:
    # Versão da prévia cujo botão foi tocado; quem compara com a versão atual é o orquestrador.
    versao: int | None = None


@dataclass(frozen=True)
class Vetar:
    versao: int | None = None


@dataclass(frozen=True)
class TrocarPauta:
    versao: int | None = None


@dataclass(frozen=True)
class Texto:
    conteudo: str


@dataclass(frozen=True)
class RefeitoOk: ...


@dataclass(frozen=True)
class RefeitoReprovado:
    motivos: list[str]


@dataclass(frozen=True)
class Relogio: ...


@dataclass(frozen=True)
class PreparoFalhou:
    motivos: list[str]


@dataclass(frozen=True)
class PublicacaoOk: ...


@dataclass(frozen=True)
class PublicacaoFalhou:
    motivo: str


@dataclass(frozen=True)
class EnviarPrevia: ...


@dataclass(frozen=True)
class Refazer:
    ajuste: str


@dataclass(frozen=True)
class EscolherOutraPauta: ...


@dataclass(frozen=True)
class Publicar: ...


@dataclass(frozen=True)
class Pausar: ...


@dataclass(frozen=True)
class Avisar:
    texto: str
    por_email: bool = False


@dataclass(frozen=True)
class Situacao:
    estado: Estado
    refazimentos: int = 0
    previa_enviada: bool = False
    ultima_tentativa_envio: datetime | None = None
    # Impede Publicar repetido a cada Relogio enquanto a resposta da publicação não chega.
    publicacao_pedida: bool = False
    # Vira True na primeira prévia enviada do dia e nunca volta: é o que define "dia sem envio".
    alguma_previa_enviada: bool = False
    # Só a primeira falha de envio do dia vira e-mail; as seguintes são silenciosas.
    falha_de_envio_avisada: bool = False
    # Depois que a prévia refeita chega: antes disto (salvo no corte) não publica. Aprovar zera.
    publicar_a_partir_de: datetime | None = None
    # Pauta sensível: silêncio não publica; só Aprovar da versão em vigor (spec 5.4).
    sensivel: bool = False
    # Lembretes da prévia sensível já dados hoje, um por horário de config.HORAS_DOS_LEMBRETES. Gravado antes de o
    # aviso sair: um reinício não repete o lembrete.
    lembretes_dados: int = 0
    # Quando a versão em vigor chegou: lembrete só de horário posterior (prévia das 11h20 não leva o "das 11h").
    versao_entregue_em: datetime | None = None
    # Trocas de pauta concluídas hoje, à parte dos refazimentos: cada uma tem o seu limite.
    trocas: int = 0
    # O REFAZENDO em curso é uma troca de pauta: o resultado conta como troca, não como refazimento.
    trocando: bool = False


Resultado = tuple[Situacao, list]


def _hora(agora: datetime) -> time:
    return agora.astimezone(config.FUSO).time()


def versao(s: Situacao) -> int:
    """A versão da prévia em vigor: 1 para a primeira do dia, mais uma por refazimento e por troca de pauta."""
    return 1 + s.refazimentos + s.trocas


def _sem_acao(s: Situacao) -> Resultado:
    return s, []


def _encerrar(s: Situacao, texto: str) -> Resultado:
    return replace(s, estado="SEM_POST"), [Avisar(texto)]


def _publicar(s: Situacao) -> Resultado:
    return replace(s, publicacao_pedida=True), [Publicar()]


def _motivos(motivos: list[str]) -> str:
    return "; ".join(motivos)


def _no_corte(agora: datetime) -> bool:
    return _hora(agora) >= config.HORA_CORTE_PUBLICACAO


def _espera_cumprida(s: Situacao, agora: datetime) -> bool:
    # O corte é o limite de tudo: a espera do vídeo refeito que ainda corre é cortada junto. A da pauta trocada não:
    # é uma notícia que ela nunca viu, e só sai no silêncio depois dos 15 minutos inteiros.
    if s.publicar_a_partir_de is None or agora >= s.publicar_a_partir_de:
        return True
    return _no_corte(agora) and not s.trocas


def _sem_tempo_de_espera(s: Situacao, agora: datetime) -> bool:
    """Pauta trocada cuja espera passa do corte, sem Aprovar: no corte, o dia fecha."""
    return _no_corte(agora) and not _espera_cumprida(s, agora)


def _pode_publicar(s: Situacao, agora: datetime) -> bool:
    return _hora(agora) >= config.HORA_PUBLICACAO and _espera_cumprida(s, agora)


def _refeita_pendente(s: Situacao) -> bool:
    """Já houve prévia hoje, e a refeita ainda não chegou."""
    return s.alguma_previa_enviada and not s.previa_enviada


def _minutos_de_reenvio(s: Situacao) -> int:
    return config.MINUTOS_REENVIO_REFEITA if versao(s) > 1 else config.MINUTOS_REENVIO


def _texto_da_recusa(s: Situacao, comum: str, sensivel: str) -> str:
    # Já aprovada, a última versão sai como em dia comum; sem aprovação, a sensível ainda depende dela.
    return sensivel if s.sensivel and s.estado != "APROVADO" else comum


def _pedir_ajuste(s: Situacao, evento: Texto, agora: datetime) -> Resultado:
    if s.refazimentos >= config.MAX_REFAZIMENTOS:
        # Recusa sem encerrar: vale a última versão, e ela ainda pode vetar.
        return s, [Avisar(_texto_da_recusa(s, TEXTO_AJUSTE_RECUSADO_LIMITE, TEXTO_AJUSTE_RECUSADO_LIMITE_SENSIVEL))]
    if _no_corte(agora):
        return _encerrar(s, TEXTO_AJUSTE_NO_CORTE)
    nova = replace(s, estado="REFAZENDO", publicar_a_partir_de=None)
    return nova, [Refazer(evento.conteudo), Avisar(TEXTO_AJUSTE_RECEBIDO)]


def _trocar_pauta(s: Situacao, agora: datetime) -> Resultado:
    """O mesmo caminho do ajuste (REFAZENDO, depois a espera da prévia nova), com limite próprio. O toque prova que a
    prévia chegou, como no Aprovar: sem isso, a pauta nova de uma primeira prévia incerta sairia ao meio-dia sem ela
    ver. A confirmação vai antes do preparo, que leva minutos."""
    if s.trocas >= config.MAX_TROCAS_DE_PAUTA:
        return s, [Avisar(_texto_da_recusa(s, TEXTO_TROCA_RECUSADA_LIMITE, TEXTO_TROCA_RECUSADA_LIMITE_SENSIVEL))]
    if _no_corte(agora):
        return _encerrar(s, TEXTO_TROCA_NO_CORTE)
    nova = replace(s, estado="REFAZENDO", publicar_a_partir_de=None, trocando=True, alguma_previa_enviada=True)
    return nova, [Avisar(TEXTO_TROCA_RECEBIDA), EscolherOutraPauta()]


def _tentar_reenvio(s: Situacao, agora: datetime) -> Resultado:
    if _hora(agora) < config.HORA_PREVIA:
        return _sem_acao(s)  # preparada antes da hora, a prévia espera as 8h
    ultima = s.ultima_tentativa_envio
    if ultima is not None and (agora - ultima).total_seconds() < _minutos_de_reenvio(s) * 60:
        return _sem_acao(s)
    return replace(s, ultima_tentativa_envio=agora), [EnviarPrevia()]


def _refeita_que_nao_chegou_no_corte(s: Situacao) -> Resultado:
    """No corte, silêncio publica a versão refeita da notícia que ela viu; não conta para a pausa (já houve prévia
    hoje). Depois de uma troca, a pauta em vigor pode ser uma que ela nunca viu: não publica."""
    if s.trocas:
        return replace(s, estado="SEM_POST"), [Avisar(TEXTO_PAUTA_NOVA_NAO_CHEGOU, por_email=True)]
    aviso = Avisar(TEXTO_PREVIA_REFEITA_NAO_CHEGOU, por_email=True)
    return replace(s, publicacao_pedida=True), [Publicar(), aviso]


def _publicar_sem_previa(s: Situacao, dias_sem_envio: int) -> Resultado:
    nova = replace(s, publicacao_pedida=True)
    # dias_sem_envio conta os dias anteriores; hoje é mais um.
    if dias_sem_envio + 1 >= config.DIAS_SEM_ENVIO_PARA_PAUSAR:
        return nova, [Publicar(), Pausar(), Avisar(TEXTO_PAUSADA, por_email=True)]
    return nova, [Publicar(), Avisar(TEXTO_PUBLICA_SEM_PREVIA, por_email=True)]


def _fora_da_janela_do_corte(agora: datetime) -> bool:
    return _hora(agora) >= FIM_DA_JANELA_DO_CORTE


def _aguardando_relogio(s: Situacao, agora: datetime, dias_sem_envio: int) -> Resultado:
    if _fora_da_janela_do_corte(agora):
        return _encerrar(s, TEXTO_PASSOU_DA_JANELA)
    if s.previa_enviada:
        if _sem_tempo_de_espera(s, agora):
            return _encerrar(s, TEXTO_TROCA_SEM_TEMPO_DE_ESPERA)
        return _publicar(s) if _pode_publicar(s, agora) else _sem_acao(s)
    if _refeita_pendente(s):
        return _refeita_que_nao_chegou_no_corte(s) if _no_corte(agora) else _tentar_reenvio(s, agora)
    if _pode_publicar(s, agora):
        return _publicar_sem_previa(s, dias_sem_envio)
    return _tentar_reenvio(s, agora)


# ---------- pauta sensível: o silêncio nunca publica

def _sem_aprovacao(s: Situacao) -> Resultado:
    return replace(s, estado="SEM_APROVACAO"), [Avisar(TEXTO_SEM_APROVACAO)]


def _lembrar(s: Situacao, agora: datetime) -> Resultado:
    """Um lembrete pelos horários que passaram desde o último (acordar depois das 12h sem nenhum dado gera um só),
    e só se algum deles veio depois da entrega da versão em vigor. Horário passado conta como visto, com ou sem
    aviso."""
    passados = sum(_hora(agora) >= hora for hora in config.HORAS_DOS_LEMBRETES)
    if passados <= s.lembretes_dados:
        return _sem_acao(s)
    entregue = _hora(s.versao_entregue_em) if s.versao_entregue_em else None
    novos = config.HORAS_DOS_LEMBRETES[s.lembretes_dados:passados]
    nova = replace(s, lembretes_dados=passados)
    if entregue is not None and all(hora <= entregue for hora in novos):
        return nova, []
    return nova, [Avisar(TEXTO_LEMBRETE_SENSIVEL)]


def _aguardando_sensivel_relogio(s: Situacao, agora: datetime) -> Resultado:
    # Sem Publicar em ramo nenhum: nem prévia que não chegou, nem fim da espera, nem corte publicam.
    if _no_corte(agora):
        return _sem_aprovacao(s)
    if not s.previa_enviada:
        return _tentar_reenvio(s, agora)
    return _lembrar(s, agora)


def _aprovado_sensivel_relogio(s: Situacao, agora: datetime) -> Resultado:
    if _refeita_pendente(s):
        # Só por estado restaurado do disco: o Aprovar foi de outra versão, a refeita não foi aprovada.
        return _aguardando_sensivel_relogio(s, agora)
    if _fora_da_janela_do_corte(agora):
        return _encerrar(s, TEXTO_PASSOU_DA_JANELA)
    return _publicar(s) if _pode_publicar(s, agora) else _sem_acao(s)


def _aprovar(s: Situacao, agora: datetime) -> Resultado:
    """A resposta diz o que de fato vai acontecer. O botão é da versão em vigor (o orquestrador confere): se ela
    tocou, a prévia chegou, mesmo sem a confirmação registrada, e não há refeita pendente depois do Aprovar."""
    if s.sensivel and _no_corte(agora):
        return _sem_aprovacao(s)  # "sem Aprovar até as 13h": o toque que chega depois não salva o dia
    if _sem_tempo_de_espera(s, agora):
        return _encerrar(s, TEXTO_TROCA_SEM_TEMPO_DE_ESPERA)  # pela mesma regra, na pauta trocada
    if _fora_da_janela_do_corte(agora):
        return _encerrar(s, TEXTO_PASSOU_DA_JANELA)
    texto = TEXTO_APROVADO_NA_HORA if _hora(agora) >= config.HORA_PUBLICACAO else TEXTO_APROVADO
    nova = replace(s, estado="APROVADO", publicar_a_partir_de=None, previa_enviada=True, alguma_previa_enviada=True)
    return nova, [Avisar(texto)]


# ---------- aguardando

def _previa_enviada(s: Situacao, agora: datetime) -> Resultado:
    if s.previa_enviada:
        return _sem_acao(s)  # confirmação repetida não empurra a espera
    # A espera só existe para a prévia refeita ou da pauta trocada e conta da chegada dela.
    espera = agora + _ESPERA_APOS_REFAZER if versao(s) > 1 else None
    nova = replace(s, previa_enviada=True, alguma_previa_enviada=True, publicar_a_partir_de=espera,
                   versao_entregue_em=agora)
    return nova, []


def _aguardando_envio_falhou(s: Situacao) -> Resultado:
    if s.falha_de_envio_avisada:
        return _sem_acao(s)
    texto = TEXTO_ENVIO_FALHOU.format(minutos=_minutos_de_reenvio(s))
    aviso = Avisar(f"{texto} {TEXTO_AVISO_SENSIVEL}" if s.sensivel else texto, por_email=True)
    return replace(s, falha_de_envio_avisada=True), [aviso]


def _aguardando(s: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    if isinstance(evento, PreviaEnviada):
        return _previa_enviada(s, agora)
    if isinstance(evento, EnvioFalhou):
        return _aguardando_envio_falhou(s)
    if isinstance(evento, Aprovar):
        return _aprovar(s, agora)
    if isinstance(evento, Vetar):
        return _encerrar(s, TEXTO_VETADO)
    if isinstance(evento, Texto):
        return _pedir_ajuste(s, evento, agora)
    if isinstance(evento, TrocarPauta):
        return _trocar_pauta(s, agora)
    if isinstance(evento, Relogio):
        if s.sensivel:
            return _aguardando_sensivel_relogio(s, agora)
        return _aguardando_relogio(s, agora, dias_sem_envio)
    return _sem_acao(s)


def _aprovado(s: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    # Aprovado segue as mesmas regras de prévia, espera e corte; só um novo Aprovar não tem efeito.
    # Com a refeita pendente (só alcançável por estado restaurado do disco), vale o caminho da refeita.
    if isinstance(evento, Aprovar):
        return _sem_acao(s)
    if s.sensivel and isinstance(evento, Relogio):
        return _aprovado_sensivel_relogio(s, agora)
    return _aguardando(s, evento, agora, dias_sem_envio)


def _refazendo(s: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    if isinstance(evento, RefeitoOk):
        # A prévia nova ainda não foi enviada; o ciclo de envio recomeça.
        contagem = dict(trocas=s.trocas + 1) if s.trocando else dict(refazimentos=s.refazimentos + 1)
        nova = replace(
            s, estado="AGUARDANDO", previa_enviada=False, ultima_tentativa_envio=agora, falha_de_envio_avisada=False,
            publicar_a_partir_de=None, trocando=False, **contagem,
        )
        return nova, [EnviarPrevia()]
    if isinstance(evento, RefeitoReprovado):
        texto = TEXTO_TROCA_FALHOU if s.trocando else TEXTO_REFEITO_REPROVADO
        return _encerrar(s, texto.format(motivos=_motivos(evento.motivos)))
    if isinstance(evento, Vetar):
        return _encerrar(s, TEXTO_VETADO)
    if isinstance(evento, (Aprovar, Texto, TrocarPauta)):
        return s, [Avisar(TEXTO_TROCANDO if s.trocando else TEXTO_REFAZENDO)]
    if isinstance(evento, Relogio) and _no_corte(agora):
        # Não publica versão contestada.
        return _encerrar(s, TEXTO_TROCA_NAO_TERMINOU if s.trocando else TEXTO_REFAZENDO_NO_CORTE)
    return _sem_acao(s)


def _preparando(s: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    if isinstance(evento, PreparoOk):
        if _hora(agora) < config.HORA_PREVIA:
            # Pronta antes da hora: o primeiro Relogio das 8h a envia (ver _tentar_reenvio).
            return replace(s, estado="AGUARDANDO", previa_enviada=False, ultima_tentativa_envio=None), []
        nova = replace(s, estado="AGUARDANDO", previa_enviada=False, ultima_tentativa_envio=agora)
        return nova, [EnviarPrevia()]
    if isinstance(evento, PreparoFalhou):
        return _encerrar(s, TEXTO_PREPARO_FALHOU.format(motivos=_motivos(evento.motivos)))
    if isinstance(evento, (Aprovar, Vetar, Texto, TrocarPauta)):
        return s, [Avisar(TEXTO_SEM_PREVIA)]
    if isinstance(evento, Relogio) and _no_corte(agora):
        return _encerrar(s, TEXTO_PREPARANDO_NO_CORTE)
    return _sem_acao(s)


def _inerte(s: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    return _sem_acao(s)


_POR_ESTADO: dict[str, Callable[..., Resultado]] = {
    "PREPARANDO": _preparando,
    "AGUARDANDO": _aguardando,
    "APROVADO": _aprovado,
    "REFAZENDO": _refazendo,
    "PUBLICADO": _inerte,
    "SEM_POST": _inerte,
    "PAUSADA": _inerte,
    "SEM_APROVACAO": _inerte,
}


def proximo(situacao: Situacao, evento, agora: datetime, dias_sem_envio: int) -> Resultado:
    """Devolve (nova situação, ações). Pura: não altera `situacao`."""
    if agora.utcoffset() is None:
        # Comparar hora local de um datetime sem fuso daria resposta errada em silêncio.
        raise ValueError("`agora` precisa ter fuso (datetime com tzinfo)")
    if isinstance(evento, PublicacaoOk):
        return replace(situacao, estado="PUBLICADO"), []
    if isinstance(evento, PublicacaoFalhou):
        return _encerrar(situacao, TEXTO_PUBLICACAO_FALHOU.format(motivo=evento.motivo))
    if situacao.publicacao_pedida and situacao.estado in ("AGUARDANDO", "APROVADO"):
        # Depois de Publicar, só resta avisar que não dá mais para mexer.
        if isinstance(evento, (Aprovar, Vetar, Texto, TrocarPauta)):
            return situacao, [Avisar(TEXTO_JA_PUBLICANDO)]
        return _sem_acao(situacao)
    return _POR_ESTADO[situacao.estado](situacao, evento, agora, dias_sem_envio)
