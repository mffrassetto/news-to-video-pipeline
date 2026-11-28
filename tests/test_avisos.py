"""Testa avisos.py: Telegram primeiro, e-mail quando pedido ou quando o Telegram falha, e o remetente Resend.
Consome avisos.py e config.py; HTTP e canais falsos, sem rede real.
"""
import logging

import avisos
import config

TEXTO = "texto-sigiloso-do-aviso"


class TelegramFalso:
    def __init__(self, resultado):
        self.resultado = resultado
        self.enviados = []

    def enviar_texto(self, texto):
        self.enviados.append(texto)
        return self.resultado


class EmailFalso:
    def __init__(self, resultado=True):
        self.resultado = resultado
        self.enviados = []

    def enviar(self, assunto, texto):
        self.enviados.append((assunto, texto))
        return self.resultado


class Resposta:
    def __init__(self, status):
        self.status_code = status


class HttpFalso:
    def __init__(self, status=200, erro=None):
        self.status, self.erro, self.chamadas = status, erro, []

    def post(self, url, **argumentos):
        self.chamadas.append((url, argumentos))
        if self.erro:
            raise self.erro
        return Resposta(self.status)


def test_aviso_so_no_telegram_quando_ele_funciona():
    telegram, email = TelegramFalso(True), EmailFalso()
    avisos.avisar(TEXTO, False, telegram, email)
    assert telegram.enviados == [TEXTO]
    assert email.enviados == []


def test_aviso_cai_para_email_quando_o_telegram_falha():
    telegram, email = TelegramFalso(False), EmailFalso()
    avisos.avisar(TEXTO, False, telegram, email)
    assert email.enviados == [("Rotina de vídeos: aviso", TEXTO)]


def test_email_sai_com_por_email_mesmo_com_telegram_ok():
    telegram, email = TelegramFalso(True), EmailFalso()
    avisos.avisar(TEXTO, True, telegram, email)
    assert telegram.enviados == [TEXTO]
    assert len(email.enviados) == 1


def test_dois_canais_falhando_nao_levanta_e_loga_uma_linha_sem_o_texto(caplog):
    with caplog.at_level(logging.DEBUG):
        avisos.avisar(TEXTO, True, TelegramFalso(False), EmailFalso(False))
    erros = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(erros) == 1
    assert TEXTO not in caplog.text


def test_resend_envia_com_bearer_e_campos_certos():
    http = HttpFalso()
    assert avisos.Resend("chave-resend", para="mafe@exemplo.com", http=http).enviar("Assunto", TEXTO) is True
    url, argumentos = http.chamadas[0]
    assert url == "https://api.resend.com/emails"
    assert argumentos["headers"] == {"Authorization": "Bearer chave-resend"}
    assert argumentos["json"] == {
        "from": config.REMETENTE_AVISO, "to": ["mafe@exemplo.com"], "subject": "Assunto", "text": TEXTO,
    }


def test_resend_le_destinatario_do_ambiente(monkeypatch):
    monkeypatch.setenv("AVISO_EMAIL_PARA", "ambiente@exemplo.com")
    http = HttpFalso()
    avisos.Resend("k", http=http).enviar("a", "b")
    assert http.chamadas[0][1]["json"]["to"] == ["ambiente@exemplo.com"]


def test_resend_falha_devolve_false_sem_vazar_chave_nem_texto(caplog):
    with caplog.at_level(logging.DEBUG):
        por_status = avisos.Resend("chave-resend", para="m@x.com", http=HttpFalso(status=422))
        por_rede = avisos.Resend("chave-resend", para="m@x.com", http=HttpFalso(erro=ConnectionError("chave-resend")))
        assert por_status.enviar("a", TEXTO) is False
        assert por_rede.enviar("a", TEXTO) is False
    assert "chave-resend" not in caplog.text + repr(por_status)
    assert TEXTO not in caplog.text
