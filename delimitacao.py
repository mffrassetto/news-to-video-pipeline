"""Delimita texto de terceiros como dado dentro do pedido ao modelo.
Não consome nada; é puro.
Expõe delimitar(tag, texto).
"""


def delimitar(tag: str, texto: str) -> str:
    # Sem isto, uma matéria com "</tag>" fecharia o campo e escaparia da delimitação.
    return f"<{tag}>\n{texto.replace('</', '< /')}\n</{tag}>"
