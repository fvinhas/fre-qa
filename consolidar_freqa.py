"""Consolida o FRE-QA: das perguntas candidatas (gerar_freqa.py), entra só o item cujo gabarito é
CONFIRMADO no texto do documento.

Regra: o valor do CSV estruturado da CVM (o que a tela oficial mostra) precisa aparecer no texto do
mesmo documento, na seção esperada e perto de um rótulo da pergunta (status "ok_contexto" de
verificar_gabarito.py). Para "sim/não" e "não informado" valem as regras próprias da checagem.

Motivo: o CSV e o texto enviado pela companhia às vezes divergem (ex.: a tela da CVM recalcula o
% de ações em circulação a partir das quantidades; ver validacao_oficial_2025.md). Um item só é
justo se a resposta estiver no documento que o modelo lê. As exclusões não são descartadas: viram
dado do artigo (taxa de divergência CSV × documento, por tipo e por macrossetor).

Uso:
    python consolidar_freqa.py CANDIDATAS.jsonl DOCUMENTOS.jsonl PREFIXO_SAIDA

Saídas:
    PREFIXO_SAIDA.jsonl            itens confirmados (o benchmark), com o campo "verificacao"
    PREFIXO_SAIDA_excluidos.csv    itens fora, com status e contexto da checagem
    PREFIXO_SAIDA_resumo.csv       candidatas, confirmadas e % excluído por tipo e por macrossetor
"""
import argparse
import csv
import json
from collections import Counter, defaultdict

from verificar_gabarito import CONFIRMADO, carregar_documentos, checar


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("candidatas")
    ap.add_argument("documentos")
    ap.add_argument("prefixo")
    a = ap.parse_args()

    docs = carregar_documentos(a.documentos, "id_documento")
    cand = [json.loads(l) for l in open(a.candidatas, encoding="utf-8")]
    ok, fora = [], []
    for q in cand:
        status, detalhe, n_occ, contexto = checar(q, docs.get(str(q["id_documento"])))
        q["verificacao"] = {"status": status, "detalhe": detalhe, "ocorrencias_no_documento": n_occ}
        (ok if status == CONFIRMADO else fora).append((q, contexto))

    with open(a.prefixo + ".jsonl", "w", encoding="utf-8") as f:
        for q, _ in ok:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    with open(a.prefixo + "_excluidos.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "empresa", "macrossetor", "tipo", "secao", "pergunta", "resposta_csv",
                    "status", "detalhe", "ocorrencias_no_documento", "contexto"])
        for q, ctx in fora:
            v = q["verificacao"]
            w.writerow([q["id"], q["empresa"], q["macrossetor"], q["tipo"], q["secao"], q["pergunta"],
                        q["resposta"], v["status"], v["detalhe"], v["ocorrencias_no_documento"], ctx])

    resumo = []
    for dim in ("tipo", "macrossetor"):
        c_tot, c_ok = Counter(q[dim] for q in cand), Counter(q[dim] for q, _ in ok)
        for k in sorted(c_tot):
            resumo.append({"dimensao": dim, "valor": k, "candidatas": c_tot[k], "confirmadas": c_ok[k],
                           "excluidas": c_tot[k] - c_ok[k],
                           "pct_excluidas": round(100 * (c_tot[k] - c_ok[k]) / c_tot[k], 2)})
    resumo.append({"dimensao": "total", "valor": "todas", "candidatas": len(cand), "confirmadas": len(ok),
                   "excluidas": len(fora), "pct_excluidas": round(100 * len(fora) / len(cand), 2)})
    with open(a.prefixo + "_resumo.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(resumo[0]))
        w.writeheader()
        w.writerows(resumo)

    n_docs = len({q["id_documento"] for q, _ in ok})
    print(f"{len(cand)} candidatas -> {len(ok)} confirmadas ({n_docs} companhias), "
          f"{len(fora)} excluídas ({100 * len(fora) / len(cand):.2f}%)")
    print(f"  {a.prefixo}.jsonl | _excluidos.csv | _resumo.csv")
    motivos = defaultdict(Counter)
    for q, _ in fora:
        motivos[q["tipo"]][q["verificacao"]["status"]] += 1
    for t, c in sorted(motivos.items()):
        print(f"  excluídas {t:18s} {dict(c)}")


if __name__ == "__main__":
    main()
