"""Testa telegram.py com HTTP falso: envio da prévia, atualizações, tradução de eventos e sigilo de token e texto.
Consome telegram.py e aprovacao.py; nenhuma chamada de rede real.
"""
import json
import logging
from datetime import date, datetime, timezone

import pytest
import requests
import urllib3

from aprovacao import Aprovar, Texto, TrocarPauta, Vetar
from telegram import (LIMITE_ATUALIZACOES, LIMITE_LEGENDA, LIMITE_MENSAGEM, Cliente, Lote, ResultadoEnvio, id_do_toque,
                      momento_da_mensagem, traduzir)

CHAT = 123
TOKEN = "999:SEGREDO-DO-TOKEN"
HOJE = date(2026, 11, 23)


SEM_CORPO = object()  # distingue "padrão" de um corpo JSON null


class Resposta:
    def __init__(self, status=200, corpo=SEM_CORPO):
        self.status_code = status
        self._corpo = {"ok": True, "result": []} if corpo is SEM_CORPO else corpo

    def json(self):
        return self._corpo


class HttpFalso:
    def __init__(self, respostas=None, erro=None):
        self.chamadas = []
        self._respostas = list(respostas or [])
        self._erro = erro

    def post(self, url, **argumentos):
        self.chamadas.append((url, argumentos))
        if self._erro:
            raise self._erro
        return self._respostas.pop(0) if self._respostas else Resposta()

    def metodos(self):
        return [url.rsplit("/", 1)[1] for url, _ in self.chamadas]


def callback(dados, chat=CHAT, id="cb1"):
    return {"update_id": 1, "callback_query": {"id": id, "data": dados, "message": {"chat": {"id": chat}}}}


def mensagem(texto, chat=CHAT, update_id=1):
    return {"update_id": update_id, "message": {"chat": {"id": chat}, "text": texto}}


@pytest.fixture
def video(tmp_path):
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"video")
    return arquivo


def cliente(http):
    return Cliente(TOKEN, CHAT, http)


def teclado_de(chamada):
    return json.loads(chamada[1]["data"]["reply_markup"])["inline_keyboard"][0]


# --- traduzir ---

def test_botao_de_hoje_vira_evento():
    assert isinstance(traduzir(callback("aprovar:2026-11-23"), CHAT, HOJE), Aprovar)
    assert isinstance(traduzir(callback("vetar:2026-11-23"), CHAT, HOJE), Vetar)


def test_botao_de_ontem_e_ignorado():
    assert traduzir(callback("aprovar:2026-11-22"), CHAT, HOJE) is None


def test_botao_de_outro_chat_e_ignorado():
    assert traduzir(callback("aprovar:2026-11-23", chat=999), CHAT, HOJE) is None


def test_mensagem_de_outro_chat_e_ignorada():
    assert traduzir(mensagem("ok", chat=999), CHAT, HOJE) is None


def test_texto_digitado_vira_pedido_de_ajuste():
    assert traduzir(mensagem("troque a capa"), CHAT, HOJE) == Texto("troque a capa")


def test_comando_do_bot_e_ignorado():
    assert traduzir(mensagem("/start"), CHAT, HOJE) is None


def test_mensagem_sem_texto_e_ignorada():
    assert traduzir({"update_id": 1, "message": {"chat": {"id": CHAT}, "photo": []}}, CHAT, HOJE) is None
    assert traduzir(mensagem(""), CHAT, HOJE) is None


def test_chat_id_compara_como_inteiro():
    assert traduzir(mensagem("oi", chat="123"), CHAT, HOJE) == Texto("oi")


@pytest.mark.parametrize("atualizacao", [
    {"callback_query": None},
    {"callback_query": {"id": "1", "data": None, "message": {"chat": {"id": CHAT}}}},
    {"callback_query": {"id": "1", "data": 5, "message": {"chat": {"id": CHAT}}}},
    {"callback_query": {"id": "1", "data": "aprovar:2026-11-23", "message": None}},
    {"message": {"chat": {"id": CHAT}, "text": 7}},
    {"message": None},
    {"message": {"chat": None, "text": "oi"}},
    {},
])
def test_traduzir_e_total(atualizacao):
    assert traduzir(atualizacao, CHAT, HOJE) is None


def test_id_do_toque():
    assert id_do_toque(callback("aprovar:2026-11-22", id="abc")) == "abc"
    assert id_do_toque(mensagem("oi")) is None
    assert id_do_toque({"callback_query": None}) is None


# --- envio ---

def test_previa_curta_leva_legenda_e_botoes_no_video(video):
    http = HttpFalso()
    assert cliente(http).enviar_previa(HOJE, video, "legenda curta") == ResultadoEnvio(True, True)
    assert http.metodos() == ["sendVideo"]
    chamada = http.chamadas[0]
    assert chamada[1]["data"]["caption"] == "legenda curta"
    assert chamada[1]["data"]["supports_streaming"] == "true"
    assert teclado_de(chamada) == [
        {"text": "Aprovar", "callback_data": "aprovar:2026-11-23:1"},
        {"text": "Trocar pauta", "callback_data": "trocar:2026-11-23:1"},
        {"text": "Vetar", "callback_data": "vetar:2026-11-23:1"},
    ]


def test_legenda_longa_vai_em_mensagem_separada_com_botoes_na_ultima(video):
    http = HttpFalso()
    texto = "x" * (LIMITE_LEGENDA + 1)
    assert cliente(http).enviar_previa(HOJE, video, texto) == ResultadoEnvio(True, True)
    assert http.metodos() == ["sendVideo", "sendMessage"]
    video_chamada, texto_chamada = http.chamadas
    assert len(video_chamada[1]["data"]["caption"]) <= LIMITE_LEGENDA
    assert "reply_markup" not in video_chamada[1]["data"]
    assert texto_chamada[1]["data"]["text"] == texto
    assert teclado_de(texto_chamada)[0]["callback_data"] == "aprovar:2026-11-23:1"


def test_botoes_ficam_so_na_ultima_de_varias_mensagens(video):
    http = HttpFalso()
    texto = "\n".join(["linha " + "y" * 90] * 100)
    assert cliente(http).enviar_previa(HOJE, video, texto) == ResultadoEnvio(True, True)
    mensagens = http.chamadas[1:]
    assert len(mensagens) > 1
    assert all("reply_markup" not in m[1]["data"] for m in mensagens[:-1])
    assert "reply_markup" in mensagens[-1][1]["data"]
    assert "\n".join(m[1]["data"]["text"] for m in mensagens) == texto


def test_envio_de_texto_longo_divide_em_fronteira_de_linha():
    http = HttpFalso()
    linhas = ["a" * 1000] * 10
    assert cliente(http).enviar_texto("\n".join(linhas)) is True
    textos = [c[1]["data"]["text"] for c in http.chamadas]
    assert len(textos) == 3
    assert all(len(t) <= LIMITE_MENSAGEM for t in textos)
    assert all(set(t.split("\n")) == {"a" * 1000} for t in textos)


def test_linha_unica_maior_que_o_limite_e_cortada():
    http = HttpFalso()
    assert cliente(http).enviar_texto("z" * (LIMITE_MENSAGEM + 10)) is True
    assert [len(c[1]["data"]["text"]) for c in http.chamadas] == [LIMITE_MENSAGEM, 10]


def test_falha_de_rede_no_envio_devolve_false_sem_excecao(video):
    http = HttpFalso(erro=ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendVideo"))
    assert cliente(http).enviar_previa(HOJE, video, "t") == ResultadoEnvio(False, False, incerto=True)
    assert cliente(http).enviar_texto("t") is False


def test_status_de_erro_devolve_false(video):
    http = HttpFalso([Resposta(400, {"ok": False})])
    assert cliente(http).enviar_texto("t") is False


def test_previa_nao_envia_texto_se_o_video_falhou(video):
    http = HttpFalso([Resposta(500)])
    assert cliente(http).enviar_previa(HOJE, video, "x" * 2000) == ResultadoEnvio(False, False, incerto=False)
    assert http.metodos() == ["sendVideo"]


def test_video_inexistente_devolve_false(tmp_path):
    http = HttpFalso()
    assert cliente(http).enviar_previa(HOJE, tmp_path / "nao-existe.mp4", "t") == ResultadoEnvio(False, False)
    assert http.chamadas == []


def test_responder_toque():
    http = HttpFalso()
    assert cliente(http).responder_toque("cb1", "Esta prévia já venceu.") is True
    assert http.metodos() == ["answerCallbackQuery"]
    assert http.chamadas[0][1]["data"] == {"callback_query_id": "cb1", "text": "Esta prévia já venceu."}
    assert cliente(HttpFalso(erro=OSError())).responder_toque("cb1") is False


def test_texto_falhou_depois_do_video_informa_video_enviado(video):
    http = HttpFalso([Resposta(), Resposta(500)])
    assert cliente(http).enviar_previa(HOJE, video, "x" * 2000) == ResultadoEnvio(False, True, incerto=True)


def test_nova_tentativa_com_video_ja_enviado_manda_so_texto_com_botoes(video):
    http = HttpFalso()
    resultado = cliente(http).enviar_previa(HOJE, video, "x" * 2000, video_ja_enviado=True)
    assert resultado == ResultadoEnvio(True, True)
    assert http.metodos() == ["sendMessage"]
    assert teclado_de(http.chamadas[0])[0]["callback_data"] == "aprovar:2026-11-23:1"


def test_texto_vazio_nao_chama_a_api():
    http = HttpFalso()
    assert cliente(http).enviar_texto("") is False
    assert cliente(http).enviar_texto("  \n") is False
    assert http.chamadas == []


@pytest.mark.parametrize("corpo", [None, [], "html de portal", 5])
def test_corpo_que_nao_e_objeto_e_falha_sem_excecao(corpo, video):
    http = HttpFalso([Resposta(corpo=corpo)] * 4)
    c = cliente(http)
    assert c.enviar_texto("t") is False
    assert c.responder_toque("cb") is False
    # O pedido saiu e a resposta é ilegível: a prévia pode ter chegado.
    assert c.enviar_previa(HOJE, video, "t") == ResultadoEnvio(False, False, incerto=True)
    assert c.atualizacoes(3) == Lote([], 3, ok=False)


@pytest.mark.parametrize("resultado", [[{"sem_id": 1}], ["texto"], [{"update_id": "x"}], {"update_id": 1}])
def test_lista_malformada_e_vazia_com_um_aviso(resultado, caplog):
    http = HttpFalso([Resposta(corpo={"ok": True, "result": resultado})])
    with caplog.at_level(logging.DEBUG):
        assert cliente(http).atualizacoes(3) == Lote([], 3, ok=False)
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_urllib3_nao_fica_em_debug_para_nao_vazar_o_token():
    assert logging.getLogger("urllib3").getEffectiveLevel() >= logging.WARNING


# --- atualizações ---

def test_atualizacoes_avanca_o_cursor():
    lista = [mensagem("a", update_id=10), mensagem("b", update_id=11)]
    http = HttpFalso([Resposta(corpo={"ok": True, "result": lista})])
    assert cliente(http).atualizacoes(10) == Lote(lista, 12, ok=True, completo=True)
    corpo = http.chamadas[0][1]["json"]
    assert corpo["offset"] == 10 and corpo["limit"] == LIMITE_ATUALIZACOES
    assert corpo["allowed_updates"] == ["message", "callback_query"]
    assert http.chamadas[0][1]["timeout"] > corpo["timeout"]


def test_atualizacoes_vazia_mantem_o_cursor():
    assert cliente(HttpFalso()).atualizacoes(7) == Lote([], 7, ok=True, completo=True)


def test_falha_de_rede_em_atualizacoes_devolve_vazio_e_um_aviso(caplog):
    http = HttpFalso(erro=ConnectionError("caiu"))
    with caplog.at_level(logging.DEBUG):
        assert cliente(http).atualizacoes(7) == Lote([], 7, ok=False)
    assert [r.levelname for r in caplog.records] == ["WARNING"]


# --- sigilo ---

def test_texto_da_mafe_nao_aparece_em_log(caplog):
    segredo = "texto-privado-da-mafe"
    http = HttpFalso([Resposta(corpo={"ok": True, "result": [mensagem(segredo)]})])
    with caplog.at_level(logging.DEBUG):
        lista = cliente(http).atualizacoes(0).atualizacoes
        traduzir(lista[0], CHAT, HOJE)
        traduzir(mensagem(segredo, chat=999), CHAT, HOJE)
        cliente(HttpFalso(erro=ConnectionError("x"))).atualizacoes(0)
    assert segredo not in caplog.text


def test_token_nao_aparece_em_log_nem_em_repr(caplog, video):
    falhas = [
        HttpFalso(erro=ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendMessage")),
        HttpFalso([Resposta(401, {"ok": False})] * 5),
    ]
    with caplog.at_level(logging.DEBUG):
        for http in falhas:
            c = cliente(http)
            c.enviar_texto("t")
            c.enviar_previa(HOJE, video, "t")
            c.responder_toque("cb")
            c.atualizacoes(0)
            assert TOKEN not in repr(c)
    assert caplog.records
    assert TOKEN not in caplog.text
    assert "SEGREDO" not in "".join(r.getMessage() for r in caplog.records)


def test_momento_da_mensagem_vem_do_campo_date_em_utc():
    instante = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
    atualizacao = {"update_id": 1, "message": {"chat": {"id": CHAT}, "text": "a", "date": int(instante.timestamp())}}
    assert momento_da_mensagem(atualizacao) == instante


@pytest.mark.parametrize("atualizacao", [{}, {"message": {}}, {"message": {"date": "ontem"}}, {"message": "x"},
                                         {"callback_query": {"id": "c"}}])
def test_momento_da_mensagem_sem_data_legivel_e_none(atualizacao):
    assert momento_da_mensagem(atualizacao) is None


def test_lote_cheio_nao_e_completo():
    lista = [mensagem("a", update_id=i) for i in range(LIMITE_ATUALIZACOES)]
    lote = cliente(HttpFalso([Resposta(corpo={"ok": True, "result": lista})])).atualizacoes(0)
    assert lote.ok and not lote.completo and lote.cursor == LIMITE_ATUALIZACOES


def test_recusa_do_telegram_e_certa_e_nao_incerta(video):
    http = HttpFalso([Resposta(400, {"ok": False, "description": "chat not found"})])
    assert cliente(http).enviar_previa(HOJE, video, "t") == ResultadoEnvio(False, False, incerto=False)


def test_botoes_entregues_com_parte_anterior_recusada_e_incerto(video):
    http = HttpFalso([Resposta(400, {"ok": False}), Resposta()])
    resultado = cliente(http).enviar_previa(HOJE, video, "x\n" * 3000, video_ja_enviado=True)
    assert http.metodos() == ["sendMessage", "sendMessage"]
    assert resultado == ResultadoEnvio(False, True, incerto=True)


# --- o que é falha certa (nada saiu) e o que é incerto (o pedido pode ter chegado) ---

def _sem_conexao(causa):
    return requests.exceptions.ConnectionError(urllib3.exceptions.MaxRetryError(None, "u", reason=causa))


@pytest.mark.parametrize("erro", [
    requests.exceptions.ConnectTimeout("sem conexão"),
    _sem_conexao(urllib3.exceptions.NewConnectionError(None, "recusada")),
    _sem_conexao(urllib3.exceptions.NameResolutionError("api.telegram.org", None, OSError("dns"))),
], ids=["connect-timeout", "conexao-recusada", "dns"])
def test_falha_antes_de_enviar_e_certa(video, erro):
    assert cliente(HttpFalso(erro=erro)).enviar_previa(HOJE, video, "t") == ResultadoEnvio(False, False, incerto=False)


@pytest.mark.parametrize("erro", [
    requests.exceptions.ReadTimeout("lento"),
    requests.exceptions.ConnectionError(urllib3.exceptions.ProtocolError("Connection aborted.")),
], ids=["read-timeout", "conexao-abortada"])
def test_falha_depois_de_enviar_e_incerta(video, erro):
    assert cliente(HttpFalso(erro=erro)).enviar_previa(HOJE, video, "t") == ResultadoEnvio(False, False, incerto=True)


def test_video_incerto_sem_botoes_nao_e_previa_talvez_entregue(video):
    # Texto longo: os botões iriam nas mensagens de texto, que nem foram tentadas.
    http = HttpFalso([Resposta(500)])
    resultado = cliente(http).enviar_previa(HOJE, video, "x" * 2000)
    assert resultado == ResultadoEnvio(False, False, incerto=False) and http.metodos() == ["sendVideo"]



# --- versão da prévia nos botões ---

def test_botao_leva_a_versao_da_previa(video):
    http = HttpFalso()
    cliente(http).enviar_previa(HOJE, video, "legenda", versao=3)
    assert [b["callback_data"] for b in teclado_de(http.chamadas[0])] == [
        "aprovar:2026-11-23:3", "trocar:2026-11-23:3", "vetar:2026-11-23:3"]


def test_previa_sem_troca_de_pauta_leva_so_aprovar_e_vetar(video):
    http = HttpFalso()
    cliente(http).enviar_previa(HOJE, video, "legenda", versao=2, trocar_pauta=False)
    assert [b["text"] for b in teclado_de(http.chamadas[0])] == ["Aprovar", "Vetar"]


def test_traduzir_o_botao_de_trocar_pauta():
    assert traduzir(callback("trocar:2026-11-23:2"), CHAT, HOJE) == TrocarPauta(versao=2)
    assert traduzir(callback("trocar:2026-11-23"), CHAT, HOJE) == TrocarPauta(versao=None)
    assert traduzir(callback("trocar:2026-11-22:1"), CHAT, HOJE) is None


def test_traduzir_devolve_a_versao_com_o_evento():
    assert traduzir(callback("aprovar:2026-11-23:2"), CHAT, HOJE) == Aprovar(versao=2)
    assert traduzir(callback("vetar:2026-11-23:1"), CHAT, HOJE) == Vetar(versao=1)


@pytest.mark.parametrize("dados", ["aprovar:2026-11-23", "aprovar:2026-11-23:x", "aprovar:2026-11-23:"])
def test_botao_sem_versao_legivel_vem_com_versao_none(dados):
    assert traduzir(callback(dados), CHAT, HOJE) == Aprovar(versao=None)


@pytest.mark.parametrize("versao", ["²", "٣", "1²"])
def test_versao_com_digito_que_nao_e_ascii_fica_sem_versao(versao):
    evento = traduzir(callback(f"aprovar:2026-11-23:{versao}"), CHAT, HOJE)
    assert isinstance(evento, Aprovar) and evento.versao is None
