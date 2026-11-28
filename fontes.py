"""Lista fechada de veículos e feeds RSS/Atom que a rotina lê, por tema, e o que cada veículo traz que não é notícia.
Não consome nada; cada endereço respondeu com itens legíveis e páginas com texto em 2026-11-27. Critério: fontes
oficiais e imprensa especializada de empresas dos EUA; duas exceções à regra das 72 horas (Search Central, Stripe).
Expõe Fonte, FONTES e os dados de filtro (MARCADORES_DE_PATROCINIO, NAO_E_NOTICIA_*, AUTORES_DA_CASA, CREDITOS_DA_CASA).
"""
from dataclasses import dataclass

from modelos import Tema


@dataclass(frozen=True)
class Fonte:
    veiculo: str
    tema: Tema
    rss: str


FONTES: list[Fonte] = [
    # Fontes primárias primeiro, imprensa especializada depois; a ordem não pesa na escolha (coleta.candidatas
    # ordena por data), só decide qual feed fica quando dois trazem a mesma URL.
    Fonte("OpenAI", "ia", "https://openai.com/news/rss.xml"),
    Fonte("Google AI", "ia", "https://blog.google/technology/ai/rss/"),
    Fonte("Hugging Face", "ia", "https://huggingface.co/blog/feed.xml"),
    Fonte("NVIDIA Blog", "ia", "https://blogs.nvidia.com/feed/"),
    Fonte("AWS Machine Learning Blog", "ia", "https://aws.amazon.com/blogs/machine-learning/feed/"),
    Fonte("GitHub Blog", "ia", "https://github.blog/feed/"),
    # Do grupo Alphabet, como o Google AI: pesquisa e produto no mesmo blog.
    Fonte("Google DeepMind", "ia", "https://deepmind.google/blog/rss.xml"),
    Fonte("Microsoft Source", "ia", "https://news.microsoft.com/source/feed/"),
    Fonte("VentureBeat", "ia", "https://venturebeat.com/feed/"),

    # Exceção ao teste das 72 horas: fonte oficial de baixa frequência, que publica quando muda regra de busca,
    # a pauta de maior valor do tema.
    Fonte("Google Search Central", "sites", "https://developers.google.com/search/blog/feed.xml"),
    Fonte("WordPress News", "sites", "https://wordpress.org/news/feed/"),
    Fonte("Cloudflare Blog", "sites", "https://blog.cloudflare.com/rss/"),
    Fonte("Vercel", "sites", "https://vercel.com/atom"),
    Fonte("Search Engine Journal", "sites", "https://www.searchenginejournal.com/feed/"),

    # Exceção às 72 horas: o Stripe publica cerca de uma vez por semana (último item de 2026-11-23); entra para o
    # tema ter cinco fontes vivas, e o filtro de texto mínimo tira o que for nota curta.
    Fonte("Stripe", "ecommerce", "https://stripe.com/blog/feed.rss"),
    Fonte("About Amazon", "ecommerce", "https://www.aboutamazon.com/news/rss"),
    Fonte("Practical Ecommerce", "ecommerce", "https://www.practicalecommerce.com/feed"),
    Fonte("Digital Commerce 360", "ecommerce", "https://www.digitalcommerce360.com/feed/"),
    Fonte("Modern Retail", "ecommerce", "https://www.modernretail.co/feed/"),

    Fonte("Google Workspace Updates", "tecnologia", "https://workspaceupdates.googleblog.com/atom.xml"),
    Fonte("AWS News Blog", "tecnologia", "https://aws.amazon.com/blogs/aws/feed/"),
    Fonte("ZDNET", "tecnologia", "https://www.zdnet.com/news/rss.xml"),
    Fonte("InfoWorld", "tecnologia", "https://www.infoworld.com/feed/"),
    Fonte("BleepingComputer", "tecnologia", "https://www.bleepingcomputer.com/feed/"),
    Fonte("The Hacker News", "tecnologia", "https://feeds.feedburner.com/TheHackersNews"),
]

# O que cada veículo traz que não é notícia. Expressões regulares sem diferença de caixa; casos reais de 2026-11-26/27.
# Marcadores de patrocínio, para toda fonte: lidos no título, no resumo e no autor do feed e no texto INTEIRO da página
# (BleepingComputer assina o patrocinado no fim da página; a VentureBeat avisa no resumo).
MARCADORES_DE_PATROCINIO = (
    r"\bpresented by\b", r"\bsponsored by\b", r"\bsponsored and written by\b", r"\bsponsor content\b",
    r"\bin partnership with\b", r"\bpaid post\b",
)
# Só no título, por veículo: é o título que diz que o item é oferta, lista de fornecedores ou review. Oferta é "Deal:"
# ou "Get N% off"; "Fake Black Friday deals on Telegram steal card data" é notícia. "best … of 2026" e "I gave…" só
# no começo do título (o ZDNET), e "this webinar" é o próprio veículo anunciando o seu (o Hacker News).
NAO_E_NOTICIA_NO_TITULO: dict[str, tuple[str, ...]] = {
    "BleepingComputer": (r"\bblack friday deals?:", r"\bget \d+\s?% off\b"),
    "The Hacker News": (r"\b(?:this|our|upcoming|free) webinar\b",),
    "ZDNET": (r"^(?:zdnet[’']s |the )?best\b[^:]{0,60}\bof 20\d\d\b", r"^i (?:gave|tried|tested|used)\b"),
    "Practical Ecommerce": (r"^new ecommerce tools\b",),
}
# Aviso de afiliado que mora no fim da página, não no feed.
NAO_E_NOTICIA_NA_PAGINA: dict[str, tuple[str, ...]] = {
    "BleepingComputer": (r"will earn a commission",),
}
# O Hacker News assina a matéria da redação com o nome do repórter e o conteúdo de fornecedor com "The Hacker News"
# (checado nos 50 itens do feed de 2026-11-27: 5 de fornecedor, todos assim, e nenhum de redação). O feed não distingue
# (o autor é sempre o mesmo); só o HTML da página, daí a regra sobre o HTML.
ASSINATURA_DE_FORNECEDOR_NA_PAGINA: dict[str, str] = {
    "The Hacker News": r"itemprop='author'[^>]*>\s*<meta content='The Hacker News' itemprop='name'",
}
# Coluna de convidado no Search Engine Journal: o feed traz o autor em dc:creator e o título termina em
# "via @sejournal, @autor". Só estes são da casa; o crédito do título é o segundo sinal.
AUTORES_DA_CASA: dict[str, tuple[str, ...]] = {
    "Search Engine Journal": ("Matt G. Southern", "Roger Montti"),
}
CREDITOS_DA_CASA: dict[str, tuple[str, ...]] = {
    "Search Engine Journal": ("@sejournal", "@MattGSouthern", "@martinibuster"),
}
