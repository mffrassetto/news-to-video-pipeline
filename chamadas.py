"""Gravador de chamadas da amostra: envolve o cliente do modelo e anota cada chamada e os motivos de cada tentativa.
Consome um cliente com responder(sistema, usuario, esquema) e tokens_usados, e um cronômetro (segundos).
Expõe GravadorDeChamadas (responder, anotar_tentativa, anotar_reparo, tokens_usados, dados, gravar); só a amostra
o usa.
"""
import json
from collections import Counter
from pathlib import Path


def _tipo(esquema: dict) -> str:
    """O tipo da chamada pelo esquema que roteiro.py e fidelidade.py montam."""
    propriedades = esquema.get("properties", {})
    if "trechos_materia" in propriedades:
        return "juiz"
    if "nenhuma_serve" in propriedades:
        return "escolha"
    if "campo_0" in propriedades:
        return "reparo"
    if "corrigido_0" in propriedades:
        return "reescrita"  # o reparo dirigido de fidelidade e de cópia (reparo.py)
    return "escrita"


# Entradas que não são chamadas ao modelo: o que roteiro.py e reparo.py anotam entre elas.
_ANOTACOES = ("tentativa", "reparo_dirigido")


class GravadorDeChamadas:
    def __init__(self, cliente, cronometro):
        self._cliente, self._cronometro = cliente, cronometro
        self._registros: list[dict] = []

    @property
    def tokens_usados(self) -> int:
        return self._cliente.tokens_usados

    def responder(self, sistema: str, usuario: str, esquema: dict) -> dict:
        tipo = _tipo(esquema)
        registro = {"tipo": tipo}
        if tipo == "juiz":
            registro["campo"] = esquema["properties"]["campo"]["enum"][0]
        inicio = self._cronometro()
        try:
            registro["resposta"] = self._cliente.responder(sistema, usuario, esquema)
            return registro["resposta"]
        except Exception as erro:
            registro["erro"] = type(erro).__name__  # só o tipo: a mensagem pode trazer dado da API
            raise
        finally:
            registro["segundos"] = round(self._cronometro() - inicio, 1)
            self._registros.append(registro)

    def anotar_tentativa(self, motivos: list[str]) -> None:
        """Chamado por roteiro._pedir ao fim de cada tentativa; lista vazia = tentativa aprovada."""
        numero = sum(r["tipo"] == "tentativa" for r in self._registros) + 1
        self._registros.append({"tipo": "tentativa", "numero": numero, "motivos": list(motivos)})

    def anotar_reparo(self, campos: list[str]) -> None:
        """Chamado por reparo.py a cada rodada: os campos que o reparo dirigido reescreveu."""
        self._registros.append({"tipo": "reparo_dirigido", "campos": list(campos)})

    def dados(self) -> dict:
        chamadas = [r for r in self._registros if r["tipo"] not in _ANOTACOES]
        total = {"chamadas": len(chamadas), **Counter(r["tipo"] for r in chamadas),
                 "segundos": round(sum(r["segundos"] for r in chamadas), 1)}
        reparos = Counter(c for r in self._registros if r["tipo"] == "reparo_dirigido" for c in r["campos"])
        return {"total": total, "reparos_por_campo": dict(reparos), "chamadas": self._registros}

    def gravar(self, arquivo: Path) -> None:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(json.dumps(self.dados(), ensure_ascii=False, indent=1), encoding="utf-8")
