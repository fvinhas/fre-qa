"""Monta o arquivo publicado do FRE-QA v1.0 a partir do conjunto consolidado.

Entradas:
  * dados/freqa_2025_v1_rascunho.jsonl  (saída de consolidar_freqa.py: só itens confirmados no texto)
  * dados/freqa_v1/ids_dev.txt e ids_teste.txt  (divisão por companhia de dividir_freqa.py; as demais formam o pool)
  * resultados/subconjunto_dificil_fixo/itens.csv  (marca `dificil`, de subconjunto_dificil_fixo.py)
  * dados/reconstituidos_2025.jsonl  (texto reconstituído, para a marca `comite_ambiguo`)
  * índice de documentos da CVM (fre_cia_aberta_2025.csv, campo LINK_DOC)

O que faz:
  * remove registros com `id` repetido (o primeiro fica);
  * acrescenta `split` (dev, test, pool), `comite_ambiguo` (regra de ambiguidade_comites.marcar) e `dificil`;
  * grava `versao_freqa` = "1.0"; os demais campos não mudam;
  * confere que os itens de dev e teste são exatamente os dos arquivos congelados (mesmos ids e mesmos campos);
  * escreve a tabela de documentos com o link oficial de download na CVM.

    python3 montar_v1.py   # -> dados/freqa_v1.0.jsonl, dados/documentos_v1.0.csv
"""
import csv
import json
from collections import Counter
from pathlib import Path

import config
from ambiguidade_comites import marcar

ENTRADA = Path("dados/freqa_2025_v1_rascunho.jsonl")
CONGELADOS = {"dev": Path("dados/freqa_v1/dev.jsonl"), "test": Path("dados/freqa_v1/teste.jsonl")}
IDS = {"dev": Path("dados/freqa_v1/ids_dev.txt"), "test": Path("dados/freqa_v1/ids_teste.txt")}
DIFICIL = Path("resultados/subconjunto_dificil_fixo/itens.csv")
INDICE = config.FRE_IA_DADOS / "fre_2025" / "fre_cia_aberta_2025.csv"
SAIDA = Path("dados/freqa_v1.0.jsonl")
SAIDA_DOCS = Path("dados/documentos_v1.0.csv")
VERSAO = "1.0"


def main():
    qs, repetidos = {}, 0
    for l in open(ENTRADA, encoding="utf-8"):
        q = json.loads(l)
        if q["id"] in qs:
            repetidos += 1
            continue
        qs[q["id"]] = q

    split_doc = {}
    for nome, arq in IDS.items():
        for d in open(arq, encoding="utf-8").read().split():
            split_doc[d] = nome

    amb, _ = marcar(qs)
    dif = {r["id"]: r["dificil"] == "1" for r in csv.DictReader(open(DIFICIL, encoding="utf-8"))}
    faltam = set(qs) - set(dif)
    if faltam:
        raise SystemExit(f"{len(faltam)} itens sem a marca `dificil` em {DIFICIL}")

    links = {}
    for r in csv.DictReader(open(INDICE, encoding="latin-1"), delimiter=";"):
        links[r["ID_DOC"]] = r["LINK_DOC"]

    saida = []
    for q in qs.values():
        r = dict(q)
        r["versao_freqa"] = VERSAO
        r["comite_ambiguo"] = q["id"] in amb
        r["dificil"] = dif[q["id"]]
        r["split"] = split_doc.get(q["id_documento"], "pool")
        saida.append(r)

    # dev e teste têm de coincidir com os arquivos congelados (fora os campos acrescentados e a versão)
    novos = {"versao_freqa", "comite_ambiguo", "dificil", "split"}
    for nome, arq in CONGELADOS.items():
        cong = {json.loads(l)["id"]: json.loads(l) for l in open(arq, encoding="utf-8")}
        pub = {r["id"]: r for r in saida if r["split"] == nome}
        if set(cong) != set(pub):
            raise SystemExit(f"{nome}: ids diferentes do congelado ({len(cong)} × {len(pub)})")
        for i, c in cong.items():
            p = {k: v for k, v in pub[i].items() if k not in novos}
            if p != {k: v for k, v in c.items() if k != "versao_freqa"}:
                raise SystemExit(f"{nome}: item {i} difere do congelado")

    with open(SAIDA, "w", encoding="utf-8") as f:
        for r in saida:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    docs = {}
    for r in saida:
        d = r["id_documento"]
        if d not in docs:
            if d not in links:
                raise SystemExit(f"documento {d} fora do índice da CVM")
            docs[d] = {"id_documento": d, "cd_cvm": r["cd_cvm"], "empresa": r["empresa"],
                       "macrossetor": r["macrossetor"], "arquivo": r["arquivo"], "split": r["split"],
                       "n_perguntas": 0, "link_doc": links[d]}
        docs[d]["n_perguntas"] += 1
    with open(SAIDA_DOCS, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(next(iter(docs.values()))))
        w.writeheader()
        w.writerows(sorted(docs.values(), key=lambda x: (x["split"], x["id_documento"])))

    cont = Counter(r["split"] for r in saida)
    print(f"{len(saida)} perguntas ({repetidos} registros repetidos removidos); {len(docs)} documentos")
    print("split:", dict(cont))
    print("comite_ambiguo:", sum(r["comite_ambiguo"] for r in saida),
          "| no teste:", sum(r["comite_ambiguo"] for r in saida if r["split"] == "test"))
    print("dificil:", sum(r["dificil"] for r in saida),
          "| no teste:", sum(r["dificil"] for r in saida if r["split"] == "test"))
    print("dev e teste conferidos contra os arquivos congelados: idênticos")


if __name__ == "__main__":
    main()
