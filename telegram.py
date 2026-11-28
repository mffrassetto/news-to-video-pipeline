"""Cliente fino da Bot API do Telegram e tradução das atualizações recebidas em eventos da aprovação.
Consome só HTTP injetado (`http`, padrão requests) e aprovacao.py; não guarda estado.
Expõe Cliente, Lote, ResultadoEnvio, traduzir, id_do_toque e momento_da_mensagem. O token nunca entra em log nem em mensagem de erro.
"""
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import requests
import urllib3

import config
from aprovacao import Aprovar, Texto, TrocarPauta, Vetar

log = logging.getLogger(__name__)
# O urllib3 grava o caminho da requisição em DEBUG, e na Bot API o caminho contém o token.
logging.getLogger("urllib3").setLevel(logging.WARNING)

URL_BASE = "https://api.telegram.org/bot{token}/{metodo}"
LIMITE_LEGENDA = 1024
LIMITE_MENSAGEM = 4096
ESPERA_LONGA_S = 25
# Acima da espera longa, senão o HTTP corta a conexão antes de o Telegram responder.
TIMEOUT_HTTP_S = ESPERA_LONGA_S + 10
TIMEOUT_ENVIO_S = 120  # upload de vídeo é lento
TIPOS_ATUALIZACAO = ["message", "callback_query"]
# O máximo que getUpdates entrega por chamada; lote cheio quer dizer que pode haver mais na fila.
LIMITE_ATUALIZACOES = 100
LEGENDA_CURTA = "Prévia do vídeo de {data}. Texto completo abaixo."
ACAO_TROCAR_PAUTA = "trocar"
BOTOES = (("Aprovar", "aprovar"), ("Trocar pauta", ACAO_TROCAR_PAUTA), ("Vetar", "vetar"))
_EVENTOS_DOS_BOTOES = {"aprovar": Aprovar, ACAO_TROCAR_PAUTA: TrocarPauta, "vetar": Vetar}


@dataclass(frozen=True)
class Lote:
    atualizacoes: list
    cursor: int
    # False quando a leitura falhou (rede ou resposta malformada): lista vazia aí não quer dizer "nada novo".
    ok: bool
    # True quando veio menos que o limite: a fila foi lida até o fim.
    completo: bool = False


@dataclass(frozen=True)
class ResultadoEnvio:
    ok: bool
    video_enviado: bool  # permite a nova tentativa não reenviar o vídeo
    # O pedido saiu e a resposta não veio legível: a prévia, com botões, pode ter chegado.
    incerto: bool = False


class Cliente:
    def __init__(self, token: str, chat_id: int, http=requests):
        self._token = token
        self._chat_id = chat_id
        self._http = http

    def __repr__(self) -> str:
        return f"Cliente(chat_id={self._chat_id})"

    def enviar_previa(self, data: date, video: Path, texto: str, video_ja_enviado: bool = False,
                      versao: int = 1, trocar_pauta: bool = True) -> ResultadoEnvio:
        # A versão no botão (1 para a primeira prévia, +1 por refazimento e por troca) impede que o Aprovar de uma
        # prévia antiga aprove uma refeita que a dona não viu. Sem `trocar_pauta` (o resumo de domingo, que não
        # tem outra pauta), o botão de troca não vai.
        teclado = json.dumps({"inline_keyboard": [[
            {"text": rotulo, "callback_data": f"{acao}:{data.isoformat()}:{versao}"} for rotulo, acao in BOTOES
            if trocar_pauta or acao != ACAO_TROCAR_PAUTA
        ]]})
        cabe_na_legenda = len(texto) <= LIMITE_LEGENDA
        if not video_ja_enviado:
            legenda = texto if cabe_na_legenda else LEGENDA_CURTA.format(data=data.isoformat())
            # Os botões vão na última mensagem, para ficarem embaixo do texto completo.
            enviado, incerto = self._enviar_video(video, legenda, teclado if cabe_na_legenda else None)
            if not enviado:
                # Sem teclado no vídeo, os botões iriam no texto, que nem foi tentado: nenhum botão vivo.
                # O vídeo talvez tenha chegado; a nova tentativa o manda de novo, o que só repete o vídeo.
                return ResultadoEnvio(ok=False, video_enviado=False, incerto=incerto and cabe_na_legenda)
            if cabe_na_legenda:
                return ResultadoEnvio(ok=True, video_enviado=True)
        ok, incerto = self._enviar_partes(texto, teclado)
        return ResultadoEnvio(ok=ok, video_enviado=True, incerto=incerto)

    def enviar_texto(self, texto: str) -> bool:
        if not texto.strip():
            return False  # a API recusa texto vazio
        return self._enviar_partes(texto, None)[0]

    def responder_toque(self, callback_id: str, texto: str = "") -> bool:
        campos = {"callback_query_id": callback_id}
        if texto:
            campos["text"] = texto
        return self._chamar("answerCallbackQuery", config.TIMEOUT_HTTP_CURTO_S, data=campos) is not None

    def atualizacoes(self, cursor: int) -> Lote:
        corpo = {"offset": cursor, "timeout": ESPERA_LONGA_S, "allowed_updates": TIPOS_ATUALIZACAO,
                 "limit": LIMITE_ATUALIZACOES}
        lista = self._chamar("getUpdates", TIMEOUT_HTTP_S, json=corpo)
        if lista is None:
            return Lote([], cursor, ok=False)
        if not _lista_valida(lista):
            log.warning("Telegram getUpdates devolveu lista malformada; ignorada")
            return Lote([], cursor, ok=False)
        completo = len(lista) < LIMITE_ATUALIZACOES
        return Lote(lista, lista[-1]["update_id"] + 1 if lista else cursor, ok=True, completo=completo)

    def _enviar_video(self, video: Path, legenda: str, teclado: str | None) -> tuple[bool, bool]:
        """(enviado, incerto)."""
        campos = {"chat_id": self._chat_id, "caption": legenda, "supports_streaming": "true"}
        if teclado:
            campos["reply_markup"] = teclado
        try:
            with open(video, "rb") as arquivo:
                resultado, incerto = self._chamar_com_desfecho("sendVideo", TIMEOUT_ENVIO_S, data=campos,
                                                               files={"video": arquivo})
        except OSError as erro:  # o arquivo não abriu: nada saiu
            log.warning("Telegram sendVideo: não consegui ler o arquivo (%s)", type(erro).__name__)
            return False, False
        return resultado is not None, incerto

    def _enviar_partes(self, texto: str, teclado: str | None) -> tuple[bool, bool]:
        """(todas enviadas, incerto). Incerto também quando os botões chegaram e uma parte anterior não."""
        partes = _dividir(texto, LIMITE_MENSAGEM)
        enviadas, incertas = [], []
        for indice, parte in enumerate(partes):
            campos = {"chat_id": self._chat_id, "text": parte}
            if teclado and indice == len(partes) - 1:
                campos["reply_markup"] = teclado
            resultado, incerto = self._chamar_com_desfecho("sendMessage", config.TIMEOUT_HTTP_CURTO_S, data=campos)
            enviadas.append(resultado is not None)
            incertas.append(incerto)
        ok = all(enviadas)
        return ok, not ok and (any(incertas) or enviadas[-1])

    def _chamar(self, metodo: str, timeout: int, **argumentos):
        return self._chamar_com_desfecho(metodo, timeout, **argumentos)[0]

    def _chamar_com_desfecho(self, metodo: str, timeout: int, **argumentos) -> tuple[object | None, bool]:
        """(`result` ou None, incerto). Incerto: o pedido pode ter chegado sem resposta legível (rede, 5xx,
        corpo ilegível). Recusa do Telegram (4xx, ok=false) é certa. O log traz só método e status: a URL
        leva o token."""
        url = URL_BASE.format(token=self._token, metodo=metodo)
        try:
            resposta = self._http.post(url, timeout=timeout, **argumentos)
        except Exception as erro:  # a mensagem do erro pode conter a URL
            log.warning("Telegram %s falhou (%s)", metodo, type(erro).__name__)
            return None, not _falhou_antes_de_enviar(erro)
        if resposta.status_code != 200:
            log.warning("Telegram %s falhou (status %s)", metodo, resposta.status_code)
            return None, resposta.status_code >= 500
        try:
            corpo = resposta.json()
        except Exception as erro:
            log.warning("Telegram %s falhou (%s)", metodo, type(erro).__name__)
            return None, True
        if not isinstance(corpo, dict):
            log.warning("Telegram %s falhou (resposta fora do formato)", metodo)
            return None, True
        if not corpo.get("ok"):
            log.warning("Telegram %s falhou (status %s)", metodo, resposta.status_code)
            return None, False
        return corpo.get("result", []), False


def _falhou_antes_de_enviar(erro: Exception) -> bool:
    """Conexão que nem abriu (tempo de conexão, recusa, DNS): o pedido não saiu, a falha é certa.
    Qualquer outra falha de transporte pode ter acontecido depois de o Telegram receber o pedido."""
    if isinstance(erro, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(erro, requests.exceptions.ConnectionError) or not erro.args:
        return False
    causa = getattr(erro.args[0], "reason", erro.args[0])
    return isinstance(causa, urllib3.exceptions.NewConnectionError)


def _lista_valida(lista) -> bool:
    return isinstance(lista, list) and all(
        isinstance(u, dict) and isinstance(u.get("update_id"), int) for u in lista
    )


def _dividir(texto: str, limite: int) -> list[str]:
    """Quebra em fronteira de linha; só corta no meio de uma linha que sozinha passa do limite."""
    partes, atual = [], ""
    for linha in texto.split("\n"):
        while len(linha) > limite:
            if atual:
                partes.append(atual)
                atual = ""
            partes.append(linha[:limite])
            linha = linha[limite:]
        candidata = f"{atual}\n{linha}" if atual else linha
        if len(candidata) > limite:
            partes.append(atual)
            candidata = linha
        atual = candidata
    partes.append(atual)
    return partes


def id_do_toque(atualizacao: dict) -> str | None:
    toque = atualizacao.get("callback_query")
    return toque.get("id") if isinstance(toque, dict) else None


def momento_da_mensagem(atualizacao: dict) -> datetime | None:
    """Quando a mensagem de texto foi escrita (campo `date`, segundos Unix), ou None."""
    mensagem = atualizacao.get("message")
    quando = mensagem.get("date") if isinstance(mensagem, dict) else None
    if not isinstance(quando, int) or isinstance(quando, bool):
        return None
    return datetime.fromtimestamp(quando, tz=timezone.utc)


def traduzir(atualizacao: dict, chat_id: int, hoje: date) -> Aprovar | TrocarPauta | Vetar | Texto | None:
    if not isinstance(atualizacao, dict):
        return None
    if "callback_query" in atualizacao:
        return _traduzir_toque(atualizacao["callback_query"], chat_id, hoje)
    return _traduzir_mensagem(atualizacao.get("message"), chat_id)


def _mesmo_chat(mensagem, chat_id: int) -> bool:
    if not isinstance(mensagem, dict):
        return False
    try:
        return int(mensagem["chat"]["id"]) == int(chat_id)
    except (KeyError, TypeError, ValueError):
        return False


def _traduzir_toque(toque, chat_id: int, hoje: date) -> Aprovar | TrocarPauta | Vetar | None:
    if not isinstance(toque, dict) or not _mesmo_chat(toque.get("message"), chat_id):
        return None
    dados = toque.get("data")
    if not isinstance(dados, str):
        return None
    acao, dia, *resto = dados.split(":") + [""]
    if dia != hoje.isoformat():
        return None
    # Botão sem versão legível (de antes da versão existir) volta com None: o orquestrador o trata como antigo.
    # isascii: "²" e outros dígitos Unicode passam no isdigit e quebram o int().
    versao = int(resto[0]) if resto and resto[0].isascii() and resto[0].isdigit() else None
    evento = _EVENTOS_DOS_BOTOES.get(acao)
    return evento(versao=versao) if evento else None


def _traduzir_mensagem(mensagem, chat_id: int) -> Texto | None:
    if not _mesmo_chat(mensagem, chat_id):
        return None
    texto = mensagem.get("text")
    if not isinstance(texto, str) or not texto.strip() or texto.startswith("/"):
        return None
    return Texto(texto)
