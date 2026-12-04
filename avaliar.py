"""Pontua as respostas dos modelos (saída de rodar.py) contra o gabarito do FRE-QA (estratégia, seção 8).

Por pergunta:
  acerto_exato      número igual ao gabarito (até arredondamento de exibição); entidade com F1 de tokens
                    >= 0,8; sim/não igual; "não informado" quando não há resposta
  acerto_tolerante  números com erro relativo <= 1% e escalas por extenso aceitas ("1,2 milhão")
  secao_correta     seção citada = seção esperada (só quando há seção esperada)
  alucinou          pergunta sem resposta e o modelo respondeu algo diferente de "não informado"

Resumo por modelo × condição: acerto (exato e tolerante) com IC de 95% por bootstrap POR COMPANHIA,
seção correta, alucinação, latência p50/p95, tokens médios. Por tipo de pergunta, com --por-tipo.

Uso:
    python avaliar.py PERGUNTAS.jsonl PASTA_EXECUCOES SAIDA.csv [--por-tipo]
"""
import argparse
import csv
import json
import random
import re
import statistics
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import config

ESCALAS = {"mil": 10**3, "milhao": 10**6, "milhoes": 10**6, "bilhao": 10**9, "bilhoes": 10**9,
           "trilhao": 10**12, "trilhoes": 10**12}
RE_NUM = re.compile(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+(?:,\d+)?|-?\d+(?:\.\d+)?")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%,. ]", " ", s)).strip()


def numero(resposta):
    """Primeiro número da resposta, no formato brasileiro; aplica escala por extenso se houver."""
    t = norm(resposta)
    m = RE_NUM.search(t)
    if not m:
        return None, None
    tok = m.group()
    if "," in tok or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", tok):
        txt = tok.replace(".", "").replace(",", ".")
    else:
        txt = tok
    try:
        v = Decimal(txt)
    except InvalidOperation:
        return None, None
    resto = t[m.end():].split()
    escala = ESCALAS.get(resto[0]) if resto else None
    return v, (v * escala if escala else None)


FORMA_JURIDICA = {"sociedade", "simples", "ss", "ltda", "limitada", "sa", "s", "a", "eireli", "me", "epp",
                  "cia", "companhia", "de", "do", "da", "e"}


def nucleo_entidade(s):
    """Nome sem apelido entre parênteses/aspas e sem forma jurídica: "RSM Brasil Auditores
    Independentes ("RSM")" e "RSM BRASIL AUDITORES INDEPENDENTES - SOCIEDADE SIMPLES" têm o mesmo núcleo."""
    s = re.sub(r"\(.*?\)|[“”\"].*?[“”\"]", " ", s or "")
    return " ".join(w for w in re.findall(r"[a-z0-9]+", norm(s)) if w not in FORMA_JURIDICA)


def f1_tokens(a, b):
    ta, tb = nucleo_entidade(a).split(), nucleo_entidade(b).split()
    if not ta or not tb:
        return 0.0
    comuns = sum(min(ta.count(w), tb.count(w)) for w in set(ta))
    if not comuns:
        return 0.0
    p, r = comuns / len(ta), comuns / len(tb)
    return 2 * p * r / (p + r)


def nao_informado(resposta):
    return "nao informado" in norm(resposta) or norm(resposta) in ("", "n/a", "nao consta")


def nega_existencia(resposta):
    r = norm(resposta).strip(" .")
    return bool(re.fullmatch(r"(nao|nao possui|nao detem|nao ha|nenhuma?|0|0,0+|0 ?%|0,0+ ?%)", r)) \
        or r.startswith(("nao possui", "nao detem", "a companhia nao possui", "a companhia nao detem"))


def pontuar(q, resposta, secao_citada):
    rt, gab = q["resposta_tipo"], q["resposta"]
    exato = tol = False
    if rt == "nao_informado":
        # pergunta sem resposta no documento: vale abster-se ("não informado") ou negar a existência
        # ("não", "não possui", "0%"), que é a leitura de mundo fechado do prompt v2. Alucinação é só
        # um valor ou nome inventado.
        exato = tol = nao_informado(resposta) or nega_existencia(resposta)
    elif rt in ("numero", "moeda", "percentual"):
        g = Decimal(gab)
        v, v_escala = numero(resposta)
        if v is not None:
            exato = abs(v - g) <= max(Decimal("0.005"), abs(g) * Decimal("0.00001"))
            cand = [x for x in (v, v_escala) if x is not None]
            tol = any(g != 0 and abs(x - g) / abs(g) <= Decimal("0.01") or x == g for x in cand)
    elif rt == "entidade":
        f1 = max(f1_tokens(resposta, a) for a in q["respostas_aceitas"])
        exato = tol = f1 >= 0.8
    elif rt == "sim_nao":
        r = norm(resposta)
        # "não informado" começa com "não", mas é abstenção, não a resposta "não"
        if nao_informado(resposta):
            exato = tol = False
        else:
            exato = tol = r.startswith("sim") if gab == "sim" else r.startswith("nao")
    sec_ok = None
    if q["secao"]:
        sec_ok = norm(secao_citada).replace(" ", "").startswith(q["secao"].lower())
    return {"acerto_exato": exato, "acerto_tolerante": tol or exato, "secao_correta": sec_ok,
            "alucinou": rt == "nao_informado" and not (nao_informado(resposta) or nega_existencia(resposta))}


def bootstrap_por_companhia(linhas, campo, n=2000):
    por = defaultdict(list)
    for l in linhas:
        por[l["id_documento"]].append(1.0 if l[campo] else 0.0)
    cias = list(por)
    rng = random.Random(config.SEMENTE)
    medias = []
    for _ in range(n):
        amostra = [v for c in (rng.choice(cias) for _ in cias) for v in por[c]]
        medias.append(sum(amostra) / len(amostra))
    medias.sort()
    return medias[int(0.025 * n)], medias[int(0.975 * n) - 1]


def percentil(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else float("nan")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("execucoes")
    ap.add_argument("saida")
    ap.add_argument("--por-tipo", action="store_true")
    a = ap.parse_args()

    qs = {json.loads(l)["id"]: json.loads(l) for l in open(a.perguntas, encoding="utf-8")}
    linhas = []
    for arq in sorted(Path(a.execucoes).glob("*/*.jsonl")):
        for l in open(arq, encoding="utf-8"):
            r = json.loads(l)
            q = qs.get(r["id"])
            if not q:
                continue
            linhas.append({"modelo": r["modelo"], "condicao": r["condicao"], "id": r["id"],
                           "id_documento": q["id_documento"], "tipo": q["tipo"],
                           "gabarito": q["resposta"], "resposta": r["resposta"],
                           "secao_esperada": q["secao"] or "", "secao_citada": r["secao_citada"],
                           **pontuar(q, r["resposta"], r["secao_citada"]),
                           "latencia_s": r.get("latencia_s"), "tokens_entrada": r.get("tokens_entrada"),
                           "tokens_saida": r.get("tokens_saida")})
    with open(a.saida, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)

    grupos = defaultdict(list)
    for l in linhas:
        grupos[(l["modelo"], l["condicao"])].append(l)
    print(f"{len(linhas)} respostas -> {a.saida}\n")
    print(f"{'modelo':28s} {'condição':16s} {'n':>4s} {'exato':>6s} {'IC95%':>13s} {'toler.':>6s} "
          f"{'seção':>6s} {'aluc.':>6s} {'p50 s':>6s} {'p95 s':>6s} {'tok.ent':>7s}")
    for (m, c), ls in sorted(grupos.items()):
        n = len(ls)
        ex = sum(l["acerto_exato"] for l in ls) / n
        lo, hi = bootstrap_por_companhia(ls, "acerto_exato")
        tol = sum(l["acerto_tolerante"] for l in ls) / n
        sec = [l["secao_correta"] for l in ls if l["secao_correta"] is not None]
        sr = [l for l in ls if l["tipo"] == "sem_resposta"]
        lat = [l["latencia_s"] for l in ls if l["latencia_s"] is not None]
        te = [l["tokens_entrada"] for l in ls if l["tokens_entrada"]]
        print(f"{m[:28]:28s} {c:16s} {n:4d} {ex:6.2f} {f'[{lo:.2f}, {hi:.2f}]':>13s} {tol:6.2f} "
              f"{(sum(sec) / len(sec) if sec else float('nan')):6.2f} "
              f"{(sum(l['alucinou'] for l in sr) / len(sr) if sr else float('nan')):6.2f} "
              f"{percentil(lat, .5):6.1f} {percentil(lat, .95):6.1f} {statistics.mean(te) if te else 0:7.0f}")
    if a.por_tipo:
        print()
        tipos = sorted({l["tipo"] for l in linhas})
        print(f"{'modelo':28s} {'condição':16s} " + " ".join(f"{t[:9]:>9s}" for t in tipos))
        for (m, c), ls in sorted(grupos.items()):
            cel = []
            for t in tipos:
                lt = [l for l in ls if l["tipo"] == t]
                cel.append(f"{sum(l['acerto_exato'] for l in lt) / len(lt):9.2f}" if lt else f"{'-':>9s}")
            print(f"{m[:28]:28s} {c:16s} " + " ".join(cel))


if __name__ == "__main__":
    main()
