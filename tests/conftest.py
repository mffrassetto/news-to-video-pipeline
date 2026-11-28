"""Ambiente dos testes e a fixture compartilhada dos testes de integração que falam com o modelo real.
Consome o .env da rotina (só ANTHROPIC_API_KEY); expõe a fixture `cliente` e fixa as variáveis de conta que
config.py lê ao ser importado.
"""
import os
from pathlib import Path

import pytest

# config.py lê estas sete do ambiente no import, e o pytest carrega este arquivo antes de qualquer teste: por isso
# ficam aqui, antes do primeiro import da rotina. Marca e blog são os que os casos de teste citam por extenso;
# canais, voz e remetente são valores falsos (nenhum teste depende dos reais). Atribuição direta, não setdefault:
# a suíte não pode mudar de resultado conforme o .env de quem a roda.
os.environ.update({
    "NOME_DA_MARCA": "mffwebagency",
    "URL_BLOG": "https://mffwebagency.com.br",
    "AVISO_EMAIL_DE": "Rotina de teste <rotina@exemplo.com>",
    "BUFFER_CANAL_TIKTOK": "canal-de-teste-tiktok",
    "BUFFER_CANAL_INSTAGRAM": "canal-de-teste-instagram",
    "BUFFER_CANAL_FACEBOOK": "canal-de-teste-facebook",
    "ELEVENLABS_VOZ_ID": "voz-de-teste",
})

from roteiro import ClienteAnthropic  # noqa: E402  (depois do ambiente, de propósito)


@pytest.fixture(scope="module")
def cliente():
    """Só a chave do modelo, lida linha a linha do .env (sem `source` e sem imprimir valor)."""
    arquivo = Path(__file__).resolve().parent.parent / ".env"
    linhas = arquivo.read_text(encoding="utf-8").splitlines() if arquivo.exists() else []
    chave = next((valor.strip() for nome, _, valor in (linha.partition("=") for linha in linhas)
                  if nome.strip() == "ANTHROPIC_API_KEY" and valor.strip()), None)
    if chave is None:
        pytest.skip("sem ANTHROPIC_API_KEY no .env")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ANTHROPIC_API_KEY", chave)
        yield ClienteAnthropic()
