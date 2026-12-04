"""Ambiguidade das respostas "não" de comitê (exploratória; 29/11/2026, a partir da taxonomia de erros).

Na taxonomia, 12 dos 19 erros com "gabarito discutível" são perguntas de comitê com gabarito "não" em que o texto do
formulário nomeia um comitê com a mesma função: misto ("Comitê de Auditoria e Riscos", codificado na 7.4 só como
Auditoria), executivo ou não listado na 7.4. O gabarito vem da tabela 7.4 (regra do `gerar_freqa.py`, congelado);
esta análise só mede o tamanho do problema no teste, sem mudar gabarito nem conjunto.

Marca como "ambíguo" o item de comitê com gabarito "não" cujo documento reconstituído (qualquer seção) traz um nome
próprio de comitê (palavras com inicial maiúscula depois de "Comitê", ligadas por de/do/da/e/vírgula) contendo um
termo da função perguntada (mesma lista de termos do `gerar_freqa.py`). Compara o acerto dos 6 modelos nos itens
ambíguos e nos demais, e o acerto geral com e sem os ambíguos.

    python3 ambiguidade_comites.py   # -> resultados/ambiguidade_comites/relatorio.md e itens.csv
    python3 ambiguidade_comites.py completo dados/freqa_2025_v1_rascunho.jsonl   # só conta -> completo.csv
"""
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from analise_inferencial import CURTO, MODELOS, carregar
from gerar_freqa import COMITES, sem_acento

TESTE = "dados/freqa_v1/teste.jsonl"
DOCS = "dados/reconstituidos_2025.jsonl"
SAIDA = Path("resultados/ambiguidade_comites")
MAI = r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ&]*"
NOME = re.compile(r"Comit[êe]s?(?:(?:\s+|\s*,\s*)(?:(?:de|do|da|dos|das|e)\s+)?" + MAI + r")+")


def nomes_por_documento(ids):
    nomes = defaultdict(set)
    for l in open(DOCS, encoding="utf-8"):
        s = json.loads(l)
        if s["id_documento"] in ids:
            for m in NOME.finditer(s.get("texto") or ""):
                nomes[s["id_documento"]].add((m.group(0), s["secao"]))
    return nomes


def marcar(qs):
    """qs: {id: pergunta}. Devolve (ambíguos, evidência) entre os itens de comitê com gabarito "não".
    É a regra do campo `comite_ambiguo` do FRE-QA v1.0."""
    nao = {i: q for i, q in qs.items() if q["tipo"] == "comite" and q["resposta"] == "não"}
    nomes = nomes_por_documento({q["id_documento"] for q in nao.values()})
    amb, evid = set(), {}
    for i, q in nao.items():
        termos = COMITES[q["rotulos"][0]][1]
        hits = sorted({(n, sec) for n, sec in nomes[q["id_documento"]]
                       if sec != "7.4" and any(re.search(r"\b" + re.escape(t), sem_acento(n)) for t in termos)})
        if hits:
            amb.add(i)
            evid[i] = hits
    return amb, evid


def completo(arq):
    """Conta (sem alterar nada) os itens que receberiam `comite_ambiguo` no arquivo indicado."""
    qs = {}
    for l in open(arq, encoding="utf-8"):
        q = json.loads(l)
        qs[q["id"]] = q  # registros duplicados contam uma vez
    amb, evid = marcar(qs)
    nao = [i for i, q in qs.items() if q["tipo"] == "comite" and q["resposta"] == "não"]
    com = [i for i, q in qs.items() if q["tipo"] == "comite"]
    SAIDA.mkdir(parents=True, exist_ok=True)
    with open(SAIDA / "completo.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "id_documento", "comite", "nomes"])
        for i in sorted(amb):
            w.writerow([i, qs[i]["id_documento"], qs[i]["rotulos"][0], " | ".join(f"{n} ({s})" for n, s in evid[i])])
    print(f"{arq}: {len(qs)} perguntas únicas; comitê {len(com)}, “não” {len(nao)}; ambíguos {len(amb)} "
          f"({len(amb) / len(nao):.0%} dos “não”, {len(amb) / len(qs):.1%} do total), "
          f"{len({qs[i]['id_documento'] for i in amb})} companhias -> {SAIDA}/completo.csv")


def main():
    qs, acerto, _ = carregar(TESTE, "resultados/execucoes")
    nao = {i: q for i, q in qs.items() if q["tipo"] == "comite" and q["resposta"] == "não"}
    sim = {i: q for i, q in qs.items() if q["tipo"] == "comite" and q["resposta"] == "sim"}
    amb, evid = marcar(qs)
    SAIDA.mkdir(parents=True, exist_ok=True)
    rel = []
    p = rel.append
    p("# Ambiguidade das respostas “não” de comitê (exploratória)\n")
    p(f"Teste: {len(nao) + len(sim)} perguntas de comitê ({len(sim)} “sim”, {len(nao)} “não”). "
      f"Itens “não” com comitê de mesma função nomeado no texto: **{len(amb)}** de {len(nao)} "
      f"({len(amb) / len(nao):.0%}), em {len({nao[i]['id_documento'] for i in amb})} companhias; "
      f"{len(amb) / len(qs):.1%} do teste ({len(qs)}).\n")
    por_com = defaultdict(lambda: [0, 0])
    for i, q in nao.items():
        por_com[q["rotulos"][0]][0] += 1
        por_com[q["rotulos"][0]][1] += i in amb
    p("| Comitê perguntado | Itens “não” | Ambíguos |")
    p("|---|---|---|")
    for c, (n, a) in por_com.items():
        p(f"| {c} | {n} | {a} |")
    p("\n## Acerto por grupo de item (acerto exato)\n")
    p("| Modelo | Condição | “sim” | “não” sem ambiguidade | “não” ambíguo | Teste inteiro | Teste sem os ambíguos | Diferença |")
    p("|---|---|---|---|---|---|---|---|")
    linhas = []
    for m in MODELOS:
        for c in ("bm25_secao", "automatica", "ideal"):
            a = acerto[(m, c)]
            f = lambda ids: sum(a[i] for i in ids) / len(ids)
            todos = f(list(qs))
            sem_amb = f([i for i in qs if i not in amb])
            p(f"| {CURTO[m]} | {c} | {f(list(sim)):.3f} | {f([i for i in nao if i not in amb]):.3f} | "
              f"{f(list(amb)):.3f} | {todos:.3f} | {sem_amb:.3f} | {sem_amb - todos:+.3f} |")
    p("\nNa `ideal` o modelo recebe só a 7.4, onde o comitê misto aparece com o código de um tipo só; nas outras "
      "condições recebe também 5.1, 7.1 e 7.2, onde o nome completo aparece.\n")
    p("## Itens ambíguos e evidência (nome do comitê, seção)\n")
    p("| id | Comitê perguntado | Nomes no texto |")
    p("|---|---|---|")
    for i in sorted(amb):
        p(f"| `{i}` | {nao[i]['rotulos'][0]} | " + "; ".join(f"{n} ({s})" for n, s in evid[i][:4])
          + (" …" if len(evid[i]) > 4 else "") + " |")
        linhas.append({"id": i, "id_documento": nao[i]["id_documento"], "comite": nao[i]["rotulos"][0],
                       "nomes": " | ".join(f"{n} ({s})" for n, s in evid[i]),
                       **{CURTO[m] + " automatica": acerto[(m, "automatica")][i] for m in MODELOS}})
    with open(SAIDA / "itens.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)
    (SAIDA / "relatorio.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel[:40]))


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "completo":
        completo(sys.argv[2])
    else:
        main()
