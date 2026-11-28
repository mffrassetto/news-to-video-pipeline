"""Constantes de agenda, fuso, conteúdo, áudio e pauta sensível, e a leitura de ambiente da rotina diária.
Consome variáveis de ambiente (segredos nunca ficam em arquivo versionado).
Expõe RAIZ, pasta_de_dados, horários e limites, canais, hashtags, as constantes de áudio, da pauta sensível
(DEFINICAO_PAUTA_SENSIVEL, PALAVRAS_SENSIVEIS, CARACTERES_DA_REDE, HORAS_DOS_LEMBRETES) e da partida (versões
mínimas, VARIAVEIS_*), tipo_do_dia, tema_do_dia, hora_em_texto e ambiente.
"""
import os
import re
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfo

from modelos import FalhaPrevista, Rede, Tema, TipoDia

RAIZ = Path(__file__).resolve().parent

# O preparo leva alguns minutos (com início às 8h a prévia chegava entre 8h04 e 8h08): começa antes, e a prévia
# pronta espera a hora dela. Pronta depois das 8h, sai assim que fica pronta.
HORA_INICIO_PREPARO = time(7, 30)
HORA_PREVIA = time(8, 0)
HORA_PUBLICACAO = time(12, 0)
# Começar depois disto não deixa à dona ao menos uma hora com a prévia: o dia não é preparado.
HORA_LIMITE_PREPARO = time(11, 0)
# Erro inesperado no preparo (rede, API do modelo): nova tentativa depois deste intervalo, até HORA_LIMITE_PREPARO
# ou até MAX_TENTATIVAS_DE_PREPARO no dia, o que vier primeiro.
MINUTOS_ENTRE_PREPAROS = 15
# Teto de tentativas por dia: cada uma pode refazer escolha e roteiro (centenas de chamadas ao modelo no pior caso),
# então repetir a cada 15 minutos até as 11h gastaria a cota num defeito que não passa sozinho.
MAX_TENTATIVAS_DE_PREPARO = 3
# Limite de tudo no dia: nada é publicado depois disto (spec 5.4, atraso no mesmo dia).
HORA_CORTE_PUBLICACAO = time(13, 0)
# Janela do corte: o primeiro passo depois das 13h ainda decide; um passo que só chega depois disto
# (máquina suspensa, passo travado) não publica mais nada no dia.
MINUTOS_DE_TOLERANCIA_DO_CORTE = 10
MAX_REFAZIMENTOS = 2
# Trocas de pauta por dia (botão "Trocar pauta"), contadas à parte dos refazimentos: cada troca é um preparo
# completo, e o limite segura o custo do dia (ver o teto de chamadas em tests/test_rotina_troca.py).
MAX_TROCAS_DE_PAUTA = 2
# Tentativas de cada troca: um erro passageiro (rede, Chrome) repete uma vez, reaproveitando o roteiro já escrito.
TENTATIVAS_DA_TROCA = 2
# Chamadas ao modelo por roteiro ou resumo: o modelo estoura limite por poucos caracteres e o
# retorno específico de cada reprovação costuma bastar para corrigir em até quatro rodadas.
TENTATIVAS_DE_ROTEIRO = 4
MINUTOS_REENVIO = 15
# A prévia refeita tem pressa: o corte das 13h está perto.
MINUTOS_REENVIO_REFEITA = 3
# Depois que a prévia refeita chega, a dona tem este tempo para responder antes de publicar.
MINUTOS_DE_ESPERA_APOS_REFAZER = 15
DIAS_SEM_ENVIO_PARA_PAUSAR = 2
# Teto por fonte entre as candidatas que vão ao modelo numa rodada de escolha (coleta._equilibrar_por_fonte).
MAX_POR_FONTE = 2
# Matéria com menos texto extraído que isto não rende roteiro (nota de versão, lista de links): vale como ilegível.
MIN_CARACTERES_DA_MATERIA = 1200
HORAS_MAX_NOTICIA = 48
# Notícia vetada, trocada, sem aprovação ou reprovada no preparo fica fora da coleta por estes dias (a notícia tem
# no máximo 48 h; a folga cobre o mesmo assunto republicado com data nova).
DIAS_DE_RECUSA_DA_NOTICIA = 7
# Artigo perene reprovado nas travas em tantos dias diferentes sai da fila; vetado sai na hora, para sempre.
TENTATIVAS_DO_ARTIGO_REPROVADO = 2
# O Buffer aceita o post na hora e a rede pode recusar depois; confere uma vez, passado este prazo.
MINUTOS_PARA_CONFERIR_PUBLICACAO = 10
# O que identifica a conta de quem opera (marca, blog, remetente, canais e voz) vem do ambiente, como os segredos:
# o repositório não carrega dado de conta. Lido aqui, uma vez, para os outros módulos seguirem usando a constante;
# valor ausente vira "" e a conferência de partida (VARIAVEIS_*) barra a subida dizendo o nome que falta.
# Como o público lê e ouve o nome da empresa, sempre com a grafia de NOME_DA_MARCA (nunca "MFF" nem "MFF Web Agency").
NOME_DA_MARCA = os.environ.get("NOME_DA_MARCA", "")
# Endereço do blog em WordPress, sem barra no fim (esquema e domínio).
URL_BLOG = os.environ.get("URL_BLOG", "")
# Artigos do blog que já viraram vídeo antes da rotina existir (slug do endereço).
ARTIGOS_JA_EM_VIDEO = frozenset({
    "core-web-vitals-em-2026-o-que-medir-e-como-corrigir",
    "automacao-de-whatsapp-para-vendas-de-alto-ticket-como-funciona",
    "google-em-setembro-de-2026-o-que-mudou-na-semana-e-o-que-exige-atencao-real",
    "sistemas-que-nao-conversam",
    "quanto-custa-um-site-profissional-em-2026",
})
# Hashtags fixas, escritas à mão: o modelo errava a grafia (Cibersseguranca). A mais específica vem
# primeiro porque o Facebook só usa as duas primeiras. Perdemos o tópico do dia; ganhamos grafia certa.
HASHTAGS_POR_TEMA: dict[Tema, list[str]] = {
    "ia": ["InteligenciaArtificial", "IA", "Tecnologia", "Negocios", NOME_DA_MARCA],
    "sites": ["Sites", "MarketingDigital", "Tecnologia", "Negocios", NOME_DA_MARCA],
    "ecommerce": ["Ecommerce", "Varejo", "VendasOnline", "Negocios", NOME_DA_MARCA],
    "tecnologia": ["Tecnologia", "Inovacao", "TransformacaoDigital", "Negocios", NOME_DA_MARCA],
}
# Frases em que a casa fala de si (convite, autoria, a própria ferramenta), completas: saem do campo antes do juiz.
# Lista fechada e estreita de propósito: frase da marca fora daqui vai inteira ao juiz, e um molde frouxo
# ("A mffwebagency explica que...") deixaria passar fato distorcido.
# Fechadas porque palavra livre depois de "para mais" deixava fato passar sem juiz ("para mais detalhes do apagão...").
SUBSTANTIVOS_DO_CONVITE = ("notícias", "conteúdo", "conteúdos", "análises", "leituras", "dicas", "novidades")
CONTINUACAO_DA_CHAMADA = "relevante para o seu negócio no digital"  # a chamada fixa de segunda a sexta a usa
CONTINUACOES_DO_CONVITE = ("como esta", "como essa", CONTINUACAO_DA_CHAMADA, "sobre tecnologia", "todos os dias",
                           "toda semana")
_CAUDA_DO_CONVITE = (f"(?: para mais (?:{'|'.join(map(re.escape, SUBSTANTIVOS_DO_CONVITE))})"
                     f"(?: (?:{'|'.join(map(re.escape, CONTINUACOES_DO_CONVITE))}))?)?")
MOLDES_DA_MARCA = (
    rf"Siga a {NOME_DA_MARCA}{_CAUDA_DO_CONVITE}[.!]?",
    rf"Leia (?:mais )?no blog da {NOME_DA_MARCA}[.!]?",
    rf"(?:Uma )?(?:[Ll]eitura|[Aa]nálise) da {NOME_DA_MARCA}[.!]?",
    rf"A {NOME_DA_MARCA} (?:indica|recomenda) a (?:análise|auditoria) gratuita do site(?: da {NOME_DA_MARCA})?[.!]?",
)
HASHTAGS_PERENE = ["MarketingDigital", "SEO", "Sites", "PequenasEmpresas", NOME_DA_MARCA]
HASHTAGS_RESUMO = ["ResumoDaSemana", "Tecnologia", "Negocios", "MarketingDigital", NOME_DA_MARCA]
# Aviso por e-mail (Resend): o remetente, na forma "Nome <caixa@dominio>", de um domínio verificado na conta.
REMETENTE_AVISO = os.environ.get("AVISO_EMAIL_DE", "")
ASSUNTO_AVISO = "Rotina de vídeos: aviso"
# Tempo limite das chamadas HTTP curtas (mensagem, aviso, resposta a toque); upload e espera longa têm o seu.
TIMEOUT_HTTP_CURTO_S = 15
# createPost baixa o vídeo da nossa URL antes de responder; prazo curto demais gera resultado incerto à toa.
TIMEOUT_PUBLICACAO_S = 60
# Veículos de notícia e o ModSecurity do WordPress barram cliente sem cara de navegador.
USER_AGENT_NAVEGADOR = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
# Canais do Buffer, um id por rede. Ids não são segredo, mas são da conta: ficam no ambiente.
CANAIS_BUFFER: dict[Rede, str] = {
    "tiktok": os.environ.get("BUFFER_CANAL_TIKTOK", ""),
    "instagram": os.environ.get("BUFFER_CANAL_INSTAGRAM", ""),
    "facebook": os.environ.get("BUFFER_CANAL_FACEBOOK", ""),
}
# ---------- áudio (narração ElevenLabs e trilha)
# Id da voz aprovada na ElevenLabs. Não é segredo, mas é escolha da conta: fica no ambiente, como a chave.
VOZ_ID = os.environ.get("ELEVENLABS_VOZ_ID", "")
MODELO_VOZ = "eleven_multilingual_v2"
IDIOMA_VOZ = "pt"
FORMATO_FALA = "mp3_44100_128"
URL_FALA = "https://api.elevenlabs.io/v1/text-to-speech"
TIMEOUT_FALA_S = 60
# Normal, depois as duas regerações do teto; 1,2 é o máximo que a ElevenLabs aceita.
VELOCIDADES_DA_FALA = (1.0, 1.1, 1.2)
# A cena fica parada este tempo depois da fala, para o último fonema não ser cortado na troca de tela.
FOLGA_APOS_FALA_S = 0.4
# 45 s: a notícia lida inteira dava ~80 s (medido em 2026-11-22), longe de qualquer teto razoável.
TETO_VIDEO_S = 45.0
# Estima a velocidade inicial, para a escada não gerar a fala três vezes à toa. 11,5: medido com a Fernanda a 1,0
# nas amostras narradas da revisão da tarefa 10b (2026-11-22). Os 12,9 de antes (1020 caracteres em 79 s, a
# notícia lida inteira) eram otimistas para as cenas curtas: a escada gerava a fala 2 a 3 vezes.
CARACTERES_POR_SEGUNDO = 11.5
# Última tela do resumo e do perene (há texto no blog para ler): a tela, a fala e o roteiro leem daqui.
CHAMADA_LINK_NA_BIO = "Link na bio"
# O que a narração lê em cada cena; o resto (apoio da capa, textos dos itens, passos, rótulos, veículo)
# fica só para leitura na tela, ou a fala passaria de 75 s. Notação: "campo" é o texto do campo;
# "campo.0" é o primeiro elemento de cada item da lista; "campo[2].1" é o segundo elemento do terceiro
# item; "=texto" é texto fixo. Uma tupla por cena.
CAMPOS_FALADOS = {
    "roteiro": (
        ("capa_titulo",),                       # a manchete abre o vídeo
        ("fato_texto",),                        # o fato em si; o título da cena é só rótulo
        ("contexto_texto",),                    # por que importa
        ("impacto_titulo", "impacto_itens.0"),  # título e os termos, sem as frases de cada um
        ("fazer_titulo",),                      # o convite; os passos ficam para ler
        ("chamada",),                           # encerramento
    ),
    "resumo": (
        ("capa_titulo",), ("itens[0].1",), ("itens[1].1",), ("itens[2].1",), ("itens[3].1",),
        ("=" + CHAMADA_LINK_NA_BIO,),                # o resumo fala os títulos; o veículo fica só na tela
    ),
}
# Como o modelo de fala soletra a sigla; só o texto falado muda, a tela fica como está.
# A ordem não importa: narracao.py casa a chave mais longa primeiro.
# CVE tem vogal, então a regra de sigla não a pega; fica aqui por ser lida letra a letra.
PRONUNCIA = {
    "MFF": "M F F", "SEO": "S E Ô", "mffwebagency": "M F F web agency", "CVE": "C V E",
    # Países e blocos saem por extenso: a voz soletra a sigla; "US" e "U.S." nunca casam "USB", "US$" nem "us".
    "EUA": "Estados Unidos", "US": "Estados Unidos", "U.S.": "Estados Unidos", "UK": "Reino Unido",
    "UE": "União Europeia",
    # A voz soletrava "FAQ" (pedido da dona em 2026-11-26): sigla com forma falada natural não se soletra.
    "FAQ": "perguntas frequentes", "FAQs": "perguntas frequentes",
}
# O ponto de "U.S." só fecha a frase quando a palavra seguinte, em maiúscula, abre frase em português ("nos U.S. Depois
# veio…"); "The U.S. Senate" não tem pausa. Lista de aberturas comuns, não gramática: errar para o lado de não pausar.
INICIOS_DE_FRASE = frozenset((
    "Depois", "Mas", "Isso", "Essa", "Esse", "Esta", "Este", "O", "A", "Os", "As", "Um", "Uma", "E", "Em", "No", "Na",
    "Com", "Para", "Por", "Se", "Ele", "Ela", "Eles", "Elas", "Hoje", "Agora", "Antes", "Assim", "Também", "Quando",
    "Já", "Veja", "Confira", "Vale", "Peça", "Segundo", "Enquanto", "Ainda", "Nos", "Nas", "Entre", "Mesmo",
))
# Sigla de até 4 letras maiúsculas sem vogal (PM, CVE, CRM) é soletrada; "&" vira " e ".
# Com vogal (IA, ONU, PIX) a fala lê como palavra, então não entra.
MAX_LETRAS_DE_SIGLA = 4
# A trilha é o fundo: sob a fala fica baixa (0,14 linear; a dona pediu "pelo menos 15%"); sozinha é a
# protagonista e precisa passar do limite de silêncio da conferência.
VOLUME_TRILHA_SOB_FALA = 0.14
VOLUME_TRILHA_SOZINHA = 0.5
FADE_FINAL_S = 1.0
PASTA_TRILHAS = RAIZ / "trilhas"
TRILHA_PADRAO = "padrao"
# Conferência do vídeo com áudio.
TOLERANCIA_AUDIO_S = 0.15
VOLUME_MINIMO_DB = -35.0
# ---------- pauta sensível (spec 5.4): só publica com "Aprovar"
# Um lugar só: o pedido da escolha ao modelo, o esquema dele e a ajuda do comando leem daqui.
DEFINICAO_PAUTA_SENSIVEL = ("o centro da notícia é acusação, processo, investigação, punição, ou falha e incidente "
                            "de segurança atribuídos a empresa, órgão ou pessoa com nome")
# Rede de palavras que o código confere no título e no começo do texto da matéria; soma-se à marca do modelo e basta
# uma dizer sim. Comparada sem acento nem caixa, por palavra inteira; terminada em "*" é radical (a palavra começa
# assim). Falso alarme é preferível a furo: "processo seletivo" e "processa pagamentos" também marcam, de
# propósito. Ficam fora só as formas que nada têm de pauta e aparecem toda semana: "processador",
# "processamento" (por isso "processo" e "processa" vão por extenso) e "atacado" (comércio; por isso "atacou").
PALAVRAS_SENSIVEIS = (
    "processo", "processos", "processa", "processam", "processou", "processaram", "processar", "processada",
    "processado", "processadas", "processados", "processando",
    "acusa*", "denunci*", "investiga*", "inquerito*", "indicia*", "multa*", "multou", "multaram", "conden*",
    "fraud*", "puni*", "sancao", "sancoes", "sancion*", "vazamento*", "vazou", "vazaram", "vazad*", "invas*",
    "invadi*", "hacker*", "hackea*", "ataque*", "atacou", "atacaram", "golpe*", "golpista*", "tribuna*",
    "justica*", "policia*", "cade", "sec", "anpd", "procon", "mpf",
    "lawsuit*", "sued", "sues", "suing", "breach*", "hacked", "hack", "probe*", "fined", "indict*",
    "investigat*", "accus*", "convict*", "scam*", "leak*", "attack*",
    # Inglês das fontes americanas (rodada 1 da tarefa 13): a rede pegava 14 de 68 itens reais e deixava passar
    # "… to pay $100M in FTC settlement", "Poisons Over 7,600 Code Repositories to Spread Malware".
    # Palavras ambíguas ficam: "charges" (também tarifa), "court", "ban" marcam à toa, e é de propósito.
    # "recall" só como recolhimento de produto ("recalls", "recall of"): "Flashcards … recall" é memória, e "flaw" é
    # palavra inteira ("flawless" não marca). Entrada com espaço casa duas palavras seguidas.
    # "fine" sozinho fica de fora: "fine-tune" é rotina nas pautas de IA e marcaria quase todo dia.
    "settlement*", "settle", "settles", "settled", "settling", "charged", "charges", "antitrust", "ban", "bans",
    "banned", "penalty", "penalties", "fines", "malware", "ransomware", "vulnerabilit*", "flaw", "flaws", "exploit*",
    "outage*", "steal", "steals", "stole", "stolen", "stealing", "phishing", "ftc", "doj", "court", "courts",
    "ruling*", "regulator*", "recalls", "recalled", "recall of",
)
# A rede olha o título e só este começo do texto, onde mora o centro da notícia: no corpo inteiro casava palavra
# incidental quase todo dia (lote v7: "Denúncia" nome de recurso, "attack traffic", "ataque" numa frase que o nega).
CARACTERES_DA_REDE = 400
# Lembretes da prévia sensível ainda sem resposta: um por horário.
HORAS_DOS_LEMBRETES = (time(11, 0), HORA_PUBLICACAO)

# ---------- partida (partida.py): o programa não sobe sem isto
# 22.12: o mínimo do puppeteer-core fixado no package.json (engines). 4.4: a primeira versão com a opção
# normalize do amix, que mixagem.py usa na mistura da fala com a trilha.
NODE_MINIMO = (22, 12)
FFMPEG_MINIMO = (4, 4)
# O que a amostra lê do ambiente; servir lê isto e o que publica e avisa. cli.construir_deps não lê mais nada
# (um teste confere).
# As de marca, blog e voz entram na amostra porque o roteiro, a fila do blog e a narração as usam; as de canal e
# remetente só no servir, que publica e avisa. Estas sete são lidas no topo deste arquivo, não por `ambiente()`.
VARIAVEIS_DA_AMOSTRA = ("ANTHROPIC_API_KEY", "WP_CATEGORIA_RESUMO", "NOME_DA_MARCA", "URL_BLOG", "ELEVENLABS_VOZ_ID")
VARIAVEIS_DO_SERVIR = VARIAVEIS_DA_AMOSTRA + (
    "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "RESEND_API_KEY", "AVISO_EMAIL_DE", "AVISO_EMAIL_PARA", "BUFFER_TOKEN",
    "BUFFER_CANAL_TIKTOK", "BUFFER_CANAL_INSTAGRAM", "BUFFER_CANAL_FACEBOOK", "WP_USUARIO",
    "WP_SENHA_APP", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "R2_URL_PUBLICA",
)

# Toda comparação de hora usa este fuso; o servidor roda em UTC.
FUSO = ZoneInfo("America/Sao_Paulo")

# Único lugar do projeto onde o nome do modelo aparece.
MODELO_PADRAO = "claude-haiku-5-5"

# date.weekday(): segunda=0 ... sexta=4
_TEMA_POR_DIA_UTIL: dict[int, Tema] = {
    0: "ia",
    1: "sites",
    2: "ecommerce",
    3: "tecnologia",
    4: "ia",
}
_SABADO = 5


def tipo_do_dia(data: date) -> TipoDia:
    dia = data.weekday()
    if dia in _TEMA_POR_DIA_UTIL:
        return "noticia"
    return "perene" if dia == _SABADO else "resumo"


def tema_do_dia(data: date) -> Tema | None:
    return _TEMA_POR_DIA_UTIL.get(data.weekday())


def categoria_da_trilha(tipo: TipoDia, tema: Tema | None) -> str:
    """Nome do arquivo de trilha do dia: perene e resumo têm a sua; a notícia usa a do tema."""
    return tema if tipo == "noticia" and tema else tipo


def pasta_de_dados() -> Path:
    """Onde ficam o registro, os vídeos do dia e o cache da fala: PASTA_DADOS, ou `dados/` ao lado do código. A
    variável existe para o contêiner apontar para um volume, sem escrever dentro da imagem."""
    return Path(os.environ.get("PASTA_DADOS") or RAIZ / "dados")


def audio_ligado() -> bool:
    """AUDIO=0 desliga fala e trilha e devolve o vídeo mudo de antes; qualquer outro valor liga."""
    return os.environ.get("AUDIO", "1") != "0"


def hora_em_texto(hora: time) -> str:
    """"12h" para hora cheia, "12h30" quando há minutos: a forma das mensagens à dona."""
    return f"{hora.hour}h{hora.minute:02d}" if hora.minute else f"{hora.hour}h"


def ambiente(nome: str) -> str:
    valor = os.environ.get(nome, "")
    if not valor:
        raise FalhaPrevista(f"Variável de ambiente ausente: {nome}")
    return valor


def modelo() -> str:
    return os.environ.get("MODELO") or MODELO_PADRAO
