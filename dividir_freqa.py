"""Divide o FRE-QA confirmado em DESENVOLVIMENTO e TESTE, por companhia (planejamento, seção 2).

  * desenvolvimento: as companhias já validadas contra a tela oficial da CVM (dados/oficial/ids.txt)
    + N_DEV_EXTRA sorteadas por macrossetor. Serve para todas as escolhas (prompt, trechos, recuperador).
  * teste (FRE-QA v1.0): N_TESTE companhias sorteadas por macrossetor entre as restantes, com TODAS as
    suas perguntas confirmadas. Só é rodado com a configuração congelada.

A divisão é por companhia, nunca por pergunta: perguntas da mesma companhia compartilham o documento,
e misturá-las entre desenvolvimento e teste vazaria informação.

Uso:
    python dividir_freqa.py CONFIRMADAS.jsonl PASTA_SAIDA [--teste 200] [--dev-extra 10]
"""
import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import config


def alocar(por_setor, n):
    """Alocação proporcional ao tamanho do setor, com pelo menos 1 por setor quando possível."""
    total = sum(len(v) for v in por_setor.values())
    alvo = {s: max(1, round(n * len(v) / total)) for s, v in por_setor.items()}
    while sum(alvo.values()) > n:
        s = max(alvo, key=lambda k: (alvo[k], k))
        alvo[s] -= 1
    while sum(alvo.values()) < n:
        s = max(por_setor, key=lambda k: (len(por_setor[k]) - alvo[k], k))
        alvo[s] += 1
    return {s: min(a, len(por_setor[s])) for s, a in alvo.items()}


def sortear(rng, ids_por_setor, n):
    escolhidos = []
    for s, k in sorted(alocar(ids_por_setor, n).items()):
        escolhidos += rng.sample(sorted(ids_por_setor[s]), k)
    return set(escolhidos)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("confirmadas")
    ap.add_argument("saida")
    ap.add_argument("--teste", type=int, default=200)
    ap.add_argument("--dev-extra", type=int, default=10)
    a = ap.parse_args()

    rng = random.Random(config.SEMENTE + 100)
    qs = [json.loads(l) for l in open(a.confirmadas, encoding="utf-8")]
    setor = {q["id_documento"]: q["macrossetor"] for q in qs}

    validadas = {l.strip() for l in open(config.DADOS / "oficial" / "ids.txt") if l.strip()} & set(setor)
    resto = defaultdict(set)
    for idd, s in setor.items():
        if idd not in validadas:
            resto[s].add(idd)
    dev = validadas | sortear(rng, resto, a.dev_extra)
    restantes = defaultdict(set)
    for idd, s in setor.items():
        if idd not in dev:
            restantes[s].add(idd)
    teste = sortear(rng, restantes, a.teste)

    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    for nome, ids in (("dev", dev), ("teste", teste)):
        sel = [q for q in qs if q["id_documento"] in ids]
        with open(out / f"{nome}.jsonl", "w", encoding="utf-8") as f:
            for q in sel:
                f.write(json.dumps(q, ensure_ascii=False) + "\n")
        (out / f"ids_{nome}.txt").write_text("\n".join(sorted(ids)) + "\n")
        tipos = Counter(q["tipo"] for q in sel)
        setores = Counter(setor[i] for i in ids)
        print(f"{nome}: {len(ids)} companhias, {len(sel)} perguntas; menor tipo: "
              f"{min(tipos.items(), key=lambda x: x[1])}")
        print(f"  setores: {dict(sorted(setores.items()))}")
    assert not dev & teste
    print(f"-> {out}/ (dev.jsonl, teste.jsonl, ids_dev.txt, ids_teste.txt)")


if __name__ == "__main__":
    main()
