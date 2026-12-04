"""Pré-calcula (só calcula, não avalia) os embeddings dos fragmentos dos documentos de um conjunto de perguntas.

Serve para deixar o cache de dados/embeddings/ pronto antes da rodada de teste, sem olhar nenhum resultado
do teste. Retoma de onde parou (o cache é por documento).

    python embutir_corpus.py dados/freqa_v1/teste.jsonl dados/reconstituidos_2025.jsonl \
        --modelo qwen3-embedding:4b --fragmentacao secao
"""
import argparse
import json
import time

import denso
from avaliar_recuperacao import carregar_secoes
from indexar import FRAGMENTADORES


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("documentos")
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--fragmentacao", default="secao", choices=sorted(FRAGMENTADORES))
    a = ap.parse_args()

    ids = sorted({json.loads(l)["id_documento"] for l in open(a.perguntas, encoding="utf-8")})
    docs = carregar_secoes(a.documentos)
    inicio = time.time()
    for n, idd in enumerate(ids, 1):
        denso.Denso(a.modelo, FRAGMENTADORES[a.fragmentacao](docs[idd]), a.fragmentacao, idd)
        if n % 10 == 0 or n == len(ids):
            print(f"{n}/{len(ids)} documentos ({(time.time() - inicio) / 60:.0f} min)", flush=True)
    print("fragmentos ajustados (modelo, caracteres originais, enviados):", denso.AJUSTADOS or "nenhum")


if __name__ == "__main__":
    main()
