"""Testa as novas chances do preparo: erro inesperado tenta de novo a cada 15 minutos, no máximo
MAX_TENTATIVAS_DE_PREPARO vezes no dia, com um aviso na primeira falha e outro na desistência; falha prevista não é
repetida; a peça já aprovada é reaproveitada; roteiro de notícia reprovado cai para o perene de reserva.
Consome o mundo falso de test_rotina (registro SQLite real em tmp_path); nenhuma rede.
"""
from dataclasses import replace
from types import SimpleNamespace
from datetime import timedelta

import pytest
import requests

import aprovacao
import config
import fidelidade
import montagem
import preparo
import reparo
import rotina
import roteiro
import travas
from fontes import FONTES
from modelos import FalhaPrevista
from modelo_teimoso import ClienteTeimoso
from test_rotina import (ARTIGO_BLOG, CATEGORIA_RESUMO, ROTEIRO, SABADO, SEGUNDA, ModeloFalso, em, mundo,  # noqa: F401
                         passo, rodar)


class ModeloFora(ModeloFalso):
    """A API do modelo cai nas primeiras `falhas` chamadas."""

    def __init__(self, falhas):
        super().__init__()
        self.falhas = falhas

    def responder(self, sistema, usuario, esquema):
        if self.falhas:
            self.falhas -= 1
            raise ConnectionError("api fora")
        return super().responder(sistema, usuario, esquema)


def avisos_de_nova_tentativa(mundo):
    return sum(t.startswith(rotina.TEXTO_PREPARO_VAI_REPETIR.split("{")[0]) for t in mundo.telegram.textos)


def a_cada_5_minutos(inicio, fim):
    momento = inicio
    while momento <= fim:
        yield momento
        momento += timedelta(minutes=5)


def test_erro_passageiro_tenta_de_novo_15_minutos_depois_e_envia_a_previa(mundo):
    mundo.modelo = ModeloFora(falhas=1)
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "PREPARANDO" and avisos_de_nova_tentativa(mundo) == 1
    rodar(deps, em(SEGUNDA, 8, 5), em(SEGUNDA, 8, 10))
    assert mundo.dia(SEGUNDA)["estado"] == "PREPARANDO" and mundo.telegram.previas_enviadas == 0
    passo(em(SEGUNDA, 8, 15), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.telegram.previas_enviadas == 1
    assert avisos_de_nova_tentativa(mundo) == 1 and mundo.dia(SEGUNDA)["detalhe"] is None


def test_erro_que_nao_passa_desiste_na_ultima_tentativa_com_um_aviso_so_de_cada(mundo):
    mundo.modelo = ModeloFora(falhas=10_000)
    deps = mundo.deps()
    rodar(deps, *a_cada_5_minutos(em(SEGUNDA, 8), em(SEGUNDA, 11, 30)))
    dia = mundo.dia(SEGUNDA)
    tentativas = config.MAX_TENTATIVAS_DE_PREPARO
    assert dia["estado"] == "SEM_POST" and mundo.telegram.previas_enviadas == 0
    assert dia["falhas_de_preparo"] == tentativas and avisos_de_nova_tentativa(mundo) == 1
    desistencia = [t for t in mundo.telegram.textos if t.startswith("Não consegui preparar")]
    assert len(desistencia) == 1 and "ConnectionError" in desistencia[0]
    assert f"{tentativas} tentativas" in desistencia[0]


def test_a_contagem_de_tentativas_sobrevive_a_reinicio(mundo):
    mundo.modelo = ModeloFora(falhas=10_000)
    for minuto in (0, 15, 30):  # um processo novo a cada passo: só o registro lembra quantas já foram
        passo(em(SEGUNDA, 8, minuto), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "SEM_POST"
    assert mundo.dia(SEGUNDA)["falhas_de_preparo"] == config.MAX_TENTATIVAS_DE_PREPARO


def test_falha_prevista_e_repetida_dentro_do_mesmo_teto_e_o_aviso_traz_a_mensagem(mundo):
    mundo.video.erro_ao_gerar = FalhaPrevista("captura.mjs falhou (código 1): Chrome não abriu em /usr/bin/chromium")
    deps = mundo.deps()
    rodar(deps, *a_cada_5_minutos(em(SEGUNDA, 8), em(SEGUNDA, 9, 30)))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and dia["falhas_de_preparo"] == config.MAX_TENTATIVAS_DE_PREPARO
    assert avisos_de_nova_tentativa(mundo) == 1
    textos = [t for t in mundo.telegram.textos if "Chrome não abriu" in t]
    assert len(textos) == 2 and not any("/usr/bin" in t for t in textos)  # o de repetir e o da desistência


def test_falha_prevista_passageira_nao_custa_o_dia(mundo):
    mundo.video.erro_ao_gerar = FalhaPrevista("captura.mjs falhou (código 1): Chrome caiu")
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "PREPARANDO"
    mundo.video.erro_ao_gerar = None
    passo(em(SEGUNDA, 8, 15), deps)
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO" and mundo.telegram.previas_enviadas == 1


def test_falha_do_video_repetida_nao_chama_o_modelo_de_novo_no_dia_inteiro(mundo):
    """Teto de chamadas do dia recalculado: com o roteiro aprovado gravado, as repetições custam zero ao modelo."""
    mundo.video.erro_ao_gerar = FalhaPrevista("captura.mjs falhou (código 1): Chrome caiu")
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    depois_da_primeira = len(mundo.modelo.chamadas)
    rodar(deps, *a_cada_5_minutos(em(SEGUNDA, 8, 5), em(SEGUNDA, 10)))
    assert len(mundo.modelo.chamadas) == depois_da_primeira and mundo.dia(SEGUNDA)["estado"] == "SEM_POST"


def test_erro_perto_do_limite_das_11h_nao_agenda_nova_tentativa(mundo):
    mundo.modelo = ModeloFora(falhas=10_000)
    passo(em(SEGUNDA, 10, 50), mundo.deps())  # a próxima seria às 11h05: já não deixaria a manhã à dona
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "SEM_POST" and dia["falhas_de_preparo"] == 1 and avisos_de_nova_tentativa(mundo) == 0


def test_nova_tentativa_depois_do_roteiro_aprovado_retoma_do_video_sem_chamar_o_modelo(mundo):
    mundo.video.erro_ao_gerar = RuntimeError("disco cheio")
    deps = mundo.deps()
    passo(em(SEGUNDA, 8), deps)
    gravado = mundo.dia(SEGUNDA)
    chamadas_antes = len(mundo.modelo.chamadas)
    assert gravado["estado"] == "PREPARANDO" and gravado["roteiro"] and chamadas_antes > 0
    mundo.video.erro_ao_gerar = None
    passo(em(SEGUNDA, 8, 15), deps)
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["video"] and mundo.telegram.previas_enviadas == 1
    assert len(mundo.modelo.chamadas) == chamadas_antes
    assert (dia["roteiro"], dia["url"], dia["titulo"], dia["tipo"], dia["sensivel"], dia["texto_fonte"]) == (
        gravado["roteiro"], gravado["url"], gravado["titulo"], gravado["tipo"], gravado["sensivel"],
        gravado["texto_fonte"])


def test_nova_tentativa_mantem_a_reserva_e_a_marca_sensivel_do_dia(mundo):
    mundo.modelo = ModeloQueReprovaANoticia()
    mundo.video.erro_ao_gerar = RuntimeError("disco cheio")
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.video.erro_ao_gerar = None
    passo(em(SEGUNDA, 8, 15), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["tipo"] == "perene" and "99" in dia["motivo_reserva"] and dia["sensivel"] == 0
    assert mundo.telegram.previas[0]["texto"].startswith(preparo.TEXTO_RESERVA.split("{")[0])


def test_roteiro_gravado_ilegivel_nao_e_reaproveitado():
    assert preparo.conteudo_gravado({"roteiro": "{não é json"}) is None
    assert preparo.conteudo_gravado({"roteiro": None}) is None
    assert preparo.conteudo_gravado({}) is None


def test_reinicio_durante_a_espera_nao_antecipa_a_tentativa(mundo):
    mundo.modelo = ModeloFora(falhas=1)
    passo(em(SEGUNDA, 8), mundo.deps())
    passo(em(SEGUNDA, 8, 10), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "PREPARANDO"
    passo(em(SEGUNDA, 8, 15), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"


def test_preparo_interrompido_depois_de_uma_falha_ainda_tem_a_sua_chance(mundo):
    mundo.modelo = ModeloFora(falhas=1)
    passo(em(SEGUNDA, 8), mundo.deps())
    mundo.registro.gravar_dia(SEGUNDA, versao=2, preparo_retentar_em=None)  # a 2ª tentativa morreu no meio
    passo(em(SEGUNDA, 8, 30), mundo.deps())
    assert mundo.dia(SEGUNDA)["estado"] == "AGUARDANDO"


class ModeloQueReprovaANoticia(ModeloFalso):
    """O roteiro da notícia nunca passa nas travas (inventa um número); o do artigo do blog passa."""

    def responder(self, sistema, usuario, esquema):
        resposta = super().responder(sistema, usuario, esquema)
        if "fato_texto" in esquema["properties"] and "artigo do próprio blog" not in sistema:
            resposta = {**resposta, "contexto_texto": "A novidade chega a 99 países e mira lojas pequenas."}
        return resposta


def test_roteiro_de_noticia_reprovado_cai_para_o_perene_de_reserva(mundo):
    mundo.modelo = ModeloQueReprovaANoticia()
    passo(em(SEGUNDA, 8), mundo.deps())
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["tipo"] == "perene" and dia["url"] == ARTIGO_BLOG["link"]
    assert dia["sensivel"] == 0 and "99" in dia["motivo_reserva"]
    texto = mundo.telegram.previas[0]["texto"]
    assert texto.startswith(preparo.TEXTO_RESERVA.split("{")[0]) and "Acme lança busca" in texto
    assert aprovacao.TEXTO_PAUTA_SENSIVEL not in texto
    primeira_de_ia = next(i for i, fonte in enumerate(FONTES) if fonte.tema == "ia")
    assert mundo.registro.url_indisponivel(f"https://noticia.exemplo/ia/{primeira_de_ia}", SEGUNDA + timedelta(days=1))


def test_reserva_silenciosa_publica_como_dia_comum(mundo):
    mundo.modelo = ModeloQueReprovaANoticia()
    rodar(mundo.deps(), em(SEGUNDA, 8), em(SEGUNDA, 12))
    assert mundo.dia(SEGUNDA)["estado"] == "PUBLICADO"


def test_teto_de_chamadas_do_preparo_com_noticia_reprovada_e_reserva(mundo, monkeypatch):
    """Pior caso de um preparo: 3 escolhas em cada um dos 4 temas (a última matéria do último tema é a única que dá
    para ler), o roteiro da notícia no teto e reprovado, e o perene de reserva também no teto: 12 + 236 + 236 = 484.
    Cada nova tentativa depois de erro inesperado custa no máximo isto de novo, e o dia tem no máximo
    MAX_TENTATIVAS_DE_PREPARO delas (a peça já aprovada não volta ao modelo)."""
    candidatas = {tema: [preparo.Noticia(f"https://noticia.exemplo/{tema}/{i}", "t", "r", "V", tema, em(SEGUNDA, 6))
                         for i in range(preparo.MAX_MATERIAS_ILEGIVEIS)] for tema in preparo.TEMAS}
    monkeypatch.setattr(preparo.coleta, "candidatas", lambda tema, *_: list(candidatas[tema]))
    legivel = candidatas[preparo.TEMAS[-1]][-1].url
    ler_de_verdade = preparo.coleta.baixar_texto

    def baixar_texto(url, baixar):
        if url.startswith("https://noticia.exemplo/") and url != legivel:
            raise requests.ConnectionError("fora do ar")
        return ler_de_verdade(url, baixar)

    monkeypatch.setattr(preparo.coleta, "baixar_texto", baixar_texto)
    pior = {**ROTEIRO, "fazer_passos": ["Teste a ferramenta"] * travas.PASSOS[1]}
    modelo = ClienteTeimoso(pior)
    with pytest.raises(preparo.DiaSemConteudo) as erro:
        preparo.montar_conteudo(SEGUNDA, em(SEGUNDA, 8), replace(mundo.deps(), cliente_modelo=modelo))
    assert legivel in erro.value.recusadas
    noticia = preparo.Noticia("https://blog/x", "t", "", "V", "ia", em(SEGUNDA, 6))
    campos = fidelidade.campos_conferidos(travas.textos_do_modelo(
        roteiro._montar_roteiro({**pior, "veiculo": "V"}, noticia, "perene")))
    por_tentativa = (1 + roteiro.RODADAS_DE_REPARO + len(campos)
                     + reparo.REPAROS_POR_TENTATIVA * (1 + len(campos)))
    teto_do_roteiro = config.TENTATIVAS_DE_ROTEIRO * por_tentativa
    escolhas = len(preparo.TEMAS) * preparo.MAX_MATERIAS_ILEGIVEIS
    assert modelo.chamadas == escolhas + 2 * teto_do_roteiro == 484
    assert config.MAX_TENTATIVAS_DE_PREPARO * modelo.chamadas == 3 * 484 == 1452  # teto do dia, sem refazimento


def test_preparo_comeca_as_7h30_e_a_previa_espera_as_8h(mundo):
    deps = mundo.deps()
    rodar(deps, em(SEGUNDA, 7, 30), em(SEGUNDA, 7, 45))
    dia = mundo.dia(SEGUNDA)
    assert dia["estado"] == "AGUARDANDO" and dia["video"] and mundo.telegram.previas_enviadas == 0
    passo(em(SEGUNDA, 8), deps)
    assert mundo.telegram.previas_enviadas == 1 and mundo.dia(SEGUNDA)["previa_enviada"] == 1


def test_preparo_que_fica_pronto_depois_das_8h_envia_na_hora(mundo):
    mundo.video.minutos_por_video = 40  # o preparo das 7h30 termina às 8h10
    passo(em(SEGUNDA, 7, 30), mundo.deps())
    passo(em(SEGUNDA, 8, 10), mundo.deps())
    assert mundo.telegram.previas_enviadas == 1


def test_fila_do_perene_pede_cem_posts_sem_a_categoria_de_resumo(mundo):
    pedidos = []
    deps = replace(mundo.deps(), baixar=lambda url: pedidos.append(url) or mundo.rede(url))
    passo(em(SABADO, 8), deps)
    (fila,) = [url for url in pedidos if "/wp-json/wp/v2/posts" in url]
    assert fila == preparo.url_da_fila(CATEGORIA_RESUMO)
    assert "per_page=100" in fila and f"categories_exclude={CATEGORIA_RESUMO}" in fila
    assert "categories" in fila.split("_fields=")[1]  # o filtro de dentro do código ainda lê as categorias


def test_nova_tentativa_nao_regrava_o_tipo_planejado_sobre_o_do_conteudo_ja_gravado(mundo, monkeypatch):
    mundo.modelo = ModeloQueReprovaANoticia()
    mundo.video.erro_ao_gerar = RuntimeError("disco cheio")
    passo(em(SEGUNDA, 8), mundo.deps())
    assert mundo.dia(SEGUNDA)["tipo"] == "perene"  # reserva de uma segunda: o tipo gravado não é o da agenda

    def morre(*argumentos):
        raise SystemExit("o processo morreu entre o início da tentativa e a gravação do conteúdo")

    monkeypatch.setattr(montagem, "_gravar_conteudo", morre)
    with pytest.raises(SystemExit):
        montagem.preparar(SEGUNDA, mundo.deps(), em(SEGUNDA, 8, 15))
    assert mundo.dia(SEGUNDA)["tipo"] == "perene"


def _deps_do_escolher():
    return SimpleNamespace(baixar=None, cliente_modelo=ModeloFalso())


def _noticias(veiculo, *urls):
    return [preparo.Noticia(url, "t", "r", veiculo, "ecommerce", em(SEGUNDA, 6)) for url in urls]


def test_pagina_de_patrocinado_e_pulada_como_a_ilegivel_e_a_proxima_candidata_serve(monkeypatch):
    patrocinada = "<html><body><article>" + "".join(f"<p>Texto {i} da matéria patrocinada.</p>" for i in range(60))
    patrocinada += "<p>Sponsor content is created on behalf of Acme.</p></article></body></html>"
    boa = "<html><body><article>" + "".join(f"<p>Texto {i} da matéria de verdade.</p>" for i in range(60))
    paginas = {"https://v/1": patrocinada, "https://v/2": boa + "</article></body></html>"}
    noticias = _noticias("Digital Commerce 360", *paginas)
    deps = SimpleNamespace(baixar=lambda url: paginas[url].encode(), cliente_modelo=ModeloFalso())
    achado = preparo._primeira_legivel(noticias, "ecommerce", deps)
    assert achado.escolha.noticia.url == "https://v/2"


def test_materia_curta_demais_e_pulada_como_ilegivel(monkeypatch):
    curta = "<html><body><article><p>Nota de versão com uma linha só.</p></article></body></html>"
    longa = "<html><body><article>" + "".join(f"<p>Texto {i} da matéria completa.</p>" for i in range(80))
    paginas = {"https://v/1": curta, "https://v/2": longa + "</article></body></html>"}
    deps = SimpleNamespace(baixar=lambda url: paginas[url].encode(), cliente_modelo=ModeloFalso())
    achado = preparo._primeira_legivel(_noticias("Vercel", *paginas), "sites", deps)
    assert achado.escolha.noticia.url == "https://v/2"


def test_candidata_cujo_texto_nao_baixa_e_pulada_sem_derrubar_o_dia(monkeypatch):
    longa = ("<html><body><article>" + "".join(f"<p>Texto {i} da matéria completa.</p>" for i in range(80))
             + "</article></body></html>")

    def baixar(url):
        if url.endswith("1"):
            raise requests.HTTPError("403")
        return longa.encode()

    deps = SimpleNamespace(baixar=baixar, cliente_modelo=ModeloFalso())
    achado = preparo._primeira_legivel(_noticias("Retail", "https://v/1", "https://v/2"), "ecommerce", deps)
    assert achado.escolha.noticia.url == "https://v/2"
