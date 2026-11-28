"""Canal de avisos: Telegram primeiro, e-mail pelo Resend quando pedido ou quando o Telegram falha.
Consome um telegram.Cliente e qualquer objeto com `enviar(assunto, texto) -> bool`.
Expõe avisar e Resend. O texto do aviso nunca vai para o log.
"""
import logging

import requests

import config

log = logging.getLogger(__name__)

URL_RESEND = "https://api.resend.com/emails"


class Resend:
    def __init__(self, chave: str, remetente: str = config.REMETENTE_AVISO, para: str | None = None, http=requests):
        self._chave = chave
        self._remetente = remetente
        self._para = para or config.ambiente("AVISO_EMAIL_PARA")
        self._http = http

    def __repr__(self) -> str:
        return "Resend()"  # a chave não pode aparecer em repr

    def enviar(self, assunto: str, texto: str) -> bool:
        corpo = {"from": self._remetente, "to": [self._para], "subject": assunto, "text": texto}
        try:
            resposta = self._http.post(
                URL_RESEND, json=corpo, timeout=config.TIMEOUT_HTTP_CURTO_S,
                headers={"Authorization": f"Bearer {self._chave}"},
            )
        except Exception as erro:
            log.warning("Resend falhou (%s)", type(erro).__name__)
            return False
        if not 200 <= resposta.status_code < 300:
            log.warning("Resend falhou (status %s)", resposta.status_code)
            return False
        return True


def avisar(texto: str, por_email: bool, telegram, email) -> None:
    entregue = telegram.enviar_texto(texto)
    if entregue and not por_email:
        return
    if email.enviar(config.ASSUNTO_AVISO, texto):
        return
    if not entregue:
        log.error("Aviso não entregue: Telegram e e-mail falharam (%d caracteres)", len(texto))
