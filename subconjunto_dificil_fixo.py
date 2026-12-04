"""Subconjunto difícil FIXO, definido sem nenhum gerador.

Um item é `dificil` se for de um dos tipos mais difíceis de ler (remuneração média por membro, que exige conta, ou
remuneração total do órgão, tabela longa com vários exercícios) OU se o baseline publicado, BM25 com fragmentos por
seção (k = 5), não trouxer entre os cinco primeiros um fragmento com o valor perto do rótulo (v2; na v1 o
fragmento também tinha de ser da seção esperada). Só usa o recuperador
de base, que faz parte do recurso; nenhum dos seis geradores entra na definição, então o subconjunto é reutilizável.

Saídas: `resultados/subconjunto_dificil_fixo/{itens.csv,relatorio.md}` (marca para todo o recurso e acerto dos seis
geradores no teste, nas condições Automática e Ideal).

    python3 subconjunto_dificil_fixo.py
"""
import csv
import json
from pathlib import Path

from analise_inferencial import CURTO, MODELOS, Bootstrap, carregar

TIPOS = {"remuneracao_media", "remuneracao_orgao"}
SAIDA = Path("resultados/subconjunto_dificil_fixo")


def bm25_falha():
    falha = {}
    # v2: a falha do BM25 usa o rótulo por valor (o fragmento contém o
    # valor do gabarito perto do rótulo, em qualquer item). Com o rótulo estrito (v1, em v1_rotulo_estrito/), a média do
    # tamanho do conselho repetida na 8.15 contava como falha. Mesmo BM25 por seção, k = 5.
    for arq in ("resultados/recuperacao_rotulo_valor/bm25.csv", "resultados/recuperacao_rotulo_valor_dev/bm25.csv"):
        for r in csv.DictReader(open(arq, encoding="utf-8-sig")):
            if r["fragmentacao"] != "secao":
                continue
            p = r["posicao_primeiro_relevante"]
            falha[r["id"]] = not (p and int(p) <= 5)
    return falha


def main():
    falha = bm25_falha()
    full = {json.loads(l)["id"]: json.loads(l) for l in open("dados/freqa_2025_v1_rascunho.jsonl", encoding="utf-8")}
    marca = {i: (q["tipo"] in TIPOS) or falha.get(i, False) for i, q in full.items()}
    SAIDA.mkdir(parents=True, exist_ok=True)
    with open(SAIDA / "itens.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tipo", "dificil", "motivo"])
        for i, q in full.items():
            mot = "+".join(m for m, c in (("tipo", q["tipo"] in TIPOS), ("bm25", falha.get(i, False))) if c)
            w.writerow([i, q["tipo"], int(marca[i]), mot])
    qs, acerto, _ = carregar("dados/freqa_v1/teste.jsonl", "resultados/execucoes")
    boot = Bootstrap(qs)
    dif = [i for i in qs if marca.get(i)]
    resto = [i for i in qs if not marca.get(i)]

    def taxa(m, c, ids):
        s = set(ids)
        por = {k: (sum(acerto[(m, c)][i] for i in v if i in s), sum(1 for i in v if i in s)) for k, v in boot.por_cia.items()}
        est = lambda cias: sum(por[k][0] for k in cias) / max(1, sum(por[k][1] for k in cias))
        lo, hi = boot.ic(est)
        return est(list(por)), lo, hi
    rel = ["# Subconjunto difícil fixo (sem geradores)\n",
           f"Recurso: {sum(marca.values())} de {len(marca)} itens marcados "
           f"({sum(marca.values()) / len(marca):.1%}). Teste: {len(dif)} de {len(qs)} ({len(dif) / len(qs):.1%}); "
           f"por tipo {sum(1 for i in dif if qs[i]['tipo'] in TIPOS)}, só por falha do BM25 "
           f"{sum(1 for i in dif if qs[i]['tipo'] not in TIPOS)}.\n",
           "| Gerador | Automática: difícil | Automática: resto | Ideal: difícil | Ideal: resto |", "|---|---|---|---|---|"]
    linhas = []
    for m in MODELOS:
        v = {(c, n): taxa(m, c, ids) for c in ("automatica", "ideal") for n, ids in (("d", dif), ("r", resto))}
        f = lambda t: f"{t[0]:.3f} [{t[1]:.3f}, {t[2]:.3f}]"
        rel.append(f"| {CURTO[m]} | {f(v[('automatica', 'd')])} | {f(v[('automatica', 'r')])} | "
                   f"{f(v[('ideal', 'd')])} | {f(v[('ideal', 'r')])} |")
        linhas.append({"modelo": CURTO[m], **{f"{c}_{n}": round(v[(c, n)][0], 6) for c, n in v}})
    with open(SAIDA / "acerto.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)
    (SAIDA / "relatorio.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))


if __name__ == "__main__":
    main()
