"""Checagem contextual do gabarito contra o texto do documento (estratégia, seções 6.3 e 9).

Para cada pergunta, procura o valor do gabarito no texto do mesmo documento e diz ONDE ele
aparece. Não basta achar o número: "1" ou "4" aparecem em qualquer lugar. A checagem exige
(a) a seção esperada e (b) algum rótulo da pergunta (região, órgão, tipo de capital...) perto
do valor.

Aceita qualquer fonte de texto no formato JSONL com id_documento (ou arquivo), secao e texto:
  * o documento reconstituído (reconstituir.py, opção B);
  * as páginas do PDF oficial (extrair_secoes.py do pipeline ia-fre-cvm), para a validação.

Uso:
    python verificar_gabarito.py PERGUNTAS.jsonl DOCUMENTOS.jsonl SAIDA.csv [--chave id_documento|arquivo]

Status por pergunta:
    ok_contexto  valor na seção esperada com rótulo da pergunta a até JANELA caracteres
    ok_secao     valor na seção esperada, sem rótulo por perto
    outra_secao  valor só em outras seções
    ausente      valor não encontrado no documento
    (sim/não e "não informado" têm regras próprias, ver checar_*)
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

JANELA = 400  # caracteres ANTES do valor em que um rótulo conta como contexto
DEPOIS = 60   # e depois (rótulos de linha e de coluna ficam antes do valor numa tabela)

RE_NUM = re.compile(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?:,\d+)?|(?<![\d.,])\d+(?:[.,]\d+)?")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def leituras(tok):
    """Valores possíveis de um número escrito no texto (formato brasileiro ou com ponto decimal)."""
    out = set()
    br = tok.replace(".", "").replace(",", ".")
    for s in {br, tok.replace(",", "")} if "," not in tok else {br}:
        try:
            out.add(Decimal(s))
        except InvalidOperation:
            pass
    if "," not in tok and tok.count(".") == 1:  # "60.700" pode ser 60700 ou 60.7
        try:
            out.add(Decimal(tok))
        except InvalidOperation:
            pass
    return out


def casa(valor, gabarito):
    if valor == gabarito:
        return True
    # tolerância de arredondamento de exibição (ex.: 4,78 vs 4.780000; 31,83 membros)
    if gabarito != 0 and abs(valor - gabarito) / abs(gabarito) < Decimal("0.0005"):
        return True
    return False


def ocorrencias_numero(texto, gabarito):
    """Posições (início, fim, escala) onde o número aparece; escala 1000 = valor em milhares."""
    occ = []
    for m in RE_NUM.finditer(texto):
        vs = leituras(m.group())
        if any(casa(v, gabarito) for v in vs):  # leitura exata tem prioridade sobre milhares
            occ.append((m.start(), m.end(), 1))
        elif gabarito >= 10000 and any(casa(v * 1000, gabarito) for v in vs):
            occ.append((m.start(), m.end(), 1000))
    return occ


def tem_rotulo(texto, ini, fim, rotulos):
    trecho = norm(texto[max(0, ini - JANELA):fim + DEPOIS])
    achados = [r for r in rotulos if norm(r) and norm(r) in trecho]
    return achados


def checar_calculado(q, secoes):
    """Múltiplos saltos: o valor final é calculado; checa cada componente no texto."""
    res = []
    for campo, v in q["origem"]["componentes"].items():
        st = checar_numero({**q, "resposta": v, "multiplos_saltos": False}, secoes)
        res.append((campo, st))
    piores = [st[0] for _, st in res]
    status = "ok_contexto" if all(p == "ok_contexto" for p in piores) else \
        next((p for p in ("ausente", "outra_secao", "ok_secao", "ok_contexto_milhar") if p in piores),
             piores[0])
    return (status, ";".join(f"{c}={st[0]}" for c, st in res),
            sum(st[2] for _, st in res), " || ".join(st[3] for _, st in res))


def checar_numero(q, secoes):
    if q.get("multiplos_saltos") and "componentes" in q.get("origem", {}):
        return checar_calculado(q, secoes)
    gab = Decimal(q["resposta"])
    por_secao = {}
    for sec, texto in secoes:
        occ = ocorrencias_numero(texto, gab)
        if occ:
            por_secao.setdefault(sec, []).extend((texto, o) for o in occ)
    total = sum(len(v) for v in por_secao.values())
    if not por_secao:
        return "ausente", "", total, ""
    alvo = por_secao.get(q["secao"], [])
    melhor = None
    for texto, (i, f, esc) in alvo:
        rot = tem_rotulo(texto, i, f, q["rotulos"])
        if rot and (melhor is None or len(rot) > len(melhor[2])):
            melhor = (texto, (i, f, esc), rot)
    if melhor:
        texto, (i, f, esc), rot = melhor
        return ("ok_contexto" if esc == 1 else "ok_contexto_milhar",
                ";".join(rot), total, trecho(texto, i, f))
    if alvo:
        texto, (i, f, esc) = alvo[0]
        return "ok_secao", "", total, trecho(texto, i, f)
    sec, lst = next(iter(por_secao.items()))
    texto, (i, f, esc) = lst[0]
    return "outra_secao", sec, total, trecho(texto, i, f)


def checar_entidade(q, secoes):
    alvos = [norm(a) for a in q["respostas_aceitas"]]
    curtos = [norm(re.sub(r"\b(sociedade simples|ltda|limitada|s s|s a)\b.*$", "", a, flags=re.I))
              for a in q["respostas_aceitas"]]
    achou = []
    for sec, texto in secoes:
        t = norm(texto)
        if any(a and a in t for a in alvos):
            achou.append((sec, "nome_completo"))
        elif any(c and len(c) > 5 and c in t for c in curtos):
            achou.append((sec, "nome_curto"))
    if not achou:
        return "ausente", "", 0, ""
    na_secao = [a for a in achou if a[0] == q["secao"]]
    if na_secao:
        return "ok_contexto" if na_secao[0][1] == "nome_completo" else "ok_secao", na_secao[0][1], len(achou), ""
    return "outra_secao", achou[0][0], len(achou), ""


def checar_sim_nao(q, secoes):
    comite = norm(q["rotulos"][0]) if q["rotulos"] else ""
    na_secao = [t for s, t in secoes if s == q["secao"]]
    presente = any(comite in norm(t) for t in na_secao)
    em_qualquer = sum(1 for s, t in secoes if comite in norm(t))
    if q["resposta"] == "sim":
        return ("ok_contexto" if presente else "ausente"), "", em_qualquer, ""
    # "não": o tipo de comitê não pode aparecer na seção de comitês
    return ("ok_contexto" if not presente else "contradiz"), "", em_qualquer, ""


def checar_sem_resposta(q, secoes):
    # a sociedade perguntada não pode aparecer no documento
    soc = re.search(r"(?:sociedade|em) (.+?)\?$", q["pergunta"])
    nome = norm(soc.group(1)) if soc else ""
    n = sum(1 for _, t in secoes if nome and nome in norm(t))
    return ("ok_contexto" if n == 0 else "contradiz"), "", n, ""


def checar(q, secoes):
    """(status, detalhe, ocorrências no documento, contexto) de uma pergunta; secoes=None se não há documento."""
    if secoes is None:
        return "sem_documento", "", 0, ""
    if q["resposta_tipo"] in ("numero", "moeda", "percentual"):
        return checar_numero(q, secoes)
    if q["resposta_tipo"] == "entidade":
        return checar_entidade(q, secoes)
    if q["resposta_tipo"] == "sim_nao":
        return checar_sim_nao(q, secoes)
    return checar_sem_resposta(q, secoes)


CONFIRMADO = "ok_contexto"  # único status que entra no FRE-QA


def trecho(texto, i, f, k=160):
    return re.sub(r"\s+", " ", texto[max(0, i - k):f + k])


def carregar_documentos(caminho, chave):
    docs = defaultdict(list)
    with open(caminho, encoding="utf-8") as f:
        for l in f:
            r = json.loads(l)
            docs[str(r[chave])].append((r["secao"], r["texto"]))
    # junta páginas da mesma seção (o PDF oficial vem por página)
    out = {}
    for k, lst in docs.items():
        por = defaultdict(list)
        ordem = []
        for s, t in lst:
            if s not in por:
                ordem.append(s)
            por[s].append(t)
        out[k] = [(s, "\n".join(por[s])) for s in ordem]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("documentos")
    ap.add_argument("saida")
    ap.add_argument("--chave", default="id_documento", choices=["id_documento", "arquivo"])
    a = ap.parse_args()

    docs = carregar_documentos(a.documentos, a.chave)
    perguntas = [json.loads(l) for l in open(a.perguntas, encoding="utf-8")]
    linhas = []
    for q in perguntas:
        status, detalhe, n_ocorrencias, contexto = checar(q, docs.get(str(q[a.chave])))
        linhas.append({"id": q["id"], "empresa": q["empresa"], "tipo": q["tipo"], "secao": q["secao"],
                       "pergunta": q["pergunta"], "resposta": q["resposta"], "status": status,
                       "detalhe": detalhe, "ocorrencias_no_documento": n_ocorrencias,
                       "contexto": contexto})
    with open(a.saida, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)

    print(f"{len(linhas)} perguntas -> {a.saida}\n")
    por_tipo = defaultdict(Counter)
    for l in linhas:
        por_tipo[l["tipo"]][l["status"]] += 1
    todos = sorted({s for c in por_tipo.values() for s in c})
    print(f"{'tipo':20s} " + " ".join(f"{s[:12]:>12s}" for s in todos) + "   % ok_contexto")
    for t in sorted(por_tipo):
        c = por_tipo[t]
        n = sum(c.values())
        print(f"{t:20s} " + " ".join(f"{c[s]:12d}" for s in todos)
              + f"   {100 * (c['ok_contexto'] + c['ok_contexto_milhar']) / n:6.1f}")


if __name__ == "__main__":
    sys.exit(main())
