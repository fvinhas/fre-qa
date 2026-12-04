"""Recuperação sem gerador com rótulo de relevância só por seção (análise complementar).

Embrulha `avaliar_recuperacao.py` (congelado, intocado): troca `relevante` por "o fragmento cobre a seção esperada",
sem exigir o valor do gabarito perto do rótulo. Mesmas perguntas, documentos, fragmentação e recuperadores da análise
pré-registrada (`rodar_recuperacao_completa.py`); o resultado é post hoc e complementar.

    python3 recuperacao_rotulo_secao.py [--rotulo-valor] <argumentos do avaliar_recuperacao.py>

Com --rotulo-valor, o rótulo é "o fragmento contém o valor perto do rótulo, em qualquer seção".
"""
import sys

import avaliar_recuperacao


def relevante_secao(q, frag):
    return q["secao"] in frag["secoes"]


def relevante_valor(q, frag):
    """Qualquer seção: o fragmento contém o valor do gabarito perto do rótulo (mesma checagem do rótulo estrito)."""
    return avaliar_recuperacao.checar(q, [(q["secao"], frag["texto"])])[0] == avaliar_recuperacao.CONFIRMADO


if "--rotulo-valor" in sys.argv:
    sys.argv.remove("--rotulo-valor")
    avaliar_recuperacao.relevante = relevante_valor
else:
    avaliar_recuperacao.relevante = relevante_secao

if __name__ == "__main__":
    avaliar_recuperacao.main()
