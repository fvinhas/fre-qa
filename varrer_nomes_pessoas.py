"""Varredura de dados pessoais no texto reconstituído.

O texto reconstituído já exclui os campos pessoais estruturados (nome, CPF, nascimento, currículo; itens 7.3, 7.5–7.6,
13). O que pode sobrar são nomes de pessoas físicas escritos pelas próprias companhias em texto livre (seções
narrativas). Esta varredura procura, em cada documento, os nomes das pessoas físicas que a própria companhia informou
nos dados estruturados da CVM (administradores e conselho fiscal, membros de comitê, relações familiares e de
subordinação, responsáveis pelo formulário, acionistas pessoa física), mais padrões de CPF e de data de nascimento.

PRIVACIDADE: os nomes de referência são lidos dos dados brutos da CVM (somente leitura) só para esta checagem. O detalhe
com nomes vai para `dados/privacidade/` (fora do git; NUNCA publicar). O relatório (`resultados/privacidade/relatorio.md`)
traz só contagens, sem nenhum nome.

    python3 varrer_nomes_pessoas.py                       # texto reconstituído (congelado)
    python3 varrer_nomes_pessoas.py mascarado             # cópia mascarada para publicação (conferência)
"""
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import sys

import config

MASC = len(sys.argv) > 1 and sys.argv[1] == "mascarado"
DOCS = Path("dados/publicacao/reconstituidos_2025_mascarado.jsonl" if MASC else "dados/reconstituidos_2025.jsonl")
DETALHE = Path("dados/privacidade/ocorrencias_nomes" + ("_mascarado" if MASC else "") + ".csv")
RELATORIO = Path("resultados/privacidade/relatorio" + ("_mascarado" if MASC else "") + ".md")
FONTES = {  # arquivo: [(coluna do nome, coluna que identifica pessoa física ou None)]
    "administrador_membro_conselho_fiscal": [("Nome", None)],
    "membro_comite": [("Nome", None)],
    "relacao_familiar": [("Nome_Administrador", None), ("Nome_Pessoa_Relacionada", None)],
    "relacao_subordinacao": [("Nome_Administrador", None), ("Nome_Pessoa_Relacionada", None)],
    "responsavel": [("Nome_Responsavel", None)],
    "posicao_acionaria": [("Acionista", "Tipo_Pessoa_Acionista"), ("Acionista_Relacionado", "Tipo_Pessoa_Acionista_Relacionado")],
}
SUFIXOS = {"junior", "jr", "filho", "neto", "sobrinho", "segundo", "terceiro"}
CONECTIVOS = {"de", "da", "do", "das", "dos", "e"}
# nomes de pessoa jurídica que aparecem nas colunas de "pessoa relacionada" (ex.: controladora) não contam
EMPRESA = re.compile(r"\b(s a|sa|ltda|ltd|inc|llc|plc|gmbh|ag|bv|nv|spa|participacoes|participacao|holding|holdings|"
                     r"fundo|fund|fii|fip|fic|fidc|banco|bank|cia|companhia|company|eireli|empreendimentos|"
                     r"investimentos|investments|capital|asset|gestao|gestora|administradora|associacao|fundacao|"
                     r"instituto|cooperativa|uniao|estado|municipio|governo|prefeitura|secretaria|ministerio|"
                     r"previdencia|caixa|trust|group|grupo|energia|engenharia|comercio|industria|servicos|"
                     r"tesouro|bndes|bndespar|petrobras|eletrobras|me|epp)\b")
RE_CPF = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
RE_NASC = re.compile(r"nascid[oa]s?\s+(em|no dia)\s+\d{1,2}", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def curto(nome_norm):
    """Primeiro + último sobrenome significativo (ex.: 'joao carlos da silva filho' -> 'joao silva')."""
    t = [w for w in nome_norm.split() if w not in CONECTIVOS]
    while len(t) > 2 and t[-1] in SUFIXOS:
        t = t[:-1]
    return f"{t[0]} {t[-1]}" if len(t) >= 2 else None


def ler_nomes():
    nomes = defaultdict(dict)  # id_documento -> {nome_norm: fonte}
    for arq, cols in FONTES.items():
        caminho = config.csv_estruturado(arq, 2025)
        with open(caminho, encoding="latin-1", newline="") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                for col, tipo in cols:
                    if tipo and (r.get(tipo) or "").strip().upper() not in ("PF", "F", "PESSOA FÍSICA", "PESSOA FISICA"):
                        continue
                    n = norm(r.get(col, ""))
                    if len(n.split()) >= 2 and len(n) >= 8 and not EMPRESA.search(n):
                        nomes[r["ID_Documento"]][n] = arq if not tipo else "acionista_pf"
    return nomes


PJ_EXTRA = {"corporation", "corp", "limited", "ltd", "inc", "llc", "co", "sarl", "srl", "lp", "llp", "pte", "kk", "kaisha",
            "kabushiki", "steel", "company", "partners", "fund", "ag", "nv", "bv", "plc", "spa", "sas", "gmbh"}  # = mascarar


def main():
    nomes = ler_nomes()
    if MASC:  # na conferência da cópia mascarada, PJ que escapou do filtro (ex.: "Nippon Steel Corporation") não conta
        nomes = {d: {n: f for n, f in ns.items() if not set(n.split()) & PJ_EXTRA} for d, ns in nomes.items()}
    ocorr = []
    por_item, por_doc, cpf, nasc, docs_total = Counter(), defaultdict(set), 0, 0, set()
    cpf_item, cpf_docs, nome_origem = Counter(), set(), Counter()
    itens_vistos = Counter()
    for l in open(DOCS, encoding="utf-8"):
        s = json.loads(l)
        d, sec, origem = s["id_documento"], s["secao"], s.get("origem")
        docs_total.add(d)
        texto = s.get("texto") or ""
        k_cpf = len(RE_CPF.findall(texto))
        cpf += k_cpf
        if k_cpf:
            cpf_item[(sec, origem)] += k_cpf
            cpf_docs.add(d)
        nasc += len(RE_NASC.findall(texto))
        alvo = " " + norm(texto) + " "
        for n, fonte in nomes.get(d, {}).items():
            k = alvo.count(" " + n + " ")
            tipo = "nome completo"
            if not k:
                c = curto(n)
                if c and c != n:
                    k = alvo.count(" " + c + " ")
                    tipo = "nome curto"
            if k:
                ocorr.append({"id_documento": d, "secao": sec, "origem": origem, "fonte_do_nome": fonte, "tipo": tipo,
                              "ocorrencias": k, "nome": n})
                por_item[(sec.split(".")[0] if "." in sec else sec, origem)] += k
                nome_origem[origem] += k
                por_doc[d].add(n)
                itens_vistos[sec] += 1
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    with open(DETALHE, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["id_documento", "secao", "origem", "fonte_do_nome", "tipo", "ocorrencias", "nome"])
        w.writeheader()
        w.writerows(ocorr)
    teste = {json.loads(l)["id_documento"] for l in open("dados/freqa_v1/teste.jsonl", encoding="utf-8")}
    n_ref = sum(len(v) for v in nomes.values())
    tot = sum(o["ocorrencias"] for o in ocorr)
    rel = ["# Varredura de dados pessoais no texto reconstituído (sem nomes neste relatório)\n",
           f"Documentos: {len(docs_total)}. Nomes de referência (pessoas físicas informadas pela própria companhia nos dados "
           f"estruturados da CVM): {n_ref} em {len(nomes)} documentos.\n",
           "| Medida | Valor |", "|---|---|",
           f"| Padrões de CPF no texto | {cpf} (em {len(cpf_docs)} documentos; " + ", ".join(
               f"{o}: {sum(v for (_, oo), v in cpf_item.items() if oo == o)}" for o in ("narrativa", "estruturado")) + ") |",
           f"| CPF por item (maiores) | " + ", ".join(f"{s_} {o[:4]}. {v}" for (s_, o), v in cpf_item.most_common(5)) + " |",
           f"| Padrões \"nascido em …\" no texto | {nasc} |",
           f"| Ocorrências de nomes de referência | {tot} |",
           f"| Ocorrências por origem do texto | " + ", ".join(f"{k}: {v}" for k, v in nome_origem.items()) + " |",
           f"| Pessoas distintas encontradas | {sum(len(v) for v in por_doc.values())} |",
           f"| Documentos com pelo menos um nome | {len(por_doc)} de {len(docs_total)} |",
           f"| Documentos do teste com pelo menos um nome | {len(set(por_doc) & teste)} de {len(teste)} |",
           f"| Por tipo de correspondência | " + ", ".join(f"{k}: {v}" for k, v in Counter(o['tipo'] for o in ocorr).items()) + " |",
           f"| Por fonte do nome | " + ", ".join(f"{k}: {v}" for k, v in Counter(o['fonte_do_nome'] for o in ocorr).most_common()) + " |",
           "\n## Ocorrências por seção do formulário (capítulo) e origem do texto\n",
           "| Capítulo | Origem | Ocorrências |", "|---|---|---|"]
    rel += [f"| {cap} | {org} | {n} |" for (cap, org), n in sorted(por_item.items(), key=lambda x: -x[1])]
    rel += ["\n## Itens com mais trechos atingidos\n", "| Item | Trechos (pessoa × item) |", "|---|---|"]
    rel += [f"| {i} | {n} |" for i, n in itens_vistos.most_common(15)]
    rel.append(f"\nDetalhe com nomes (local, nunca publicar): `{DETALHE}`.")
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))


if __name__ == "__main__":
    main()
