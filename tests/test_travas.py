"""Testa as travas determinísticas de conteúdo: números, cópia, termos, limites e resumo.
Consome travas.py e os tipos de modelos.py; não usa rede nem modelo.
"""
from dataclasses import replace

import pytest

from modelos import Resumo, Roteiro
from travas import (LIMITES, copia_vale_no_dia, META_NA_CORRECAO, conferir_resumo, conferir_roteiro, meta_de,
                    motivos_de_atribuicao_ao_veiculo, numeros_fora_da_fonte, palavras_da_meta, termos_proibidos,
                    trechos_copiados)

FONTE = (
    "A Acme lançou nesta terça um recurso de busca com IA para lojas virtuais. "
    "Segundo a empresa, o recurso reduz em 30% o tempo de cadastro de produtos e já "
    "funciona em 12 países. Lojistas pequenos poderão ativar a ferramenta sem custo "
    "extra até março."
)
VEICULOS = {"Veículo Teste"}
URL = "https://v/materia"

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
    legenda="A Acme lançou uma busca com IA para lojas virtuais. Vale testar no seu catálogo.",
    hashtags=["ecommerce", "ia", "lojavirtual", "mff"],
    fontes=[URL],
)


def roteiro(**alteracoes) -> Roteiro:
    return replace(ROTEIRO_OK, **alteracoes)


def motivos(**alteracoes) -> list[str]:
    return conferir_roteiro(roteiro(**alteracoes), FONTE, VEICULOS, [])


def test_numero_que_nao_esta_na_fonte_e_apontado():
    assert numeros_fora_da_fonte("Cresceu 43,8% em 2025", "Cresceu 43,8% no ano") == ["2025"]


def test_numero_com_formatacao_diferente_e_aceito():
    assert numeros_fora_da_fonte("3,4 milhões", "3.4 million leads") == []


def test_separador_de_milhar_e_ignorado():
    assert numeros_fora_da_fonte("1.200 lojas", "1,200 stores") == []


def test_numeros_em_hashtag_e_url_nao_contam():
    assert numeros_fora_da_fonte("veja https://x.com/p/2026 #ia2026", "sem números") == []


def test_oito_palavras_seguidas_iguais_contam_como_copia():
    copiado = "Hoje a Acme LANÇOU, nesta terça, um recurso de busca com IA e só."
    proprio = "A Acme apresentou uma busca nova para quem vende pela internet."
    assert trechos_copiados(copiado, FONTE) != []
    assert trechos_copiados(proprio, FONTE) == []


def test_sete_palavras_iguais_nao_contam():
    assert trechos_copiados("lançou nesta terça um recurso de busca", FONTE) == []


def test_termo_proibido_sem_diferenciar_maiusculas():
    assert termos_proibidos("Parceria com a AcmeCorp", ["acmecorp", "outro"]) == ["acmecorp"]


def test_roteiro_valido_passa():
    assert conferir_roteiro(ROTEIRO_OK, FONTE, VEICULOS, ["acmecorp"]) == []


def test_campo_acima_do_limite_reprova():
    assert any("capa_titulo" in m for m in motivos(capa_titulo="x" * (LIMITES["capa_titulo"] + 1)))


def test_motivo_de_tamanho_diz_atual_limite_e_quanto_cortar():
    motivo = motivos(fato_texto="x" * (LIMITES["texto"] + 12))[0]
    assert f"{LIMITES['texto'] + 12} caracteres, limite {LIMITES['texto']}" in motivo
    assert "corte 12" in motivo and f"até {meta_de(LIMITES['texto'], META_NA_CORRECAO)}" in motivo
    assert f"cerca de {palavras_da_meta(LIMITES['texto'], META_NA_CORRECAO)}" in motivo
    assert "«" + "x" * (LIMITES["texto"] + 12) + "»" in motivo  # o texto reprovado vai junto
    assert "O que passa do limite: «" + "x" * 12 + "»" in motivo


def test_trecho_copiado_mostra_o_trecho_inteiro_e_pede_outras_palavras():
    copia = "recurso de busca com IA para lojas virtuais Segundo a empresa o recurso"
    achados = [m for m in motivos(fato_texto=copia) if "copiado" in m]
    assert len(achados) == 1  # as janelas de oito palavras que se sobrepõem viram um só trecho
    assert "recurso de busca com ia para lojas virtuais segundo a empresa o recurso" in achados[0]
    assert "outras palavras" in achados[0]


def test_trecho_copiado_pode_ser_dispensado_no_conteudo_perene():
    copia = "recurso de busca com IA para lojas virtuais Segundo a empresa"
    reprovado = conferir_roteiro(roteiro(fato_texto=copia), FONTE, VEICULOS, [])
    liberado = conferir_roteiro(roteiro(fato_texto=copia), FONTE, VEICULOS, [], checar_copia=False)
    assert any("copiado" in m for m in reprovado) and liberado == []


def test_campo_no_limite_passa():
    assert motivos(capa_titulo="x" * LIMITES["capa_titulo"]) == []


@pytest.mark.parametrize("campo,valor", [
    ("rotulo", "r" * (LIMITES["rotulo"] + 1)),
    ("fato_titulo", "t" * (LIMITES["titulo"] + 1)),
    ("contexto_texto", "c" * (LIMITES["texto"] + 1)),
    ("fazer_passos", ["p" * (LIMITES["passo"] + 1)]),
    ("impacto_itens", [("t" * (LIMITES["impacto_termo"] + 1), "ok"), ("a", "b"), ("c", "d")]),
    ("impacto_itens", [("t", "x" * (LIMITES["impacto_texto"] + 1)), ("a", "b"), ("c", "d")]),
])
def test_cada_limite_e_aplicado(campo, valor):
    assert motivos(**{campo: valor}) != []


def test_campo_vazio_reprova():
    assert any("fato_texto" in m for m in motivos(fato_texto=" "))


def test_impacto_exige_tres_itens():
    assert any("impacto_itens" in m for m in motivos(impacto_itens=[("a", "b")] * 2))


@pytest.mark.parametrize("passos", [[], ["a", "b", "c", "d"]])
def test_passos_entre_um_e_tres(passos):
    assert any("fazer_passos" in m for m in motivos(fazer_passos=passos))


@pytest.mark.parametrize("hashtags", [["a", "b", "c"], list("abcdef"), ["#a", "b", "c", "d"]])
def test_hashtags_entre_quatro_e_cinco_sem_cerquilha(hashtags):
    assert any("hashtags" in m for m in motivos(hashtags=hashtags))


def test_veiculo_fora_da_lista_reprova():
    assert any("veiculo" in m for m in motivos(veiculo="Outro Jornal"))


def test_roteiro_sem_fonte_reprova():
    assert any("fontes" in m for m in motivos(fontes=[]))
    assert any("fontes" in m for m in motivos(fontes=["ftp://x/y"]))
    assert any("fontes" in m for m in motivos(fontes=["materia sem esquema"]))


def test_termo_proibido_reprova_sem_diferenciar_maiusculas():
    assert any("acmecorp" in m for m in conferir_roteiro(
        roteiro(legenda="Fala da AcmeCorp Sites"), FONTE, VEICULOS, ["acmecorp"]))


def test_numero_inventado_na_tela_ou_na_legenda_reprova():
    assert any("2025" in m for m in motivos(contexto_texto="Desde 2025 isso muda."))
    assert any("99" in m for m in motivos(legenda="Cresce 99% ao ano."))


def test_copia_da_fonte_reprova():
    copiado = "A Acme lançou nesta terça um recurso de busca com IA para lojas virtuais."
    assert any("copia" in m for m in motivos(fato_texto=copiado[:150]))


RESUMO_OK = Resumo(
    capa_titulo="Resumo da semana",
    itens=[("Veículo A", "Primeira notícia"), ("Veículo B", "Segunda notícia"),
           ("Veículo C", "Terceira notícia"), ("Veículo D", "Quarta notícia")],
    legenda="As quatro notícias da semana.",
    hashtags=["ia", "ecommerce", "sites", "mff"],
    fontes=["https://a", "https://b", "https://c", "https://d"],
    artigo_titulo="O que mudou na semana",
    artigo_descricao="Quatro notícias que afetam quem vende online.",
    artigo_markdown=("Quatro notícias da semana.\n\n## Primeira notícia\n\nA ferramenta cortou 30% do tempo.\n\n"
                     "## Segunda notícia\n\nChegou a 12 países.\n\n## Terceira notícia\n\nOutra mudança.\n\n"
                     "## Quarta notícia\n\nMais uma mudança."),
)
NOTICIAS = [{"url": u, "titulo": "T", "veiculo": "V", "texto": "texto da matéria"}
            for u in ("https://a", "https://b", "https://c", "https://d")]
SEMANA = "Texto da semana: 30% menos tempo, 12 países."


def test_resumo_valido_passa():
    assert conferir_resumo(RESUMO_OK, SEMANA, noticias=NOTICIAS) == []


def test_resumo_exige_quatro_itens():
    tres = replace(RESUMO_OK, itens=RESUMO_OK.itens[:3])
    assert any("itens" in m for m in conferir_resumo(tres, SEMANA, noticias=NOTICIAS))


def test_resumo_sem_ecomercial_no_artigo():
    artigo = replace(RESUMO_OK, artigo_markdown="Vendas & lojas")
    assert any("&" in m for m in conferir_resumo(artigo, SEMANA, noticias=NOTICIAS))


def test_resumo_com_numero_fora_da_semana_reprova():
    artigo = replace(RESUMO_OK, artigo_markdown="Foram 77 lojas.")
    assert any("77" in m for m in conferir_resumo(artigo, SEMANA, noticias=NOTICIAS))


def test_resumo_acima_do_limite_e_sem_fonte_reprovam():
    assert any("capa_titulo" in m for m in conferir_resumo(
        replace(RESUMO_OK, capa_titulo="x" * (LIMITES["capa_titulo"] + 1)), SEMANA, noticias=NOTICIAS))
    assert any("fontes" in m for m in conferir_resumo(replace(RESUMO_OK, fontes=[]), SEMANA, noticias=NOTICIAS))


def test_resumo_com_numero_inventado_em_titulo_de_item_reprova():
    itens = [("Veículo A", "Cresce 88% em um mês")] + RESUMO_OK.itens[1:]
    assert any("88" in m for m in conferir_resumo(replace(RESUMO_OK, itens=itens), SEMANA, noticias=NOTICIAS))


def test_resumo_nome_de_veiculo_longo_nao_reprova():
    itens = [("V" * 40, "Primeira notícia")] + RESUMO_OK.itens[1:]
    assert conferir_resumo(replace(RESUMO_OK, itens=itens), SEMANA, noticias=NOTICIAS) == []


@pytest.mark.parametrize("campo", ["capa_titulo", "legenda", "artigo_markdown", "artigo_titulo"])
def test_resumo_com_termo_proibido_reprova(campo):
    assert any("acmecorp" in m for m in conferir_resumo(
        replace(RESUMO_OK, **{campo: "da AcmeCorp"}), SEMANA, ["acmecorp"], noticias=NOTICIAS))


def test_resumo_com_termo_proibido_em_titulo_de_item_reprova():
    itens = [("Veículo A", "AcmeCorp ganha")] + RESUMO_OK.itens[1:]
    resumo = replace(RESUMO_OK, itens=itens)
    assert any("acmecorp" in m for m in conferir_resumo(resumo, SEMANA, ["acmecorp"], noticias=NOTICIAS))


# ---------- veículo nos passos, cópia no resumo, regra do dia

@pytest.mark.parametrize("passo", ["Acompanhe a cobertura do Veículo Teste", "siga o veículoteste hoje",
                                   "Leia VEÍCULO  TESTE sobre isso"])
def test_passo_que_cita_o_veiculo_reprova_sem_diferenciar_caixa_espaco_nem_ecomercial(passo):
    assert any("cita o veículo" in m for m in motivos(fazer_passos=[passo]))


def test_veiculo_com_ecomercial_e_comparado_sem_o_sinal():
    achados = conferir_roteiro(roteiro(veiculo="Mercado & Consumo", fazer_passos=["Leia o Mercado&Consumo"]),
                               FONTE, {"Mercado & Consumo"}, [])
    assert any("cita o veículo" in m for m in achados)


def test_veiculo_so_como_fonte_nao_reprova():
    assert motivos(fazer_passos=["Revise o cadastro de produtos"]) == []


def test_regra_da_copia_por_tipo_de_dia():
    assert copia_vale_no_dia("noticia") and copia_vale_no_dia("resumo") and not copia_vale_no_dia("perene")


SEMANA_COPIA = ("Aproveitar os descontos exige planejamento financeiro comparação antecipada de preços e atenção à "
                "segurança digital.")
COPIA = "planejamento financeiro comparação antecipada de preços e atenção à segurança digital"


@pytest.mark.parametrize("campo", ["artigo_markdown", "artigo_titulo", "artigo_descricao", "legenda"])
def test_resumo_com_trecho_copiado_da_semana_reprova_e_mostra_o_trecho(campo):
    resumo = replace(RESUMO_OK, **{campo: f"Veja: {COPIA}."})
    achados = [m for m in conferir_resumo(resumo, SEMANA_COPIA, noticias=NOTICIAS) if "copiado" in m]
    assert len(achados) == 1 and campo in achados[0] and COPIA in achados[0]
    assert "outras palavras" in achados[0]


def test_resumo_com_palavras_proprias_passa_na_trava_de_copia():
    assert not [m for m in conferir_resumo(RESUMO_OK, SEMANA_COPIA, noticias=NOTICIAS) if "copiado" in m]


def test_ecomercial_no_artigo_mostra_o_trecho_e_ensina_a_troca():
    achados = [m for m in conferir_resumo(replace(RESUMO_OK, artigo_markdown="A editora L&PM lançou uma coleção."),
                                          SEMANA_COPIA, noticias=NOTICIAS) if "&" in m]
    assert len(achados) == 1 and "L&PM" in achados[0] and "reformule" in achados[0]


# ---------- rodada 2: veículo por palavra inteira, legenda sem veículo, item sem texto, & sem mutilar

def test_veiculo_curto_nao_da_falso_alarme_dentro_de_outra_palavra():
    passos = ["Revise o G10 anual e a meta AG1X", "Compare o pacote g12 com o atual"]
    achados = conferir_roteiro(roteiro(veiculo="G1", fazer_passos=passos), FONTE, {"G1"}, [])
    assert not any("cita o veículo" in m for m in achados)


def test_veiculo_curto_como_palavra_inteira_reprova():
    achados = conferir_roteiro(roteiro(veiculo="G1", fazer_passos=["Leia o G1 sobre isso"]), FONTE, {"G1"}, [])
    assert any("cita o veículo 'G1'" in m for m in achados)


@pytest.mark.parametrize("legenda", ["Veja o que diz o Veículo Teste.", "Confira no veículo  teste agora",
                                     "Texto limpo.\nFonte: Veículo Teste.", "Resumo. Fonte: algo"])
def test_legenda_do_roteiro_nao_cita_veiculo_nem_escreve_fonte(legenda):
    assert any(m.startswith("legenda:") for m in motivos(legenda=legenda))


def test_legenda_sem_veiculo_passa():
    assert motivos(legenda="A Acme lançou uma busca com IA. Vale testar no seu catálogo.") == []


def test_legenda_do_resumo_nao_cita_veiculo_dos_itens():
    resumo = replace(RESUMO_OK, legenda="Confira a cobertura no Veículo A.")
    motivos = conferir_resumo(resumo, SEMANA_COPIA, noticias=NOTICIAS)
    assert any(m.startswith("legenda:") and "Veículo A" in m for m in motivos)


def test_resumo_reprova_item_escolhido_sem_texto_fonte():
    semana = [{"url": "https://b", "titulo": "T", "veiculo": "V", "texto": ""}]
    achados = conferir_resumo(RESUMO_OK, SEMANA_COPIA, noticias=semana)
    assert any("sem texto da matéria" in m and "https://b" in m for m in achados)


def test_resumo_com_texto_em_todos_os_itens_escolhidos_passa_nessa_trava():
    semana = [{"url": "https://b", "titulo": "T", "veiculo": "V", "texto": "algo"}]
    assert not [m for m in conferir_resumo(RESUMO_OK, SEMANA_COPIA, noticias=semana) if "sem texto" in m]


def test_retorno_do_ecomercial_nao_induz_a_mutilar_nem_trocar_o_nome():
    achado = [m for m in conferir_resumo(replace(RESUMO_OK, artigo_markdown="A editora L&PM lançou uma coleção."),
                                         SEMANA_COPIA, noticias=NOTICIAS) if "&" in m][0]
    assert "L PM" not in achado and "L e PM" not in achado
    assert "reformule" in achado and "nunca" in achado


def test_hashtags_fixas_por_categoria_tem_grafia_e_tamanho_validos():
    from config import HASHTAGS_PERENE, HASHTAGS_POR_TEMA, HASHTAGS_RESUMO
    from travas import HASHTAGS
    for lista in (*HASHTAGS_POR_TEMA.values(), HASHTAGS_PERENE, HASHTAGS_RESUMO):
        assert HASHTAGS[0] <= len(lista) <= HASHTAGS[1] and all(h.isalnum() and h.isascii() for h in lista)


@pytest.mark.parametrize("campo,valor", [("fato_titulo", "o"), ("fato_texto", "Sim"), ("capa_apoio", "Veja"),
                                         ("fazer_passos", ["Ok"])])
def test_campo_de_uma_palavra_so_reprova_como_curto_demais(campo, valor):
    assert any("curto demais" in m for m in motivos(**{campo: valor}))


def test_termo_e_rotulo_podem_ser_curtos():
    assert motivos(rotulo="IA", impacto_itens=[("IA", "Menos horas cadastrando produtos."),
                                                      ("Custo", "Sem cobrança extra no início."),
                                                      ("Busca", "Cliente acha o produto mais fácil.")]) == []


# ---------- rodada 3: hashtag escrita pelo modelo

@pytest.mark.parametrize("texto", ["Veja o caso #SEO hoje", "#1 do ranking", "fim #tag", "Texto.\n#SEO #Marketing"])
def test_hashtag_na_legenda_reprova_com_retorno_especifico(texto):
    achados = [m for m in motivos(legenda=texto) if "hashtag" in m]
    assert len(achados) == 1 and achados[0].startswith("legenda:") and "código" in achados[0]


@pytest.mark.parametrize("campo", ["capa_titulo", "capa_apoio", "fato_texto", "contexto_texto"])
def test_hashtag_em_campo_de_tela_reprova(campo):
    assert any("hashtag" in m and m.startswith(campo) for m in motivos(**{campo: "Veja #SEO agora"}))


@pytest.mark.parametrize("texto", ["Programa em C# e F#", "nº 1 do ranking", "Cerca de 3# de alta", "# sozinho",
                                   "## título"])
def test_cerquilha_que_nao_abre_hashtag_nao_reprova(texto):
    # "C#": o # vem depois de letra, não abre palavra; "# " e "##" não têm letra colada depois.
    assert not any("hashtag" in m for m in motivos(legenda=texto))


def test_hashtag_na_legenda_ou_no_titulo_do_resumo_reprova_mas_markdown_do_artigo_nao():
    resumo = replace(RESUMO_OK, legenda="Resumo #semana", artigo_markdown="## Título\n\nTexto.")
    achados = [m for m in conferir_resumo(resumo, SEMANA_COPIA, noticias=NOTICIAS) if "hashtag" in m]
    assert len(achados) == 1 and achados[0].startswith("legenda:")
    resumo = replace(RESUMO_OK, capa_titulo="Semana #IA")
    assert any(m.startswith("capa_titulo:") and "hashtag" in m
               for m in conferir_resumo(resumo, SEMANA_COPIA, noticias=NOTICIAS))


def test_retorno_do_ecomercial_nao_acrescenta_qualificacao_que_a_materia_nao_traz():
    achado = [m for m in conferir_resumo(replace(RESUMO_OK, artigo_markdown="A editora L&PM lançou uma coleção."),
                                         SEMANA_COPIA, noticias=NOTICIAS) if "&" in m][0]
    assert "gaúcha" not in achado and "'a editora'" in achado and "sem acrescentar" in achado


# ---------- marca (movida de roteiro.py na tarefa 10c, rodada 1, sem mudar o comportamento)

@pytest.mark.parametrize("texto", ["A MFF avisa.", "Análise da MFF Web Agency.", "Leitura da mff."])
def test_marca_errada_como_palavra_inteira_reprova_com_o_campo(texto):
    import travas
    motivos = travas.motivos_de_marca([("legenda", texto)])
    assert len(motivos) == 1 and motivos[0].startswith("legenda:") and '"mffwebagency"' in motivos[0]


def test_marca_na_grafia_certa_passa():
    import travas
    assert travas.motivos_de_marca([("legenda", "A mffwebagency analisou.")]) == []



# ---------- tarefa 10c, rodada 3: forma do artigo de domingo

def _artigo(*partes):
    return replace(RESUMO_OK, artigo_markdown="\n\n".join(partes))


SECOES = ["## Primeira notícia\n\nA ferramenta cortou 30% do tempo.", "## Segunda notícia\n\nChegou a 12 países.",
          "## Terceira notícia\n\nOutra mudança.", "## Quarta notícia\n\nMais uma mudança."]


def _forma(resumo):
    return [m for m in conferir_resumo(resumo, SEMANA, noticias=NOTICIAS) if m.startswith("artigo (forma)")]


def test_artigo_bem_formado_passa_na_forma():
    assert _forma(_artigo("Intro.", *SECOES)) == []


def test_artigo_sem_introducao_reprova():
    assert _forma(_artigo(*SECOES))


def test_secao_faltando_ou_sobrando_reprova():
    assert _forma(_artigo("Intro.", *SECOES[:3]))
    assert _forma(_artigo("Intro.", *SECOES, "## Quinta\n\nTexto."))


def test_secao_fora_da_ordem_dos_itens_reprova():
    assert _forma(_artigo("Intro.", SECOES[1], SECOES[0], *SECOES[2:]))


def test_titulo_fundido_ao_paragrafo_reprova():
    """Amostra v9: «## TikTok lança ferramentas ... O TikTok apresentou...» numa linha só virou um H2 enorme."""
    fundida = "## Primeira notícia A ferramenta cortou 30% do tempo e muito mais coisa aqui em uma linha só."
    assert _forma(_artigo("Intro.", fundida, *SECOES[1:]))


def test_titulo_de_mais_de_90_caracteres_reprova():
    itens = [("V", "x" * 91), *RESUMO_OK.itens[1:]]
    resumo = replace(_artigo("Intro.", "## " + "x" * 91 + "\n\nTexto.", *SECOES[1:]), itens=itens)
    assert _forma(resumo)


def test_secao_sem_corpo_reprova():
    assert _forma(_artigo("Intro.", "## Primeira notícia", *SECOES[1:]))


def test_secao_repetida_reprova():
    itens = [RESUMO_OK.itens[0], RESUMO_OK.itens[0], *RESUMO_OK.itens[2:]]
    resumo = replace(_artigo("Intro.", SECOES[0], SECOES[0], *SECOES[2:]), itens=itens)
    assert any("repetida" in m for m in _forma(resumo))


def test_titulo_de_outro_nivel_conta_como_secao_a_mais():
    assert _forma(_artigo("Intro.", *SECOES, "### Extra\n\nTexto."))


# ---------- tarefa 10c, rodada 3: marca na hashtag

@pytest.mark.parametrize("texto", ["#MFFWebAgency", "MFFWebAgency", "Leitura da MFF Web Agency"])
def test_marca_em_camel_case_ou_separada_reprova(texto):
    import travas
    assert travas.motivos_de_marca([("legenda", texto)])


@pytest.mark.parametrize("texto", ["mffwebagency", "MFFWEBAGENCY", "Mffwebagency", "#mffwebagency"])
def test_marca_certa_em_qualquer_caixa_passa(texto):
    import travas
    assert travas.motivos_de_marca([("legenda", texto)]) == []


def test_hashtags_publicadas_usam_a_marca_certa():
    import config
    por_tema = [h for lista in config.HASHTAGS_POR_TEMA.values() for h in lista]
    todas = [*config.HASHTAGS_PERENE, *config.HASHTAGS_RESUMO, *por_tema]
    assert "MFFWebAgency" not in todas and config.NOME_DA_MARCA in todas


def test_conferir_roteiro_reprova_marca_errada_tambem_na_hora_de_publicar():
    assert any("chama a empresa de «MFF»" in m for m in motivos(legenda="A MFF explica a mudança."))


def test_conferir_resumo_reprova_marca_errada_tambem_na_hora_de_publicar():
    peca = replace(RESUMO_OK, artigo_descricao="A MFF Web Agency resume a semana.")
    assert any("artigo_descricao: chama a empresa" in m for m in conferir_resumo(peca, SEMANA, noticias=NOTICIAS))


def test_caminho_de_menu_com_maior_que_reprova_no_resumo_com_o_trecho():
    peca = replace(RESUMO_OK, artigo_markdown=RESUMO_OK.artigo_markdown.replace(
        "Outra mudança.", "Vá em Configurações > Privacidade."))
    achados = [m for m in conferir_resumo(peca, SEMANA, noticias=NOTICIAS) if "caractere >" in m]
    assert len(achados) == 1 and "> Privacidade" in achados[0] and "em palavras" in achados[0]


def test_menor_que_no_artigo_reprova_no_resumo():
    peca = replace(RESUMO_OK, artigo_markdown=RESUMO_OK.artigo_markdown.replace("Outra mudança.", "Lojas < 5."))
    assert any("caractere <" in m for m in conferir_resumo(peca, SEMANA, noticias=NOTICIAS))


def test_secao_de_fontes_escrita_pelo_modelo_reprova_a_forma():
    peca = replace(RESUMO_OK, artigo_markdown=RESUMO_OK.artigo_markdown + "\n\n## Fontes\n\n- Veículo A")
    assert any("artigo (forma)" in m and "fontes" in m for m in conferir_resumo(peca, SEMANA, noticias=NOTICIAS))


# ---------- tarefa 13, rodada 1: atribuição ao veículo na tela

@pytest.mark.parametrize("campo", ["capa_apoio", "fato_texto", "legenda"])
@pytest.mark.parametrize("frase", [
    "Segundo o veículo, a Loja Exemplo pagará US$ 100 milhões.", "De acordo com a matéria, o prazo mudou.",
    "de acordo com o veículo o preço sobe", "Segundo a reportagem, o site caiu.", "segundo a matéria o plano muda"])
def test_atribuicao_ao_veiculo_ou_a_materia_reprova_em_tela_e_legenda(campo, frase):
    motivos = conferir_roteiro(roteiro(**{campo: frase}), FONTE, VEICULOS, [])
    assert any(campo in m and "atribuição ao veículo" in m for m in motivos)


@pytest.mark.parametrize("frase", ["Segundo a FTC, o prazo mudou.", "De acordo com a empresa, o preço sobe."])
def test_atribuicao_a_quem_disse_de_fato_continua_permitida(frase):
    motivos = conferir_roteiro(roteiro(fato_texto=frase), FONTE, VEICULOS, [])
    assert not any("atribuição ao veículo" in m for m in motivos)


# ---------- tarefa 13, rodada 1: número por extenso e "mil" na matéria em inglês

@pytest.mark.parametrize("texto, fonte", [
    ("12 agentes de usuário", "Google added twelve user agents to its docs."),
    ("300 empresas", "Three hundred companies joined."),
    ("21 lojas", "Twenty-one stores opened."),
    ("1,5 mil lojas", "About 1,500 stores closed."),
    ("1,5 mil lojas", "About 1.5K stores closed."),
    ("1,5 mil lojas", "About 1.5 thousand stores closed."),
    ("2 milhões de contas", "Two million accounts were hit."),
    ("1,2 bilhão", "It raised 1.2 billion dollars."),
    ("50 sites", "Fifty sites"),
    ("100 sites", "one hundred sites"),
])
def test_numero_da_materia_em_ingles_por_extenso_ou_com_mil_vale(texto, fonte):
    assert numeros_fora_da_fonte(texto, fonte) == []


@pytest.mark.parametrize("texto, fonte", [
    ("13 agentes", "Google added twelve user agents."),
    ("7 lojas", "Google added twelve user agents."),
    ("1,6 mil lojas", "About 1,500 stores closed."),
    ("40 lojas", "Fourteen stores closed."),
])
def test_numero_ausente_da_materia_continua_reprovando(texto, fonte):
    assert numeros_fora_da_fonte(texto, fonte)


def test_um_sozinho_na_materia_em_ingles_nao_vira_o_numero_1():
    assert numeros_fora_da_fonte("1 loja", "One of the stores closed.") == ["1"]


# ---------- tarefa 13, rodada 2: atribuição em mais expressões e no resumo, números sem emenda

@pytest.mark.parametrize("frase", [
    "Conforme a matéria, o prazo mudou.", "Segundo o artigo, o preço sobe.", "Segundo o site, o plano muda.",
    "De acordo com a reportagem, houve queda.", "segundo o veículo, nada mudou"])
def test_atribuicao_ao_veiculo_variantes_reprovam(frase):
    assert motivos_de_atribuicao_ao_veiculo([("fato_texto", frase)])


@pytest.mark.parametrize("frase", [
    "A Matéria Prima lançou um recurso.", "Segundo a Matéria Prima, o prazo mudou.",
    "O site da Acme mudou.", "Segundo a empresa, o preço sobe.", "O artigo 5 da lei mudou."])
def test_nome_proprio_e_outras_atribuicoes_nao_reprovam(frase):
    assert not motivos_de_atribuicao_ao_veiculo([("fato_texto", frase)])


def test_resumo_com_atribuicao_ao_veiculo_reprova_tambem():
    ruim = replace(RESUMO_OK, legenda="Segundo o veículo, a semana foi boa.")
    motivos = conferir_resumo(ruim, SEMANA, noticias=NOTICIAS)
    assert any("atribuição ao veículo" in m and "legenda" in m for m in motivos)


@pytest.mark.parametrize("texto, fonte", [
    ("18 sites", "He was ten. Eight sites closed."),
    ("18 sites", "ten (eight sites closed)"),
    ("5 lojas", "The plan costs $5,000 a month."),
    ("20 lojas", "Pricing: $20,000."),
])
def test_numero_por_extenso_nao_junta_atraves_de_pontuacao_e_o_inteiro_solto_nao_vale(texto, fonte):
    assert numeros_fora_da_fonte(texto, fonte)


@pytest.mark.parametrize("texto, fonte", [
    ("1,5 mil lojas", "About 1,500 stores closed."), ("2 mil lojas", "About 2,000 stores closed."),
    ("2 milhões de contas", "Hit 2,000,000 accounts."), ("1,2 bilhão", "It raised 1,200,000,000 dollars."),
    ("10 lojas", "Ten stores closed."), ("21 lojas", "twenty-one stores closed"),
])
def test_mil_milhao_e_bilhao_do_roteiro_valem_contra_o_numero_inteiro_da_materia(texto, fonte):
    assert numeros_fora_da_fonte(texto, fonte) == []
