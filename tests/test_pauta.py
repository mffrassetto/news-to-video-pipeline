"""Testa a marca de pauta sensível: a rede de palavras do código e a soma com a marca do modelo.
Consome pauta.py e config.PALAVRAS_SENSIVEIS; pura, sem rede nem modelo.
"""
import json
from pathlib import Path

import pytest

import config
import pauta


@pytest.mark.parametrize("titulo", [
    "Editora processa a Orbe IA", "Justiça manda a Vértice pagar", "CADE investiga a Lumina",
    "SEC abre inquérito sobre a Órbita", "Polícia indicia dono de loja", "Procon multa varejista",
    "Empresa é condenada por fraude", "Vazamento expõe dados de clientes", "Invasão derruba site do governo",
    "Hackers atacam banco", "Golpe do Pix cresce", "ANPD pune hospital", "Tribunal suspende aplicativo",
    "Startup é acusada de copiar código", "Ex-funcionário denuncia a empresa",
    "Vertice sued over teen safety", "Lumina faces lawsuit", "Data breach at retailer", "Store was hacked",
    "EU probe into Boreal", "Farol Alto fined in France",
])
def test_rede_marca_pauta_de_acusacao_processo_punicao_e_incidente(titulo):
    assert pauta.motivo_da_rede(titulo, "") is not None


@pytest.mark.parametrize("texto", [
    # Falso alarme de propósito: prefira avisar à toa a deixar passar (ver config.PALAVRAS_SENSIVEIS).
    "O processo seletivo da empresa abriu vagas.", "A plataforma processa pagamentos em segundos.",
])
def test_falso_alarme_obvio_continua_sensivel_por_prudencia(texto):
    assert pauta.motivo_da_rede("Novidade", texto) is not None


@pytest.mark.parametrize("texto", [
    "A Acme lançou um recurso de busca com IA para lojas virtuais.",
    "O novo processador da Intel é mais rápido.",           # "processador" não é "processa"
    "A seção de ofertas cresceu.",                          # "seção" não é "SEC"
    "A cadeia de lojas abriu filiais.",                     # "cadeia" não é "CADE"
    "Venda no atacado e no varejo.",                        # "atacado" (comércio) fica fora da lista
    "O processamento de imagens ficou melhor.",             # "processamento" não é forma de "processar"
])
def test_palavra_inteira_nao_casa_dentro_de_outra(texto):
    assert pauta.motivo_da_rede("Lançamento", texto) is None


def test_comparacao_ignora_acento_e_caixa():
    assert pauta.motivo_da_rede("INQUERITO aberto", "") is not None
    assert pauta.motivo_da_rede("justica decide", "") is not None
    assert pauta.motivo_da_rede("Investigação", "") is not None


def test_motivo_cita_a_palavra_como_escrita_e_onde_ela_esta():
    assert "«processa»" in pauta.motivo_da_rede("Editora Processa a Orbe IA", "")
    assert "«investigação»" in pauta.motivo_da_rede("Investigação na SEC", "")
    assert "título" in pauta.motivo_da_rede("Editora processa a Orbe IA", "")
    assert "começo da matéria" in pauta.motivo_da_rede("Lançamento", "A empresa foi multada.")


def test_lista_de_palavras_mora_em_config_e_cobre_o_que_o_brief_pede():
    for palavra in ("processo", "processa", "acusa*", "denunci*", "investiga*", "inquerito*", "indicia*",
                    "multa*", "conden*", "fraud*", "vazamento*", "invas*", "hacker*", "ataque*", "golpe*",
                    "tribuna*", "justica*", "cade", "sec", "anpd", "procon", "lawsuit*", "sued", "breach*",
                    "hacked", "probe*", "fined"):
        assert palavra in config.PALAVRAS_SENSIVEIS


# ---------- soma: modelo OU rede

def test_modelo_diz_sensivel_marca_com_o_motivo_dele():
    marca = pauta.marcar(True, "acusa empresa com nome", "Lançamento", "texto sem nada")
    assert marca.sensivel and "acusa empresa com nome" in marca.motivo


def test_rede_marca_mesmo_com_o_modelo_dizendo_que_nao():
    marca = pauta.marcar(False, "lançamento", "Lançamento", "A empresa foi multada.")
    assert marca.sensivel and "multada" in marca.motivo


def test_modelo_e_rede_dizendo_nao_nao_marca():
    assert pauta.marcar(False, "lançamento", "Lançamento", "Texto limpo.") == pauta.Marca(False, None)


def test_sem_resposta_do_modelo_e_sensivel():
    marca = pauta.marcar(None, None, "Lançamento", "Texto limpo.")
    assert marca.sensivel and marca.motivo == pauta.MOTIVO_SEM_RESPOSTA_DO_MODELO


def test_resumo_e_sensivel_se_algum_item_for():
    itens = [{"titulo": "Loja nova", "texto": "Abriu.", "sensivel": False},
             {"titulo": "SEC e Órbita", "texto": "Contas.", "sensivel": True, "motivo_sensivel": "investigação"}]
    marca = pauta.marcar_resumo(itens)
    assert marca.sensivel and "SEC e Órbita" in marca.motivo and "investigação" in marca.motivo


def test_resumo_passa_a_rede_em_cada_item_mesmo_sem_marca_gravada():
    """Dia gravado antes da marca existir (coluna vazia) não escapa: a rede confere o texto de novo."""
    itens = [{"titulo": "Loja nova", "texto": "A empresa foi multada.", "sensivel": None}]
    assert pauta.marcar_resumo(itens).sensivel


def test_resumo_sem_item_sensivel_nao_marca():
    itens = [{"titulo": "Loja nova", "texto": "Abriu.", "sensivel": False}] * 4
    assert pauta.marcar_resumo(itens) == pauta.Marca(False, None)


# ---------- rodada 1: marca ausente, janela da rede, definição num lugar só

@pytest.mark.parametrize("tipo", ["noticia", "resumo", None])
def test_marca_ausente_no_registro_vale_sensivel(tipo):
    marca = pauta.marca_do_dia({"sensivel": None, "motivo_sensivel": None, "tipo": tipo})
    assert marca.sensivel and marca.motivo == pauta.MOTIVO_SEM_MARCA_GRAVADA


def test_marca_ausente_em_dia_perene_nao_e_sensivel():
    assert pauta.marca_do_dia({"sensivel": None, "motivo_sensivel": None, "tipo": "perene"}) == pauta.SEM_MARCA


def test_marca_gravada_e_lida_como_esta():
    assert pauta.marca_do_dia({"sensivel": 0, "motivo_sensivel": None, "tipo": "noticia"}) == pauta.SEM_MARCA
    marca = pauta.marca_do_dia({"sensivel": 1, "motivo_sensivel": "processo", "tipo": "noticia"})
    assert marca == pauta.Marca(True, "processo")
    assert pauta.marca_do_dia({"sensivel": 1, "motivo_sensivel": None, "tipo": "noticia"}).motivo


def test_rede_olha_so_o_titulo_e_o_comeco_do_texto():
    limpo = "palavra " * (config.CARACTERES_DA_REDE // 8 + 5)
    assert pauta.motivo_da_rede("Lançamento", limpo + "A empresa foi multada.") is None
    assert pauta.motivo_da_rede("Lançamento", "A empresa foi multada. " + limpo) is not None


def test_definicao_de_pauta_sensivel_mora_em_config_e_chega_a_escolha():
    import roteiro
    assert config.DEFINICAO_PAUTA_SENSIVEL in roteiro.SISTEMA_ESCOLHA
    assert config.DEFINICAO_PAUTA_SENSIVEL in roteiro.ESQUEMA_ESCOLHA["properties"]["sensivel"]["description"]


def test_corte_do_comeco_nao_parte_palavra_ao_meio():
    """Lote v7, 25/11: o corte em 400 caracteres deixou «O sec» (de «século») e casou a sigla SEC."""
    texto = "a" * (config.CARACTERES_DA_REDE - 6) + " O século passado."
    assert pauta.motivo_da_rede("Apagões", texto) is None


DIAS_V7 = Path(__file__).parent / "dados" / "pauta-v7"


@pytest.mark.parametrize("dia, rede_marca", [
    ("2026-11-23", False),  # «denúncia» era nome de recurso, no meio do texto
    ("2026-11-24", True),   # era «attack traffic», no meio do texto; desde a rodada 1 da tarefa 13 «flaw» e
                            # «vulnerability» no começo marcam a divulgação de falha, e é para marcar
    ("2026-11-25", False),  # «ataque» numa frase que o nega, no meio do texto
    ("2026-11-26", True),   # «acusado» no título: o centro da notícia
])
def test_rede_reaplicada_as_materias_reais_do_lote_v7(dia, rede_marca):
    materia = json.loads((DIAS_V7 / f"{dia}.json").read_text(encoding="utf-8"))
    assert (pauta.motivo_da_rede(materia["titulo"], materia["texto"]) is not None) is rede_marca


def test_subir_nunca_baixa_a_marca_e_a_nova_sensivel_traz_o_seu_motivo():
    sensivel, outra = pauta.Marca(True, "item a"), pauta.Marca(True, "item b")
    assert pauta.subir(sensivel, pauta.SEM_MARCA) == sensivel
    assert pauta.subir(pauta.SEM_MARCA, outra) == outra and pauta.subir(sensivel, outra) == outra
    assert pauta.subir(pauta.SEM_MARCA, pauta.SEM_MARCA) == pauta.SEM_MARCA


# ---------- tarefa 13, rodada 1: a rede lê o inglês das fontes americanas (títulos inventados, no molde dos feeds americanos)

@pytest.mark.parametrize("titulo", [
    "Example retailer to pay $100M in FTC settlement over deceptive practices claims",
    "Fictional Greyheron Group Poisons Over 7,600 Code Repositories to Spread Malware",
    "Example Cloud confirms its worst-ever email outage",
    "Example CMS Warns of New Highly Critical Site Takeover Vulnerability Under Active Exploitation",
    "Tidewater malware steals webmail messages via fake spreadsheet extension",
    "Store owner charged over fake reviews", "DOJ antitrust case against the platform", "Platform banned the app",
    "Retailer settles with regulators", "Judge issues ruling on recall", "Ransomware hits hosting provider",
    "Fake paid expert interviews impersonate brands to steal example account logins", "Critical flaw patched",
    "Credentials stolen in phishing campaign", "Company hit with $5M penalty", "Exploited bug in plugin",
])
def test_rede_marca_o_ingles_de_acusacao_acordo_e_incidente(titulo):
    assert pauta.motivo_da_rede(titulo, "") is not None


@pytest.mark.parametrize("titulo", [
    "Fine-tune your store search with embeddings",
    "You can turn example chatbot documents into desktop apps now – here’s how",
    "Younger workers are the least interested in AI at work – and it’s not even close",
    "Tool servers can now deliver AI agent skills, changing what companies can build",
    "Introducing Example Search for Agents", "Example Search Announces December 2026 Ranking Update Ahead Of Rollout",
    "Example Analytics data shows online holiday spending up 9.1% ahead of the holidays",
])
def test_titulo_inocente_em_ingles_passa_pela_rede(titulo):
    assert pauta.motivo_da_rede(titulo, "") is None


def test_falso_alarme_em_ingles_fica_de_proposito_nas_palavras_ambiguas():
    assert pauta.motivo_da_rede("Shipping charges explained for new sellers", "") is not None
    assert pauta.motivo_da_rede("Court of the future: virtual hearings", "") is not None


@pytest.mark.parametrize("titulo", [
    "Flashcards in Example Notebook help recall", "A flawless launch for the new store builder",
    "Memory recall in long-context models", "Introducing Example Search for Agents",
])
def test_flaw_e_recall_so_marcam_no_sentido_de_falha_e_de_recolhimento(titulo):
    assert pauta.motivo_da_rede(titulo, "") is None


@pytest.mark.parametrize("titulo", ["Critical flaw patched", "Three flaws fixed", "Example Motors recall of 100,000 cars",
                                    "Company recalls its router", "Router recalled after fires"])
def test_flaw_e_recall_de_produto_marcam(titulo):
    assert pauta.motivo_da_rede(titulo, "") is not None


def test_palavra_incidental_fora_dos_primeiros_400_caracteres_nao_marca():
    """Guarda do caso do lote v7 de 24/11 («attack traffic» no meio do texto), que a rede em inglês deixou de cobrir
    com a matéria real: o texto de teste é fabricado e põe a palavra depois da janela."""
    limpo = "The platform added routing rules and a new dashboard for operators. " * 8
    assert len(limpo) > config.CARACTERES_DA_REDE
    assert pauta.motivo_da_rede("Example Edge adds routing rules", limpo + "Some attack traffic is filtered.") is None
    assert pauta.motivo_da_rede("Example Edge adds routing rules", "Some attack traffic is filtered. " + limpo)
