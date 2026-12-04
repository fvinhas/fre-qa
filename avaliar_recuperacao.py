"""Avalia só a RECUPERAÇÃO (RQ3, H2), sem modelo gerador: o fragmento que contém a resposta aparece
entre os k primeiros?

Fragmento relevante = cobre a seção esperada da pergunta E contém o valor do gabarito perto de um
rótulo da pergunta (a mesma checagem contextual de verificar_gabarito.py, aplicada ao fragmento).
Para múltiplos saltos, o fragmento precisa conter os dois componentes.
Ficam fora das métricas de recuperação (não há trecho que "contenha" a resposta): perguntas sem
resposta e comitês com resposta "não".

Uso:
    python avaliar_recuperacao.py PERGUNTAS.jsonl DOCUMENTOS.jsonl SAIDA.csv [--fragmentacao secao,janela]
        [--recuperadores bm25,denso:bge-m3,hibrido:bge-m3]

Saída: uma linha por pergunta × fragmentação (posição do primeiro relevante, nº de relevantes);
resumo por fragmentação e por tipo: recall@1/3/5/10 e MRR@10.
"""
import argparse
import csv
import json
from collections import defaultdict

from denso import recuperador
from indexar import BM25, FRAGMENTADORES
from verificar_gabarito import CONFIRMADO, checar

KS = (1, 3, 5, 10)


def relevante(q, frag):
    if q["secao"] not in frag["secoes"]:
        return False
    return checar(q, [(q["secao"], frag["texto"])])[0] == CONFIRMADO


def avaliavel(q):
    return q["resposta_tipo"] != "nao_informado" and not (q["tipo"] == "comite" and q["resposta"] == "não")


def carregar_secoes(caminho):
    docs = defaultdict(list)
    for l in open(caminho, encoding="utf-8"):
        r = json.loads(l)
        docs[r["id_documento"]].append((r["secao"], r.get("titulo", ""), r["texto"]))
    return docs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("documentos")
    ap.add_argument("saida")
    ap.add_argument("--fragmentacao", default="secao,janela")
    ap.add_argument("--recuperadores", default="bm25",
                    help="bm25, denso:<modelo ollama>, hibrido:<modelo ollama>, separados por vírgula")
    ap.add_argument("--por-tipo", action="store_true")
    a = ap.parse_args()

    docs = carregar_secoes(a.documentos)
    perguntas = defaultdict(list)
    for l in open(a.perguntas, encoding="utf-8"):
        q = json.loads(l)
        if avaliavel(q):
            perguntas[q["id_documento"]].append(q)

    linhas = []
    estat_frag = defaultdict(list)
    recs = a.recuperadores.split(",")
    for nome in a.fragmentacao.split(","):
        frag_fn = FRAGMENTADORES[nome]
        for n_doc, (idd, qs) in enumerate(sorted(perguntas.items()), 1):
            if idd not in docs:
                continue
            frags = frag_fn(docs[idd])
            estat_frag[nome].append(len(frags))
            bm = BM25(frags)
            rels = {q["id"]: [i for i, f in enumerate(frags) if relevante(q, f)] for q in qs}
            for rec_nome in recs:
                rec = recuperador(rec_nome, frags, nome, idd, bm25=bm)
                for q in qs:
                    top = rec.buscar(q["pergunta"], k=max(KS))
                    pos = next((r + 1 for r, i in enumerate(top) if i in rels[q["id"]]), None)
                    linhas.append({"fragmentacao": nome, "recuperador": rec_nome, "id": q["id"],
                                   "tipo": q["tipo"], "secao": q["secao"], "n_fragmentos": len(frags),
                                   "n_relevantes": len(rels[q["id"]]),
                                   "posicao_primeiro_relevante": pos or ""})
            if len(recs) > 1 and n_doc % 10 == 0:
                print(f"  {nome}: {n_doc}/{len(perguntas)} documentos", flush=True)

    with open(a.saida, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)

    def resumo(ls):
        n = len(ls)
        rec = {k: sum(1 for l in ls if l["posicao_primeiro_relevante"] and l["posicao_primeiro_relevante"] <= k) / n
               for k in KS}
        mrr = sum(1 / l["posicao_primeiro_relevante"] for l in ls if l["posicao_primeiro_relevante"]) / n
        sem_rel = sum(1 for l in ls if l["n_relevantes"] == 0) / n
        return n, rec, mrr, sem_rel

    print(f"{len(linhas)} avaliações -> {a.saida}\n")
    for nome, ns in estat_frag.items():
        print(f"fragmentação {nome}: {sum(ns) / len(ns):.0f} fragmentos por documento (mín. {min(ns)}, máx. {max(ns)})")
    print(f"\n{'fragmentação':12s} {'recuperador':28s} {'tipo':20s} {'n':>5s} "
          + " ".join(f"{'R@' + str(k):>6s}" for k in KS) + f" {'MRR':>6s} {'sem rel.':>8s}")
    for nome in estat_frag:
        for rec_nome in recs:
            ls = [l for l in linhas if l["fragmentacao"] == nome and l["recuperador"] == rec_nome]
            grupos = [("TODOS", ls)]
            if a.por_tipo:
                grupos += sorted(((t, [l for l in ls if l["tipo"] == t]) for t in {l["tipo"] for l in ls}))
            for t, g in grupos:
                n, rec, mrr, sem = resumo(g)
                print(f"{nome:12s} {rec_nome[:28]:28s} {t:20s} {n:5d} " + " ".join(f"{rec[k]:6.2f}" for k in KS)
                      + f" {mrr:6.2f} {sem:8.2f}")
        print()


if __name__ == "__main__":
    main()
