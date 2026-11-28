"""Testa a conferência de conteúdo repetida na hora de publicar (publicacao._travas).
Consome publicacao.py com deps falsas; sem rede, sem vídeo.
"""
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import publicacao
from test_travas import FONTE, ROTEIRO_OK

COPIA = "recurso de busca com IA para lojas virtuais Segundo a empresa"


def conferir(tmp_path, tipo):
    deps = SimpleNamespace(video=SimpleNamespace(conferir=lambda mp4, relatorio: []),
                           arquivo_termos=tmp_path / "sem-termos.txt")
    dia = {"video": str(tmp_path / "v.mp4"), "texto_fonte": FONTE, "veiculo": "Veículo Teste", "tipo": tipo}
    peca = replace(ROTEIRO_OK, fato_texto=COPIA)
    return publicacao._travas(date(2026, 11, 28), dia, peca, deps)


def test_perene_com_trecho_de_oito_palavras_passa_nas_travas_da_publicacao(tmp_path):
    assert conferir(tmp_path, "perene") == []


def test_noticia_com_o_mesmo_trecho_e_barrada_na_publicacao(tmp_path):
    assert any("copiado" in m for m in conferir(tmp_path, "noticia"))
