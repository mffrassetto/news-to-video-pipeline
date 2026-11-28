"""Testa a geração do HTML, do vídeo e da capa, e as travas técnicas do resultado.
Consome video.py e os tipos de modelos.py; os testes de integração abrem o Chrome
e o ffmpeg de verdade (cada vídeo leva cerca de dois minutos).
"""
import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

import config
import video
from modelos import Resumo, Roteiro
from travas import LIMITES
from video import conferir, gerar, gerar_capa, html_do_resumo, html_do_roteiro

ROTEIRO_OK = Roteiro(
    rotulo="IA no e-commerce",
    capa_titulo="Acme lança busca com IA para lojas virtuais",
    capa_apoio="Recurso promete cadastro de produtos mais rápido para lojistas.",
    fato_titulo="O que aconteceu",
    fato_texto="A Acme apresentou uma busca com IA pensada para quem vende online. "
               "A empresa diz que o cadastro fica 30% mais curto.",
    veiculo="Veículo Teste",
    contexto_titulo="Por que importa",
    contexto_texto="A novidade chega a 12 países e mira lojas pequenas, de equipe enxuta.",
    impacto_titulo="O que muda para você",
    impacto_itens=[("Tempo", "Menos horas cadastrando produtos."),
                   ("Custo", "Sem cobrança extra no início."),
                   ("Busca", "Cliente acha o produto mais fácil.")],
    fazer_titulo="O que fazer agora",
    fazer_passos=["Teste a ferramenta", "Compare o tempo de cadastro"],
    chamada="Siga a mffwebagency para mais conteúdo relevante para o seu negócio no digital.",
    legenda="A Acme lançou uma busca com IA para lojas virtuais.",
    hashtags=["ecommerce", "ia", "lojavirtual", "mff"],
    fontes=["https://v/materia"],
)

RESUMO_OK = Resumo(
    capa_titulo="A semana em tecnologia para lojistas",
    itens=[("Veículo A", "Acme lança busca com IA"), ("Veículo B", "Nova regra para o Pix"),
           ("Veículo C", "Plataforma muda o checkout"), ("Veículo D", "Hospedagem fica mais barata")],
    legenda="Resumo da semana.",
    hashtags=["resumo", "ia", "sites", "mff"],
    fontes=["https://v/materia"],
    artigo_titulo="Resumo da semana",
    artigo_descricao="As quatro notícias da semana.",
    artigo_markdown="Texto do artigo.",
)


def no_limite(chave: str) -> str:
    """Texto de letras largas com exatamente o limite de caracteres de travas.LIMITES[chave]."""
    base = "Webmaster Mudanças Quem Mostra Wmm "
    return (base * LIMITES[chave])[:LIMITES[chave]]


# Pior caso aceito pelas travas: todo campo de tela com o tamanho máximo.
ROTEIRO_NO_LIMITE = replace(
    ROTEIRO_OK,
    rotulo=no_limite("rotulo"), capa_titulo=no_limite("capa_titulo"), capa_apoio=no_limite("capa_apoio"),
    fato_titulo=no_limite("titulo"), fato_texto=no_limite("texto"),
    contexto_titulo=no_limite("titulo"), contexto_texto=no_limite("texto"),
    impacto_titulo=no_limite("titulo"), fazer_titulo=no_limite("titulo"),
    impacto_itens=[(no_limite("impacto_termo"), no_limite("impacto_texto"))] * 3,
    fazer_passos=[no_limite("passo")] * 3,
)


def roteiro(**alteracoes) -> Roteiro:
    return replace(ROTEIRO_OK, **alteracoes)


def duracoes(html: str) -> list[float]:
    return [float(d) for d in re.findall(r'data-duracao="([\d.]+)"', html)]


def dimensoes(arquivo) -> str:
    saida = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "csv=p=0",
         "-show_entries", "stream=width,height,codec_name", str(arquivo)],
        capture_output=True, text=True, check=True).stdout
    return saida.strip()


def test_html_tem_seis_telas_e_escapa_o_texto():
    html = html_do_roteiro(roteiro(capa_titulo="A <b> & C"))
    assert html.count('class="cena') == 6
    assert "A &lt;b&gt; &amp; C" in html
    assert "<b>" not in html


def test_duracoes_somam_25_6_segundos():
    assert sum(duracoes(html_do_roteiro(ROTEIRO_OK))) == pytest.approx(25.6)


def test_resumo_tem_capa_quatro_noticias_e_chamada():
    html = html_do_resumo(RESUMO_OK)
    assert html.count('class="cena') == 6
    assert sum(duracoes(html)) == pytest.approx(25.6)
    assert "Notícia 4 de 4" in html and "Fonte: Veículo D" in html
    assert "Link na bio" in html


def test_cada_tela_tem_rodape_com_contador_e_ao_menos_duas_animacoes():
    for html in (html_do_roteiro(ROTEIRO_OK), html_do_resumo(RESUMO_OK)):
        telas = html.split('<section class="cena')[1:]
        assert len(telas) == 6
        for n, tela in enumerate(telas, start=1):
            assert f"{n:02d} / 06" in tela and "mffwebagency" in tela
            assert tela.count("anima ") >= 2


def test_roteiro_mapeia_os_campos_nas_telas():
    html = html_do_roteiro(ROTEIRO_OK)
    for esperado in ("O fato", "Fonte: Veículo Teste", "Por que importa",
                     "O que muda para a sua empresa", "Tempo", "O que fazer",
                     ROTEIRO_OK.chamada, ROTEIRO_OK.rotulo):
        assert esperado in html
    assert html.count('class="numero') == 2 and html.count('class="elo') == 1


def test_cada_tela_tem_duas_animacoes_mesmo_com_um_unico_passo():
    telas = html_do_roteiro(roteiro(fazer_passos=["Teste a ferramenta"])).split('<section class="cena')[1:]
    assert telas[4].count("anima ") >= 2


def test_fonte_do_veiculo_aparece_em_corpo_legivel():
    for html in (html_do_roteiro(ROTEIRO_OK), html_do_resumo(RESUMO_OK)):
        assert 'class="fonte' in html
    estilo = (video.MOLDES / "_estilo.css.j2").read_text(encoding="utf-8")
    assert int(re.search(r"--t-fonte:\s*(\d+)px", estilo).group(1)) >= 32


def test_resumo_exige_exatamente_quatro_itens():
    with pytest.raises(ValueError, match="exatamente 4 itens"):
        html_do_resumo(replace(RESUMO_OK, itens=RESUMO_OK.itens[:3]))


def test_pagina_temporaria_leva_a_fonte_e_nao_toca_em_moldes():
    antes = sorted(p.name for p in video.MOLDES.iterdir())
    with video._pagina_temporaria("<p>oi</p>") as pagina:
        assert pagina.read_text(encoding="utf-8") == "<p>oi</p>"
        assert (pagina.parent / "fontes" / "space-grotesk-var.woff2").exists()
        assert video.MOLDES not in pagina.parents
    assert not pagina.exists()
    assert sorted(p.name for p in video.MOLDES.iterdir()) == antes


SONDA_OK = {"width": 1080, "height": 1920, "r_frame_rate": "30/1", "duration": 25.6}


def test_motivos_tecnicos_aprova_a_sonda_certa():
    assert video._motivos_tecnicos(SONDA_OK) == []


@pytest.mark.parametrize("alteracao, trecho", [
    ({"width": 720, "height": 1280}, "720x1280"),
    ({"r_frame_rate": "25/1"}, "25/1"),
    ({"duration": 12.0}, "duração 12.0"),
    ({"duration": 41.0}, "duração 41.0"),
])
def test_motivos_tecnicos_reprova_formato_taxa_e_duracao(alteracao, trecho):
    motivos = video._motivos_tecnicos({**SONDA_OK, **alteracao})
    assert len(motivos) == 1 and trecho in motivos[0]


def relatorio_em(tmp_path, conteudo) -> Path:
    arquivo = tmp_path / "relatorio.json"
    arquivo.write_text(conteudo if isinstance(conteudo, str) else json.dumps(conteudo), encoding="utf-8")
    return arquivo


def telas(*estouros: bool) -> list[dict]:
    return [{"tela": n, "estoura": e} for n, e in enumerate(estouros, start=1)]


@pytest.fixture
def sonda_ok(monkeypatch):
    monkeypatch.setattr(video, "_sondar", lambda mp4: SONDA_OK)


def test_conferir_lista_as_telas_que_estouram(tmp_path, sonda_ok):
    relatorio = relatorio_em(tmp_path, telas(False, True, False, False, True, False))
    motivos = conferir(tmp_path / "v.mp4", relatorio)
    assert [m[:6] for m in motivos] == ["tela 2", "tela 5"] and all("estoura" in m for m in motivos)


def test_conferir_aprova_seis_telas_sem_estouro(tmp_path, sonda_ok):
    assert conferir(tmp_path / "v.mp4", relatorio_em(tmp_path, telas(*[False] * 6))) == []


@pytest.mark.parametrize("conteudo", [
    [], telas(False, False, False), telas(*[False] * 7), "{nao e json",
    [{"tela": n} for n in range(1, 7)], [{"tela": n, "estoura": "nao"} for n in range(1, 7)],
    {"estoura": False}, [1, 2, 3, 4, 5, 6],
])
def test_conferir_reprova_relatorio_malformado(tmp_path, sonda_ok, conteudo):
    motivos = conferir(tmp_path / "v.mp4", relatorio_em(tmp_path, conteudo))
    assert len(motivos) == 1 and "relatório" in motivos[0]


def test_conferir_reprova_relatorio_ausente(tmp_path, sonda_ok):
    motivos = conferir(tmp_path / "v.mp4", tmp_path / "nao-existe.json")
    assert len(motivos) == 1 and "relatório" in motivos[0]


def test_captura_com_saida_de_erro_levanta_com_a_mensagem_do_node(monkeypatch):
    monkeypatch.setattr(video, "navegador", lambda: "/chrome")
    monkeypatch.setattr(video.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, stdout="", stderr="Chrome nao abriu"))
    with pytest.raises(RuntimeError, match="código 1.*Chrome nao abriu"):
        video._rodar_captura(["pagina.html"])


def test_captura_que_passa_do_tempo_levanta_erro_claro(monkeypatch):
    def estoura_o_tempo(*args, **kwargs):
        assert kwargs["timeout"] == video.TEMPO_LIMITE_S == 600
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])
    monkeypatch.setattr(video, "navegador", lambda: "/chrome")
    monkeypatch.setattr(video.subprocess, "run", estoura_o_tempo)
    with pytest.raises(RuntimeError, match="passou de 600 s"):
        video._rodar_captura(["pagina.html"])


def test_abrir_em_branco_roda_a_captura_de_uma_pagina_vazia_com_tempo_curto(monkeypatch):
    chamadas = []

    def captura(argumentos, tempo_limite_s=video.TEMPO_LIMITE_S):
        chamadas.append((argumentos, tempo_limite_s, Path(argumentos[0]).read_text(encoding="utf-8")))

    monkeypatch.setattr(video, "_rodar_captura", captura)
    video.abrir_em_branco()
    (argumentos, tempo, pagina), = chamadas
    assert argumentos[1] == "--imagem" and tempo == video.TEMPO_DA_ABERTURA_S < video.TEMPO_LIMITE_S
    assert "<body></body>" in pagina


def test_captura_com_tempo_proprio_usa_esse_tempo(monkeypatch):
    def estoura_o_tempo(*args, **kwargs):
        assert kwargs["timeout"] == 7
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])
    monkeypatch.setattr(video, "navegador", lambda: "/chrome")
    monkeypatch.setattr(video.subprocess, "run", estoura_o_tempo)
    with pytest.raises(RuntimeError, match="passou de 7 s"):
        video._rodar_captura(["pagina.html"], tempo_limite_s=7)


def test_navegador_usa_chrome_path_quando_definido(monkeypatch):
    monkeypatch.setenv("CHROME_PATH", "/opt/chrome")
    assert video.navegador() == "/opt/chrome"


def test_navegador_sem_variavel_e_sem_chrome_do_macos_levanta_erro(monkeypatch, tmp_path):
    monkeypatch.delenv("CHROME_PATH", raising=False)
    monkeypatch.setattr(video, "CHROME_MACOS", tmp_path / "nao-existe")
    with pytest.raises(RuntimeError, match="CHROME_PATH"):
        video.navegador()


# ---------- duração vinda da fala e conferência do áudio

def test_html_usa_as_duracoes_calculadas_no_lugar_das_do_molde():
    calculadas = (3.4, 6.0, 4.8, 4.8, 7.5, 3.4)
    assert duracoes(html_do_roteiro(ROTEIRO_OK, calculadas)) == list(calculadas)
    assert duracoes(html_do_resumo(RESUMO_OK, calculadas)) == list(calculadas)


def test_html_sem_duracoes_mantem_o_molde_de_25_6_segundos():
    assert duracoes(html_do_roteiro(ROTEIRO_OK)) == list(video.DURACOES)


def test_ultima_tela_do_resumo_le_a_chamada_de_config():
    assert f"<span>{config.CHAMADA_LINK_NA_BIO}</span>" in html_do_resumo(RESUMO_OK)


def ffmpeg(*argumentos) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *argumentos], check=True)


def mp4_sintetico(destino: Path, duracao_video: float, duracao_audio: float | None,
                  volume: float = 1.0) -> Path:
    """Vídeo 1080x1920 30 fps de cor lisa e, se pedido, áudio de tom com o volume dado."""
    entradas = ["-f", "lavfi", "-i", f"color=c=black:s=1080x1920:r=30:d={duracao_video}"]
    if duracao_audio is not None:
        entradas += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duracao_audio}",
                     "-af", f"volume={volume}", "-c:a", "aac"]
    ffmpeg(*entradas, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(destino))
    return destino


def conferir_com_audio(tmp_path, esperada=None, **mp4):
    arquivo = mp4_sintetico(tmp_path / "v.mp4", **mp4)
    relatorio = relatorio_em(tmp_path, telas(*[False] * 6))
    return conferir(arquivo, relatorio, audio=True, duracao_esperada_s=esperada or mp4["duracao_video"])


def test_conferir_com_audio_aprova_video_de_40_s_com_audio_do_mesmo_tamanho(tmp_path):
    assert conferir_com_audio(tmp_path, duracao_video=40.0, duracao_audio=40.0, volume=3.0) == []


def test_conferir_com_audio_exige_o_fluxo_de_audio(tmp_path):
    motivos = conferir_com_audio(tmp_path, duracao_video=25.0, duracao_audio=None)
    assert motivos == ["sem fluxo de áudio"]


def test_conferir_com_audio_reprova_audio_de_duracao_diferente(tmp_path):
    motivos = conferir_com_audio(tmp_path, duracao_video=25.0, duracao_audio=24.5, volume=3.0)
    assert len(motivos) == 1 and "duração do áudio" in motivos[0]


def test_conferir_com_audio_reprova_silencio(tmp_path):
    motivos = conferir_com_audio(tmp_path, duracao_video=25.0, duracao_audio=25.0, volume=0.0)
    assert len(motivos) == 1 and "silêncio" in motivos[0]


def test_conferir_reprova_duracao_que_nao_e_a_planejada_por_quadros_a_mais_e_a_menos(tmp_path):
    quadro = 1 / video.FPS
    for esperada in (30.0 + 2 * quadro, 30.0 - 2 * quadro):
        motivos = conferir_com_audio(tmp_path, esperada=esperada, duracao_video=30.0, duracao_audio=30.0, volume=3.0)
        assert len(motivos) == 1 and "planejada" in motivos[0]


def test_conferir_aceita_meio_quadro_de_diferenca(tmp_path):
    esperada = 30.0 + 0.5 / video.FPS
    assert conferir_com_audio(tmp_path, esperada=esperada, duracao_video=30.0, duracao_audio=30.0, volume=3.0) == []


def test_conferir_reprova_acima_do_teto_mesmo_com_a_duracao_planejada_certa(tmp_path):
    teto = config.TETO_VIDEO_S
    motivos = conferir_com_audio(tmp_path, duracao_video=teto + 2, duracao_audio=teto + 2, volume=3.0)
    assert len(motivos) == 1 and "teto" in motivos[0]


def test_falha_ao_medir_o_audio_vira_motivo_e_nao_excecao(tmp_path, monkeypatch):
    import mixagem
    arquivo = mp4_sintetico(tmp_path / "v.mp4", 25.0, 25.0, 3.0)
    relatorio = relatorio_em(tmp_path, telas(*[False] * 6))

    def trava(*argumentos):
        raise mixagem.FalhaMixagem("ffmpeg passou do tempo")
    for medida in ("medir_volume", "duracoes_dos_fluxos"):
        monkeypatch.setattr(mixagem, medida, trava)
        motivos = conferir(arquivo, relatorio, audio=True, duracao_esperada_s=25.0)
        assert any("não consegui medir o áudio" in m for m in motivos)
        monkeypatch.undo()


def test_falha_ao_sondar_o_video_vira_motivo_e_nao_excecao(tmp_path):
    (tmp_path / "v.mp4").write_bytes(b"nao e video")
    motivos = conferir(tmp_path / "v.mp4", relatorio_em(tmp_path, telas(*[False] * 6)))
    assert any("não consegui ler o vídeo" in m for m in motivos)


def test_conferir_sem_audio_continua_pedindo_20_a_35_s(sonda_ok, tmp_path):
    relatorio = relatorio_em(tmp_path, telas(*[False] * 6))
    assert conferir(tmp_path / "v.mp4", relatorio) == []


@pytest.mark.integracao
def test_gera_video_dentro_das_travas(tmp_path):
    mp4 = gerar(html_do_roteiro(ROTEIRO_OK), tmp_path / "v.mp4")
    assert conferir(mp4, tmp_path / "relatorio.json") == []


@pytest.mark.integracao
def test_texto_nos_limites_das_travas_nao_estoura(tmp_path):
    mp4 = gerar(html_do_roteiro(ROTEIRO_NO_LIMITE), tmp_path / "v.mp4")
    assert conferir(mp4, tmp_path / "relatorio.json") == []


@pytest.mark.integracao
def test_texto_que_estoura_e_reprovado(tmp_path):
    mp4 = gerar(html_do_roteiro(roteiro(fato_texto="palavra " * 120)), tmp_path / "v.mp4")
    motivos = conferir(mp4, tmp_path / "relatorio.json")
    assert any("estoura" in m and "tela 2" in m for m in motivos)
    relatorio = json.loads((tmp_path / "relatorio.json").read_text())
    assert [t["estoura"] for t in relatorio] == [False, True, False, False, False, False]


@pytest.mark.integracao
def test_capa_e_1200x675(tmp_path):
    capa = gerar_capa("Acme lança busca com IA para lojas virtuais", "IA no e-commerce",
                      tmp_path / "capa.jpg")
    assert dimensoes(capa) == "mjpeg,1200,675"
