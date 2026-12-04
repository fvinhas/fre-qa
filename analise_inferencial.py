"""Análise confirmatória do teste, conforme o plano congelado (`plano_analise.md`, seções 5, 6 e 8). 22/11/2026.

Usa só a rodada principal de cada modelo × condição (`<condicao>.jsonl`; as repetições de variabilidade
`*_rep1/2.jsonl` ficam de fora, ao contrário do resumo do `avaliar.py`, que as soma à `automatica`).
Pontuação: `avaliar.pontuar` (congelado). Só biblioteca padrão.

  * acerto exato por modelo × condição, IC 95% por bootstrap por companhia (2.000, semente 20261112);
  * C1 (RQ1, H1): distância API − local nas condições 4 e 5 para os 9 pares; H1 pela diferença das distâncias
    médias (5 − 4) com IC por bootstrap por companhia; McNemar exato por par e condição, Holm na família;
  * C2 (H2): bm25_secao × bm25_janela por modelo; McNemar, Holm;
  * C3 (RQ3): ideal × automatica e automatica × bm25_secao por modelo; McNemar, Holm;
  * C4 (H3): acerto por grupo de tipo × condição × modelo (descritivo; o teste da interação fica para o
    modelo misto, seção 5, que precisa de statsmodels ou R);
  * C5 (RQ2, H4): acerto na condição 4 × custo por mil perguntas e × latência p50; dominância de Pareto.

    python3 analise_inferencial.py [--saida resultados/analise_inferencial]
"""
import argparse
import csv
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

import config
from avaliar import percentil, pontuar

LOCAIS = ["ollama:qwen3.5:4b-q4_K_M", "ollama:qwen3.5:9b-q4_K_M", "ollama:gemma4:12b-it-q4_K_M"]
APIS = ["anthropic:claude-haiku-5-5", "anthropic:claude-sonnet-5-5", "anthropic:claude-opus-5-5"]
MODELOS = LOCAIS + APIS
CURTO = {"ollama:qwen3.5:4b-q4_K_M": "Qwen 4B", "ollama:qwen3.5:9b-q4_K_M": "Qwen 9B",
         "ollama:gemma4:12b-it-q4_K_M": "Gemma 12B", "anthropic:claude-haiku-5-5": "Haiku",
         "anthropic:claude-sonnet-5-5": "Sonnet", "anthropic:claude-opus-5-5": "Opus"}
# potência na tomada sob carga, W (planejamento_experimentos.md, §22): entrada do sistema (SystemPowerIn) + perda do
# carregador, 60 leituras em 10 min com cada modelo rodando sozinho; None = ainda não medido (usa a média dos medidos)
POTENCIA_W = {"ollama:gemma4:12b-it-q4_K_M": 17.4, "ollama:qwen3.5:4b-q4_K_M": 23.2, "ollama:qwen3.5:9b-q4_K_M": 20.2}
CONDICOES = ["sem_recuperacao", "bm25_janela", "bm25_secao", "automatica", "ideal"]
GRUPOS = {  # plano_analise.md, C4
    "numérico de tabela": {"capital_valor", "capital_acoes", "empregados_regiao", "empregados_idade",
                           "acionistas_pf", "acionistas_pj", "acoes_circulacao", "participacao",
                           "remuneracao_orgao", "membros_orgao"},
    "conta": {"remuneracao_media"},
    "entidade ou existência": {"auditor", "comite"},
    "abstenção": {"sem_resposta"},
}
GRUPO_DE = {t: g for g, ts in GRUPOS.items() for t in ts}
N_BOOT = 2000


def pasta(modelo):
    return modelo.replace(":", "_").replace("/", "_")


def carregar(perguntas, execucoes):
    qs = {json.loads(l)["id"]: json.loads(l) for l in open(perguntas, encoding="utf-8")}
    acerto = {}  # (modelo, condicao) -> {id: 0/1}
    extra = defaultdict(dict)  # (modelo, condicao) -> {"lat": [...], "custo": [...], "falhas": n}
    for m in MODELOS:
        for c in CONDICOES:
            arq = Path(execucoes) / pasta(m) / f"{c}.jsonl"
            if not arq.exists():
                raise SystemExit(f"falta {arq}")
            d, lat, custo, falhas = {}, [], [], 0
            for l in open(arq, encoding="utf-8"):
                r = json.loads(l)
                q = qs.get(r["id"])
                if not q:
                    continue
                d[r["id"]] = 1 if pontuar(q, r["resposta"], r["secao_citada"])["acerto_exato"] else 0
                if r.get("latencia_s") is not None:
                    lat.append(r["latencia_s"])
                if r.get("custo_usd") is not None:
                    custo.append(r["custo_usd"])
                if not r.get("json_valido", True) or r.get("recusa"):
                    falhas += 1
            # resposta ausente (erro não refeito) conta como erro (plano, seção 4)
            for i in qs:
                if i not in d:
                    d[i] = 0
                    falhas += 1
            acerto[(m, c)] = d
            extra[(m, c)] = {"lat": lat, "custo": custo, "falhas": falhas}
    return qs, acerto, extra


def mcnemar_exato(a, b):
    """a, b: {id: 0/1} pareados. Retorna (b_só, a_só, p bilateral exato)."""
    so_a = sum(1 for i in a if a[i] == 1 and b[i] == 0)
    so_b = sum(1 for i in a if a[i] == 0 and b[i] == 1)
    n, k = so_a + so_b, min(so_a, so_b)
    if n == 0:
        return so_a, so_b, 1.0
    # P(X <= k) com X ~ Bin(n, 1/2), em log para n grande
    logs = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) - n * math.log(2) for i in range(k + 1)]
    mx = max(logs)
    cauda = math.exp(mx) * sum(math.exp(x - mx) for x in logs)
    return so_a, so_b, min(1.0, 2 * cauda)


def holm(ps):
    ordem = sorted(range(len(ps)), key=lambda i: ps[i])
    aj, acum = [0.0] * len(ps), 0.0
    for pos, i in enumerate(ordem):
        acum = max(acum, min(1.0, (len(ps) - pos) * ps[i]))
        aj[i] = acum
    return aj


class Bootstrap:
    """Reamostragem de companhias (mesmas 2.000 amostras para todas as estatísticas)."""

    def __init__(self, qs):
        self.por_cia = defaultdict(list)
        for i, q in qs.items():
            self.por_cia[q["id_documento"]].append(i)
        cias = sorted(self.por_cia)
        rng = random.Random(config.SEMENTE)
        self.amostras = [[rng.choice(cias) for _ in cias] for _ in range(N_BOOT)]

    def ic(self, estat):
        """estat(lista_de_companhias) -> valor; devolve (lo, hi) percentil 95%."""
        vs = sorted(estat(a) for a in self.amostras)
        return vs[int(0.025 * N_BOOT)], vs[int(0.975 * N_BOOT) - 1]

    def somas(self, d):
        """Pré-soma por companhia: {cia: (acertos, n)}."""
        return {c: (sum(d[i] for i in ids), len(ids)) for c, ids in self.por_cia.items()}


def taxa(somas, cias):
    a = sum(somas[c][0] for c in cias)
    n = sum(somas[c][1] for c in cias)
    return a / n


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--perguntas", default="dados/freqa_v1/teste.jsonl")
    ap.add_argument("--execucoes", default="resultados/execucoes")
    ap.add_argument("--calibracao", default="resultados/calibracao_v2",
                    help="latência das APIs no modo direto (plano, seção 8)")
    ap.add_argument("--saida", default="resultados/analise_inferencial")
    ap.add_argument("--potencia-w", type=float, default=None,
                    help="sobrepõe a potência medida por modelo (POTENCIA_W) com um valor único, em W "
                         "(sensibilidade: ~7,1 W só do chip, powermetrics)")
    ap.add_argument("--tarifa-usd-kwh", type=float, default=0.2377,
                    help="tarifa de referência em US$/kWh: Light (RJ), B1 residencial, ref. nov/2026, R$ 1,32703/kWh "
                         "com tributos ÷ PTAX venda de 10/11/2026 (R$ 5,5840) (planejamento_experimentos.md, §22)")
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    rel = []

    def p(s=""):
        print(s)
        rel.append(s)

    qs, acerto, extra = carregar(a.perguntas, a.execucoes)
    bs = Bootstrap(qs)
    somas = {k: bs.somas(v) for k, v in acerto.items()}
    todas = sorted(bs.por_cia)
    p(f"# Análise confirmatória do teste ({len(qs)} perguntas, {len(todas)} companhias)\n")

    # acerto por modelo × condição -----------------------------------------------------------------------
    p("## Acerto exato (IC 95%, bootstrap por companhia)\n")
    p("| Modelo | " + " | ".join(CONDICOES) + " | falhas |")
    p("|---|" + "---|" * (len(CONDICOES) + 1))
    linhas_csv = []
    for m in MODELOS:
        cel = []
        for c in CONDICOES:
            s = somas[(m, c)]
            v = taxa(s, todas)
            lo, hi = bs.ic(lambda cs, s=s: taxa(s, cs))
            cel.append(f"{v:.3f} [{lo:.3f}, {hi:.3f}]")
            linhas_csv.append({"modelo": m, "condicao": c, "acerto": round(v, 4), "ic_lo": round(lo, 4),
                               "ic_hi": round(hi, 4), "falhas": extra[(m, c)]["falhas"]})
        p(f"| {CURTO[m]} | " + " | ".join(cel) + f" | {sum(extra[(m, c)]['falhas'] for c in CONDICOES)} |")
    with open(out / "acerto.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas_csv[0]))
        w.writeheader()
        w.writerows(linhas_csv)

    testes = []  # para o CSV

    def familia(nome, itens):
        """itens: [(rótulo, a, b)] com a, b = (modelo, condição). Diferença = b − a."""
        res = []
        for rot, ka, kb in itens:
            so_a, so_b, pv = mcnemar_exato(acerto[ka], acerto[kb])
            sa, sb = somas[ka], somas[kb]
            dif = taxa(sb, todas) - taxa(sa, todas)
            lo, hi = bs.ic(lambda cs, sa=sa, sb=sb: taxa(sb, cs) - taxa(sa, cs))
            res.append([rot, dif, lo, hi, so_a, so_b, pv])
        for r, pa in zip(res, holm([r[6] for r in res])):
            r.append(pa)
            testes.append({"familia": nome, "contraste": r[0], "diferenca": round(r[1], 4), "ic_lo": round(r[2], 4),
                           "ic_hi": round(r[3], 4), "so_a": r[4], "so_b": r[5], "p": r[6], "p_holm": pa})
        p("| Contraste | Diferença | IC 95% | só A | só B | p (McNemar) | p Holm |")
        p("|---|---|---|---|---|---|---|")
        for r in res:
            p(f"| {r[0]} | {r[1]:+.3f} | [{r[2]:+.3f}, {r[3]:+.3f}] | {r[4]} | {r[5]} | {r[6]:.2g} | {r[7]:.2g} |")
        p()

    # C1 -------------------------------------------------------------------------------------------------
    p("## C1 (RQ1, H1): distância API − local, condições 4 (automatica) e 5 (ideal)\n")
    pares = [(l, api) for l in LOCAIS for api in APIS]
    familia("C1", [(f"{CURTO[api]} − {CURTO[l]}, {c}", (l, c), (api, c)) for c in ("automatica", "ideal")
                   for l, api in pares])

    def dist_media(cs, c):
        return statistics.mean(taxa(somas[(api, c)], cs) - taxa(somas[(l, c)], cs) for l, api in pares)

    d4, d5 = dist_media(todas, "automatica"), dist_media(todas, "ideal")
    lo, hi = bs.ic(lambda cs: dist_media(cs, "ideal") - dist_media(cs, "automatica"))
    h1 = hi < 0
    p(f"Distância média API − local: automatica {d4:+.3f}; ideal {d5:+.3f}; "
      f"diferença (ideal − automatica) {d5 - d4:+.3f}, IC 95% [{lo:+.3f}, {hi:+.3f}].")
    p(f"**H1 {'apoiada' if h1 else 'não apoiada'}** (critério: a distância diminui na ideal e o IC exclui zero).\n")
    p("Por par (distância automatica → ideal):\n")
    for l, api in pares:
        x4 = taxa(somas[(api, 'automatica')], todas) - taxa(somas[(l, 'automatica')], todas)
        x5 = taxa(somas[(api, 'ideal')], todas) - taxa(somas[(l, 'ideal')], todas)
        p(f"- {CURTO[api]} − {CURTO[l]}: {x4:+.3f} → {x5:+.3f}")
    p()

    # C2 -------------------------------------------------------------------------------------------------
    p("## C2 (H2): bm25_secao − bm25_janela, por modelo\n")
    familia("C2", [(CURTO[m], (m, "bm25_janela"), (m, "bm25_secao")) for m in MODELOS])

    # C3 -------------------------------------------------------------------------------------------------
    p("## C3 (RQ3): ideal − automatica (perda da recuperação) e automatica − bm25_secao (ganho do recuperador)\n")
    familia("C3", [(f"{CURTO[m]}: ideal − automatica", (m, "automatica"), (m, "ideal")) for m in MODELOS]
            + [(f"{CURTO[m]}: automatica − bm25_secao", (m, "bm25_secao"), (m, "automatica")) for m in MODELOS])

    with open(out / "contrastes.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(testes[0]))
        w.writeheader()
        w.writerows(testes)

    # C4 -------------------------------------------------------------------------------------------------
    p("## C4 (H3): acerto por grupo de tipo (descritivo; interação grupo × condição no modelo misto)\n")
    p("| Modelo | Condição | " + " | ".join(f"{g} (n={sum(1 for q in qs.values() if GRUPO_DE[q['tipo']] == g)})"
                                       for g in GRUPOS) + " |")
    p("|---|---|" + "---|" * len(GRUPOS))
    c4 = []
    for m in MODELOS:
        for c in CONDICOES[1:]:
            cel = []
            for g in GRUPOS:
                ids = [i for i, q in qs.items() if GRUPO_DE[q["tipo"]] == g]
                v = sum(acerto[(m, c)][i] for i in ids) / len(ids)
                cel.append(f"{v:.3f}")
                c4.append({"modelo": m, "condicao": c, "grupo": g, "n": len(ids), "acerto": round(v, 4)})
            p(f"| {CURTO[m]} | {c} | " + " | ".join(cel) + " |")
    with open(out / "c4_grupos.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(c4[0]))
        w.writeheader()
        w.writerows(c4)
    p()

    # C5 -------------------------------------------------------------------------------------------------
    p("## C5 (RQ2, H4): acerto (automatica) × custo por mil perguntas e × latência p50\n")
    lat_api = {}
    for api in APIS:
        arq = Path(a.calibracao) / pasta(api) / "bm25_secao.jsonl"
        ls = [json.loads(l).get("latencia_s") for l in open(arq, encoding="utf-8")] if arq.exists() else []
        lat_api[api] = [x for x in ls if x is not None]
    pontos = []
    for m in MODELOS:
        e = extra[(m, "automatica")]
        v = taxa(somas[(m, "automatica")], todas)
        if m in APIS:
            custo = 1000 * statistics.mean(e["custo"]) if e["custo"] else float("nan")
            lat = percentil(lat_api[m], .5)
            fonte = f"latência: calibração direta, bm25_secao (n={len(lat_api[m])})"
        else:
            # energia (plano, seção 8): horas de máquina por mil perguntas × kW × tarifa
            horas = 1000 * statistics.mean(e["lat"]) / 3600
            medidas = [w for w in POTENCIA_W.values() if w]
            w = a.potencia_w or POTENCIA_W.get(m) or statistics.mean(medidas)
            obs = "" if (a.potencia_w or POTENCIA_W.get(m)) else " (média dos medidos; falta medir)"
            custo = horas * w / 1000 * a.tarifa_usd_kwh
            lat = percentil(e["lat"], .5)
            fonte = f"latência: M5 16 GB (n={len(e['lat'])}); {horas:.1f} h/mil × {w:.1f} W{obs} × US$ {a.tarifa_usd_kwh:g}/kWh"
        pontos.append((m, v, custo, lat, fonte))

    def dominado(i, eixo):
        _, vi, *_ = pontos[i]
        xi = pontos[i][eixo]
        return any(j != i and pontos[j][1] >= vi and pontos[j][eixo] <= xi
                   and (pontos[j][1] > vi or pontos[j][eixo] < xi) for j in range(len(pontos)))

    p("| Modelo | Acerto | US$/mil perguntas | latência p50 (s) | dominado (custo) | dominado (latência) | nota |")
    p("|---|---|---|---|---|---|---|")
    for i, (m, v, custo, lat, fonte) in enumerate(pontos):
        p(f"| {CURTO[m]} | {v:.3f} | {custo:.4f} | {lat:.1f} | {'sim' if dominado(i, 2) else 'não'} | "
          f"{'sim' if dominado(i, 3) else 'não'} | {fonte} |")
    nd = [CURTO[pontos[i][0]] for i in range(len(pontos)) if pontos[i][0] in LOCAIS and not dominado(i, 2)]
    p(f"\nLocais não dominados em acerto × custo: {', '.join(nd) or 'nenhum'}. "
      f"**H4 {'apoiada' if nd else 'não apoiada'}** (potência na tomada medida por modelo, tarifa de referência da rede; o resultado só muda se o custo "
      f"de energia por mil perguntas passar o da API mais barata com acerto igual ou maior).")

    (out / "relatorio.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print(f"\n-> {out}/relatorio.md, acerto.csv, contrastes.csv, c4_grupos.csv")


if __name__ == "__main__":
    main()
