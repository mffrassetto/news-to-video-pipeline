"""Travas determinísticas: limites de tela, números, cópia, marca, termos e forma do artigo (lista vazia = aprovado).
Consome Roteiro e Resumo (modelos.py), config.NOME_DA_MARCA e artigo_do_blog (a validação do publicador); sem rede
nem modelo.
Expõe LIMITES, PALAVRAS_DE_COPIA, CAMPOS_COPIAVEIS_DO_RESUMO, TITULO_MARKDOWN, palavras, textos_do_modelo/do_resumo,
limite_do_campo, trechos_copiados e as conferências (motivos_de_*, conferir_roteiro e conferir_resumo).
"""
import re
from urllib.parse import urlparse

import config
from artigo_do_blog import TITULO_DAS_FONTES, artigo_completo, motivos_do_artigo
from modelos import Resumo, Roteiro, TipoDia

# Caracteres por campo de tela; o texto de sistema e o esquema do modelo leem daqui.
# Cada valor é o maior que ainda passa no teste de pior caso de tests/test_video.py.
LIMITES = {"capa_titulo": 62, "capa_apoio": 110, "titulo": 48, "texto": 150,
           "impacto_termo": 22, "impacto_texto": 74, "passo": 60, "rotulo": 32}
# Meta pedida ao modelo: com folga abaixo do limite ele deixa de estourar por poucos caracteres.
META_DO_LIMITE = 0.85
# Na correção a meta é mais baixa: o modelo corrige até perto do limite e estoura por um ou dois
# caracteres, então pedir 65% é o que o faz terminar abaixo dele.
META_NA_CORRECAO = 0.65
# O modelo conta palavras melhor do que caracteres; em português uma palavra com o espaço dá cerca de 7.
CARACTERES_POR_PALAVRA = 7


def meta_de(limite: int, proporcao: float = META_DO_LIMITE) -> int:
    return int(limite * proporcao)


def palavras_da_meta(limite: int, proporcao: float = META_DO_LIMITE) -> str:
    """"1 palavra" ou "N palavras", para a frase "cerca de ..." do pedido e do retorno."""
    quantas = max(1, meta_de(limite, proporcao) // CARACTERES_POR_PALAVRA)
    return f"{quantas} palavra" if quantas == 1 else f"{quantas} palavras"

_PODE_SER_CURTO = {"impacto_termo", "rotulo"}  # "IA" é um termo válido
MIN_CARACTERES_DE_TELA = 5
QTD_IMPACTO = 3
PASSOS = (1, 3)
HASHTAGS = (4, 5)
QTD_ITENS_RESUMO = 4

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
_URL_OU_HASHTAG = re.compile(r"https?://\S+|#\w+")
_PALAVRA = re.compile(r"\w+")
# Palavras seguidas iguais às da fonte que já contam como cópia; o retorno do juiz de fidelidade cita o mesmo número.
PALAVRAS_DE_COPIA = 8


def palavras(texto: str) -> list[str]:
    """Único corte de texto em palavras do projeto (cópia, veículo, citação do juiz, pauta sensível): minúsculas,
    sem pontuação nem aspas. "&" sai: "Mercado & Consumo" e "Mercado&Consumo" dão as mesmas palavras."""
    return _PALAVRA.findall(texto.lower())


def _normalizar_numero(bruto: str) -> str:
    """Remove milhar e unifica o decimal em ponto; '3,4' e '3.4' viram o mesmo número."""
    separadores = re.findall(r"[.,]", bruto)
    if not separadores:
        return bruto
    ultimo = max(bruto.rfind("."), bruto.rfind(","))
    inteiro, final = re.sub(r"[.,]", "", bruto[:ultimo]), bruto[ultimo + 1:]
    so_milhar = len(final) == 3 and (len(set(separadores)) == 1 and
                                     (len(separadores) > 1 or (len(inteiro) <= 3 and inteiro != "0")))
    if so_milhar:
        return inteiro + final
    return f"{inteiro}.{final}".rstrip("0").rstrip(".")


def _numeros(texto: str) -> list[str]:
    return _NUMERO.findall(_URL_OU_HASHTAG.sub(" ", texto))


_POR_EXTENSO = {
    **{p: i for i, p in enumerate((
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split())},
    **{p: 10 * i for i, p in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)},
}
_ESCALAS = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}


def _valor_por_extenso(palavras_do_numero: list[str]) -> int:
    total = atual = 0
    for p in palavras_do_numero:
        if p in _POR_EXTENSO:
            atual += _POR_EXTENSO[p]
        elif p == "hundred":
            atual = (atual or 1) * 100
        else:
            total, atual = total + (atual or 1) * _ESCALAS[p], 0
    return total + atual


def _numeros_por_extenso(fonte: str) -> set[str]:
    """Os números que a matéria em inglês escreve por extenso (zero a vinte, dezenas, hundred a billion): o composto e
    cada parte, porque o roteiro em português pode usar "300" ou "2 milhões". Pontuação corta a corrida ("He was ten.
    Eight" não é 18), e "one" sozinho é pronome ("one of the"), não número."""
    achados: set[str] = set()
    corrida: list[str] = []
    for palavra in [*re.findall(r"[a-z]+|[^\w\s-]", fonte.lower()), ""]:
        if palavra in _POR_EXTENSO or palavra in _ESCALAS:
            corrida.append(palavra)
            continue
        if corrida and corrida != ["one"]:
            achados |= {str(_valor_por_extenso(corrida)), *(str(_valor_por_extenso([p])) for p in corrida)}
        corrida = []
    return achados


def _em_milhares(numero: str) -> set[str]:
    """"1,500" da matéria também é o "1,5 mil" do roteiro. Só o decimal: o inteiro solto ("$5,000" legitimando um "5")
    não vale; "2 mil" contra "2,000" é conferido do lado do roteiro, que traz a palavra "mil"."""
    if not numero.isdigit():
        return set()
    valor = int(numero)
    return {f"{valor / escala:g}" for escala in (1_000, 1_000_000, 1_000_000_000)
            if valor >= escala and valor % escala and valor % (escala // 10) == 0}


_ESCALA_EM_PORTUGUES = {"mil": 1_000, "milhão": 1_000_000, "milhões": 1_000_000, "bilhão": 1_000_000_000,
                        "bilhões": 1_000_000_000}
_NUMERO_COM_ESCALA = re.compile(r"(\d+(?:[.,]\d+)*)\s+(mil|milhão|milhões|bilhão|bilhões)\b")


def _numeros_com_escala_conhecidos(texto: str, conhecidos: set[str]) -> set[str]:
    """Os números do texto escritos como "2 milhões" ou "1,5 mil" cujo valor inteiro a matéria traz."""
    achados = set()
    for bruto, escala in _NUMERO_COM_ESCALA.findall(_URL_OU_HASHTAG.sub(" ", texto)):
        valor = float(_normalizar_numero(bruto)) * _ESCALA_EM_PORTUGUES[escala]
        if valor.is_integer() and str(int(valor)) in conhecidos:
            achados.add(_normalizar_numero(bruto))
    return achados


def numeros_fora_da_fonte(texto: str, fonte: str) -> list[str]:
    conhecidos = {_normalizar_numero(n) for n in _numeros(fonte)} | _numeros_por_extenso(fonte)
    conhecidos |= {m for n in set(conhecidos) for m in _em_milhares(n)}
    conhecidos |= _numeros_com_escala_conhecidos(texto, conhecidos)
    fora = [n for n in _numeros(texto) if _normalizar_numero(n) not in conhecidos]
    return list(dict.fromkeys(fora))


def _sequencias(texto: str, tamanho: int) -> list[str]:
    tokens = palavras(texto)
    return [" ".join(tokens[i:i + tamanho]) for i in range(len(tokens) - tamanho + 1)]


def trechos_copiados(texto: str, fonte: str, tamanho: int = PALAVRAS_DE_COPIA) -> list[str]:
    """Trechos de `tamanho` ou mais palavras seguidas iguais aos da fonte; janelas que se
    sobrepõem viram um só trecho, para o retorno ao modelo mostrar a frase copiada inteira."""
    na_fonte = set(_sequencias(fonte, tamanho))
    tokens = palavras(texto)
    trechos, inicio, fim = [], None, None
    for i in range(len(tokens) - tamanho + 1):
        if " ".join(tokens[i:i + tamanho]) not in na_fonte:
            continue
        if fim is not None and i < fim:
            fim = i + tamanho
            continue
        if inicio is not None:
            trechos.append(" ".join(tokens[inicio:fim]))
        inicio, fim = i, i + tamanho
    if inicio is not None:
        trechos.append(" ".join(tokens[inicio:fim]))
    return list(dict.fromkeys(trechos))


def termos_proibidos(texto: str, termos: list[str]) -> list[str]:
    minusculo = texto.lower()
    return [t for t in termos if t.strip() and t.lower() in minusculo]


def _url_valida(url: str) -> bool:
    analisada = urlparse(url)
    return analisada.scheme in ("http", "https") and bool(analisada.netloc)


def _fora_da_faixa(valores: list, faixa: tuple[int, int]) -> bool:
    return not faixa[0] <= len(valores) <= faixa[1]


def _conferir_fontes_e_hashtags(fontes: list[str], hashtags: list[str]) -> list[str]:
    motivos = []
    if not fontes or not all(_url_valida(u) for u in fontes):
        motivos.append("fontes: precisa de ao menos uma URL http(s) válida")
    if _fora_da_faixa(hashtags, HASHTAGS) or any(h.startswith("#") or not h.strip() for h in hashtags):
        motivos.append("hashtags: use de 4 a 5, sem o caractere #")
    return motivos


def _conferir_tamanho(campo: str, valor: str, chave_limite: str) -> list[str]:
    if not valor.strip():
        return [f"{campo}: vazio"]
    if chave_limite not in _PODE_SER_CURTO and len(valor.strip()) < MIN_CARACTERES_DE_TELA:
        # Um título saiu "o" na amostra de 28/11. Piso baixo de propósito: só pega o defeito, sem falso alarme.
        return [f"{campo}: curto demais ({valor!r}); escreva uma frase"]
    limite = LIMITES[chave_limite]
    if len(valor) > limite:
        # O número exato de caracteres a cortar evita o modelo "encurtar" sem chegar ao limite.
        # O texto reprovado vai junto: sem ele o modelo reescreve do zero e erra de novo.
        return [f"{campo}: {len(valor)} caracteres, limite {limite}; corte {len(valor) - limite} "
                f"ou mais (escreva com até {meta_de(limite, META_NA_CORRECAO)}, "
                f"cerca de {palavras_da_meta(limite, META_NA_CORRECAO)}). "
                f"Texto reprovado: «{valor}». O que passa do limite: «{valor[limite:]}»"]
    return []


def _campos_de_tela(roteiro: Roteiro) -> list[tuple[str, str, str]]:
    """(campo, texto, chave em LIMITES) de tudo que aparece escrito no vídeo."""
    campos = [
        ("rotulo", roteiro.rotulo, "rotulo"),
        ("capa_titulo", roteiro.capa_titulo, "capa_titulo"),
        ("capa_apoio", roteiro.capa_apoio, "capa_apoio"),
        ("fato_titulo", roteiro.fato_titulo, "titulo"),
        ("fato_texto", roteiro.fato_texto, "texto"),
        ("contexto_titulo", roteiro.contexto_titulo, "titulo"),
        ("contexto_texto", roteiro.contexto_texto, "texto"),
        ("impacto_titulo", roteiro.impacto_titulo, "titulo"),
        ("fazer_titulo", roteiro.fazer_titulo, "titulo"),
    ]
    for i, (termo, texto) in enumerate(roteiro.impacto_itens):
        campos += [(f"impacto_itens[{i}].termo", termo, "impacto_termo"),
                   (f"impacto_itens[{i}].texto", texto, "impacto_texto")]
    campos += [(f"fazer_passos[{i}]", p, "passo") for i, p in enumerate(roteiro.fazer_passos)]
    return campos


def limite_do_campo(roteiro: Roteiro, campo: str) -> int | None:
    """O limite de caracteres de um campo de tela pelo nome usado nos motivos; None para a legenda."""
    return next((LIMITES[chave] for nome, _, chave in _campos_de_tela(roteiro) if nome == campo), None)


def textos_do_modelo(roteiro: Roteiro) -> list[tuple[str, str]]:
    """(campo, texto) de tudo que o modelo escreveu e vai a público: telas e legenda."""
    return [(campo, valor) for campo, valor, _ in _campos_de_tela(roteiro)] + [("legenda", roteiro.legenda)]


def campos_acima_do_limite(roteiro: Roteiro) -> list[tuple[str, str, int]]:
    """(campo, texto, limite) dos campos de tela que passam do limite; alimenta o reparo de tamanho."""
    return [(campo, valor, LIMITES[chave]) for campo, valor, chave in _campos_de_tela(roteiro)
            if len(valor) > LIMITES[chave]]


def copia_vale_no_dia(tipo: TipoDia) -> bool:
    """A cópia de 8 palavras só reprova quando a fonte é de terceiro; a do perene é o blog da MFF.
    Único lugar da regra: a geração e a conferência na hora de publicar leem daqui."""
    return tipo != "perene"


def _cita_veiculo(texto: str, veiculo: str) -> bool:
    """Palavras inteiras, contíguas; junta ou separa espaços ("veículoteste"), mas "G1" não casa "G10"."""
    alvo = "".join(palavras(veiculo))
    do_texto = palavras(texto)
    for inicio in range(len(do_texto)):
        junto = ""
        for palavra in do_texto[inicio:]:
            junto += palavra
            if junto == alvo:
                return True
            if len(junto) >= len(alvo):
                break
    return False


def _veiculos_citados(texto: str, veiculos) -> list[str]:
    return [v for v in sorted(veiculos) if v.strip() and _cita_veiculo(texto, v)]


def _veiculo_nos_passos(passos: list[str], veiculos: set[str]) -> list[str]:
    """O veículo só aparece como fonte; passo que manda acompanhar o veículo desvia o espectador."""
    return [f"fazer_passos: cita o veículo '{v}'; passo não manda ler nem acompanhar veículo, "
            "só ação da empresa" for v in _veiculos_citados(" ".join(passos), veiculos)]


# "#" que abre palavra. "C#" não casa (vem depois de letra); "# " e "## título" também não (sem letra colada).
_HASHTAG = re.compile(r"(?<!\w)#[^\W_]\w*")


def _hashtags_no_texto(campo: str, texto: str) -> list[str]:
    achadas = _HASHTAG.findall(texto)
    return [f"{campo}: contém hashtag ({' '.join(achadas)}); as hashtags são do código, escreva sem o caractere #"
            ] if achadas else []


# "MFF" como palavra, em qualquer caixa ("MFF Web Agency"), ou colado em camel case ("#MFFWebAgency"). A grafia
# certa, "mffwebagency", não casa em caixa nenhuma: o \b pede palavra inteira e o camel case pede minúscula depois.
_MARCA_ERRADA = re.compile(r"(?i:\bMFF\b)|MFF(?=[A-Z][a-z])")


def motivos_de_marca(textos: list[tuple[str, str]]) -> list[str]:
    """Reprova texto do modelo que chame a empresa de "MFF" ou "MFF Web Agency": o público lê e ouve
    "mffwebagency". A grafia certa não casa porque a palavra inteira é outra."""
    return [f'{campo}: chama a empresa de «{achado.group()}»; escreva sempre "{config.NOME_DA_MARCA}" e nunca "MFF" '
            f'nem "MFF Web Agency"'
            for campo, texto in textos if (achado := _MARCA_ERRADA.search(texto))]


_FONTE_NO_TEXTO = re.compile(r"\bfonte\s*:", re.IGNORECASE)


def motivos_de_veiculo_na_legenda(legenda: str, veiculos) -> list[str]:
    """O veículo e a palavra "Fonte:" só existem na linha de fonte, que o código monta."""
    motivos = [f"legenda: cita o veículo '{v}'; o veículo só aparece na linha Fonte, que o código acrescenta"
               for v in _veiculos_citados(legenda, veiculos)]
    if _FONTE_NO_TEXTO.search(legenda):
        motivos.append("legenda: não escreva 'Fonte:' no texto; o código acrescenta as linhas de fonte")
    return motivos


def _conferir_estrutura(roteiro: Roteiro) -> list[str]:
    motivos = []
    if len(roteiro.impacto_itens) != QTD_IMPACTO:
        motivos.append(f"impacto_itens: precisa de exatamente {QTD_IMPACTO} pares")
    if _fora_da_faixa(roteiro.fazer_passos, PASSOS):
        motivos.append(f"fazer_passos: de {PASSOS[0]} a {PASSOS[1]} passos")
    return motivos


# Um lugar só para o que o juiz, o reparo e a trava de cópia sugerem ao reescrever: a atribuição ao veículo vazou
# para a capa ("Segundo o veículo, a loja pagará…", 2026-12-02); a fonte já aparece na linha "Fonte:".
DICA_DE_REESCRITA = ("use outras palavras; atribuição só em frase longa (fato, contexto, legenda) e a quem disse de "
                     "fato (\"segundo a FTC\"), nunca ao veículo nem à matéria; em título, capa e item de impacto "
                     "diga menos, sem atribuir")
# Artigo e substantivo comum em minúsculas: "Matéria Prima", nome próprio, não reprova; "segundo a matéria" sim.
_ATRIBUICAO_AO_VEICULO = re.compile(
    r"\b(?i:segundo|de acordo com|conforme)\s+(?i:o|a)\s+(?:ve[íi]culo|mat[ée]ria|reportagem|artigo|site)\b")


def motivos_de_atribuicao_ao_veiculo(textos: list[tuple[str, str]]) -> list[str]:
    return [f"{campo}: atribuição ao veículo («{achada.group()}»); a fonte já aparece na linha Fonte; "
            f"{DICA_DE_REESCRITA}"
            for campo, texto in textos if (achada := _ATRIBUICAO_AO_VEICULO.search(texto))]


def motivos_de_copia(campo: str, texto: str, fonte: str) -> list[str]:
    # O retorno do juiz pede o grau da matéria; este pede outras palavras. Cada um diz a restrição do outro, ou a
    # correção de um cai no outro (lote v7, 29/11: «responde a um processo em liberdade sob fiança em Singapura»).
    return [f"{campo}: trecho copiado da fonte ({len(trecho.split())} palavras seguidas): «{trecho}»; reescreva com "
            f"outras palavras ({DICA_DE_REESCRITA}), sem mudar o grau do fato (\"responde a "
            "processo\" não vira \"foi condenado\" nem \"em julgamento\") e mantendo a ressalva, o número e quem disse"
            for trecho in trechos_copiados(texto, fonte)]


def _conferir_conteudo(campos: list[tuple[str, str]], fonte: str, termos: list[str],
                       checar_copia: bool) -> list[str]:
    junto = "\n".join(texto for _, texto in campos)
    motivos = [f"número fora da fonte: {n}" for n in numeros_fora_da_fonte(junto, fonte)]
    if checar_copia:
        # Por campo: uma janela que atravessa dois campos não é frase copiada por ninguém.
        for campo, texto in campos:
            motivos += motivos_de_copia(campo, texto, fonte)
    motivos += [f"termo proibido: {t}" for t in termos_proibidos(junto, termos)]
    return motivos


def conferir_roteiro(roteiro: Roteiro, fonte: str, veiculos_validos: set[str],
                     termos: list[str], checar_copia: bool = True) -> list[str]:
    """`checar_copia=False` só no conteúdo perene: a fonte é texto da própria MFF, não de terceiro."""
    campos = _campos_de_tela(roteiro)
    motivos = _conferir_estrutura(roteiro)
    for campo, valor, chave in campos:
        motivos += _conferir_tamanho(campo, valor, chave)
    motivos += _veiculo_nos_passos(roteiro.fazer_passos, veiculos_validos)
    if roteiro.veiculo not in veiculos_validos:
        motivos.append(f"veiculo: '{roteiro.veiculo}' não está na lista de veículos válidos")
    if not roteiro.legenda.strip():
        motivos.append("legenda: vazia")
    motivos += motivos_de_veiculo_na_legenda(roteiro.legenda, veiculos_validos)
    textos = textos_do_modelo(roteiro)
    for campo, texto in textos:
        motivos += _hashtags_no_texto(campo, texto)
    motivos += _conferir_fontes_e_hashtags(roteiro.fontes, roteiro.hashtags)
    # Aqui e não só na escrita: a conferência de antes de publicar também a repete.
    motivos += motivos_de_marca(textos)
    motivos += motivos_de_atribuicao_ao_veiculo(textos)
    return motivos + _conferir_conteudo(textos, fonte, termos, checar_copia)


def textos_do_resumo(resumo: Resumo) -> list[tuple[str, str]]:
    """(campo, texto) de tudo que o modelo escreveu no resumo; as travas e o juiz de fidelidade leem daqui."""
    return [("capa_titulo", resumo.capa_titulo), *((f"itens[{i}].titulo", t) for i, (_, t) in enumerate(resumo.itens)),
            ("artigo_titulo", resumo.artigo_titulo), ("artigo_descricao", resumo.artigo_descricao),
            ("artigo_markdown", resumo.artigo_markdown), ("legenda", resumo.legenda)]


def _itens_sem_texto(resumo: Resumo, noticias: list[dict]) -> list[str]:
    """Item escolhido sem o texto da matéria: sem fonte, número e cópia não têm contra o que conferir."""
    sem_texto = {n["url"] for n in noticias if not (n.get("texto") or "").strip()}
    return [f"item da semana sem texto da matéria, não dá para conferir: {url}"
            for url in resumo.fontes if url in sem_texto]


# Título de markdown: cerquilhas e espaço. "#IA" no começo da linha é hashtag, não título.
TITULO_MARKDOWN = re.compile(r"^#{1,6}\s", re.MULTILINE)
# Seção do artigo de domingo: "## " e o título do item, sozinho na linha. O H2 longo era título fundido ao parágrafo.
MAX_CARACTERES_TITULO_DA_SECAO = 90
SECAO = "## "


def normalizar_titulo(linha: str) -> str:
    """O título de seção sem diferença de caixa, pontuação nem espaço: a mesma conta da forma e do reparo."""
    return " ".join(palavras(linha))


def _secoes_do_artigo(markdown: str) -> tuple[str, list[tuple[str, str]]]:
    """(introdução, [(linha do título, corpo)]) pelas linhas de título de qualquer nível."""
    intro, secoes = [], []
    for linha in markdown.strip().splitlines():
        if TITULO_MARKDOWN.match(linha):
            secoes.append((linha.strip(), []))
        elif secoes:
            secoes[-1][1].append(linha)
        else:
            intro.append(linha)
    return "\n".join(intro).strip(), [(titulo, "\n".join(corpo).strip()) for titulo, corpo in secoes]


def _forma_do_artigo(resumo: Resumo, completo: str) -> list[str]:
    """Do artigo completo (o que o blog publica): introdução sem título, uma seção "## " por item, na ordem dos itens
    e com o título dele, e por último a seção de fontes, que é do código e não corresponde a item; título sozinho na
    linha, curto, corpo não vazio, nenhuma seção repetida. Impede que um reparo torto chegue ao blog."""
    intro, secoes = _secoes_do_artigo(completo)
    motivos = [] if intro else ["falta a introdução, sem título, antes da primeira seção"]
    esperados = [titulo for _, titulo in resumo.itens]
    if ([normalizar_titulo(t) for t, _ in secoes]
            != [normalizar_titulo(SECAO + t) for t in [*esperados, TITULO_DAS_FONTES]]):
        motivos.append(f"o artigo precisa de exatamente {len(esperados)} seções, uma por item e na ordem dos itens, "
                       "cada uma aberta por uma linha \"## \" com o título do item, e nenhuma seção de fontes (ela é "
                       "acrescentada pelo código): " + " | ".join(esperados))
    for titulo, corpo in secoes:
        if not titulo.startswith(SECAO) or len(titulo) - len(SECAO) > MAX_CARACTERES_TITULO_DA_SECAO:
            motivos.append(f"o título «{titulo}» precisa ser \"## \" e até {MAX_CARACTERES_TITULO_DA_SECAO} caracteres,"
                           " sozinho na linha")
        if not corpo:
            motivos.append(f"a seção «{titulo}» está sem texto")
    normalizados = [normalizar_titulo(t) for t, _ in secoes]
    motivos += [f"a seção «{t}» está repetida" for t in dict.fromkeys(
        titulo for (titulo, _), n in zip(secoes, normalizados) if normalizados.count(n) > 1)]
    return [f"artigo (forma): {m}" for m in motivos]


# Campos do resumo que passam pela trava de cópia; o reparo dirigido confere os mesmos, com o artigo por bloco.
CAMPOS_COPIAVEIS_DO_RESUMO = ("artigo_markdown", "artigo_titulo", "artigo_descricao", "legenda")


def conferir_resumo(resumo: Resumo, textos_da_semana: str, termos: list[str] | None = None, *,
                    noticias: list[dict], checar_copia: bool = True) -> list[str]:
    """`checar_copia=False` só no reparo dirigido, que confere a cópia campo a campo."""
    motivos = _conferir_tamanho("capa_titulo", resumo.capa_titulo, "capa_titulo")
    motivos += _itens_sem_texto(resumo, noticias)
    motivos += motivos_de_veiculo_na_legenda(resumo.legenda, [veiculo for veiculo, _ in resumo.itens])
    if len(resumo.itens) != QTD_ITENS_RESUMO:
        motivos.append(f"itens: precisa de exatamente {QTD_ITENS_RESUMO}")
    # O veículo vem do item da semana, preenchido pelo código; só o título é do modelo.
    titulos = [titulo for _, titulo in resumo.itens]
    for i, titulo in enumerate(titulos):
        motivos += _conferir_tamanho(f"itens[{i}].titulo", titulo, "titulo")
    if not all(a.strip() for a in (resumo.artigo_titulo, resumo.artigo_descricao, resumo.artigo_markdown)):
        motivos.append("artigo: título, descrição e texto não podem ser vazios")
    # A mesma validação do publicador, sobre o artigo que ele recebe: o que passa aqui o blog aceita.
    completo = artigo_completo(resumo)
    motivos += motivos_do_artigo(resumo.artigo_titulo, resumo.artigo_descricao, completo)
    motivos += _forma_do_artigo(resumo, completo)
    motivos += _conferir_fontes_e_hashtags(resumo.fontes, resumo.hashtags)
    escritos = textos_do_resumo(resumo)
    for campo, texto in escritos:
        if campo != "artigo_markdown":  # o markdown do artigo usa # para título
            motivos += _hashtags_no_texto(campo, texto)
    motivos += motivos_de_marca(escritos)
    motivos += motivos_de_atribuicao_ao_veiculo(escritos)
    textos = [texto for _, texto in escritos]
    numeros = numeros_fora_da_fonte("\n".join(textos), textos_da_semana)
    motivos += [f"número fora da semana: {n}" for n in numeros]
    # O artigo vai para o blog da dona: frase de matéria de terceiro não entra, como no vídeo.
    for campo in CAMPOS_COPIAVEIS_DO_RESUMO if checar_copia else ():
        motivos += motivos_de_copia(campo, getattr(resumo, campo), textos_da_semana)
    return motivos + [f"termo proibido: {t}" for t in termos_proibidos("\n".join(textos), termos or [])]
