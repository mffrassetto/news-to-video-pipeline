"""Modelo falso que leva cada tentativa ao pior caso de chamadas, para os testes de teto do roteiro e do dia.
Consome travas.LIMITES; nenhuma rede.
Expõe ClienteTeimoso (conta todas as chamadas: escolha, escrita, reparos e juiz; o juiz reprova todo campo pedido,
e o reparo dirigido sempre devolve texto válido, para que as duas rodadas de reparo aconteçam).
"""
from travas import LIMITES

LONGO = "x y " * (LIMITES["texto"] // 4 + 8)
CURTO = "Texto curto de verdade"
# O reparo dirigido devolve um texto válido (sem número: a trava de números reprovaria) e diferente a cada
# chamada: texto igual a um anterior encerra o campo
# (reparo.py), e o pior caso precisa de texto novo a cada rodada.


class ClienteTeimoso:
    def __init__(self, resposta: dict):
        self.resposta = resposta
        self.chamadas = self.rodada_de_reparo = self.reparos_dirigidos = 0

    def responder(self, sistema, usuario, esquema):
        self.chamadas += 1
        propriedades = esquema["properties"]
        if "trechos_materia" in propriedades:  # distorção no campo pedido: reparável, o pior caso
            [campo] = propriedades["campo"]["enum"]
            return {"campo": campo, "trechos_materia": [], "categoria": "grau", "problema": "grau mais forte"}
        if "corrigido_0" in propriedades:
            self.reparos_dirigidos += 1
            return {chave: "Texto novo " + "abc"[self.reparos_dirigidos % 3] for chave in propriedades}
        if "nenhuma_serve" in propriedades:
            return {"indice": 0, "motivo": "consequência para a empresa", "nenhuma_serve": False,
                    "sensivel": False, "motivo_sensivel": "lançamento"}
        if "campo_0" in propriedades:
            self.rodada_de_reparo += 1
            # 1ª rodada conserta só o primeiro campo; a 2ª conserta o resto: o máximo de rodadas. O texto ainda longo
            # muda a cada rodada: devolver o mesmo encerraria o campo (roteiro._reparar_tamanho).
            ainda_longo = LONGO + "zy"[self.rodada_de_reparo % 2]
            return {chave: (CURTO if i == 0 or self.rodada_de_reparo % 2 == 0 else ainda_longo)
                    for i, chave in enumerate(propriedades)}
        # O veículo certo deixa as travas passarem depois do reparo: só assim o juiz roda em toda tentativa.
        veiculo = usuario.split("\n", 1)[0].removeprefix("Veículo da matéria: ")
        return {**self.resposta, "veiculo": veiculo, "fato_texto": LONGO, "contexto_texto": LONGO}
