"""Gera as perguntas com gabarito automático do FRE-QA a partir dos CSVs estruturados da CVM
(estratégia, seção 6.4). Nenhum anotador: a resposta certa é o valor que a própria companhia
informou no campo estruturado do mesmo documento (mesmo ID_Documento do ZIP).

Uso:
    python gerar_freqa.py ANO SAIDA.jsonl [--amostra N] [--sem-financeiras] [--ids-saida ids.txt]

Regras (decididas na construção, 12/11/2026; revisar no piloto):
  * só documentos cujo ZIP foi baixado na mesma versão dos CSVs (pareamento por ID_Documento);
  * auditor: só firmas (CPF_Auditor vazio) e só companhias com UMA firma informada, porque a
    CVM não preenche Data_Fim_Contratacao e não há como saber qual de várias é a atual;
  * capital: o registro mais recente (Data_Autorizacao_Aprovacao) de cada tipo de capital;
  * remuneração: último exercício encerrado antes da data de referência (o exercício corrente
    é previsão); órgãos com total > 0;
  * comitês: só companhias que preencheram a tabela de comitês; "não" só quando nenhum
    comitê do tipo aparece, nem como "Outros Comitês" com descrição que cite o tipo;
  * empregados: até 2 células não nulas por tabela, sorteadas;
  * sem resposta (~5%): pergunta sobre participação numa sociedade de outro grupo econômico;
  * nenhuma pergunta sobre pessoa física; os campos pessoais nem são lidos.
"""
import argparse
import hashlib
import json
import random
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import config
import fre_xml
from setores import carregar_cadastro

MODELOS = json.loads((config.RAIZ / "perguntas" / "modelos_v1.json").read_text(encoding="utf-8"))
TIPOS = MODELOS["tipos"]

REGIOES = {"Norte": "Norte", "Nordeste": "Nordeste", "Centro_Oeste": "Centro-Oeste",
           "Sudeste": "Sudeste", "Sul": "Sul", "Exterior": "Exterior"}
FAIXAS = {"Quantidade_Ate30Anos": ("menos de 30 anos de idade", "Abaixo de 30 anos"),
          "Quantidade_30a50Anos": ("idade entre 30 e 50 anos", "De 30 a 50 anos"),
          "Quantidade_Acima50Anos": ("mais de 50 anos de idade", "Acima de 50 anos")}
ORGAOS = {
    "Conselho de Administração": ("do conselho de administração", "ao conselho de administração",
                                  "o conselho de administração"),
    "Diretoria Estatutária": ("da diretoria estatutária", "à diretoria estatutária",
                              "a diretoria estatutária"),
    "Conselho Fiscal": ("do conselho fiscal", "ao conselho fiscal", "o conselho fiscal"),
}
# Para responder "não", nenhum "Outros Comitês" pode ter nome que sugira a mesma função. Lista ampliada
# em 12/11/2026 depois da conferência do piloto ("Comitê de Gente" pode fazer o papel do comitê de
# remuneração). Termos sem acento, em minúsculas, procurados como início de palavra.
COMITES = {
    "Comitê de Auditoria": ("um comitê de auditoria", ("auditoria", "audit", "controles internos")),
    "Comitê de Risco": ("um comitê de riscos", ("risco", "compliance", "integridade", "conformidade")),
    "Comitê Financeiro": ("um comitê financeiro", ("financ", "investiment", "tesour", "orcament")),
    "Comitê de Remuneração": ("um comitê de remuneração",
                              ("remunera", "gente", "pessoas", "people", "recursos humanos", "rh",
                               "talento", "nomeacao", "indicacao", "elegibilidade", "sucessao",
                               "compensa")),
}


def dec(s):
    try:
        return Decimal(str(s).strip())
    except (InvalidOperation, ValueError):
        return None


def canon(d):
    """Decimal -> texto canônico sem zeros à direita (ex.: 49.600000 -> 49.6)."""
    if d is None:
        return None
    s = format(d.normalize(), "f")
    return s


def sem_acento(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def nome_curto(razao):
    """Parte distintiva da razão social, para a checagem contextual."""
    razao = re.sub(r"\(.*?\)", "", razao)
    s = re.sub(r"\b(S\.?/?A\.?|LTDA\.?|LIMITADA|S/A|EIRELI|SOCIEDADE ANONIMA|SOCIEDADE ANÔNIMA)\b", "",
               razao, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" .,-") or razao


class Gerador:
    def __init__(self, ano, semente):
        self.ano = ano
        self.rng = random.Random(semente)
        self.csv = {t: fre_xml.ler_csv(t, ano) for t in
                    {v["csv"] for v in TIPOS.values()}}
        self.docs = fre_xml.indice_documentos(ano)
        cad = carregar_cadastro(config.CADASTRO)
        self.setor = {i: cad.get(d["cd_cvm"].lstrip("0"), ("", "Não classificado"))[1]
                      for i, d in self.docs.items()}
        self.contador = Counter()
        self.inconsistentes = Counter()  # documentos excluídos por regra de consistência, por tipo

    # ------------------------------------------------------------ base ---
    def item(self, idd, tipo, campos, resposta, origem, aceitas=None, rotulos_extra=None):
        m = TIPOS[tipo]
        fmt = defaultdict(str, campos)
        paraf = [p.format_map(fmt) for p in m["parafrases"]]
        rot = [r.format_map(fmt) for r in m["rotulos"]] + (rotulos_extra or [])
        self.contador[tipo] += 1
        d = self.docs[idd]
        # id e paráfrase dependem só do conteúdo (documento, tipo, campos): mudar uma regra de outro
        # tipo não renumera nem troca o texto das demais perguntas
        chave = json.dumps([idd, tipo, sorted(campos.items())], ensure_ascii=False)
        h = hashlib.sha1(chave.encode()).hexdigest()
        return {
            "id": f"{self.ano}-{idd}-{tipo}-{h[:8]}",
            "versao_freqa": MODELOS["versao"], "ano": self.ano, "id_documento": idd,
            "arquivo": d["arquivo"], "cd_cvm": d["cd_cvm"], "empresa": d["empresa"],
            "macrossetor": self.setor[idd], "tipo": tipo, "resposta_tipo": m["resposta"],
            "secao": m["secao"], "multiplos_saltos": bool(m.get("multiplos_saltos")),
            "pergunta": paraf[int(h, 16) % len(paraf)], "parafrases": paraf,
            "resposta": resposta, "respostas_aceitas": aceitas or [resposta],
            "rotulos": [r for r in rot if r], "origem": origem,
        }

    # ----------------------------------------------------------- tipos ---
    def auditor(self, idd):
        firmas = [r for r in self.csv["auditor"].get(idd, []) if not r["CPF_Auditor"].strip()]
        nomes = sorted({r["Auditor"].strip() for r in firmas})
        if len(nomes) != 1:
            return []
        r = firmas[0]
        return [self.item(idd, "auditor", {}, nomes[0],
                          {"csv": "auditor", "campos": ["Auditor"], "ID_Auditor": r["ID_Auditor"]},
                          rotulos_extra=[])]

    def capital(self, idd):
        out = []
        por_tipo = defaultdict(list)
        for r in self.csv["capital_social"].get(idd, []):
            por_tipo[r["Tipo_Capital"]].append(r)
        def ultimo(tipo_cap):
            rs = por_tipo.get(tipo_cap)
            if not rs:
                return None
            datas = sorted({r["Data_Autorizacao_Aprovacao"] for r in rs})
            ult = [r for r in rs if r["Data_Autorizacao_Aprovacao"] == datas[-1]]
            return ult[0] if len(ult) == 1 else None  # dois registros na mesma data: ambíguo

        # consistência: integralizado <= subscrito <= emitido (último registro de cada tipo). Em 2025
        # falha em 24 companhias, por erro de digitação (mesma data: Vitru 2,196 bi x 196 mi; Centrais
        # Elétricas de SC, escala 1.000x) ou por registro desatualizado (datas diferentes: Caramuru
        # atualizou o integralizado em 2025 e não o subscrito). Em ambos os casos o gabarito "acertaria o
        # documento", mas a pergunta seria injusta ou ambígua. O capital dessas companhias fica de fora.
        ints, sub, emi = (ultimo(t) for t in ("Capital Integralizado", "Capital Subscrito", "Capital Emitido"))
        val = [dec(r["Valor_Capital"]) if r else None for r in (ints, sub, emi)]
        if any(a is not None and b is not None and b > 0 and a > b for a, b in
               ((val[0], val[1]), (val[1], val[2]), (val[0], val[2]))):
            self.inconsistentes["capital"] += 1
            return out
        for tipo_cap in ("Capital Integralizado", "Capital Subscrito", "Capital Emitido"):
            r = ultimo(tipo_cap)
            if r is None:
                continue
            campos = {"tipo_capital_min": tipo_cap.split()[-1].lower()}
            orig = {"csv": "capital_social", "ID_Capital_Social": r["ID_Capital_Social"]}
            v = dec(r["Valor_Capital"])
            if v and v > 0:
                out.append(self.item(idd, "capital_valor", campos, canon(v),
                                     {**orig, "campos": ["Valor_Capital"]},
                                     rotulos_extra=[tipo_cap.split()[-1].lower()]))
            q = dec(r["Quantidade_Total_Acoes"])
            if q and q > 0:
                out.append(self.item(idd, "capital_acoes", campos, canon(q),
                                     {**orig, "campos": ["Quantidade_Total_Acoes"]},
                                     rotulos_extra=[tipo_cap.split()[-1].lower()]))
            if len(out) >= 4:
                break
        return out

    def empregados(self, idd):
        out = []
        cel = []
        for r in self.csv["empregado_posicao_local"].get(idd, []):
            for col, reg in REGIOES.items():
                v = dec(r.get(f"Quantidade_{col}"))
                if v and v > 0:
                    cel.append((r["Posicao"], reg, v))
        for pos, reg, v in self.rng.sample(cel, min(2, len(cel))):
            out.append(self.item(idd, "empregados_regiao",
                                 {"posicao": pos, "posicao_min": pos.lower().replace("-", " "),
                                  "regiao": reg}, canon(v),
                                 {"csv": "empregado_posicao_local", "campos": ["Posicao", reg]}))
        cel = []
        for r in self.csv["empregado_local_faixa_etaria"].get(idd, []):
            for col, (txt, rot) in FAIXAS.items():
                v = dec(r.get(col))
                if v and v > 0:
                    cel.append((r["Local"], col, txt, rot, v))
        for loc, col, txt, rot, v in self.rng.sample(cel, min(2, len(cel))):
            out.append(self.item(idd, "empregados_idade",
                                 {"local": loc, "faixa_texto": txt, "faixa_rotulo": rot}, canon(v),
                                 {"csv": "empregado_local_faixa_etaria", "campos": ["Local", col]}))
        return out

    def acionistas(self, idd):
        out = []
        rs = self.csv["distribuicao_capital"].get(idd, [])
        if len(rs) != 1:
            return out
        r = rs[0]
        for tipo, col in (("acionistas_pf", "Quantidade_Acionistas_PF"),
                          ("acionistas_pj", "Quantidade_Acionistas_PJ"),
                          ("acoes_circulacao", "Percentual_Total_Acoes_Circulacao")):
            v = dec(r[col])
            if v is not None and v > 0:
                out.append(self.item(idd, tipo, {}, canon(v),
                                     {"csv": "distribuicao_capital", "campos": [col]}))
        return out

    def comites(self, idd):
        rs = self.csv["membro_comite"].get(idd, [])
        if not rs:
            return []
        tipos = {r["Tipo_Comite"] for r in rs}
        descricoes = [sem_acento(r["Descricao_Outros_Comites"]) for r in rs
                      if r["Tipo_Comite"] == "Outros Comitês"]
        outros = " ".join(descricoes)
        # "Outros Comitês" sem nome (vazio ou genérico, ex.: "Membro do Comitê"): não se sabe que
        # comitê é, então nenhuma resposta "não" é segura (ressalva do autor na rodada 2 do gate)
        sem_nome = any(re.fullmatch(r"(comites?|membro( do comite)?|outros?|n/?a|-|\.)?",
                                    re.sub(r"[^a-z/.\- ]", "", d).strip()) for d in descricoes)
        out = []
        for com, (artigo, termos) in COMITES.items():
            if com in tipos:
                resp = "sim"
            elif sem_nome or any(re.search(r"\b" + re.escape(t), outros) for t in termos):
                continue  # pode existir com outro nome: ambíguo, fica de fora
            else:
                resp = "não"
            out.append(self.item(idd, "comite", {"comite": com, "comite_artigo": artigo}, resp,
                                 {"csv": "membro_comite", "campos": ["Tipo_Comite",
                                                                     "Descricao_Outros_Comites"]}))
        return out

    def remuneracao(self, idd):
        rs = self.csv["remuneracao_total_orgao"].get(idd, [])
        if not rs:
            return []
        ref = rs[0]["Data_Referencia"]
        fins = sorted({r["Data_Fim_Exercicio_Social"] for r in rs if r["Data_Fim_Exercicio_Social"] < ref})
        if not fins:
            return []
        fim = fins[-1]
        out = []
        validos = []
        for r in rs:
            if r["Data_Fim_Exercicio_Social"] != fim or r["Orgao_Administracao"] not in ORGAOS:
                continue
            tot, n = dec(r["Total_Remuneracao_Orgao"]), dec(r["Numero_Membros"])
            if not tot or tot <= 0:
                continue
            de, a_, art = ORGAOS[r["Orgao_Administracao"]]
            campos = {"orgao": r["Orgao_Administracao"], "orgao_de": de, "orgao_a": a_,
                      "orgao_art": art, "ano_fim": fim[:4] if fim.endswith("12-31") else fim}
            orig = {"csv": "remuneracao_total_orgao", "Orgao_Administracao": r["Orgao_Administracao"],
                    "Data_Fim_Exercicio_Social": fim}
            out.append(self.item(idd, "remuneracao_orgao", campos, canon(tot),
                                 {**orig, "campos": ["Total_Remuneracao_Orgao"]}))
            if n and n > 0:
                out.append(self.item(idd, "membros_orgao", campos, canon(n),
                                     {**orig, "campos": ["Numero_Membros"]}))
                validos.append((campos, orig, tot, n))
        if validos:  # um item de múltiplos saltos por documento
            campos, orig, tot, n = self.rng.choice(validos)
            out.append(self.item(idd, "remuneracao_media", campos,
                                 canon((tot / n).quantize(Decimal("0.01"))),
                                 {**orig, "campos": ["Total_Remuneracao_Orgao", "Numero_Membros"],
                                  "operacao": "Total_Remuneracao_Orgao / Numero_Membros",
                                  "componentes": {"Total_Remuneracao_Orgao": canon(tot),
                                                  "Numero_Membros": canon(n)}}))
        return out

    def participacao(self, idd):
        rs = [r for r in self.csv["participacao_sociedade"].get(idd, [])
              if dec(r["Participacao_Emissor"]) and r["Razao_Social"].strip()]
        nomes = Counter(sem_acento(r["Razao_Social"]) for r in rs)
        rs = [r for r in rs if nomes[sem_acento(r["Razao_Social"])] == 1]
        if not rs:
            return []
        r = self.rng.choice(rs)
        soc = r["Razao_Social"].strip()
        return [self.item(idd, "participacao", {"sociedade": soc, "sociedade_curta": nome_curto(soc)},
                          canon(dec(r["Participacao_Emissor"])),
                          {"csv": "participacao_sociedade", "ID_Sociedade": r["ID_Sociedade"],
                           "campos": ["Participacao_Emissor"]},
                          rotulos_extra=[" ".join(nome_curto(soc).split()[:2])])]

    def sem_resposta(self, idd, pool):
        """Pergunta sobre sociedade de outro documento, sem palavra em comum com as do próprio."""
        proprias = " ".join(sem_acento(r["Razao_Social"]) + " " + sem_acento(r["CNPJ"])
                            for r in self.csv["participacao_sociedade"].get(idd, []))
        proprias += " " + sem_acento(self.docs[idd]["empresa"])
        palavras = set(re.findall(r"[a-z]{4,}", proprias))
        for _ in range(50):
            outro, soc = self.rng.choice(pool)
            if outro == idd:
                continue
            if set(re.findall(r"[a-z]{4,}", sem_acento(soc))) & palavras:
                continue
            return [self.item(idd, "sem_resposta", {"sociedade": soc}, "não informado",
                              {"csv": "participacao_sociedade", "documento_da_sociedade": outro,
                               "campos": []})]
        return []

    # ---------------------------------------------------------- driver ---
    def elegiveis(self):
        """Documentos com ZIP pareado e presentes em ao menos 4 tabelas estruturadas."""
        out = []
        for idd in self.docs:
            n = sum(1 for t in self.csv if idd in self.csv[t])
            if n >= 4:
                out.append(idd)
        return sorted(out)

    def amostrar(self, ids, n, sem_financeiras):
        if sem_financeiras:
            ids = [i for i in ids if self.setor[i] != "Financeiro"]
        por = defaultdict(list)
        for i in ids:
            por[self.setor[i]].append(i)
        # alocação proporcional com ao menos 1 por macrossetor (quando n permite)
        total = len(ids)
        alvo = {s: max(1, round(n * len(v) / total)) for s, v in por.items()}
        while sum(alvo.values()) > n:
            s = max(alvo, key=lambda k: (alvo[k], k))
            alvo[s] -= 1
        while sum(alvo.values()) < n:
            s = max(por, key=lambda k: (len(por[k]) - alvo[k], k))
            alvo[s] += 1
        escolhidos = []
        for s in sorted(por):
            escolhidos += self.rng.sample(sorted(por[s]), min(alvo[s], len(por[s])))
        return sorted(escolhidos)

    def gerar(self, ids, prop_sem_resposta=0.05):
        pool = [(i, r["Razao_Social"].strip()) for i, rs in self.csv["participacao_sociedade"].items()
                for r in rs if r["Razao_Social"].strip()]
        itens = []
        for idd in ids:
            for f in (self.auditor, self.capital, self.empregados, self.acionistas,
                      self.comites, self.remuneracao, self.participacao):
                itens += f(idd)
        n_sem = round(len(itens) * prop_sem_resposta / (1 - prop_sem_resposta))
        for idd in self.rng.sample(ids, min(n_sem, len(ids))):
            itens += self.sem_resposta(idd, pool)
        return itens


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ano", type=int)
    ap.add_argument("saida")
    ap.add_argument("--amostra", type=int, help="nº de companhias (estratificado por macrossetor)")
    ap.add_argument("--sem-financeiras", action="store_true")
    ap.add_argument("--ids-saida", help="grava os ID_Documento usados (para reconstituir.py --ids)")
    ap.add_argument("--semente", type=int, default=config.SEMENTE)
    a = ap.parse_args()

    g = Gerador(a.ano, a.semente)
    ids = g.elegiveis()
    print(f"{len(g.docs)} ZIPs pareáveis; {len(ids)} elegíveis (>= 4 tabelas estruturadas)")
    if a.amostra:
        ids = g.amostrar(ids, a.amostra, a.sem_financeiras)
    itens = g.gerar(ids)
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    with open(a.saida, "w", encoding="utf-8") as f:
        for it in itens:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    if a.ids_saida:
        Path(a.ids_saida).write_text("\n".join(ids) + "\n")
    print(f"{len(ids)} companhias, {len(itens)} perguntas -> {a.saida}")
    for t, n in Counter(i["tipo"] for i in itens).most_common():
        print(f"  {t:20s} {n}")
    print("  setores:", dict(Counter(g.setor[i] for i in ids)))
    if g.inconsistentes:
        print("  documentos sem perguntas de um tipo por inconsistência interna:", dict(g.inconsistentes))


if __name__ == "__main__":
    main()
