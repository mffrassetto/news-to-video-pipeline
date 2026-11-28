"""Confere com o modelo real que a pauta vetada em 2026-11-26 (fábrica de carros) não é escolhida.
Consome roteiro.escolher e a fixture `cliente` (conftest); lê só ANTHROPIC_API_KEY do .env.
Marcado integracao (rede e custo): rode com `pytest -m integracao tests/test_escolha_real.py`.
"""
import pytest

import roteiro
from test_roteiro import MONTADORA

pytestmark = pytest.mark.integracao


def test_modelo_real_responde_nenhuma_serve_para_a_fabrica_de_carros(cliente):
    assert roteiro.escolher([MONTADORA], "tecnologia", cliente) is None
