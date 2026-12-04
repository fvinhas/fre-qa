"""Análise principal do plano congelado (`plano_analise.md`, seção 5, e teste da interação do C4). 22/11/2026.

Regressão logística de efeitos mistos (statsmodels BinomialBayesMixedGLM, ajuste variacional):
  acerto ~ modelo × condição + tipo, intercepto aleatório por companhia e, se couber, por pergunta.
Efeitos como probabilidades marginais (média sobre as perguntas do teste, efeitos aleatórios em zero), com
IC 95% por 2.000 sorteios da posterior aproximada (semente 20261112).

C4: o mesmo modelo com a interação grupo de tipo × condição (sem a condição `sem_recuperacao`, em que o
acerto é ~0,05 em todos os grupos); teste de Wald conjunto dos termos de interação, na posterior aproximada e,
como conferência, num GLM binomial com erros robustos por companhia.

    .venv/bin/python modelo_misto.py [--sem-pergunta] [--saida resultados/analise_inferencial]
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import patsy
import scipy.sparse as sp
import statsmodels.api as sm
from scipy import stats
from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM

import config
from analise_inferencial import CONDICOES, CURTO, GRUPO_DE, MODELOS, carregar

N_SORTEIOS = 2000


def tabela(qs, acerto):
    linhas = []
    for (m, c), d in acerto.items():
        for i, v in d.items():
            q = qs[i]
            linhas.append((v, CURTO[m], c, q["tipo"], GRUPO_DE[q["tipo"]], q["id_documento"], i))
    df = pd.DataFrame(linhas, columns=["acerto", "modelo", "condicao", "tipo", "grupo", "cia", "pergunta"])
    df["modelo"] = pd.Categorical(df["modelo"], [CURTO[m] for m in MODELOS])
    df["condicao"] = pd.Categorical(df["condicao"], CONDICOES)
    return df


def indicadora(codigos):
    n, k = len(codigos), codigos.max() + 1
    return sp.csr_matrix((np.ones(n), (np.arange(n), codigos)), shape=(n, k))


def ajustar(df, formula, com_pergunta):
    y, X = patsy.dmatrices(formula, df, return_type="dataframe")
    blocos = [indicadora(pd.factorize(df["cia"])[0])]
    ident = [np.zeros(blocos[0].shape[1], dtype=int)]
    if com_pergunta:
        b = indicadora(pd.factorize(df["pergunta"])[0])
        blocos.append(b)
        ident.append(np.ones(b.shape[1], dtype=int))
    Z = sp.hstack(blocos).tocsr()
    mod = BinomialBayesMixedGLM(y.values.ravel(), X.values, Z, np.concatenate(ident),
                                vcp_p=1, fe_p=2, fep_names=list(X.columns),
                                vcp_names=["cia"] + (["pergunta"] if com_pergunta else []))
    res = mod.fit_vb(minim_opts={"maxiter": 5000})
    return res, X


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--perguntas", default="dados/freqa_v1/teste.jsonl")
    ap.add_argument("--execucoes", default="resultados/execucoes")
    ap.add_argument("--saida", default="resultados/analise_inferencial")
    ap.add_argument("--sem-pergunta", action="store_true", help="só o intercepto aleatório por companhia")
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    rel = []

    def p(s=""):
        print(s, flush=True)
        rel.append(s)

    qs, acerto, _ = carregar(a.perguntas, a.execucoes)
    df = tabela(qs, acerto)
    rng = np.random.default_rng(config.SEMENTE)
    com_perg = not a.sem_pergunta
    p(f"# Modelo misto ({len(df)} respostas; efeitos aleatórios: companhia{' e pergunta' if com_perg else ''})\n")

    # modelo principal --------------------------------------------------------------------------------
    res, X = ajustar(df, "acerto ~ C(modelo) * C(condicao) + C(tipo)", com_perg)
    sd_vc = np.exp(res.vcp_mean)
    p("Desvio-padrão dos efeitos aleatórios (logit): " +
      ", ".join(f"{n} {v:.2f}" for n, v in zip(res.model.vcp_names, sd_vc)) + "\n")
    beta = rng.normal(res.fe_mean, res.fe_sd, size=(N_SORTEIOS, len(res.fe_mean)))
    # probabilidade marginal por modelo × condição: média sobre as 3.458 perguntas (os tipos observados)
    base = df[(df["modelo"] == CURTO[MODELOS[0]]) & (df["condicao"] == CONDICOES[0])]
    marg, marg_s = {}, {}
    for m in MODELOS:
        for c in CONDICOES:
            d = base.assign(modelo=pd.Categorical([CURTO[m]] * len(base), df["modelo"].cat.categories),
                            condicao=pd.Categorical([c] * len(base), CONDICOES))
            Xd = patsy.build_design_matrices([X.design_info], d, return_type="dataframe")[0].values
            marg[(m, c)] = (1 / (1 + np.exp(-Xd @ res.fe_mean))).mean()
            marg_s[(m, c)] = (1 / (1 + np.exp(-Xd @ beta.T))).mean(axis=0)
    p("## Probabilidade marginal de acerto (IC 95%)\n")
    p("| Modelo | " + " | ".join(CONDICOES) + " |")
    p("|---|" + "---|" * len(CONDICOES))
    for m in MODELOS:
        p(f"| {CURTO[m]} | " + " | ".join(
            f"{marg[(m, c)]:.3f} [{np.percentile(marg_s[(m, c)], 2.5):.3f}, {np.percentile(marg_s[(m, c)], 97.5):.3f}]"
            for c in CONDICOES) + " |")
    p()

    def dif(ka, kb, rot):
        s = marg_s[kb] - marg_s[ka]
        return f"| {rot} | {marg[kb] - marg[ka]:+.3f} | [{np.percentile(s, 2.5):+.3f}, {np.percentile(s, 97.5):+.3f}] |"

    p("## Contrastes no modelo misto (diferença de probabilidade marginal, IC 95%)\n")
    p("| Contraste | Diferença | IC 95% |\n|---|---|---|")
    locais, apis = MODELOS[:3], MODELOS[3:]
    for c in ("automatica", "ideal"):
        for l in locais:
            for api in apis:
                p(dif((l, c), (api, c), f"C1 {CURTO[api]} − {CURTO[l]}, {c}"))
    d4 = np.mean([marg_s[(api, "automatica")] - marg_s[(l, "automatica")] for l in locais for api in apis], axis=0)
    d5 = np.mean([marg_s[(api, "ideal")] - marg_s[(l, "ideal")] for l in locais for api in apis], axis=0)
    h = d5 - d4
    p(f"| C1 H1: distância média (ideal − automatica) | {np.mean(h):+.3f} | "
      f"[{np.percentile(h, 2.5):+.3f}, {np.percentile(h, 97.5):+.3f}] |")
    for m in MODELOS:
        p(dif((m, "bm25_janela"), (m, "bm25_secao"), f"C2 {CURTO[m]}: secao − janela"))
    for m in MODELOS:
        p(dif((m, "automatica"), (m, "ideal"), f"C3 {CURTO[m]}: ideal − automatica"))
    for m in MODELOS:
        p(dif((m, "bm25_secao"), (m, "automatica"), f"C3 {CURTO[m]}: automatica − bm25_secao"))
    p()

    # C4: interação grupo × condição ---------------------------------------------------------------------
    p("## C4 (H3): interação grupo de tipo × condição (sem `sem_recuperacao`)\n")
    d4f = df[df["condicao"] != "sem_recuperacao"].copy()
    d4f["condicao"] = d4f["condicao"].cat.remove_unused_categories()
    # interação explícita: grupo de referência "numérico de tabela" (o maior), condição de referência
    # bm25_janela; o tipo já fixa o grupo, então não há efeito principal de grupo
    inter = []
    for gr in ("conta", "entidade ou existência", "abstenção"):
        for c in ("bm25_secao", "automatica", "ideal"):
            n = f"int_{gr.split()[0]}_{c}"
            d4f[n] = ((d4f["grupo"] == gr) & (d4f["condicao"] == c)).astype(float)
            inter.append(n)
    f4 = "acerto ~ C(modelo) * C(condicao) + C(tipo) + " + " + ".join(inter)
    r4, X4 = ajustar(d4f, f4, com_perg)
    idx = [list(X4.columns).index(n) for n in inter]
    w = float(np.sum((r4.fe_mean[idx] / r4.fe_sd[idx]) ** 2))
    p(f"Posterior aproximada (VB, termos tratados como independentes): Wald χ² = {w:.1f}, gl = {len(idx)}, "
      f"p = {stats.chi2.sf(w, len(idx)):.2g}\n")
    p("Termos de interação (logit; referência: numérico de tabela, bm25_janela):\n")
    for i, n in zip(idx, inter):
        p(f"- {n}: {r4.fe_mean[i]:+.2f} (dp {r4.fe_sd[i]:.2f})")
    # conferência: GLM binomial com erros robustos por companhia, sem o grupo abstenção (acerto ~1,0 em quase
    # todas as células: separação, o GLM sem priori não estima)
    sem_abs = [n for n in inter if not n.startswith("int_abstenção")]
    d4g = d4f[d4f["grupo"] != "abstenção"].copy()
    d4g["tipo"] = d4g["tipo"].astype(str)
    fg = "acerto ~ C(modelo) * C(condicao) + C(tipo) + " + " + ".join(sem_abs)
    y4, Xg = patsy.dmatrices(fg, d4g, return_type="dataframe")
    g = sm.GLM(y4, Xg, family=sm.families.Binomial()).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(d4g["cia"])[0]})
    wt = g.wald_test(" = 0, ".join(sem_abs) + " = 0", scalar=True)
    p(f"\nConferência sem o grupo abstenção, GLM com erros robustos por companhia: Wald χ² = "
      f"{float(wt.statistic):.1f}, gl = {len(sem_abs)}, p = {float(wt.pvalue):.2g}")
    for n in sem_abs:
        p(f"- {n}: {g.params[n]:+.2f} (ep {g.bse[n]:.2f})")

    (out / "modelo_misto.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print(f"\n-> {out}/modelo_misto.md")


if __name__ == "__main__":
    main()
