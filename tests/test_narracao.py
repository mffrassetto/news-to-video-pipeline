"""Testa o texto falado, a duração das cenas e a escada de velocidade da narração.
Consome narracao.py com um cliente falso que devolve tons gerados pelo ffmpeg; não usa rede.
"""
import subprocess
from functools import lru_cache

import pytest

import config
import narracao
from modelos import Resumo, Roteiro
from narracao import (Fala, FalhaDaFala, NarracaoFalhou, duracoes_das_cenas, narrar, texto_falado,
                      textos_das_cenas, velocidade_inicial)
from test_video import RESUMO_OK, ROTEIRO_OK
import video
from video import DURACOES


@lru_cache(maxsize=None)
def tom_mp3(duracao_s: float) -> bytes:
    """Um mp3 de verdade (tom senoidal) com a duração pedida."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={duracao_s}",
         "-f", "mp3", "-"], capture_output=True, check=True).stdout


class ClienteFalso:
    """Fala de 3 s por cena, dividida pela velocidade; falhas programadas por número da chamada."""

    def __init__(self, base_s=3.0, falhas=(), repetivel=True):
        self.base_s, self.falhas, self.repetivel = base_s, set(falhas), repetivel
        self.chamadas = []

    def falar(self, texto, velocidade, anterior="", proximo=""):
        self.chamadas.append({"texto": texto, "velocidade": velocidade, "anterior": anterior,
                              "proximo": proximo})
        if len(self.chamadas) in self.falhas:
            raise FalhaDaFala("erro de rede", repetivel=self.repetivel)
        return Fala(tom_mp3(round(self.base_s / velocidade, 1)), len(texto))


# ---------- texto falado

def test_pronuncia_soletra_as_tres_siglas_do_pedido():
    assert texto_falado(["A MFF faz SEO em mffwebagency."]) == (
        "A M F F faz S E Ô em M F F web agency.")


def test_pronuncia_nao_mexe_em_palavra_que_contem_a_sigla():
    assert texto_falado(["MFFlex e SEOUL continuam como estão."]) == "MFFlex e SEOUL continuam como estão."


def test_e_comercial_entre_letras_ou_palavras_vira_e():
    assert texto_falado(["A L&PM cita a Mercado & Consumo."]) == "A L e P M cita a Mercado e Consumo."


@pytest.mark.parametrize("sigla, falada", [
    ("PM", "P M"), ("CVE", "C V E"), ("CRM", "C R M"), ("MFF", "M F F"), ("TV", "T V"), ("WP", "W P"),
])
def test_sigla_de_ate_4_letras_sem_vogal_e_soletrada(sigla, falada):
    assert texto_falado([f"O {sigla} mudou."]) == f"O {falada} mudou."


@pytest.mark.parametrize("palavra", ["IA", "ONU", "SEUL", "PIX", "NRFSS", "Pm", "A"])
def test_sigla_com_vogal_ou_longa_demais_fica_como_esta(palavra):
    assert texto_falado([f"O {palavra} mudou."]) == f"O {palavra} mudou."


def test_dicionario_de_pronuncia_mora_so_em_config():
    assert {"MFF", "SEO", "mffwebagency"} <= set(config.PRONUNCIA)


def test_texto_falado_nao_le_url_hashtag_nem_fonte():
    textos = ["Título da cena", "Veja https://exemplo.com/materia agora", "#MFFWebAgency #IA",
              "Fonte: Veículo Teste"]
    assert texto_falado(textos) == "Título da cena. Veja agora."


@pytest.mark.parametrize("endereco", ["www.g1.com.br", "olhardigital.com.br/materia", "mffwebagency.com.br/blog",
                                      "exemplo.com/", "https://exemplo.com"])
def test_endereco_com_esquema_www_ou_caminho_nao_e_lido(endereco):
    assert texto_falado([f"Veja {endereco} agora"]) == "Veja agora."


@pytest.mark.parametrize("nome", ["Booking.com", "Character.ai", "Americanas.com", "Open.AI", "exemplo.com"])
def test_dominio_nu_e_nome_de_empresa_e_e_falado(nome):
    assert texto_falado([f"A {nome} mudou a regra."]) == f"A {nome} mudou a regra."


@pytest.mark.parametrize("texto,esperado", [
    ("Leia em https://exemplo.com/materia.", "Leia em."),
    ("Veja www.g1.com.br, depois decida.", "Veja, depois decida."),
    ("Nota 3.5/10 no teste.", "Nota 3.5/10 no teste."),
])
def test_endereco_sai_sem_levar_a_pontuacao_vizinha(texto, esperado):
    assert texto_falado([texto]) == esperado


def test_ranking_dentro_de_endereco_sai_com_o_endereco():
    assert texto_falado(["Veja https://exemplo.com/lista#1 e o #2 da lista."]) == "Veja e o número 2 da lista."


def test_ponto_de_fim_de_frase_nao_e_confundido_com_endereco():
    assert texto_falado(["Usa SEO.Também ajuda."]) == "Usa S E Ô.Também ajuda."


def test_hashtag_de_ranking_vira_numero_e_a_frase_segue_com_sentido():
    assert texto_falado(["O app é o #1 do mercado #IA"]) == "O app é o número 1 do mercado."


def test_texto_falado_separa_trechos_sem_duplicar_pontuacao():
    assert texto_falado(["Tempo", "Menos horas.", "Cliente acha o produto?"]) == (
        "Tempo. Menos horas. Cliente acha o produto?")


def test_pronuncia_vale_so_para_a_fala_e_a_tela_fica_intacta():
    html = video.html_do_roteiro(ROTEIRO_OK)
    assert "Siga a mffwebagency" in html and "M F F" not in html
    assert texto_falado([ROTEIRO_OK.chamada]).startswith("Siga a M F F web agency para")


def test_cada_cena_do_roteiro_fala_so_a_linha_principal():
    r = ROTEIRO_OK
    assert textos_das_cenas(r) == [
        [r.capa_titulo], [r.fato_texto], [r.contexto_texto],
        [r.impacto_titulo, "Tempo", "Custo", "Busca"], [r.fazer_titulo], [r.chamada]]


def test_o_que_fica_so_na_tela_nao_e_falado():
    falado = " ".join(t for cena in textos_das_cenas(ROTEIRO_OK) for t in cena)
    for so_na_tela in (ROTEIRO_OK.rotulo, ROTEIRO_OK.capa_apoio, ROTEIRO_OK.veiculo,
                       ROTEIRO_OK.impacto_itens[0][1], *ROTEIRO_OK.fazer_passos):
        assert so_na_tela not in falado


def test_cenas_do_resumo_leem_so_os_titulos():
    cenas = textos_das_cenas(RESUMO_OK)
    assert cenas == [[RESUMO_OK.capa_titulo], *([t] for _, t in RESUMO_OK.itens), [config.CHAMADA_LINK_NA_BIO]]


# ---------- duração das cenas

def test_cena_dura_o_maior_entre_o_molde_e_a_fala_mais_a_folga():
    duracoes = duracoes_das_cenas((3.2, 4.8, 4.8), (1.0, 6.0, 4.4))
    assert duracoes == pytest.approx((3.2, 6.4, 4.8))


def test_numero_de_falas_diferente_do_de_cenas_e_erro():
    with pytest.raises(ValueError):
        duracoes_das_cenas((3.2, 4.8), (1.0,))


def test_duracao_fecha_em_quadros_inteiros():
    for duracao in duracoes_das_cenas(DURACOES, (3.37, 5.01, 1.0, 1.0, 1.0, 1.0)):
        assert duracao * 30 == pytest.approx(round(duracao * 30), abs=1e-2)


# ---------- narrar: blocos, escada de velocidade, falhas

def test_narrar_gera_um_bloco_por_cena_e_mede_cada_mp3(tmp_path):
    cliente = ClienteFalso()
    narracao_ = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 6 and len(narracao_.arquivos) == 6
    assert all(a.exists() for a in narracao_.arquivos)
    assert narracao_.velocidade == 1.0
    assert narracao_.duracoes_cenas == pytest.approx((3.4, 4.8, 4.8, 4.8, 4.8, 3.4), abs=0.1)
    assert narracao_.caracteres == sum(len(c["texto"]) for c in cliente.chamadas)


def test_cada_bloco_recebe_o_texto_vizinho_para_manter_a_entonacao(tmp_path):
    cliente = ClienteFalso()
    narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    primeiro, segundo = cliente.chamadas[0], cliente.chamadas[1]
    assert primeiro["anterior"] == "" and primeiro["proximo"] == segundo["texto"]
    assert segundo["anterior"] == primeiro["texto"]
    assert cliente.chamadas[5]["proximo"] == ""


def velocidades_pedidas(cliente):
    return [c["velocidade"] for c in cliente.chamadas[::6]]


def test_estimativa_pela_taxa_medida_escolhe_a_velocidade_inicial():
    curtas = textos_das_cenas(ROTEIRO_OK)
    assert velocidade_inicial(curtas) == 1.0
    medias = [["x" * 85]] * 6  # 85 car / 11,5 = 7,4 s a 1.0: seis cenas de 7,8 s = 46,8 s > 45; a 1.1 cabe
    assert velocidade_inicial(medias) == 1.1
    enormes = [["x" * 400]] * 6  # nem a 1.2 cabe pela estimativa: tenta a mais rapida, uma vez
    assert velocidade_inicial(enormes) == 1.2


def test_texto_que_pela_estimativa_nao_cabe_em_1_0_comeca_direto_a_1_1(tmp_path):
    cliente = ClienteFalso(base_s=5.0)
    cenas = [["x" * 85]] * 6
    resultado = narrar(cenas, cliente, tmp_path)
    assert velocidades_pedidas(cliente) == [1.1] and resultado.velocidade == 1.1
    assert len(cliente.chamadas) == 6


def test_medicao_real_acima_do_teto_regera_na_velocidade_seguinte(tmp_path):
    cliente = ClienteFalso(base_s=7.5)  # 1.0: 6 x 7,9 = 47,4 s > 45; 1.1: 6 x 7,2 = 43,2 s cabe
    resultado = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert velocidades_pedidas(cliente) == [1.0, 1.1] and resultado.velocidade == 1.1
    assert sum(resultado.duracoes_cenas) <= config.TETO_VIDEO_S == 45.0
    assert resultado.caracteres == sum(len(c["texto"]) for c in cliente.chamadas)


def test_acima_do_teto_em_todas_as_velocidades_falha_com_o_teto_no_motivo(tmp_path):
    cliente = ClienteFalso(base_s=9.0)
    with pytest.raises(NarracaoFalhou, match=f"{config.TETO_VIDEO_S:.0f} s"):
        narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert velocidades_pedidas(cliente) == [1.0, 1.1, 1.2]


def test_falha_de_rede_repete_o_bloco_uma_vez(tmp_path):
    cliente = ClienteFalso(falhas={3})
    resultado = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 7 and len(resultado.arquivos) == 6
    assert cliente.chamadas[2]["texto"] == cliente.chamadas[3]["texto"]


def test_bloco_3_que_falha_de_novo_derruba_a_fala_inteira(tmp_path):
    cliente = ClienteFalso(falhas={3, 4})
    with pytest.raises(NarracaoFalhou, match="bloco 3 de 6") as erro:
        narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 4  # uma repetição e mais nada: sem terceira tentativa
    assert erro.value.caracteres == sum(len(c["texto"]) for c in cliente.chamadas[:2])


def test_recusa_definitiva_nao_e_repetida(tmp_path):
    cliente = ClienteFalso(falhas={2}, repetivel=False)
    with pytest.raises(NarracaoFalhou, match="bloco 2 de 6"):
        narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 2


def test_motivo_da_falha_nao_traz_texto_da_materia(tmp_path):
    cliente = ClienteFalso(falhas={1, 2})
    with pytest.raises(NarracaoFalhou) as erro:
        narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert ROTEIRO_OK.capa_titulo not in str(erro.value)


def test_segunda_geracao_do_mesmo_lote_reaproveita_os_mp3_sem_cobrar(tmp_path):
    cliente = ClienteFalso()
    primeira = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    segunda = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 6 and segunda.caracteres == 0
    assert segunda.arquivos == primeira.arquivos


# ---------- cliente HTTP

class RespostaFalsa:
    def __init__(self, status=200, corpo=b"mp3", cabecalhos=None):
        self.status_code, self.content = status, corpo
        self.headers = {"content-type": "audio/mpeg", **(cabecalhos or {})}


class HttpFalso:
    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.pedidos = resposta, erro, []

    def post(self, url, **pedido):
        self.pedidos.append({"url": url, **pedido})
        if self.erro:
            raise self.erro
        return self.resposta


def cliente_http(http):
    return narracao.ClienteElevenLabs("chave-secreta", http=http)


def test_cliente_monta_o_pedido_como_a_chamada_verificada():
    http = HttpFalso(RespostaFalsa(cabecalhos={"character-cost": "42"}))
    fala = cliente_http(http).falar("Olá", 1.0, anterior="antes", proximo="depois")
    pedido = http.pedidos[0]
    assert pedido["url"].endswith(f"/v1/text-to-speech/{config.VOZ_ID}")
    assert pedido["params"] == {"output_format": "mp3_44100_128"}
    assert pedido["headers"]["xi-api-key"] == "chave-secreta"
    assert pedido["json"] == {"text": "Olá", "model_id": "eleven_multilingual_v2", "language_code": "pt",
                              "previous_text": "antes", "next_text": "depois"}
    assert fala == Fala(b"mp3", 42)


def test_cliente_so_manda_velocidade_fora_do_normal_e_omite_vizinho_vazio():
    http = HttpFalso(RespostaFalsa())
    cliente_http(http).falar("Olá", 1.1)
    assert http.pedidos[0]["json"]["voice_settings"] == {"speed": 1.1}
    assert "previous_text" not in http.pedidos[0]["json"]


def test_cabecalho_de_custo_malformado_nao_derruba_a_fala():
    http = HttpFalso(RespostaFalsa(cabecalhos={"character-cost": "muitos"}))
    assert cliente_http(http).falar("Olá", 1.0).caracteres == 3


def test_cliente_sem_cabecalho_de_custo_conta_os_caracteres_enviados():
    assert cliente_http(HttpFalso(RespostaFalsa())).falar("Olá", 1.0).caracteres == 3


@pytest.mark.parametrize("resposta, repetivel", [
    (RespostaFalsa(status=503), True), (RespostaFalsa(status=429), True),
    (RespostaFalsa(status=401), False), (RespostaFalsa(status=422), False),
    (RespostaFalsa(corpo=b"{}", cabecalhos={"content-type": "application/json"}), False),
])
def test_cliente_classifica_a_falha_sem_vazar_chave_nem_texto(resposta, repetivel):
    with pytest.raises(FalhaDaFala) as erro:
        cliente_http(HttpFalso(resposta)).falar("texto da matéria", 1.0)
    assert erro.value.repetivel is repetivel
    assert "chave-secreta" not in str(erro.value) and "matéria" not in str(erro.value)


def test_cliente_trata_erro_de_rede_como_repetivel():
    import requests
    with pytest.raises(FalhaDaFala) as erro:
        cliente_http(HttpFalso(erro=requests.ConnectionError("x"))).falar("Olá", 1.0)
    assert erro.value.repetivel


def test_representacao_do_cliente_nao_mostra_a_chave():
    assert "chave-secreta" not in repr(cliente_http(HttpFalso()))


def test_cache_de_fala_e_gravado_por_arquivo_temporario_e_substituicao(tmp_path):
    narrar(textos_das_cenas(ROTEIRO_OK), ClienteFalso(), tmp_path)
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".mp3"] * 6


def test_arquivo_parcial_de_uma_gravacao_interrompida_nao_vira_cache(tmp_path):
    cliente = ClienteFalso()
    primeira = narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    cache = primeira.arquivos[0]
    cache.unlink()
    cache.with_suffix(".mp3.tmp").write_bytes(b"pedaco")
    narrar(textos_das_cenas(ROTEIRO_OK), cliente, tmp_path)
    assert len(cliente.chamadas) == 7 and cache.exists() and cache.stat().st_size > 1000


@pytest.mark.parametrize("sigla, falada", [
    ("EUA", "Estados Unidos"), ("US", "Estados Unidos"), ("U.S.", "Estados Unidos"), ("UK", "Reino Unido"),
    ("UE", "União Europeia"), ("FAQ", "perguntas frequentes"), ("FAQs", "perguntas frequentes"),
])
def test_sigla_de_pais_e_faq_saem_por_extenso_na_fala(sigla, falada):
    assert texto_falado([f"A regra vale nos {sigla} desde ontem."]) == f"A regra vale nos {falada} desde ontem."


def test_us_com_ponto_no_fim_da_frase_mantem_o_ponto():
    assert texto_falado(["A lei é dos U.S."]) == "A lei é dos Estados Unidos."


@pytest.mark.parametrize("texto", ["O cabo USB novo.", "Fale com us mesmo.", "Custa US$ 5 milhões.", "Uso de UEFA.",
                                   "Os FAQS e a FAQUIR.", "Aja como us."])
def test_siglas_de_pais_nao_pegam_palavra_maior_nem_dolar_nem_minuscula(texto):
    assert texto_falado([texto]) == texto


def test_a_tela_nao_muda_so_a_fala():
    assert config.PRONUNCIA["EUA"] == "Estados Unidos" and "EUA" not in texto_falado(["Nos EUA."])


@pytest.mark.parametrize("texto, falado", [
    ("A U.S. Senate aprovou a lei", "A Estados Unidos Senate aprovou a lei."),  # o ponto da sigla não fecha frase
    ("A U.S.-based Acme cresceu", "A Estados Unidos based Acme cresceu."),      # nunca "Estados Unidos-based"
    ("A UK-based loja cresceu", "A Reino Unido based loja cresceu."),
    ("Custa $5 US por mês", "Custa $5 Estados Unidos por mês."),
    ("Dois trechos: U.S. e UK.", "Dois trechos: Estados Unidos e Reino Unido."),
])
def test_sigla_de_pais_com_ponto_hifen_ou_depois_do_valor(texto, falado):
    assert texto_falado([texto]) == falado


def test_ponto_da_sigla_no_fim_do_trecho_fecha_a_frase_e_o_proximo_trecho_nao_herda():
    assert texto_falado(["A lei é dos U.S.", "Senate vota hoje"]) == "A lei é dos Estados Unidos. Senate vota hoje."


@pytest.mark.parametrize("texto, falado", [
    ("A lei vale nos U.S. Depois veio outra regra", "A lei vale nos Estados Unidos. Depois veio outra regra."),
    ("The U.S. Senate vota hoje", "The Estados Unidos Senate vota hoje."),
    ("Nos U.S. Mas a regra mudou", "Nos Estados Unidos. Mas a regra mudou."),
    ("A regra do U.S. Congress passou", "A regra do Estados Unidos Congress passou."),
])
def test_ponto_de_us_so_fecha_a_frase_quando_a_proxima_palavra_abre_frase_em_portugues(texto, falado):
    assert texto_falado([texto]) == falado
