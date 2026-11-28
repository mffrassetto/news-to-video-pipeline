"""Testa a orquestração do dia (rotina, preparo e publicacao) com dependências falsas e relógio injetado.
Consome rotina.py com registro SQLite real em tmp_path; nenhuma rede, Chrome ou chamada de modelo.
"""
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import requests

import aprovacao
import cli
import legendas
import preparo
import publicacao
import retomada
import roteiro
import rotina
import telegram
import travas
import config
import fidelidade
import reparo
from config import FUSO, URL_BLOG
from fontes import FONTES
from juiz_falso import vereditos_fieis
from modelo_teimoso import ClienteTeimoso
from publicadores import ArtigoFalhou, HospedagemFalhou, PublicacaoParcial
from registro import abrir
from telegram import LIMITE_ATUALIZACOES, Lote, ResultadoEnvio

SEGUNDA = date(2026, 11, 23)
SABADO = date(2026, 11, 28)
DOMINGO = date(2026, 11, 29)
CHAT = 555
CATEGORIA_RESUMO = 9

FONTE_TEXTO = (
    "A Acme lançou nesta terça um recurso de busca com IA para lojas virtuais. "
    "Segundo a empresa, o recurso reduz em 30% o tempo de cadastro de produtos e já "
    "funciona em 12 países."
)
# Longa o bastante para passar do texto mínimo de uma matéria (config.MIN_CARACTERES_DA_MATERIA).
CONTEXTO_DO_SETOR = "".join(
    f"<p>Contexto {letra} do setor: lojistas comparam ferramentas, prazos e custos antes de mudar a operação.</p>"
    for letra in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
PAGINA = (
    "<html><body><article><h1>Acme lança busca</h1>"
    f"<p>{FONTE_TEXTO}</p>"
    "<p>O anúncio foi feito durante um evento com lojistas e parceiros de tecnologia da empresa.</p>"
    "<p>A companhia afirma que o recurso chega primeiro para quem já usa a plataforma de vendas.</p>"
    "<p>Analistas do setor avaliam que a disputa por ferramentas de busca deve crescer no varejo.</p>"
    f"{CONTEXTO_DO_SETOR}</article></body></html>"
)
ROTEIRO = {
    "rotulo": "IA no e-commerce",
    "capa_titulo": "Acme lança busca com IA para lojas virtuais",
    "capa_apoio": "Recurso promete cadastro de produtos mais rápido para lojistas.",
    "fato_titulo": "O que aconteceu",
    "fato_texto": "A Acme apresentou uma busca com IA pensada para quem vende online.",
    "contexto_titulo": "Por que importa",
    "contexto_texto": "A novidade chega a 12 países e mira lojas pequenas.",
    "impacto_titulo": "O que muda para você",
    "impacto_itens": [{"termo": "Tempo", "texto": "Menos horas cadastrando."},
                      {"termo": "Custo", "texto": "Sem cobrança extra."},
                      {"termo": "Busca", "texto": "Produto mais fácil de achar."}],
    "fazer_titulo": "O que fazer agora",
    "fazer_passos": ["Teste a ferramenta"],
    "legenda": "A Acme lançou uma busca com IA. O cadastro cai 30%.",
    "hashtags": ["ecommerce", "ia", "lojavirtual", "mff"],
}
RESUMO = {
    "capa_titulo": "Resumo da semana",
    "itens": [{"indice": 4, "titulo": "Quarta"}, {"indice": 0, "titulo": "Primeira"},
              {"indice": 1, "titulo": "Segunda"}, {"indice": 2, "titulo": "Terceira"}],
    "legenda": "Quatro notícias da semana.", "hashtags": ["ia", "sites", "ecommerce", "mff"],
    "artigo_titulo": "A semana em quatro notícias", "artigo_descricao": "O que mudou.",
    "artigo_markdown": ("Quatro notícias da semana.\n\n## Quarta\n\nUma delas cortou 30% do tempo de cadastro.\n\n"
                        "## Primeira\n\nUma loja mudou.\n\n## Segunda\n\nOutra loja mudou.\n\n"
                        "## Terceira\n\nMais uma loja mudou."),
}
MOTIVO_DO_MODELO = "a notícia acusa uma empresa com nome"
ARTIGO_BLOG = {"id": 1, "link": f"{URL_BLOG}/artigo-novo/", "title": {"rendered": "Artigo novo &#8211; guia"},
               "date": "2026-11-17T10:00:00", "categories": [3]}


def em(dia: date, hora: int, minuto: int = 0) -> datetime:
    return datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=FUSO)


# ---------- dependências falsas

class TelegramFalso:
    """Guarda as atualizações como o Telegram: entrega as de id >= cursor e esquece as anteriores."""

    def __init__(self, relogio=None):
        self.previas, self.textos, self.toques, self.fila = [], [], [], []
        self.resultados_de_envio: list[ResultadoEnvio] = []
        self.leituras_que_falham = 0
        self.textos_falham = False
        self.relogio, self.minutos_por_envio = relogio, 0
        self.morrer_no_texto_com = None

    def chegar(self, *atualizacoes):
        self.fila.extend(atualizacoes)

    @property
    def previas_enviadas(self):
        return len(self.previas)

    def enviar_previa(self, data, video, texto, video_ja_enviado=False, versao=1, trocar_pauta=True):
        if self.minutos_por_envio:
            self.relogio.avancar(self.minutos_por_envio)
        self.previas.append({"data": data, "video": video, "texto": texto, "video_ja_enviado": video_ja_enviado,
                             "versao": versao, "trocar_pauta": trocar_pauta})
        return self.resultados_de_envio.pop(0) if self.resultados_de_envio else ResultadoEnvio(True, True)

    def enviar_texto(self, texto):
        if self.morrer_no_texto_com and self.morrer_no_texto_com in texto:
            self.morrer_no_texto_com = None
            raise Desligado()
        if self.textos_falham:
            return False
        self.textos.append(texto)
        return True

    def responder_toque(self, callback_id, texto=""):
        self.toques.append((callback_id, texto))
        return True

    def atualizacoes(self, cursor):
        if self.leituras_que_falham:
            self.leituras_que_falham -= 1
            return Lote([], cursor, ok=False)
        self.fila = [a for a in self.fila if a["update_id"] >= cursor]
        lote = self.fila[:LIMITE_ATUALIZACOES]
        return Lote(lote, lote[-1]["update_id"] + 1 if lote else cursor, ok=True,
                    completo=len(lote) < LIMITE_ATUALIZACOES)

    def avisou(self, trecho):
        return any(trecho in t for t in self.textos)


class EmailFalso:
    def __init__(self):
        self.enviados = []

    def enviar(self, assunto, texto):
        self.enviados.append(texto)
        return True


class BufferFalso:
    def __init__(self, diario):
        self.diario, self.publicacoes, self.consultas = diario, [], []
        self.resultado = None
        self.estados: dict[str, tuple] = {}

    @property
    def vezes(self):
        return len(self.publicacoes)

    def publicar(self, video_url, legendas_por_rede, ja_publicadas, ensaio=False, agora=None):
        self.diario.append("buffer")
        self.publicacoes.append({"video_url": video_url, "legendas": legendas_por_rede, "ensaio": ensaio})
        if isinstance(self.resultado, BaseException):
            raise self.resultado
        return self.resultado or {rede: f"id-{rede}" for rede in legendas_por_rede}

    def estado(self, post_id):
        self.consultas.append(post_id)
        valor = self.estados.get(post_id, ("sent", None))
        if isinstance(valor, Exception):
            raise valor
        return valor


class HospedagemFalsa:
    def __init__(self, diario):
        self.diario, self.envios, self.erro = diario, [], None

    def enviar(self, video, nome):
        self.diario.append("hospedagem")
        self.envios.append((video, nome))
        if self.erro:
            raise self.erro
        return f"https://midia.exemplo/{nome}-ab12cd34.mp4"


class ArtigoFalso:
    def __init__(self, diario):
        self.diario, self.publicados = diario, []
        self.erro, self.no_ar = None, True

    def publicar(self, titulo, descricao, markdown, capa, slug, rascunho=False):
        self.diario.append("artigo")
        self.publicados.append({"titulo": titulo, "capa": capa, "slug": slug, "rascunho": rascunho,
                                "markdown": markdown})
        if self.erro:
            raise self.erro
        return f"{URL_BLOG}/{slug}/"

    def responde(self, url, titulo):
        self.diario.append("responde")
        return self.no_ar


class VideoFalso:
    def __init__(self, relogio=None):
        self.relogio, self.minutos_por_video = relogio, 0
        self.gerados, self.capas, self.motivos, self.conferidos = [], [], [], []
        # Exigências recebidas em cada conferência; motivos_com_audio só reprovam quando o áudio é exigido.
        self.exigencias, self.motivos_com_audio = [], []
        self.erro_ao_gerar = self.erro_ao_conferir = None

    def gerar(self, html, destino):
        if self.erro_ao_gerar:
            raise self.erro_ao_gerar
        if self.minutos_por_video:
            self.relogio.avancar(self.minutos_por_video)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(f"video {len(self.gerados)}".encode())
        self.gerados.append(destino)
        return destino

    def gerar_capa(self, titulo, rotulo, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"png")
        self.capas.append((titulo, rotulo, destino))
        return destino

    def conferir(self, mp4, relatorio, **exigencias):
        if self.erro_ao_conferir:
            raise self.erro_ao_conferir
        self.conferidos.append(mp4)
        self.exigencias.append(exigencias)
        return list(self.motivos) + (list(self.motivos_com_audio) if exigencias.get("audio") else [])


class ModeloFalso:
    def __init__(self):
        self.chamadas = []
        self.tokens_usados = 0
        self.invalido = False
        self.temas_sem_pauta: set[str] = set()  # temas em que nenhuma candidata serve ao gestor
        self.pauta_sensivel = False  # a marca que o modelo dá na escolha

    def responder(self, sistema, usuario, esquema):
        self.tokens_usados += 10
        propriedades = esquema["properties"]
        if "trechos_materia" in propriedades:  # juiz de fidelidade: aprova; não entra em `chamadas` (só escrita)
            return vereditos_fieis(usuario, esquema)
        self.chamadas.append(usuario)
        if "nenhuma_serve" in propriedades:
            sem_pauta = any(f"Tema do dia: {t}." in usuario for t in self.temas_sem_pauta)
            return {"indice": 0, "motivo": "efeito prático para a empresa", "nenhuma_serve": sem_pauta,
                    "sensivel": self.pauta_sensivel, "motivo_sensivel": MOTIVO_DO_MODELO}
        if "itens" in propriedades:
            return dict(RESUMO)
        if self.invalido:
            return {"lixo": 1}
        veiculo = usuario.split("\n", 1)[0].removeprefix("Veículo da matéria: ")
        return {**ROTEIRO, "veiculo": veiculo}


class RedeFalsa:
    """Feeds, páginas e a fila do blog; só os temas pedidos têm notícia."""

    def __init__(self):
        self.temas = {"ia", "sites", "ecommerce", "tecnologia"}
        self.fila = [ARTIGO_BLOG]
        self.momento = em(SEGUNDA, 6)
        self.pagina = PAGINA  # a matéria e o artigo do blog

    def __call__(self, url):
        if "/wp-json/wp/v2/posts" in url:
            return json.dumps(self.fila).encode()
        indice = next((i for i, f in enumerate(FONTES) if f.rss == url), None)
        if indice is None:
            return self.pagina.encode()
        fonte = FONTES[indice]
        itens = ""
        if fonte.tema in self.temas:
            quando = self.momento.strftime("%a, %d %b %Y %H:%M:%S %z")
            itens = (f"<item><title>Acme lança busca</title><link>https://noticia.exemplo/{fonte.tema}/{indice}</link>"
                     f"<description>r</description><pubDate>{quando}</pubDate></item>")
        return f'<?xml version="1.0"?><rss version="2.0"><channel>{itens}</channel></rss>'.encode()


class RelogioFalso:
    """O relógio das deps: `passo()` o acerta, e o vídeo falso pode avançá-lo como se demorasse."""

    def __init__(self):
        self.agora = None
        self.morrer_na_proxima_leitura = False

    def __call__(self):
        if self.morrer_na_proxima_leitura:
            self.morrer_na_proxima_leitura = False
            raise Desligado()
        return self.agora

    def avancar(self, minutos):
        self.agora += timedelta(minutes=minutos)


class Desligado(BaseException):
    """Simula o processo morrer no meio de uma chamada (não é capturado por except Exception)."""


class Mundo:
    def __init__(self, pasta: Path):
        self.pasta = pasta
        self.diario: list[str] = []
        self.relogio = RelogioFalso()
        self.telegram, self.email = TelegramFalso(self.relogio), EmailFalso()
        self.buffer, self.hospedagem = BufferFalso(self.diario), HospedagemFalsa(self.diario)
        self.artigo, self.video = ArtigoFalso(self.diario), VideoFalso(self.relogio)
        self.modelo, self.rede = ModeloFalso(), RedeFalsa()
        self.ensaio = False

    @property
    def registro(self):
        return abrir(self.pasta / "registro.db", ensaio=self.ensaio)

    def deps(self) -> rotina.Deps:
        """Deps novas com o mesmo banco: equivale a reiniciar o contêiner."""
        return rotina.Deps(
            registro=self.registro, cliente_modelo=self.modelo, telegram=self.telegram, email=self.email,
            buffer=self.buffer, artigo=self.artigo, hospedagem=self.hospedagem, baixar=self.rede,
            video=self.video, pasta_dados=self.pasta / "dados", ensaio=self.ensaio, chat_id=CHAT,
            categoria_resumo=CATEGORIA_RESUMO, arquivo_termos=self.pasta / "termos.txt", relogio=self.relogio,
        )

    def dia(self, data):
        return self.registro.dia(data)


@pytest.fixture
def mundo(tmp_path):
    return Mundo(tmp_path)


def toque(acao: str, data: date, uid: int = 1, versao: int | None = 1) -> dict:
    dados = f"{acao}:{data.isoformat()}" + (f":{versao}" if versao is not None else "")
    return {"update_id": uid, "callback_query": {
        "id": f"toque-{uid}", "data": dados, "message": {"chat": {"id": CHAT}}}}


def mensagem(texto: str, uid: int = 1, quando: datetime | None = None, chat: int = CHAT) -> dict:
    quando = quando or em(SEGUNDA, 9)
    return {"update_id": uid, "message": {"chat": {"id": chat}, "text": texto, "date": int(quando.timestamp())}}


def passo(momento, deps):
    if isinstance(deps.relogio, RelogioFalso):
        deps.relogio.agora = momento
    rotina.passo(momento, deps)


def rodar(deps, *momentos):
    for momento in momentos:
        passo(momento, deps)


def em_hora(dia: date, hora) -> datetime:
    return datetime.combine(dia, hora, FUSO)


def preencher_semana(mundo, quantas=5):
    for i in range(quantas):
        mundo.registro.gravar_dia(
            SEGUNDA + timedelta(days=i), estado="PUBLICADO", tipo="noticia", url=f"https://noticia.exemplo/s/{i}",
            titulo=f"Notícia {i}", veiculo=f"V{i}", texto_fonte="Uma loja cortou 30% do tempo de cadastro.", sensivel=0,
            previa_enviada_em=em(SEGUNDA + timedelta(days=i), 8).isoformat())


def test_previa_avisa_a_dona_quando_o_audio_caiu_de_degrau(mundo):
    # Vídeo falso não é mp4: com áudio ligado e sem chave da fala, a escada desce até "sem áudio".
    passo(em(SEGUNDA, 8), replace(mundo.deps(), audio_ligado=True))
    texto = mundo.telegram.previas[0]["texto"]
    assert "Áudio: sem áudio:" in texto and "chave da ElevenLabs" in texto
    assert mundo.dia(SEGUNDA)["audio_modo"] == "nenhum"


def test_previa_com_audio_desligado_nao_fala_de_audio(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    assert "Áudio:" not in mundo.telegram.previas[0]["texto"]
    assert mundo.dia(SEGUNDA)["audio_modo"] == "desligado"


# ---------- dia comum

def test_dia_comum_do_inicio_ao_fim(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    assert mundo.telegram.previas_enviadas == 1 and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    passo(em(SEGUNDA, 9), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "APROVADO" and mundo.telegram.toques == [("toque-1", "")]
    passo(em(SEGUNDA, 12), deps)
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "PUBLICADO"
    assert mundo.diario == ["hospedagem", "buffer"]
    publicado = mundo.buffer.publicacoes[0]
    assert publicado["video_url"] == dia["video_url"] and publicado["ensaio"] is False
    assert set(publicado["legendas"]) == {"tiktok", "instagram", "facebook"}
    assert all(dia["url"] in texto for texto in publicado["legendas"].values())
    assert json.loads(dia["redes_feitas"]) == {"tiktok": "id-tiktok", "instagram": "id-instagram",
                                               "facebook": "id-facebook"}
    assert dia["tipo"] == "noticia" and dia["tema"] == "ia" and dia["acao_em_curso"] is None
    assert dia["tokens"] > 0 and dia["duracao_video_s"] is not None
    assert mundo.registro.url_ja_publicada(dia["url"])
    assert mundo.telegram.avisou("Publicado")


def test_previa_traz_a_legenda_com_a_fonte_e_o_estado_ja_registra_o_envio(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    previa = mundo.telegram.previas[0]
    assert previa["data"] == SEGUNDA and previa["video"] == Path(dia["video"])
    assert f"Fonte: {dia['url']}" in previa["texto"] and "A Acme lançou" in previa["texto"]
    assert dia["alguma_previa_enviada"] == 1 and dia["previa_enviada_em"]


def test_silencio_publica_ao_meio_dia(mundo):
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 10), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1


def test_veto_deixa_o_dia_sem_post_e_nada_e_publicado(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("vetar", SEGUNDA))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 12), em(SEGUNDA, 12, 30))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.diario == [] and mundo.telegram.avisou("Vetado")


def test_antes_das_7h30_nada_acontece(mundo):
    passo(em(SEGUNDA, 7, 29), mundo.deps())
    assert mundo.dia(SEGUNDA) is None and mundo.modelo.chamadas == []


def test_toque_de_previa_antiga_e_respondido_e_ignorado(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("vetar", SEGUNDA - timedelta(days=1), uid=7))
    passo(em(SEGUNDA, 9), deps)
    assert mundo.telegram.toques == [("toque-7", rotina.TEXTO_PREVIA_VENCIDA)]
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"


def test_cursor_do_telegram_avanca_depois_do_lote(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=1), mensagem("/start", uid=2))
    passo(em(SEGUNDA, 9), deps)
    assert mundo.registro.cursor_telegram() == 3


def test_previa_que_falha_tenta_de_novo_sem_reenviar_o_video(mundo):
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(ok=False, video_enviado=True)]
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 8, 5), em(SEGUNDA, 8, 15))
    assert [p["video_ja_enviado"] for p in mundo.telegram.previas] == [False, True]
    assert mundo.dia(SEGUNDA)["previa_enviada"] == 1
    assert len(mundo.email.enviados) == 1


# ---------- reinício e idempotência

def test_reinicio_as_10h_nao_reenvia_previa_nem_publica_duas_vezes(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    deps2 = mundo.deps()
    rodar(deps2, em(SEGUNDA, 10), em(SEGUNDA, 12), em(SEGUNDA, 12, 1))
    assert mundo.telegram.previas_enviadas == 1 and mundo.buffer.vezes == 1
    assert len(mundo.modelo.chamadas) == 2  # escolha e roteiro, uma vez só


def test_reinicio_entre_anunciar_e_registrar_a_publicacao_nao_publica_de_novo_e_avisa(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.buffer.resultado = Desligado()
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 12), mundo.deps())
    assert mundo.dia(SEGUNDA)["acao_em_curso"] == "buffer"
    mundo.buffer.resultado = None
    rodar(mundo.deps(), em(SEGUNDA, 12, 1), em(SEGUNDA, 12, 30))
    dia = mundo.dia(SEGUNDA)
    assert mundo.buffer.vezes == 1
    assert dia["estado"] == "SEM_POST" and dia["talvez_no_ar"] == 1 and dia["acao_em_curso"] is None
    assert mundo.telegram.avisou("confira no Buffer")
    assert mundo.registro.url_ja_publicada(dia["url"])


def test_reinicio_no_meio_do_envio_da_previa_nao_reenvia_e_avisa(mundo):
    def envio_que_morre(*argumentos, **nomeados):
        raise Desligado()

    deps = mundo.deps()
    original = mundo.telegram.enviar_previa
    mundo.telegram.enviar_previa = envio_que_morre
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 8), deps)
    mundo.telegram.enviar_previa = original
    rodar(mundo.deps(), em(SEGUNDA, 8, 1), em(SEGUNDA, 8, 30))
    assert mundo.telegram.previas_enviadas == 0
    assert mundo.telegram.avisou("não sei se ela chegou") and mundo.email.enviados
    assert mundo.dia(SEGUNDA)["previa_enviada"] == 1


def test_dia_com_publicacao_ja_tentada_nunca_chama_o_buffer_de_novo(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    # Estado inconsistente de propósito: a tentativa ficou registrada, mas a situação não.
    mundo.registro.gravar_dia(SEGUNDA, publicacao_tentada_em=em(SEGUNDA, 11).isoformat())
    passo(em(SEGUNDA, 12), mundo.deps())
    assert mundo.buffer.vezes == 0 and mundo.telegram.avisou("já tinha sido tentada")
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.dia(SEGUNDA)["talvez_no_ar"] == 1


def test_dia_anterior_que_ficou_aberto_e_encerrado_com_aviso(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    terca = SEGUNDA + timedelta(days=1)
    passo(em(terca, 7), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou("2026-11-23 ficou sem post")


def test_container_iniciado_as_13h_nao_prepara_nem_publica_o_dia(mundo):
    rodar(mundo.deps(), em(SEGUNDA, 13), em(SEGUNDA, 13, 5))
    assert mundo.modelo.chamadas == [] and mundo.telegram.previas_enviadas == 0 and mundo.diario == []
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert sum(retomada.TEXTO_INICIO_TARDE in t for t in mundo.telegram.textos) == 1


def test_container_iniciado_as_10h_prepara_e_envia_a_previa(mundo):
    passo(em(SEGUNDA, 10), mundo.deps())
    assert mundo.telegram.previas_enviadas == 1


def test_preparo_interrompido_e_refeito_uma_vez_so(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="PREPARANDO", versao=1)
    passo(em(SEGUNDA, 8, 30), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.dia(SEGUNDA)["versao"] == 2
    mundo.registro.gravar_dia(SEGUNDA + timedelta(days=1), estado="PREPARANDO", versao=2)
    passo(em(SEGUNDA + timedelta(days=1), 9), mundo.deps())
    assert mundo.dia(SEGUNDA + timedelta(days=1))["estado"] == "SEM_POST"


# ---------- montagem do dia

def test_sem_noticia_do_tema_usa_outro_tema(mundo):
    mundo.rede.temas = {"tecnologia"}
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert (dia["tipo"], dia["tema"]) == ("noticia", "tecnologia")
    assert dia["url"].startswith("https://noticia.exemplo/tecnologia/")


def test_sem_noticia_nenhuma_vira_perene(mundo):
    mundo.rede.temas = set()
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and dia["url"] == ARTIGO_BLOG["link"]
    assert dia["artigo_url"] == ARTIGO_BLOG["link"] and dia["titulo"] == "Artigo novo – guia"
    assert f"Fonte: {ARTIGO_BLOG['link']}" in mundo.telegram.previas[0]["texto"]


def test_tema_sem_candidata_que_sirva_usa_outro_tema(mundo):
    mundo.modelo.temas_sem_pauta = {"ia", "sites", "ecommerce"}
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert (dia["tipo"], dia["tema"]) == ("noticia", "tecnologia")


def test_nenhuma_candidata_que_sirva_em_tema_nenhum_vira_perene(mundo):
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and dia["url"] == ARTIGO_BLOG["link"]


def test_teto_de_chamadas_ao_modelo_no_dia_de_noticia(mundo, monkeypatch):
    """Pior caso do preparo: em cada tema, três matérias ilegíveis (três escolhas); sem notícia, o perene
    com o roteiro no teto (236, com o reparo dirigido). 4 temas x 3 + 236 = 248. Cada refazimento pedido pela dona
    soma até 236."""
    noticias = [preparo.Noticia(f"https://noticia.exemplo/{i}", "t", "r", "V", "ia", em(SEGUNDA, 6))
                for i in range(preparo.MAX_MATERIAS_ILEGIVEIS + 1)]
    monkeypatch.setattr(preparo.coleta, "candidatas", lambda *_: list(noticias))
    ler_de_verdade = preparo.coleta.baixar_texto

    def baixar_texto(url, baixar):
        if url.startswith("https://noticia.exemplo/"):
            raise requests.ConnectionError("fora do ar")
        return ler_de_verdade(url, baixar)

    monkeypatch.setattr(preparo.coleta, "baixar_texto", baixar_texto)
    pior = {**ROTEIRO, "fazer_passos": ["Teste a ferramenta"] * travas.PASSOS[1]}
    modelo = ClienteTeimoso(pior)
    deps = replace(mundo.deps(), cliente_modelo=modelo)
    with pytest.raises(preparo.DiaSemConteudo):
        preparo.montar_conteudo(SEGUNDA, em(SEGUNDA, 8), deps)
    noticia = preparo.Noticia("https://blog/x", "t", "", "V", "ia", em(SEGUNDA, 6))
    campos = fidelidade.campos_conferidos(travas.textos_do_modelo(
        roteiro._montar_roteiro({**pior, "veiculo": "V"}, noticia, "perene")))
    por_tentativa = (1 + roteiro.RODADAS_DE_REPARO + len(campos)
                     + reparo.REPAROS_POR_TENTATIVA * (1 + len(campos)))
    teto_do_roteiro = config.TENTATIVAS_DE_ROTEIRO * por_tentativa
    assert modelo.chamadas == len(preparo.TEMAS) * preparo.MAX_MATERIAS_ILEGIVEIS + teto_do_roteiro == 248


def test_sabado_pula_resumos_e_artigos_ja_usados(mundo):
    resumo = {**ARTIGO_BLOG, "link": f"{URL_BLOG}/resumo-x/", "categories": [CATEGORIA_RESUMO]}
    antigo = {**ARTIGO_BLOG, "link": f"{URL_BLOG}/sistemas-que-nao-conversam/"}
    usado = {**ARTIGO_BLOG, "link": f"{URL_BLOG}/ja-usado/"}
    mundo.rede.fila = [resumo, antigo, usado, ARTIGO_BLOG]
    mundo.registro.gravar_dia(SEGUNDA, estado="PUBLICADO", url=usado["link"])
    passo(em(SABADO, 8), mundo.deps())
    assert mundo.dia(SABADO)["url"] == ARTIGO_BLOG["link"]


def test_sabado_sem_artigo_disponivel_fica_sem_post_e_avisa(mundo):
    mundo.rede.fila = [{**ARTIGO_BLOG, "categories": [CATEGORIA_RESUMO]}]
    passo(em(SABADO, 8), mundo.deps())
    assert mundo.dia(SABADO)["estado"] == "SEM_POST" and mundo.telegram.previas_enviadas == 0
    assert mundo.telegram.avisou("nenhum artigo do blog")


def test_roteiro_invalido_deixa_sem_post_e_avisa(mundo):
    mundo.modelo.invalido = True
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.diario == []
    assert mundo.telegram.avisou("Não consegui preparar") and mundo.telegram.previas_enviadas == 0


def test_video_reprovado_nas_travas_nao_envia_previa(mundo):
    mundo.video.motivos = ["tela 3: o texto estoura a área segura"]
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.telegram.avisou("tela 3")


def test_termos_proibidos_do_arquivo_chegam_ao_roteiro(mundo):
    (mundo.pasta / "termos.txt").write_text("busca com IA\n", encoding="utf-8")
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.telegram.avisou("termo proibido")


def test_ajuste_refaz_em_pasta_nova_e_envia_nova_previa(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    primeiro = Path(mundo.dia(SEGUNDA)["video"])
    mundo.telegram.chegar(mensagem("deixe a capa mais curta"))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 12))
    dia = mundo.dia(SEGUNDA)
    assert mundo.telegram.previas_enviadas == 2 and dia["refazimentos"] == 1
    assert Path(dia["video"]) != primeiro and primeiro.read_bytes() == b"video 0"
    assert Path(dia["video"]).parent.name == "v2" and dia["estado"] == "PUBLICADO"
    assert "deixe a capa mais curta" in mundo.modelo.chamadas[-1]
    assert mundo.telegram.previas[1]["video_ja_enviado"] is False


# ---------- travas antes de publicar

def test_travas_na_hora_de_publicar_barram_legenda_sem_o_link_da_fonte(mundo, monkeypatch):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    montar = legendas.montar

    def sem_fonte(*argumentos):
        return {rede: texto.replace("Fonte: ", "") .split("https://")[0]
                for rede, texto in montar(*argumentos).items()}

    monkeypatch.setattr(legendas, "montar", sem_fonte)
    passo(em(SEGUNDA, 12), deps)
    assert mundo.diario == [] and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.telegram.avisou("não traz a fonte")


def test_travas_na_hora_de_publicar_repetem_a_conferencia_do_video(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.motivos = ["duração 40.0 s, esperado de 20 a 35 s"]
    passo(em(SEGUNDA, 12), deps)
    assert mundo.diario == [] and mundo.telegram.avisou("duração 40.0 s")


# ---------- resultado da publicação

def test_publicacao_parcial_guarda_o_que_saiu_e_avisa_qual_rede_falhou(mundo):
    mundo.buffer.resultado = PublicacaoParcial(
        {"tiktok": "id-tt"}, {"instagram": "Recusada: formato"}, {"facebook": "HTTP 502"})
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1
    assert json.loads(dia["redes_feitas"]) == {"tiktok": "id-tt"}
    assert json.loads(dia["redes_recusadas"]) == {"instagram": "Recusada: formato"}
    assert json.loads(dia["redes_incertas"]) == {"facebook": "HTTP 502"}
    avisos = [t for t in mundo.telegram.textos if "Instagram" in t]
    assert len(avisos) == 1
    assert all(trecho in avisos[0] for trecho in ("TikTok", "formato", "Facebook", "HTTP 502", "Buffer"))


def test_publicacao_sem_nenhuma_rede_fica_sem_post_e_marca_talvez_no_ar(mundo):
    mundo.buffer.resultado = PublicacaoParcial({}, {"tiktok": "x"}, {"instagram": "HTTP 502", "facebook": "y"})
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12), em(SEGUNDA, 12, 5))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and dia["talvez_no_ar"] == 1 and mundo.buffer.vezes == 1
    assert mundo.telegram.avisou("HTTP 502")


def test_hospedagem_que_falha_nao_chama_o_buffer_e_avisa(mundo):
    mundo.hospedagem.erro = HospedagemFalhou("HTTP 403")
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.telegram.avisou("HTTP 403")


def test_conferencia_assincrona_avisa_rede_que_recusou_depois_uma_vez_so(mundo):
    mundo.buffer.estados = {"id-instagram": ("error", "vídeo curto demais"), "id-facebook": TimeoutError()}
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 12), em(SEGUNDA, 12, 5))
    assert mundo.buffer.consultas == []
    rodar(deps, em(SEGUNDA, 12, 10), em(SEGUNDA, 12, 20))
    assert sorted(mundo.buffer.consultas) == ["id-facebook", "id-instagram", "id-tiktok"]
    avisos = [t for t in mundo.telegram.textos if "vídeo curto demais" in t]
    assert len(avisos) == 1 and "facebook" in avisos[0]
    assert mundo.dia(SEGUNDA)["conferido_em"]


# ---------- ensaio

def test_ensaio_so_usa_rascunho_e_nunca_grava_publicado(mundo):
    mundo.ensaio = True
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12), em(SEGUNDA, 12, 30))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "ENSAIADO" and mundo.buffer.publicacoes[0]["ensaio"] is True
    assert not mundo.registro.url_ja_publicada(dia["url"]) and mundo.buffer.consultas == []
    assert mundo.telegram.avisou("Ensaio")


def test_ensaio_de_domingo_grava_o_artigo_como_rascunho(mundo):
    mundo.ensaio = True
    preencher_semana(mundo)
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    assert mundo.artigo.publicados[0]["rascunho"] is True and "responde" not in mundo.diario
    assert mundo.dia(DOMINGO)["estado"] == "ENSAIADO"


def test_noticia_de_dia_ensaiado_nao_entra_no_resumo(mundo):
    mundo.ensaio = True
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.registro.noticias_da_semana(DOMINGO) == []


# ---------- domingo

def test_domingo_publica_o_artigo_antes_do_video(mundo):
    preencher_semana(mundo)
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    assert mundo.diario == ["artigo", "responde", "hospedagem", "buffer"]
    dia = mundo.dia(DOMINGO)
    slug = "resumo-da-semana-2026-11-29"
    assert mundo.artigo.publicados[0]["slug"] == slug and mundo.artigo.publicados[0]["capa"].name.isascii()
    assert dia["artigo_url"] == f"{URL_BLOG}/{slug}/" and dia["estado"] == "PUBLICADO"
    assert dia["artigo_url"] in mundo.buffer.publicacoes[0]["legendas"]["facebook"]
    assert mundo.video.capas[0][:2] == ("Resumo da semana", "Resumo da semana")
    publicado = mundo.artigo.publicados[0]["markdown"]
    assert publicado.startswith(RESUMO["artigo_markdown"]) and "\n\n## Fontes\n\n" in publicado
    for i in (4, 0, 1, 2):
        assert f"- [V{i}](https://noticia.exemplo/s/{i})" in publicado


def test_domingo_previa_traz_o_artigo_e_o_texto_inteiro_em_separado(mundo):
    preencher_semana(mundo)
    passo(em(DOMINGO, 8), mundo.deps())
    assert RESUMO["artigo_titulo"] in mundo.telegram.previas[0]["texto"]
    assert RESUMO["artigo_descricao"] in mundo.telegram.previas[0]["texto"]
    artigo = next(t for t in mundo.telegram.textos if t.startswith(RESUMO["artigo_markdown"]))
    assert artigo.endswith("- [V4](https://noticia.exemplo/s/4)\n- [V0](https://noticia.exemplo/s/0)\n"
                           "- [V1](https://noticia.exemplo/s/1)\n- [V2](https://noticia.exemplo/s/2)")


def test_domingo_com_artigo_que_nao_responde_nao_publica_o_video(mundo):
    preencher_semana(mundo)
    mundo.artigo.no_ar = False
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    assert mundo.diario == ["artigo", "responde"] and mundo.dia(DOMINGO)["estado"] == "SEM_POST"
    assert mundo.telegram.avisou("não respondeu")


def test_domingo_com_artigo_que_falha_nao_publica_o_video(mundo):
    preencher_semana(mundo)
    mundo.artigo.erro = ArtigoFalhou("posts respondeu HTTP 500")
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    assert mundo.diario == ["artigo"] and mundo.dia(DOMINGO)["estado"] == "SEM_POST"
    assert mundo.telegram.avisou("HTTP 500")


def test_domingo_com_menos_de_quatro_noticias_vira_perene(mundo):
    preencher_semana(mundo, quantas=3)
    passo(em(DOMINGO, 8), mundo.deps())
    assert mundo.dia(DOMINGO)["tipo"] == "perene"


# ---------- pausa

def test_pausar_grava_a_pausa_e_o_dia_seguinte_comeca_pausado(mundo):
    domingo_anterior = SEGUNDA - timedelta(days=1)
    mundo.registro.gravar_dia(domingo_anterior, estado="SEM_POST", sensivel=0,
                              previa_tentada_em=em(domingo_anterior, 8).isoformat())
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 20
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.registro.pausada() is True and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"
    terca = SEGUNDA + timedelta(days=1)
    chamadas = len(mundo.modelo.chamadas)
    rodar(mundo.deps(), em(terca, 8), em(terca, 12))
    assert mundo.dia(terca)["estado"] == "PAUSADA" and len(mundo.modelo.chamadas) == chamadas
    assert mundo.buffer.vezes == 1


def test_despausar_limpa_a_pausa(mundo, monkeypatch):
    mundo.registro.gravar_pausa(True)
    monkeypatch.setattr(cli, "CAMINHO_REGISTRO", mundo.pasta / "registro.db")
    cli.main(["despausar"])
    assert mundo.registro.pausada() is False


# ---------- laço

def test_leituras_vazias_e_rapidas_alongam_a_pausa_do_laco(mundo):
    deps = mundo.deps()
    assert rotina.pausa_do_laco(deps) == rotina.PAUSA_DO_LACO_S
    rodar(deps, em(SEGUNDA, 7), em(SEGUNDA, 7, 1))
    assert rotina.pausa_do_laco(deps) == rotina.ESPERA_APOS_FALHA_DE_REDE_S
    instantes = iter([0.0, 30.0])
    deps = replace(deps, cronometro=lambda: next(instantes))
    passo(em(SEGUNDA, 7, 2), deps)
    assert rotina.pausa_do_laco(deps) == rotina.PAUSA_DO_LACO_S


def test_amostra_gera_video_e_legendas_sem_telegram_nem_publicacao(mundo, tmp_path):
    deps = replace(mundo.deps(), telegram=None, buffer=None, artigo=None, hospedagem=None, email=None,
                   relogio=lambda: em(SEGUNDA, 8))
    pasta = tmp_path / "amostras"
    preparo.amostra(SEGUNDA, deps, pasta)
    destino = pasta / "2026-11-23"
    assert (destino / "video.mp4").exists() and (destino / "roteiro.json").exists()
    assert all((destino / f"legenda-{rede}.txt").exists() for rede in ("tiktok", "instagram", "facebook"))
    assert json.loads((destino / "noticia.json").read_text())["texto"]
    assert mundo.dia(SEGUNDA) is None


def test_lote_de_amostras_nao_repete_materia_entre_datas_e_nao_grava_no_registro(mundo, tmp_path):
    """A amostra não grava no registro; sem contar as datas anteriores do lote, 25/11 repetia a matéria de 23/11."""
    mundo.rede.temas = {"tecnologia"}  # as duas datas caem nas mesmas candidatas
    pasta = tmp_path / "amostras"
    urls = []
    for dia in (SEGUNDA, SEGUNDA + timedelta(days=1), SEGUNDA + timedelta(days=2)):
        deps = replace(mundo.deps(), telegram=None, relogio=lambda dia=dia: em(dia, 8))
        preparo.amostra(dia, deps, pasta)
        urls.append(json.loads((pasta / dia.isoformat() / "noticia.json").read_text())["url"])
    assert len(set(urls)) == len(urls), urls
    assert all(mundo.dia(SEGUNDA + timedelta(days=i)) is None for i in range(3))


def test_amostra_so_conta_como_usadas_as_datas_anteriores_do_lote(mundo, tmp_path):
    pasta = tmp_path / "amostras"
    escrever_noticias(pasta, {"2026-11-22": "noticia", "2026-11-24": "noticia"})
    registro = preparo.registro_da_amostra(mundo.registro, SEGUNDA, pasta)
    assert registro.url_indisponivel("https://n/2026-11-22", SEGUNDA)
    assert not registro.url_indisponivel("https://n/2026-11-24", SEGUNDA)
    assert "https://n/2026-11-22" in registro.links_usados()


def test_amostra_de_domingo_usa_as_noticias_das_amostras_da_pasta(mundo, tmp_path):
    pasta = tmp_path / "amostras"
    for i in range(5):
        (pasta / f"2026-11-2{3 + i}").mkdir(parents=True)
        (pasta / f"2026-11-2{3 + i}" / "noticia.json").write_text(json.dumps(
            {"url": f"https://n/{i}", "titulo": f"T{i}", "veiculo": f"V{i}", "texto": TEXTO_DA_SEMANA}))
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(DOMINGO, 8))
    preparo.amostra(DOMINGO, deps, pasta)
    assert (pasta / "2026-11-29" / "capa.png").exists()
    assert "https://n/4" in (pasta / "2026-11-29" / "legenda-tiktok.txt").read_text()


# Quatro palavras ou mais: a citação do juiz falso tem o piso da real.
TEXTO_DA_SEMANA = "Uma loja teve corte de 30%."


def escrever_noticias(pasta, dias):
    for dia, tipo in dias.items():
        (pasta / dia).mkdir(parents=True)
        (pasta / dia / "noticia.json").write_text(json.dumps(
            {"url": f"https://n/{dia}", "titulo": "T", "veiculo": "V", "texto": TEXTO_DA_SEMANA, "tipo": tipo}))


def test_semana_da_pasta_so_conta_dia_util_da_semana_do_tipo_noticia(tmp_path):
    escrever_noticias(tmp_path, {"2026-11-22": "noticia", "2026-11-23": "noticia", "2026-11-24": "perene",
                                 "2026-11-27": "noticia", "2026-11-28": "perene"})
    (tmp_path / "2026-11-25").mkdir()
    (tmp_path / "2026-11-25" / "noticia.json").write_text(json.dumps(  # sem tipo: vale o do calendário
        {"url": "https://n/sem-tipo", "titulo": "T", "veiculo": "V", "texto": "x"}))
    urls = [n["url"] for n in preparo._semana_da_pasta(DOMINGO, tmp_path)]
    assert urls == ["https://n/2026-11-23", "https://n/sem-tipo", "https://n/2026-11-27"]


def test_amostra_de_domingo_nao_inclui_o_sabado_nem_o_dia_fora_da_semana(mundo, tmp_path):
    pasta = tmp_path / "amostras"
    escrever_noticias(pasta, {"2026-11-22": "noticia", "2026-11-23": "noticia", "2026-11-24": "noticia",
                              "2026-11-25": "noticia", "2026-11-26": "noticia", "2026-11-27": "noticia",
                              "2026-11-28": "perene"})
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(DOMINGO, 8))
    preparo.amostra(DOMINGO, deps, pasta)
    fontes = (pasta / "2026-11-29" / "legenda-tiktok.txt").read_text()
    assert "https://n/2026-11-28" not in fontes and "https://n/2026-11-22" not in fontes


# ---------- rodada de correção: dia que não pode travar em silêncio

def test_morte_durante_as_travas_encerra_o_dia_sem_publicar_e_avisa(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.video.erro_ao_conferir = Desligado()
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 12), mundo.deps())
    mundo.video.erro_ao_conferir = None
    rodar(mundo.deps(), em(SEGUNDA, 12, 1), em(SEGUNDA, 12, 2))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and mundo.diario == [] and not dia["talvez_no_ar"]
    assert mundo.telegram.avisou("antes de chamar o Buffer")


def test_excecao_depois_de_registrar_o_buffer_termina_publicado(mundo, monkeypatch):
    passo(em(SEGUNDA, 8), mundo.deps())

    original, chamadas = publicacao.texto_do_resultado, []

    def quebra(*argumentos, **nomeados):
        chamadas.append(1)
        if len(chamadas) == 1:
            raise RuntimeError("disco cheio")
        return original(*argumentos, **nomeados)

    monkeypatch.setattr(publicacao, "texto_do_resultado", quebra)
    passo(em(SEGUNDA, 12), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1
    assert len([t for t in mundo.telegram.textos if t.startswith("Publicado no")]) == 1


def test_morte_depois_de_registrar_o_buffer_termina_publicado_no_reinicio(mundo, monkeypatch):
    passo(em(SEGUNDA, 8), mundo.deps())

    def morre(*argumentos):
        raise Desligado()

    monkeypatch.setattr(publicacao, "texto_do_resultado", morre)
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 12), mundo.deps())
    monkeypatch.undo()
    passo(em(SEGUNDA, 12, 1), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1
    assert mundo.dia(SEGUNDA)["publicado_em"]


def test_excecao_inesperada_antes_do_buffer_vira_falha_com_o_tipo(mundo, monkeypatch):
    passo(em(SEGUNDA, 8), mundo.deps())

    def quebra(texto):
        raise KeyError("roteiro")

    monkeypatch.setattr(preparo, "peca_de_json", quebra)
    passo(em(SEGUNDA, 12), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.diario == []
    assert mundo.telegram.avisou("KeyError")


@pytest.mark.parametrize("etapa,trecho", [("artigo", "artigo"), ("hospedagem", "hospedagem")])
def test_morte_durante_artigo_ou_hospedagem_nao_repete_e_avisa(mundo, etapa, trecho):
    preencher_semana(mundo)
    passo(em(DOMINGO, 8), mundo.deps())
    getattr(mundo, etapa).erro = Desligado()
    with pytest.raises(Desligado):
        passo(em(DOMINGO, 12), mundo.deps())
    getattr(mundo, etapa).erro = None
    rodar(mundo.deps(), em(DOMINGO, 12, 1), em(DOMINGO, 12, 2))
    assert mundo.diario.count(etapa) == 1 and mundo.buffer.vezes == 0
    assert mundo.dia(DOMINGO)["estado"] == "SEM_POST"
    assert any(trecho in t and "interrompida" in t for t in mundo.telegram.textos)


def test_erro_no_laco_avisa_por_email_uma_vez_por_dia(mundo, monkeypatch):
    def quebra(agora, deps):
        raise RuntimeError("bug")

    voltas = iter(range(3))

    def dormir(segundos):
        if next(voltas, None) is None:
            raise Desligado()

    monkeypatch.setattr(rotina, "passo", quebra)
    deps = replace(mundo.deps(), relogio=lambda: em(SEGUNDA, 9), dormir=dormir)
    with pytest.raises(Desligado):
        rotina.servir(deps)
    assert len(mundo.email.enviados) == 1 and rotina.TEXTO_ERRO_NO_LACO in mundo.email.enviados[0]


def test_segunda_instancia_nao_pega_a_trava(tmp_path):
    primeira = rotina.travar_instancia(tmp_path)
    with pytest.raises(rotina.RotinaJaRodando):
        rotina.travar_instancia(tmp_path)
    primeira.close()
    rotina.travar_instancia(tmp_path).close()


# ---------- dia vencido

def test_dia_vencido_com_redes_feitas_fecha_como_publicado(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="APROVADO", publicacao_pedida=1, redes_feitas='{"tiktok": "id"}',
                              publicacao_tentada_em=em(SEGUNDA, 12).isoformat())
    passo(em(SEGUNDA + timedelta(days=1), 7), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_dia_vencido_nunca_baixa_talvez_no_ar(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="APROVADO", talvez_no_ar=1)
    mundo.registro.gravar_dia(SEGUNDA + timedelta(days=1), estado="APROVADO", publicacao_pedida=1,
                              publicacao_tentada_em=em(SEGUNDA, 12).isoformat())
    passo(em(SEGUNDA + timedelta(days=2), 7), mundo.deps())
    assert mundo.dia(SEGUNDA)["talvez_no_ar"] == 1 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.dia(SEGUNDA + timedelta(days=1))["talvez_no_ar"] == 1


def test_dias_sem_registro_desde_o_ultimo_viram_um_aviso_na_partida(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="PUBLICADO")
    quinta = SEGUNDA + timedelta(days=3)
    deps = mundo.deps()
    rodar(deps, em(quinta, 7), em(quinta, 7, 5))
    avisos = [t for t in mundo.telegram.textos if "2026-11-24" in t]
    assert len(avisos) == 1 and "2026-11-25" in avisos[0] and "2026-11-26" not in avisos[0]


# ---------- leitura fresca, corte e início tarde

def test_leitura_que_falha_ao_meio_dia_segura_a_publicacao_e_o_veto_vale(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.leituras_que_falham = 1
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=3))
    passo(em(SEGUNDA, 12, 5), deps)
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_leitura_falhando_ate_o_corte_fecha_o_dia_sem_post(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.leituras_que_falham = 10
    corte = em_hora(SEGUNDA, config.HORA_CORTE_PUBLICACAO)
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 15), corte, corte + timedelta(minutes=15))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert any("Não consegui ler suas respostas" in t for t in mundo.email.enviados)


def test_sem_nenhuma_previa_publica_mesmo_com_leitura_falhando(mundo):
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 20
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.leituras_que_falham = 1
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 1


def test_container_iniciado_depois_das_11h_nao_prepara(mundo):
    rodar(mundo.deps(), em(SEGUNDA, 11, 5), em(SEGUNDA, 11, 10))
    assert mundo.modelo.chamadas == [] and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert sum(retomada.TEXTO_INICIO_TARDE in t for t in mundo.telegram.textos) == 1


# ---------- entrada do Telegram

def test_texto_anterior_a_previa_nao_vira_ajuste(mundo):
    mundo.telegram.chegar(mensagem("muda tudo", quando=em(SEGUNDA, 7, 50)))
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.telegram.previas_enviadas == 1
    assert mundo.telegram.avisou(rotina.TEXTO_SEM_PREVIA_ABERTA)


def test_cursor_avanca_a_cada_atualizacao_e_reinicio_nao_repete_o_toque(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=5), mensagem("ajuste", uid=6))
    mundo.video.erro_ao_gerar = Desligado()
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 9), mundo.deps())
    assert mundo.registro.cursor_telegram() == 6
    mundo.video.erro_ao_gerar = None
    passo(em(SEGUNDA, 9, 1), mundo.deps())
    assert mundo.telegram.toques == [("toque-5", "")]
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_toque_em_dia_encerrado_recebe_resposta_curta(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=1))
    passo(em(SEGUNDA, 9), deps)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2))
    passo(em(SEGUNDA, 9, 5), deps)
    assert mundo.telegram.toques[-1] == ("toque-2", rotina.TEXTO_DIA_ENCERRADO)
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_mensagem_de_outro_chat_nao_muda_nada(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    textos = list(mundo.telegram.textos)
    mundo.telegram.chegar(mensagem("vetar tudo", chat=999), {"update_id": 2, "callback_query": {
        "id": "x", "data": f"vetar:{SEGUNDA.isoformat()}", "message": {"chat": {"id": 999}}}})
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.dia(SEGUNDA)["refazimentos"] == 0
    assert mundo.telegram.textos[:len(textos)] == textos and not mundo.telegram.avisou("Vetado")


# ---------- refazimento e domingo

def test_depois_do_refazimento_a_publicacao_confere_e_hospeda_o_video_v2(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(mensagem("encurte a capa"))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 12))
    v2 = Path(mundo.dia(SEGUNDA)["video"])
    assert v2.parent.name == "v2"
    assert mundo.video.conferidos[-1] == v2 and mundo.hospedagem.envios[0][0] == v2


def test_domingo_legenda_reprovada_barra_antes_de_publicar_o_artigo(mundo, monkeypatch):
    preencher_semana(mundo)
    deps = mundo.deps()
    passo(em(DOMINGO, 8), deps)
    montar = legendas.montar
    monkeypatch.setattr(legendas, "montar", lambda *a: {r: t.split("Fonte:")[0] for r, t in montar(*a).items()})
    passo(em(DOMINGO, 12), deps)
    assert mundo.diario == [] and mundo.dia(DOMINGO)["estado"] == "SEM_POST"


def test_domingo_avisa_quando_o_texto_do_artigo_nao_chega_na_previa(mundo):
    preencher_semana(mundo)
    mundo.telegram.textos_falham = True
    passo(em(DOMINGO, 8), mundo.deps())
    assert any(rotina.TEXTO_ARTIGO_NAO_ENVIADO in t for t in mundo.email.enviados)



# ---------- rodada de correção 2

def test_texto_escrito_antes_da_entrega_real_da_previa_nao_e_ajuste(mundo):
    mundo.video.minutos_por_video = 5
    mundo.telegram.chegar(mensagem("muda a capa", quando=em(SEGUNDA, 8, 2)))
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert datetime.fromisoformat(dia["previa_enviada_em"]) == em(SEGUNDA, 8, 5)
    assert dia["estado"] == "AGUARDANDO" and mundo.telegram.avisou(rotina.TEXTO_SEM_PREVIA_ABERTA)


def comandos(inicio, quantos):
    return [mensagem("/start", uid=i) for i in range(inicio, inicio + quantos)]


def test_veto_depois_de_cem_atualizacoes_na_fila_e_visto(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(*comandos(10, 119), toque("vetar", SEGUNDA, uid=129), *comandos(130, 30))
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_fila_que_nao_acaba_no_passo_segura_a_publicacao(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(*comandos(10, LIMITE_ATUALIZACOES * rotina.MAX_LEITURAS_POR_PASSO + 1))
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"


def test_envio_incerto_conta_como_previa_que_pode_ter_chegado(mundo):
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False, incerto=True)] + \
        [ResultadoEnvio(False, False)] * 20
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    assert mundo.dia(SEGUNDA)["previa_talvez_entregue"] == 1
    mundo.telegram.leituras_que_falham = 1
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 0


def test_acao_interrompida_so_e_limpa_depois_de_aplicada(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="AGUARDANDO", acao_em_curso="previa", roteiro="{}")
    original = mundo.telegram.enviar_texto

    def morre(texto):
        raise Desligado()

    mundo.telegram.enviar_texto = morre
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 9), mundo.deps())
    assert mundo.dia(SEGUNDA)["acao_em_curso"] == "previa"
    mundo.telegram.enviar_texto = original
    passo(em(SEGUNDA, 9, 1), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["acao_em_curso"] is None and dia["previa_enviada"] == 1
    assert mundo.telegram.avisou("não sei se ela chegou")


def test_aviso_de_lacunas_nao_se_repete_no_reinicio(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="PUBLICADO")
    quinta = SEGUNDA + timedelta(days=3)
    passo(em(quinta, 7), mundo.deps())
    passo(em(quinta, 7, 5), mundo.deps())
    assert len([t for t in mundo.telegram.textos if "2026-11-24" in t]) == 1


def test_leitura_que_quebra_todo_passo_nao_segura_o_dia_depois_do_corte(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())

    def quebra(cursor):
        raise RuntimeError("telegram")

    mundo.telegram.atualizacoes = quebra
    with pytest.raises(RuntimeError):
        passo(em_hora(SEGUNDA, config.HORA_CORTE_PUBLICACAO), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


def test_dia_vencido_de_ensaio_nao_diz_que_foi_publicado(mundo):
    mundo.ensaio = True
    mundo.registro.gravar_dia(SEGUNDA, estado="APROVADO", publicacao_pedida=1, redes_feitas='{"tiktok": "id"}')
    passo(em(SEGUNDA + timedelta(days=1), 7), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "ENSAIADO"
    aviso = next(t for t in mundo.telegram.textos if "2026-11-23" in t)
    assert "publicado" not in aviso and "ensaio" in aviso.lower()


def test_domingo_vencido_no_meio_do_artigo_avisa_que_ele_pode_estar_no_ar(mundo):
    mundo.registro.gravar_dia(DOMINGO, estado="APROVADO", tipo="resumo", publicacao_pedida=1,
                              acao_em_curso="artigo")
    passo(em(DOMINGO + timedelta(days=1), 7), mundo.deps())
    aviso = next(t for t in mundo.telegram.textos if "2026-11-29" in t)
    assert "artigo" in aviso and mundo.dia(DOMINGO)["estado"] == "SEM_POST"



# ---------- Tarefa 9b: atraso no mesmo dia e mensagem depois de publicar

def com_ajuste(mundo, deps, quando, texto="encurte a capa", uid=1):
    mundo.telegram.chegar(mensagem(texto, uid=uid, quando=quando))
    passo(quando, deps)


def test_ajuste_as_11h50_publica_so_15_minutos_depois_da_previa_refeita(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 5
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    dia = mundo.dia(SEGUNDA)
    assert mundo.telegram.previas_enviadas == 2
    assert datetime.fromisoformat(dia["publicar_a_partir_de"]) == em(SEGUNDA, 12, 10)
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 9))
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 10), deps)
    assert mundo.buffer.vezes == 1 and mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_aprovar_durante_a_espera_publica_ao_meio_dia(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 5
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2, versao=2))
    passo(em(SEGUNDA, 11, 57), deps)
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 1


def test_ajuste_as_12h20_com_a_espera_correndo_refaz_e_espera_de_novo(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 5
    com_ajuste(mundo, deps, em(SEGUNDA, 12), uid=1)
    passo(em(SEGUNDA, 12, 10), deps)
    assert mundo.buffer.vezes == 0
    com_ajuste(mundo, deps, em(SEGUNDA, 12, 20), "mais curto ainda", uid=2)
    assert mundo.dia(SEGUNDA)["refazimentos"] == 2
    passo(em(SEGUNDA, 12, 39), deps)
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 40), deps)
    assert mundo.buffer.vezes == 1


def test_terceiro_pedido_de_ajuste_e_recusado_e_a_ultima_versao_publica(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    com_ajuste(mundo, deps, em(SEGUNDA, 9), uid=1)
    com_ajuste(mundo, deps, em(SEGUNDA, 10), uid=2)
    video_da_segunda = mundo.dia(SEGUNDA)["video"]
    com_ajuste(mundo, deps, em(SEGUNDA, 11), uid=3)
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["refazimentos"] == 2 and dia["video"] == video_da_segunda
    assert mundo.telegram.avisou("Já refiz o vídeo duas vezes hoje")
    passo(em(SEGUNDA, 12), deps)
    assert mundo.buffer.vezes == 1 and mundo.hospedagem.envios[0][0] == Path(video_da_segunda)


def test_previa_refeita_que_so_chega_na_terceira_tentativa_conta_a_espera_da_chegada(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False), ResultadoEnvio(False, False)]
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    rodar(deps, em(SEGUNDA, 11, 53), em(SEGUNDA, 11, 56))
    assert mundo.telegram.previas_enviadas == 4
    assert datetime.fromisoformat(mundo.dia(SEGUNDA)["publicar_a_partir_de"]) == em(SEGUNDA, 12, 11)
    passo(em(SEGUNDA, 12, 10), deps)
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 11), deps)
    assert mundo.buffer.vezes == 1


def test_previa_refeita_que_nunca_chega_publica_no_corte_com_email_sem_pausar(mundo):
    mundo.registro.gravar_dia(SEGUNDA - timedelta(days=1), estado="SEM_POST",
                              previa_tentada_em=em(SEGUNDA - timedelta(days=1), 8).isoformat())
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 40
    com_ajuste(mundo, deps, em(SEGUNDA, 11))
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 59))
    assert mundo.buffer.vezes == 0
    passo(em_hora(SEGUNDA, config.HORA_CORTE_PUBLICACAO), deps)
    assert mundo.buffer.vezes == 1 and mundo.registro.pausada() is False
    assert any("prévia refeita não chegou" in t for t in mundo.email.enviados)


def test_video_ainda_sendo_refeito_no_corte_fica_sem_post(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 10
    com_ajuste(mundo, deps, em(SEGUNDA, 12, 55))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0
    assert mundo.telegram.avisou("ainda estava sendo refeito")


def test_veto_durante_a_espera_nao_publica(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 55))
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=2))
    rodar(deps, em(SEGUNDA, 12, 5), em(SEGUNDA, 12, 30))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_depois_de_refazer_o_passo_termina_e_o_proximo_le_o_telegram_antes(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(mensagem("ajuste", uid=1, quando=em(SEGUNDA, 11)),
                          toque("vetar", SEGUNDA, uid=2))
    passo(em(SEGUNDA, 12, 30), deps)  # refaz; o veto fica para o próximo passo
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.registro.cursor_telegram() == 2
    passo(em(SEGUNDA, 12, 50), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


def test_reinicio_no_meio_da_espera_respeita_a_espera(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.video.minutos_por_video = 5
    com_ajuste(mundo, mundo.deps(), em(SEGUNDA, 11, 55))
    passo(em(SEGUNDA, 12, 5), mundo.deps())
    assert mundo.buffer.vezes == 0
    espera = datetime.fromisoformat(mundo.dia(SEGUNDA)["publicar_a_partir_de"])
    assert espera.utcoffset() is not None and espera == em(SEGUNDA, 12, 15)
    passo(em(SEGUNDA, 12, 15), mundo.deps())
    assert mundo.buffer.vezes == 1


def test_rotina_que_volta_depois_do_corte_de_13h_nao_publica(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    passo(em(SEGUNDA, 13, 10), mundo.deps())
    assert mundo.buffer.vezes == 0 and mundo.telegram.avisou("depois do horário de corte")


# ---------- mensagem depois de publicar

def mensagens_com(mundo, trecho):
    return [t for t in mundo.telegram.textos if trecho in t]


def test_mensagem_quando_tudo_deu_certo(mundo):
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mensagens_com(mundo, "Publicado") == ["Publicado no TikTok, Instagram e Facebook."]


def test_mensagem_quando_tudo_falhou(mundo):
    mundo.buffer.resultado = PublicacaoParcial({}, {"tiktok": "formato", "instagram": "formato"},
                                               {"facebook": "HTTP 502"})
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    avisos = mensagens_com(mundo, "Recusado")
    assert len(avisos) == 1 and "TikTok" in avisos[0] and "Facebook" in avisos[0] and "Buffer" in avisos[0]
    assert "Não saiu em nenhuma rede" in avisos[0]


def test_mensagem_de_ensaio_diz_que_nada_foi_ao_ar(mundo):
    mundo.ensaio = True
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    avisos = mensagens_com(mundo, "Ensaio")
    assert len(avisos) == 1 and "nada foi ao ar" in avisos[0] and "TikTok" in avisos[0]


def test_mensagem_de_domingo_traz_o_endereco_do_artigo(mundo):
    preencher_semana(mundo)
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    avisos = mensagens_com(mundo, "Publicado")
    assert len(avisos) == 1 and f"{URL_BLOG}/resumo-da-semana-2026-11-29/" in avisos[0]



# ---------- rodada de correção 3

class HttpForaDoAr:
    """O Telegram não atende: a conexão nem abre."""

    def post(self, url, **argumentos):
        raise requests.exceptions.ConnectTimeout("sem conexão")


def test_telegram_fora_do_ar_a_manha_toda_publica_ao_meio_dia_com_email(mundo):
    deps = replace(mundo.deps(), telegram=telegram.Cliente("TOKEN", CHAT, http=HttpForaDoAr()))
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 8, 15), em(SEGUNDA, 11, 45), em(SEGUNDA, 12))
    dia = mundo.dia(SEGUNDA)
    assert dia["previa_talvez_entregue"] is None and dia["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1
    assert any("prévia não chegou" in t for t in mundo.email.enviados)


def test_retomada_que_quebra_nao_segura_o_dia_depois_do_corte(mundo, monkeypatch):
    passo(em(SEGUNDA, 8), mundo.deps())

    def quebra(*argumentos, **nomeados):
        raise RuntimeError("bug na retomada")

    monkeypatch.setattr(retomada, "acao_interrompida", quebra)
    mundo.telegram.leituras_que_falham = 1
    with pytest.raises(RuntimeError):
        passo(em_hora(SEGUNDA, config.HORA_CORTE_PUBLICACAO), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


def test_domingo_de_ensaio_vencido_nao_diz_que_o_artigo_pode_estar_no_ar(mundo):
    mundo.ensaio = True
    mundo.registro.gravar_dia(DOMINGO, estado="APROVADO", tipo="resumo", publicacao_pedida=1,
                              acao_em_curso="artigo")
    passo(em(DOMINGO + timedelta(days=1), 7), mundo.deps())
    aviso = next(t for t in mundo.telegram.textos if "2026-11-29" in t)
    assert "artigo" not in aviso


def test_morte_entre_a_entrega_da_previa_e_o_registro_nao_reenvia(mundo):
    mundo.relogio.morrer_na_proxima_leitura = True
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["acao_em_curso"] == "previa_entregue"
    passo(em(SEGUNDA, 8, 20), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert mundo.telegram.previas_enviadas == 1 and dia["previa_enviada"] == 1 and dia["acao_em_curso"] is None
    assert not mundo.telegram.avisou("não sei se ela chegou")



# ---------- Tarefa 9b, rodada de correção 1

def test_espera_conta_de_quando_o_envio_da_previa_refeita_terminou(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 5
    mundo.telegram.minutos_por_envio = 2
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    assert datetime.fromisoformat(mundo.dia(SEGUNDA)["publicar_a_partir_de"]) == em(SEGUNDA, 12, 12)
    passo(em(SEGUNDA, 12, 11), deps)
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12, 12), deps)
    assert mundo.buffer.vezes == 1


def test_previas_levam_o_numero_da_versao(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    com_ajuste(mundo, deps, em(SEGUNDA, 9))
    assert [p["versao"] for p in mundo.telegram.previas] == [1, 2]


@pytest.mark.parametrize("versao", [1, None], ids=["versao-antiga", "sem-versao"])
def test_aprovar_de_previa_antiga_nao_aprova_a_refeita_pendente(mundo, versao):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.resultados_de_envio = [ResultadoEnvio(False, False)] * 40
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=7, versao=versao))
    passo(em(SEGUNDA, 11, 52), deps)
    assert mundo.telegram.toques[-1] == ("toque-7", rotina.TEXTO_PREVIA_SUBSTITUIDA)
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 30))
    assert mundo.buffer.vezes == 0


def test_vetar_de_previa_antiga_e_honrado(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 50))
    mundo.telegram.chegar(toque("vetar", SEGUNDA, uid=7, versao=1))
    rodar(deps, em(SEGUNDA, 11, 55), em(SEGUNDA, 12, 30))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


def test_processo_parado_depois_da_janela_do_corte_nao_publica(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    mundo.video.minutos_por_video = 5
    com_ajuste(mundo, deps, em(SEGUNDA, 11, 55))
    passo(em(SEGUNDA, 12), deps)
    passo(em(SEGUNDA, 15), deps)  # o mesmo processo, sem passo entre 12h e 15h
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_aviso_de_previa_refeita_incerta_fala_da_espera_e_do_corte(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="AGUARDANDO", acao_em_curso="previa", roteiro="{}", refazimentos=1,
                              alguma_previa_enviada=1, sensivel=0)
    passo(em(SEGUNDA, 11), mundo.deps())
    aviso = next(t for t in mundo.telegram.textos if "não sei se ela chegou" in t)
    assert "15 minutos" in aviso and "13h" in aviso and "12h" not in aviso


def test_aviso_de_primeira_previa_incerta_fala_do_meio_dia(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="AGUARDANDO", acao_em_curso="previa", roteiro="{}", sensivel=0)
    passo(em(SEGUNDA, 9), mundo.deps())
    aviso = next(t for t in mundo.telegram.textos if "não sei se ela chegou" in t)
    assert "12h" in aviso and "ajuste" in aviso


def test_toda_rede_tem_nome_na_mensagem():
    from typing import get_args

    from modelos import Rede
    assert set(publicacao.NOMES_DAS_REDES) == set(get_args(Rede))


def test_mensagem_de_domingo_de_ensaio_nao_traz_o_rascunho(mundo):
    mundo.ensaio = True
    preencher_semana(mundo)
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    aviso = next(t for t in mundo.telegram.textos if t.startswith("Ensaio"))
    assert "Artigo:" not in aviso


def test_reinicio_antes_da_mensagem_de_publicacao_manda_uma_vez_no_passo_seguinte(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.telegram.morrer_no_texto_com = "Publicado no"
    with pytest.raises(Desligado):
        passo(em(SEGUNDA, 12), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"
    rodar(mundo.deps(), em(SEGUNDA, 12, 1), em(SEGUNDA, 12, 2))
    assert len([t for t in mundo.telegram.textos if t.startswith("Publicado no")]) == 1
    assert mundo.buffer.vezes == 1 and mundo.dia(SEGUNDA)["mensagem_publicacao_enviada_em"]


def test_leitura_que_quebra_as_13h_com_a_espera_correndo_fecha_o_dia(mundo):
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    com_ajuste(mundo, deps, em(SEGUNDA, 12, 50))

    def quebra(cursor):
        raise RuntimeError("telegram")

    mundo.telegram.atualizacoes = quebra
    with pytest.raises(RuntimeError):
        passo(em_hora(SEGUNDA, config.HORA_CORTE_PUBLICACAO), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.buffer.vezes == 0


# ---------- pauta sensível: só publica com "Aprovar" (spec 5.4)

def dia_sensivel(mundo):
    mundo.modelo.pauta_sensivel = True
    return mundo.deps()


def lembretes(mundo):
    return sum(aprovacao.TEXTO_LEMBRETE_SENSIVEL in t for t in mundo.telegram.textos)


def test_dia_sensivel_grava_a_marca_e_a_previa_avisa_com_o_motivo(mundo):
    passo(em(SEGUNDA, 8), dia_sensivel(mundo))
    dia = mundo.dia(SEGUNDA)
    assert dia["sensivel"] == 1 and MOTIVO_DO_MODELO in dia["motivo_sensivel"]
    texto = mundo.telegram.previas[0]["texto"]
    assert texto.startswith(aprovacao.TEXTO_PAUTA_SENSIVEL) and MOTIVO_DO_MODELO in texto


def test_dia_comum_nao_traz_a_linha_de_pauta_sensivel(mundo):
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["sensivel"] == 0
    assert aprovacao.TEXTO_PAUTA_SENSIVEL not in mundo.telegram.previas[0]["texto"]


def test_linha_de_pauta_sensivel_convive_com_a_do_audio(mundo):
    passo(em(SEGUNDA, 8), replace(dia_sensivel(mundo), audio_ligado=True))
    texto = mundo.telegram.previas[0]["texto"]
    assert texto.startswith(aprovacao.TEXTO_PAUTA_SENSIVEL) and "Áudio: sem áudio:" in texto


def test_rede_de_palavras_marca_mesmo_com_o_modelo_dizendo_que_nao(mundo):
    mundo.rede.pagina = PAGINA.replace("O anúncio foi feito", "A empresa foi multada; o anúncio foi feito")
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["sensivel"] == 1 and "«multada»" in dia["motivo_sensivel"]


def test_dia_sensivel_em_silencio_nao_publica_lembra_as_11_e_as_12_e_fecha_as_13(mundo):
    deps = dia_sensivel(mundo)
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 10), em(SEGUNDA, 11), em(SEGUNDA, 11, 30), em(SEGUNDA, 12),
          em(SEGUNDA, 12, 30), em(SEGUNDA, 13), em(SEGUNDA, 13, 5))
    dia = mundo.dia(SEGUNDA)
    assert mundo.buffer.vezes == 0 and mundo.diario == []
    assert dia["estado"] == "SEM_APROVACAO" and lembretes(mundo) == 2
    assert mundo.telegram.avisou(aprovacao.TEXTO_SEM_APROVACAO)


def test_dia_sensivel_aprovado_antes_das_12_publica_as_12(mundo):
    deps = dia_sensivel(mundo)
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 11, 59))
    assert mundo.buffer.vezes == 0
    passo(em(SEGUNDA, 12), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.buffer.vezes == 1 and lembretes(mundo) == 0


def test_dia_sensivel_aprovado_entre_12_e_13_publica_na_hora(mundo):
    deps = dia_sensivel(mundo)
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 12), em(SEGUNDA, 12, 20))
    assert mundo.buffer.vezes == 0
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    passo(em(SEGUNDA, 12, 40), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO" and mundo.telegram.avisou(aprovacao.TEXTO_APROVADO_NA_HORA)


def test_dia_sensivel_aprovar_de_previa_antiga_nao_aprova_a_refeita(mundo):
    deps = dia_sensivel(mundo)
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(mensagem("troque a capa", uid=1, quando=em(SEGUNDA, 9)))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 9, 1))
    assert mundo.telegram.previas_enviadas == 2
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=2, versao=1))
    rodar(deps, em(SEGUNDA, 10), em(SEGUNDA, 12, 30), em(SEGUNDA, 13))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO"


def test_dia_sensivel_refeito_depois_de_aprovado_exige_novo_aprovar(mundo):
    deps = dia_sensivel(mundo)
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=1),
                          mensagem("troque a capa", uid=2, quando=em(SEGUNDA, 9, 30)))
    rodar(deps, em(SEGUNDA, 9, 30), em(SEGUNDA, 9, 31), em(SEGUNDA, 12, 30))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"
    mundo.telegram.chegar(toque("aprovar", SEGUNDA, uid=3, versao=2))
    passo(em(SEGUNDA, 12, 31), deps)
    assert mundo.buffer.vezes == 1


def test_dia_sensivel_veto_continua_valendo(mundo):
    deps = dia_sensivel(mundo)
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("vetar", SEGUNDA))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 13))
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST" and mundo.telegram.avisou(aprovacao.TEXTO_VETADO)


def test_reinicio_no_meio_do_dia_sensivel_mantem_a_exigencia_e_nao_repete_o_lembrete(mundo):
    passo(em(SEGUNDA, 8), dia_sensivel(mundo))
    passo(em(SEGUNDA, 11), mundo.deps())
    rodar(mundo.deps(), em(SEGUNDA, 11, 5), em(SEGUNDA, 11, 50))
    assert lembretes(mundo) == 1
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 12), em(SEGUNDA, 12, 1))
    assert mundo.buffer.vezes == 0 and lembretes(mundo) == 2
    passo(em(SEGUNDA, 13), deps)  # o mesmo processo: um que nasce às 13h fecha o dia por outra regra
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO" and mundo.buffer.vezes == 0


def test_ensaio_segue_a_mesma_regra_da_pauta_sensivel(mundo):
    mundo.ensaio = True
    deps = dia_sensivel(mundo)
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 12), em(SEGUNDA, 13))
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO"


def test_ensaio_sensivel_aprovado_vai_ao_buffer_como_rascunho(mundo):
    mundo.ensaio = True
    deps = dia_sensivel(mundo)
    passo(em(SEGUNDA, 8), deps)
    mundo.telegram.chegar(toque("aprovar", SEGUNDA))
    rodar(deps, em(SEGUNDA, 9), em(SEGUNDA, 12))
    assert mundo.buffer.publicacoes[0]["ensaio"] is True and mundo.dia(SEGUNDA)["estado"] == "ENSAIADO"


def test_dia_sensivel_com_telegram_fora_do_ar_nao_publica_avisa_por_email_e_nao_pausa(mundo):
    deps = replace(dia_sensivel(mundo), telegram=telegram.Cliente("TOKEN", CHAT, http=HttpForaDoAr()))
    rodar(deps, em(SEGUNDA, 8), em(SEGUNDA, 8, 15), em(SEGUNDA, 12), em(SEGUNDA, 13))
    dia = mundo.dia(SEGUNDA)
    assert mundo.buffer.vezes == 0 and dia["estado"] == "SEM_APROVACAO"
    assert any(aprovacao.TEXTO_AVISO_SENSIVEL in t for t in mundo.email.enviados)
    assert not mundo.registro.pausada()
    assert mundo.registro.dias_seguidos_sem_envio(SEGUNDA) == 0


def test_previa_sensivel_de_entrega_incerta_nao_promete_publicar_e_diz_que_e_sensivel(mundo):
    mundo.registro.gravar_dia(SEGUNDA, estado="AGUARDANDO", acao_em_curso="previa", roteiro="{}", sensivel=1)
    rodar(mundo.deps(), em(SEGUNDA, 9), em(SEGUNDA, 12), em(SEGUNDA, 13))
    aviso = next(t for t in mundo.email.enviados if "não sei se ela chegou" in t)
    assert aprovacao.TEXTO_AVISO_SENSIVEL in aviso and "sai às" not in aviso
    assert mundo.buffer.vezes == 0 and mundo.dia(SEGUNDA)["estado"] == "SEM_APROVACAO"


def test_domingo_e_sensivel_se_algum_item_da_semana_for(mundo):
    preencher_semana(mundo)
    mundo.registro.gravar_dia(SEGUNDA, sensivel=1, motivo_sensivel="investigação da SEC")
    passo(em(DOMINGO, 8), mundo.deps())
    dia = mundo.dia(DOMINGO)
    assert dia["sensivel"] == 1 and "investigação da SEC" in dia["motivo_sensivel"]
    assert mundo.telegram.previas[0]["texto"].startswith(aprovacao.TEXTO_PAUTA_SENSIVEL)


def test_domingo_sem_item_sensivel_segue_o_silencio(mundo):
    preencher_semana(mundo)
    rodar(mundo.deps(), em(DOMINGO, 8), em(DOMINGO, 12))
    assert mundo.dia(DOMINGO)["sensivel"] == 0 and mundo.dia(DOMINGO)["estado"] == "PUBLICADO"


def test_domingo_sensivel_sem_o_texto_do_artigo_na_previa_nao_promete_publicar(mundo):
    preencher_semana(mundo)
    mundo.registro.gravar_dia(SEGUNDA, sensivel=1)
    mundo.telegram.textos_falham = True
    passo(em(DOMINGO, 8), mundo.deps())
    aviso = next(t for t in mundo.email.enviados if "texto do artigo" in t)
    assert aprovacao.TEXTO_AVISO_SENSIVEL in aviso and "saem às" not in aviso


def test_perene_nunca_e_sensivel(mundo):
    mundo.rede.pagina = PAGINA.replace("O anúncio foi feito", "A empresa foi multada; o anúncio foi feito")
    mundo.modelo.pauta_sensivel = True
    rodar(mundo.deps(), em(SABADO, 8), em(SABADO, 12))
    dia = mundo.dia(SABADO)
    assert dia["tipo"] == "perene" and dia["sensivel"] == 0 and dia["estado"] == "PUBLICADO"


def test_amostra_mostra_a_marca_de_sensivel_com_o_motivo(mundo, tmp_path):
    mundo.modelo.pauta_sensivel = True
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(SEGUNDA, 8))
    pasta = tmp_path / "amostras"
    preparo.amostra(SEGUNDA, deps, pasta)
    marca = json.loads((pasta / "2026-11-23" / preparo.NOME_PAUTA).read_text())
    assert marca["sensivel"] is True and MOTIVO_DO_MODELO in marca["motivo_sensivel"]
    noticia = json.loads((pasta / "2026-11-23" / "noticia.json").read_text())
    assert noticia["sensivel"] is True


def test_amostra_de_domingo_herda_a_marca_das_amostras_da_semana(mundo, tmp_path):
    pasta = tmp_path / "amostras"
    escrever_noticias(pasta, {f"2026-11-2{3 + i}": "noticia" for i in range(5)})
    arquivo = pasta / "2026-11-23" / "noticia.json"
    arquivo.write_text(json.dumps({**json.loads(arquivo.read_text()), "sensivel": True,
                                   "motivo_sensivel": "processo"}))
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(DOMINGO, 8))
    preparo.amostra(DOMINGO, deps, pasta)
    marca = json.loads((pasta / "2026-11-29" / preparo.NOME_PAUTA).read_text())
    assert marca["sensivel"] is True and "processo" in marca["motivo_sensivel"]


def test_quatro_temas_sem_candidata_que_sirva_viram_alerta_no_log(mundo, caplog):
    caplog.set_level("WARNING", logger="rotina")
    mundo.modelo.temas_sem_pauta = set(preparo.TEMAS)
    passo(em(SEGUNDA, 8), mundo.deps())
    assert any("nenhuma serve" in m and "quatro temas" in m for m in caplog.messages)


def test_um_tema_que_serve_nao_gera_o_alerta(mundo, caplog):
    caplog.set_level("WARNING", logger="rotina")
    mundo.modelo.temas_sem_pauta = {"ia", "sites", "ecommerce"}
    passo(em(SEGUNDA, 8), mundo.deps())
    assert not any("quatro temas" in m for m in caplog.messages)


def test_amostra_grava_as_chamadas_com_os_motivos_de_cada_tentativa(mundo, tmp_path):
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(SEGUNDA, 8))
    pasta = tmp_path / "amostras"
    preparo.amostra(SEGUNDA, deps, pasta)
    dados = json.loads((pasta / "2026-11-23" / preparo.NOME_CHAMADAS).read_text())
    tipos = [c["tipo"] for c in dados["chamadas"]]
    assert tipos[:2] == ["escolha", "escrita"] and "juiz" in tipos and tipos[-1] == "tentativa"
    assert dados["chamadas"][-1]["motivos"] == []


def test_amostra_que_reprova_grava_as_chamadas_mesmo_assim(mundo, tmp_path):
    mundo.modelo.invalido = True
    deps = replace(mundo.deps(), telegram=None, relogio=lambda: em(SEGUNDA, 8))
    pasta = tmp_path / "amostras"
    with pytest.raises(preparo.DiaSemConteudo):
        preparo.amostra(SEGUNDA, deps, pasta)
    dados = json.loads((pasta / "2026-11-23" / preparo.NOME_CHAMADAS).read_text())
    tentativas = [c for c in dados["chamadas"] if c["tipo"] == "tentativa"]
    # As da notícia e as do perene de reserva, que também reprova.
    assert len(tentativas) == 2 * config.TENTATIVAS_DE_ROTEIRO
    assert all("fora do esquema" in t["motivos"][0] for t in tentativas)
