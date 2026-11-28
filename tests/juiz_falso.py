"""Respostas falsas do juiz de fidelidade para os testes do roteiro e da rotina.
Consome o pedido (usuário delimitado) e o esquema que fidelidade.py monta; nenhuma rede.
Expõe vereditos_fieis: o veredito "fiel", com citação real da matéria, do campo pedido.
"""
import re

_MATERIA = re.compile(r"<(materia(?:_\d+)?)>\n(.*?)\n</\1>", re.DOTALL)
PALAVRAS_DA_CITACAO = 8


def _citacao(campo: str, materias: dict[str, str]) -> str:
    # Título de item do resumo cita a matéria do seu dia, como fidelidade.py exige.
    item = re.match(r"itens\[(\d+)\]", campo)
    texto = materias.get(f"materia_{int(item.group(1)) + 1}") if item else None
    # As primeiras palavras inteiras da matéria: a citação vale por palavra inteira, com piso de quatro.
    return " ".join((texto or next(iter(materias.values()), "")).split()[:PALAVRAS_DA_CITACAO])


def vereditos_fieis(usuario: str, esquema: dict, trocas: list[dict] = ()) -> dict:
    """O veredito do campo pedido: o de `trocas` se houver (ex.: uma distorção na capa), senão "fiel" com citação
    real. Uma troca de campo que não foi pedido volta como veio, como um juiz que responde sobre outro campo."""
    materias = dict(_MATERIA.findall(usuario))
    [campo] = esquema["properties"]["campo"]["enum"]
    proprio = next((t for t in trocas if t["campo"] == campo), None)
    if proprio or trocas:
        return proprio or trocas[0]
    return {"campo": campo, "trechos_materia": [_citacao(campo, materias)], "categoria": "fiel", "problema": "ok"}
