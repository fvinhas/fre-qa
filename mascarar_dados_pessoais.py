"""Mascaramento de dados pessoais no texto reconstituído para publicação.

Gera uma CÓPIA mascarada (`dados/publicacao/reconstituidos_2025_mascarado.jsonl`); o arquivo congelado
`dados/reconstituidos_2025.jsonl`, usado nos experimentos, não muda. Troca:
  * nomes das pessoas físicas que a própria companhia informou à CVM (mesma lista de `varrer_nomes_pessoas.py`:
    administradores, conselho fiscal, comitês, relações familiares e de subordinação, responsáveis, acionistas PF),
    na forma completa e na curta (primeiro + último sobrenome), sem distinguir maiúsculas nem acentos -> "[PESSOA]";
  * nomes depois de tratamento (Sr., Sra., Dr., Dra.) -> "[PESSOA]";
  * CPF no formato 000.000.000-00 ou "CPF" seguido de 11 dígitos -> "[CPF]";
  * data depois de "nascido(a) em" -> "[DATA]";
  * endereços de e-mail (podem trazer nome de pessoa, como nome.sobrenome@empresa) -> "[EMAIL]".
Versão 2 (30/11/2026), depois da auditoria manual de 200 trechos (14 com dado residual, sobretudo 13.1 e nomes fora
das listas da companhia):
  * item 13.1 (declarações assinadas, nenhuma pergunta usa) -> texto trocado por um aviso de omissão;
  * nomes fora das listas: léxico de prenomes e sobrenomes de TODAS as pessoas físicas dos dados estruturados da CVM
    (2023–2026, ~14 mil pessoas); prenome do léxico seguido de 1 a 5 sobrenomes -> "[PESSOA]", com exclusões de lugares,
    logradouros, usinas e nomes de companhias; prenome sozinho de uma pessoa já mascarada no mesmo documento -> "[PESSOA]";
  * "família(s) X, Y e Z" -> "[FAMÍLIA]"; "sob responsabilidade de <nome> <matrícula>" -> "[PESSOA]";
  * RG/identidade com número -> "[RG]"; CPF fora do formato padrão perto da palavra CPF -> "[CPF]"; UUID -> "[ID]";
  * correção: depois de Sr./Dr., o conectivo "de" não casa mais com o começo de uma palavra ("declarou").
Relatório só com contagens em `resultados/privacidade/mascaramento.md`. Backup da v1 em `dados/privacidade/`.

    python3 mascarar_dados_pessoais.py
"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import config
from varrer_nomes_pessoas import CONECTIVOS, EMPRESA, FONTES, SUFIXOS, curto, ler_nomes, norm

ENTRADA = Path("dados/reconstituidos_2025.jsonl")
SAIDA = Path("dados/publicacao/reconstituidos_2025_mascarado.jsonl")
RELATORIO = Path("resultados/privacidade/mascaramento.md")
ACENTOS = {"a": "aáàâãä", "e": "eéèêë", "i": "iíìîï", "o": "oóòôõö", "u": "uúùûü", "c": "cç", "n": "nñ"}
RE_CPF = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b|(?<=CPF)(\s*(?:n[º°o.]*\s*)?:?\s*)\d{11}\b", re.I)
MAI = r"[A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ][a-záàâãéêíóôõúüç]+"
RE_TRAT = re.compile(r"\b(Sr|Sra|Srta|Dr|Dra)\.?\s+(" + MAI + r"(?:(?:\s+(?:de|da|do|dos|das|e))?\s+" + MAI + r"){0,5}"
                     + r"(?<=[a-záàâãéêíóôõúüç]))")
RE_EMAIL = re.compile(r"[\w.\-+*\ufb00-\ufb06]+@\.?[\w\-]+(?:\.[\w\-]+)+")
RE_NASC = re.compile(r"(nascid[oa]s?\s+(?:em|no dia)\s+)(\d{1,2}[^\n,;]{0,25}?\d{4})", re.I)


def padrao(nome_norm):
    partes = []
    for tok in nome_norm.split():
        partes.append("".join(f"[{ACENTOS[c]}]" if c in ACENTOS else re.escape(c) for c in tok))
    return r"(?<![^\W_])" + r"[\W_]+".join(partes) + r"(?![^\W_])"  # "_" conta como separador (nomes de arquivo)


PJ_EXTRA = {"corporation", "corp", "limited", "ltd", "inc", "llc", "co", "sarl", "srl", "lp", "llp", "pte", "kk", "kaisha",
            "kabushiki", "steel", "company", "partners", "fund", "ag", "nv", "bv", "plc", "spa", "sas", "gmbh"}


def eh_pj(nome_norm):
    """Nome de pessoa jurídica que escapou do filtro EMPRESA (ex.: "Nippon Steel Corporation" como pessoa relacionada)."""
    return any(w in PJ_EXTRA for w in nome_norm.split())


def montar_regex():
    """Regex por documento com as formas completa e curta dos nomes informados pela companhia."""
    regex_doc = {}
    for d, ns in ler_nomes().items():
        ns = [n for n in ns if not eh_pj(n)]
        formas = set(ns)
        formas |= {c for c in (curto(n) for n in ns) if c}
        formas = sorted(formas, key=len, reverse=True)
        regex_doc[d] = re.compile("|".join(padrao(f) for f in formas), re.I) if formas else None
    return regex_doc


def mascarar(t, rx, cont, secao=None, por_item=None):
    t, k = RE_EMAIL.subn("[EMAIL]", t)  # antes dos nomes, para não sobrar "[PESSOA]@dominio"
    cont["e-mail"] += k
    if rx:
        t, k = rx.subn("[PESSOA]", t)
        cont["nome da lista"] += k
        if por_item is not None:
            por_item[secao] += k
    t, k = RE_TRAT.subn(lambda m: m.group(1) + ". [PESSOA]", t)
    cont["nome após tratamento"] += k
    t, k = RE_CPF.subn(lambda m: (m.group(1) or "") + "[CPF]" if m.group(1) is not None else "[CPF]", t)
    cont["CPF"] += k
    t, k = RE_NASC.subn(lambda m: m.group(1) + "[DATA]", t)
    cont["data de nascimento"] += k
    return t


# ---------------------------------------------------------------- versão 2 (30/11/2026)
AVISO_131 = "[Item 13.1 omitido na versão publicada: declarações assinadas com dados pessoais dos signatários.]"
U, L = "A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ", "a-záàâãéêíóôõúüç"
RE_TOK = re.compile(rf"[{U}](?:[{L}]+|[{U}]+)(?:['’][{U}{L}]+)?|[{U}]\.(?![ \t]?[A-Z]\.|/)")
RE_INICIO = re.compile(rf"(?<![\w\[\]@.])[{U}](?:[{L}]+|[{U}]+)\b")
RE_SEP = re.compile(r"[ \t]+(?:(de|da|do|dos|das|di|del|e|DE|DA|DO|DOS|DAS|E)[ \t]+)?")
PREF = re.compile(r"(?i)\b(?:são|sao|santo|santa|rio|porto|vila|jardim|rua|r\.|av\.|avenida|praça|alameda|rodovia|estrada|"
                  r"travessa|largo|fundação|instituto|usina|uhe|pch|ute|hidrelétrica|aproveitamento|hidroenergético|"
                  r"embarcação|navio|rebocador|hospital|colégio|escola|parque|ponte|engenheiro|eng\.|presidente|"
                  r"governador|senador|deputado|prefeito|barão|visconde|conde|marquês|dom|padre|frei|professor|prof\.|"
                  r"marechal|general|coronel|almirante|brigadeiro|desembargador|aeroporto|estádio|edifício|ed\.|"
                  r"shopping|condomínio|loteamento|residencial|bairro|distrito|município|municipio|cidade|teatro|museu|"
                  r"complexo|fazenda|sítio|centro|unidade|autopista|concessionária|lps|fábrica|planta|loja|marca|marcas|empreendimento|projeto|"
                  r"campo|bloco|poço|terminal|mina|subestação|linha|fundo|programa|prêmio|selo|monte|buenos|san|bom|boa|nova|novo|ilha|serra|lagoa|baía|cabo|foz|barra|ribeirão|arroio|uhes|comarca|vara|grupo|bônus|plano|rodovias?|br|sp|museu|memorial|praia|ministros?|min\.|desa?\.|relator|relatora|desembargadora)\s+(?:(?:d[eao]s?|del|of)\s+)?$")
SUFX_RX = re.compile(r"^[ \t]*(?:S\.?/?A\b|&|-[ \t]+(?:em|EM)\b)")
EMP_EXTRA = re.compile(r"\b(?:ltda|consultoria|imoveis|transmissora|distribuidora|geracao|concessionaria|rodovias?|"
                       r"autopista|spe|incorporacoes|incorporadora|empreendimentos|construtora|construcoes|agropecuaria|"
                       r"advogados|associados|auditores|consultores|sociedade|shopping|imobiliaria|comercial|"
                       r"agricola|mineracao|logistica|transportes|telecom|saneamento|seguros|seguradora|corretora|"
                       r"securitizadora|emp|imob|hidreletrica|eolica|solar|termeletrica|usina|parque|lojas?|marca|energias|renovaveis|"
                       r"eolicas|ventos|geradora|transmissao|holding|investimentos|participacoes)\b")


class _Sufx:
    """Depois do nome vem palavra de empresa (S.A., Ltda, Energia, Consultoria...): é razão social, não pessoa."""
    @staticmethod
    def match(trecho):
        if SUFX_RX.match(trecho):
            return True
        prox = " ".join(norm(trecho).split()[:1])  # só a palavra seguinte ("Souza Energia"), não "como marca"
        return bool(prox and (EMPRESA.search(prox) or EMP_EXTRA.search(prox)))


SUFX = _Sufx()
PARA = {"advogados", "associados", "consultoria", "farms", "poultry", "ambiental", "mining", "corp", "polo", "reus", "res", "reu", "re", "autor", "autora", "autores", "tel", "relacao", "outros", "outras", "emp",
        "em", "cpf", "cnpj", "rg", "oab", "ltda", "sa", "me", "epp", "brasileiro", "brasileira", "diretor", "diretora",
        "conselheiro", "conselheira", "presidente", "membro", "suplente", "titular", "efetivo", "independente",
        "interveniente", "requerente", "requerido", "requerida", "reclamante", "reclamada", "exequente", "executado",
        "impetrante", "apelante", "apelado", "agravante", "agravado", "embargante", "embargado", "terceiro", "advogado"}
LUGARES = {"joao pessoa", "francisco beltrao", "pedro de toledo", "miguel burnier", "paulo afonso", "bento goncalves",
           "getulio vargas", "teofilo otoni", "pedro leopoldo", "jose bonifacio", "afonso pena", "candido mota",
           "joao monlevade", "antonio prado", "marechal deodoro", "duque de caxias", "rui barbosa", "barbosa ferraz",
           "luis eduardo magalhaes", "carlos barbosa", "rolim de moura", "julio de castilhos", "alvaro de carvalho",
           "henry borden", "fernando de noronha", "maria filo", "venancio aires", "sebastiao do paraiso",
           "manoel ribas", "nilo pecanha", "rubens paiva", "celso ramos", "anita garibaldi", "edgard souza",
           "francisco morato", "rafael jambeiro", "jorge lins", "lucio meira", "jeronimo martins", "jesus da lapa",
           "monte carlo", "carlos chagas", "raul soares", "tomas gonzaga", "alfredo chaves", "eugenio de castro",
           "presidente prudente", "marechal candido rondon", "abelardo luz", "antonio carlos", "sao jose"}
RE_RG = re.compile(r"(?i)\b((?:c[ée]dula|carteira|documento)\s+de\s+identidade|identidade|R\.?G\.?)"
                   r"(\s*(?:\(?R\.?G\.?\)?)?\s*(?:n[º°o.]*|sob\s+o\s+n[º°o.]*|de\s+n[º°o.]*)?\s*:?\s*)"
                   r"((?:[A-Z]{2}[\s-]?)?\d[\d.\-]{3,14}[\dxX])\b")
RE_CPF_IRR = re.compile(r"(?i)(CPF[^\d\[]{0,60}?)(\d[\d.\- ]{9,17}\d)")
RE_UUID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
RE_FAMILIA = re.compile(rf"(?<![\w])((?i:fam[íi]lias?)[ \t]+)([{U}][{L}]+(?:(?:[ \t]*,[ \t]*|[ \t]+e[ \t]+|[ \t]+(?:d[eao]s?[ \t]+)?)[{U}][{L}]+)*)")
RE_RESP = re.compile(rf"((?i:sob\s+(?:a\s+)?responsabilidade\s+de|(?:criado|assinado|enviado|visualizado|rubricado)\s+por)\s+)([{U}][{U}{L}]+(?:[ \t]+(?:d[aeo]s?|DE|DA|DO|DOS|DAS|"
                     rf"[{U}][{U}{L}]+)){{1,6}})(?:[ \t]+[A-Z]?\d{{4,}})?")


RE_PALAVRA = re.compile(r"[^\W\d_]+")
RE_PARTES = re.compile(r"(?i)\b(?:partes\s+(?:do|no)\s+processo\s*:?|(?:polo\s+(?:ativo|passivo)|autora?(?:es)?|r[ée]us?|"
                       r"r[ée]s|r[ée]|requerentes?|requeridos?|requeridas?|reclamantes?|exequentes?|executados?|"
                       r"impetrantes?|apelantes?|apelados?|agravantes?|agravados?)\s*:)\s*")
RE_FIM_PARTES = re.compile(r"(?i)\n|valores|valor\s|principais\s+fatos|\b[a-h]\)\s|\b[a-h]\.\s|polo\s|r[ée]us?:|autora?:|"
                           r"chance\s+de\s+perda|data\s+de\s+instaura")


def indice_nomes(pessoas, minusc, freq, tok_cia):
    """Índice dos nomes completos de todas as pessoas físicas da CVM: primeira palavra -> tuplas de palavras.
    Descarta "nomes" com palavra comum que quase não aparece em nomes (ex.: "Ações em Tesouraria" marcado como PF)."""
    ind = defaultdict(set)
    for n in pessoas:
        t = tuple(n.split())
        if len(t) < 2 or len(n) < 8 or eh_pj(n):
            continue
        if any(w not in CONECTIVOS and ((minusc[w] >= 20 and freq[w] < 5) or (w in tok_cia and freq[w] < 3)) for w in t):
            continue
        ind[t[0]].add(t)
    return {k: sorted(v, key=len, reverse=True) for k, v in ind.items()}


def nomes_cvm(t, lex):
    """Spans de nomes completos de pessoas físicas informadas à CVM por QUALQUER companhia (2023–2026)."""
    toks = [(m.start(), m.end(), norm(m.group(0))) for m in RE_PALAVRA.finditer(t)]
    spans, i = [], 0
    while i < len(toks):
        a, b, w = toks[i]
        cands = lex["indice"].get(w) if t[a].isupper() else None
        achou = None
        for c in cands or ():
            if i + len(c) <= len(toks) and tuple(x[2] for x in toks[i:i + len(c)]) == c:
                fim = toks[i + len(c) - 1][1]
                if "\n" not in t[a:fim]:
                    achou = (a, fim, len(c))
                    break
        if achou and (SUFX.match(t[achou[1]:achou[1] + 30]) or PREF.search(t[max(0, a - 40):a])):
            i += achou[2]
            continue
        if achou:
            spans.append(achou[:2])
            i += achou[2]
        else:
            i += 1
    return spans


def nomes_partes(t, lex):
    """Partes de processo (4.4, 4.7...): pedaços com 2 a 6 palavras capitalizadas que parecem nome de pessoa."""
    spans = []
    for m in RE_PARTES.finditer(t):
        ini = m.end()
        f = RE_FIM_PARTES.search(t, ini, ini + 400)
        fim = f.start() if f else min(len(t), ini + 400)
        for pm in re.finditer(rf"[{U}][{L}]+(?:[ \t]+(?:(?:de|da|do|dos|das)[ \t]+)?[{U}][{L}]+){{1,5}}", t[ini:fim]):
            nome = pm.group(0)
            palavras = [norm(w) for w in nome.split() if w not in CONECTIVOS]
            if palavras[0] in ("sao", "santo", "santa", "nova", "novo", "porto", "rio", "vila", "campo", "boa", "bom"):
                continue
            if (any(EMPRESA.search(w) or w in PARA or (lex["minusc"][w] > 0 and w not in lex["sob"] and w not in lex["prim_todos"])
                    for w in palavras) or (" " + norm(nome) + " ") in lex["cias"]
                    or SUFX.match(t[ini + pm.end():ini + pm.end() + 30])):
                continue
            spans.append((ini + pm.start(), ini + pm.end()))
    return spans


def montar_lexico():
    """Prenomes e sobrenomes de todas as pessoas físicas dos dados estruturados (2023–2026) e vocabulário minúsculo."""
    pessoas, outros = set(), set()
    for ano in (2023, 2024, 2025, 2026):
        for arq, cols in FONTES.items():
            caminho = config.csv_estruturado(arq, ano)
            if not caminho.exists():
                continue
            with open(caminho, encoding="latin-1", newline="") as fh:
                for r in csv.DictReader(fh, delimiter=";"):
                    for col, tipo in cols:
                        if tipo and (r.get(tipo) or "").strip().upper() not in ("PF", "F", "PESSOA FÍSICA", "PESSOA FISICA"):
                            continue
                        n = norm(r.get(col, ""))
                        if len(n.split()) >= 2 and not EMPRESA.search(n):
                            limpo = arq != "posicao_acionaria" and col != "Nome_Pessoa_Relacionada"
                            (pessoas if limpo else outros).add(n)
    # acionistas PF e "pessoas relacionadas" trazem pessoas jurídicas ("Energisa Acre", "Ações em Tesouraria"):
    # só entram se o prenome e todas as palavras aparecem nos nomes de administradores, comitês e responsáveis
    vocab = {w for n in pessoas for w in n.split()}
    prenomes = {n.split()[0] for n in pessoas}
    pessoas |= {n for n in outros if n.split()[0] in prenomes and all(w in vocab for w in n.split())}
    prim, sob = Counter(), Counter()
    for n in pessoas:
        t = n.split()
        prim[t[0]] += 1
        sob.update(w for w in t[1:] if w not in CONECTIVOS)
    minusc = Counter()  # quantas vezes a palavra aparece em minúscula no corpus (palavra comum, não nome)
    sozinho = defaultdict(set)  # palavra capitalizada sem nome ao lado -> documentos (cidade, país, marca...)
    rx_soz = re.compile(rf"(?<![\w\[])([{U}][{L}]{{3,}})\b(?![ \t]+(?:(?:de|da|do|dos|das|e)[ \t]+)?[{U}])")
    with open(ENTRADA, encoding="utf-8") as fh:
        for l in fh:
            r = json.loads(l)
            if r["secao"] == "13.1":
                continue
            texto = r.get("texto") or ""
            minusc.update(norm(w) for w in re.findall(rf"\b[{L}]{{2,}}\b", texto))
            for w in set(rx_soz.findall(texto)):
                sozinho[norm(w)].add(r["id_documento"])
    cias, prim_cia = set(), Counter()
    with open(config.CADASTRO, encoding="latin-1", newline="") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            for k in ("DENOM_SOCIAL", "DENOM_COMERC"):
                n = norm(r.get(k) or "")
                if n:
                    cias.add(" " + n + " ")
                    prim_cia[n.split()[0]] += 1
    primeiros = {w for w, c in prim.items() if c >= 2 and len(w) >= 3 and minusc[w] < 50
                 and not (prim_cia[w] and c < 10)}
    tok_cia = {w for c in cias for w in c.split()}
    return {"prim": primeiros, "prim_todos": set(prim), "sob": set(sob), "minusc": minusc, "cias": " ".join(cias),
            "tok_cia": tok_cia, "sozinho_df": Counter({w: len(d) for w, d in sozinho.items()}),
            "pessoas": len(pessoas), "indice": indice_nomes(pessoas, minusc, prim + sob, tok_cia)}


def _aceita(tok, caixa_alta, lex):
    if re.fullmatch(r"[A-Z]\.", tok):
        return True
    if caixa_alta != tok.isupper():
        return False
    n = norm(tok)
    if not n or n in PARA or EMPRESA.search(n):
        return False
    return n in lex["sob"] or n in lex["prim"] or lex["minusc"][n] == 0


def estender(t, ini, fim, caixa_alta, lex, maximo=5):
    """Estende o nome para a direita com até `maximo` sobrenomes (conectivos e iniciais permitidos)."""
    i, k = fim, 0
    while k < maximo:
        sep = RE_SEP.match(t, i)
        if not sep:
            break
        tm = RE_TOK.match(t, sep.end())
        if not tm or not _aceita(tm.group(0), caixa_alta, lex):
            break
        i = fim = tm.end()
        k += 1
    return fim


def recuar(t, ini, caixa_alta, lex):
    """Inclui até dois prenomes imediatamente à esquerda (ex.: 'Marcos Augusto de Sousa', com 'Marcos' fora do léxico)."""
    for _ in range(2):
        m = re.search(rf"([{U}](?:[{L}]+|[{U}]+))[ \t]+$", t[max(0, ini - 40):ini])
        if not m or norm(m.group(1)) not in lex["prim_todos"] or (m.group(1).isupper() != caixa_alta):
            break
        novo = ini - (len(t[max(0, ini - 40):ini]) - m.start(1))
        if PREF.search(t[max(0, novo - 40):novo]):
            break
        ini = novo
    return ini


def excluido(t, ini, fim, lex):
    nn = norm(t[ini:fim])
    return (nn in LUGARES or PREF.search(t[max(0, ini - 40):ini]) or SUFX.match(t[fim:fim + 30])
            or (" " + nn + " ") in lex["cias"])


def nomes_lexico(t, lex):
    """Spans (ini, fim) de prenome do léxico + 1 a 5 sobrenomes, com as exclusões."""
    spans, pos = [], 0
    for m in RE_INICIO.finditer(t):
        if m.start() < pos or norm(m.group(0)) not in lex["prim"]:
            continue
        caixa_alta = m.group(0).isupper() and len(m.group(0)) > 1
        fim = estender(t, m.start(), m.end(), caixa_alta, lex)
        toks = [w for w in RE_TOK.findall(t[m.end():fim]) if not w.endswith(".")]
        if not toks:
            continue
        pos = fim  # mesmo excluído, as palavras de dentro não recomeçam outro nome
        if excluido(t, m.start(), fim, lex):
            continue
        ini = recuar(t, m.start(), caixa_alta, lex)
        if spans and ini < spans[-1][1]:
            ini = spans[-1][1]
        spans.append((ini, fim))
    return spans


def substituir(t, spans, marca="[PESSOA]"):
    for a, b in reversed(spans):
        t = t[:a] + marca + t[b:]
    return t


def mascarar_v2(t, cont, lex, primeiros_doc):
    """Passos novos da versão 2, depois dos da versão 1. Devolve o texto e acrescenta prenomes achados."""
    t, k = RE_UUID.subn(lambda m: m.group(0) if (t[max(0, m.start() - 2):m.start()].strip()[-1:] in ("/", "=", "@", "-")
                                                or t[m.end():m.end() + 1] in ("/", "?", "&")) else "[ID]", t)
    k = t.count("[ID]")
    cont["identificador (UUID)"] += k
    t, k = RE_RESP.subn(lambda m: m.group(1) + "[PESSOA]", t)
    cont["nome em 'sob responsabilidade de'"] += k
    t, k = RE_FAMILIA.subn(lambda m: m.group(1) + re.sub(rf"[{U}][{L}]+", lambda w: "[FAMÍLIA]" if sobrenome_ok(w.group(0), lex)
                                                         else w.group(0), m.group(2)), t)
    cont["sobrenome de família"] += k
    spans = nomes_cvm(t, lex)
    for a, b in spans:
        primeiros_doc.add(norm(RE_PALAVRA.search(t, a).group(0)))
    t = substituir(t, spans)
    cont["nome de pessoa da CVM (qualquer companhia)"] += len(spans)
    spans = nomes_partes(t, lex)
    t = substituir(t, spans)
    cont["nome em partes de processo"] += len(spans)
    spans = nomes_lexico(t, lex)
    for a, b in spans:
        primeiros_doc.add(norm(RE_PALAVRA.search(t, a).group(0)))
    t = substituir(t, spans)
    cont["nome fora das listas (léxico)"] += len(spans)
    t, k = RE_RG.subn(lambda m: m.group(1) + m.group(2) + "[RG]", t)
    cont["RG / identidade"] += k

    def cpf(m):
        dig = re.sub(r"\D", "", m.group(2))
        return m.group(1) + "[CPF]" if 11 <= len(dig) <= 12 else m.group(0)
    t2 = RE_CPF_IRR.sub(cpf, t)
    cont["CPF fora do formato"] += t2.count("[CPF]") - t.count("[CPF]")
    return t2


def prenomes_sozinhos(t, primeiros, lex, cont):
    """Prenome de pessoa já mascarada no mesmo documento, sozinho ou com sobrenomes que o léxico não pegou.
    Fica de fora o prenome que também é palavra de nome de companhia ou que aparece sozinho em muitos documentos
    (cidades, países, marcas: Salvador, Israel...)."""
    alvo = {p for p in primeiros if len(p) >= 4 and lex["minusc"][p] < 50 and p not in lex["tok_cia"]
            and lex["sozinho_df"][p] <= 20}
    if not alvo:
        return t
    spans, pos = [], 0
    for m in RE_INICIO.finditer(t):
        if m.start() < pos or norm(m.group(0)) not in alvo or m.group(0).isupper():
            continue
        fim = estender(t, m.start(), m.end(), False, lex)
        pos = fim
        if excluido(t, m.start(), fim, lex):
            continue
        spans.append((m.start(), fim))
    cont["prenome sozinho (pessoa já mascarada)"] += len(spans)
    return substituir(t, spans)

def sobrenome_ok(w, lex):
    """Palavra depois de "família" que é mesmo sobrenome: rara em minúscula (ou sobrenome da CVM), não de empresa."""
    n = norm(w)
    return (len(n) >= 4 and (lex["minusc"][n] < 5 or n in lex["sob"]) and n not in PARA and n not in PJ_EXTRA
            and not EMPRESA.search(n) and not EMP_EXTRA.search(n) and n not in ("familia", "familias"))


def sobrenomes_familia(t, familias, lex, cont):
    """Sobrenome que o próprio documento apresenta como família ("famílias Seabra, Leal...") reaparece sozinho
    ("Bloco Pinotti") -> "[FAMÍLIA]"."""
    alvo = {f for f in familias if sobrenome_ok(f, lex) and f not in lex["tok_cia"]}
    if not alvo:
        return t
    spans = [(m.start(), m.end()) for m in RE_INICIO.finditer(t)
             if norm(m.group(0)) in alvo and not m.group(0).isupper() and not SUFX.match(t[m.end():m.end() + 30])]
    cont["sobrenome de família (reaparece no documento)"] += len(spans)
    return substituir(t, spans, "[FAMÍLIA]")


RE_CAP = re.compile(rf"(?<![\w\[])[{U}][{L}]{{2,}}(?![\w])")
RE_LIGA = re.compile(r"[ \t]+(?:(?:de|da|do|dos|das)[ \t]+)?")


def organograma(t, lex, cont):
    """Item 6.5 (organogramas): sequência de 2 a 7 palavras capitalizadas, todas com cara de nome (sobrenome ou prenome de
    pessoa da CVM, ou palavra que nunca aparece em minúscula e não é de empresa), com ao menos um sobrenome da CVM
    ("Voigt Silva Werminghaus", "Eggon Silva") -> "[PESSOA]"."""
    def ok(w):
        w = norm(w)
        return not (EMPRESA.search(w) or EMP_EXTRA.search(w) or w in PARA or w in PJ_EXTRA
                    or (lex["minusc"][w] > 0 and w not in lex["sob"] and w not in lex["prim_todos"])
                    or (w in lex["tok_cia"] and w not in lex["sob"]))
    spans, pos = [], 0
    for m in RE_CAP.finditer(t):
        if m.start() < pos or not ok(m.group(0)):
            continue
        toks, fim = [m.group(0)], m.end()
        while len(toks) < 7:
            lg = RE_LIGA.match(t, fim)
            nx = RE_CAP.match(t, lg.end()) if lg else None
            if not nx or not ok(nx.group(0)):
                break
            toks.append(nx.group(0))
            fim = nx.end()
        if (len(toks) < 2 or not any(norm(w) in lex["sob"] for w in toks) or excluido(t, m.start(), fim, lex)
                or norm(toks[0]) in ("santo", "santa", "sao", "nossa", "bom", "boa")):
            continue
        spans.append((m.start(), fim))
        pos = fim
    cont["nome em organograma (6.5)"] += len(spans)
    return substituir(t, spans)


def main():
    regex_doc = montar_regex()
    lex = montar_lexico()
    nomes_doc = ler_nomes()
    cont, por_item = Counter(), Counter()
    SAIDA.parent.mkdir(parents=True, exist_ok=True)

    def processar(grupo, fs):
        d = grupo[0]["id_documento"]
        primeiros = {n.split()[0] for n in nomes_doc.get(d, {})}
        # sobrenome que reaparece: de uma lista "famílias X, Y e Z" (2 nomes ou mais) ou sobrenome de pessoa da CVM
        familias = set()
        for s in grupo:
            if s["secao"] == "13.1":
                continue
            for m in RE_FAMILIA.finditer(s.get("texto") or ""):
                ws = [norm(w) for w in re.findall(rf"[{U}][{L}]+", m.group(2))]
                familias |= set(ws) if len(ws) >= 2 and m.group(1).lower().startswith(("famílias", "familias")) \
                    else {w for w in ws if w in lex["sob"]}
        for s in grupo:
            if s["secao"] == "13.1":
                s["texto"] = AVISO_131
                cont["item 13.1 omitido (registros)"] += 1
                continue
            t = mascarar(s.get("texto") or "", regex_doc.get(d), cont, s["secao"], por_item)
            primeiros |= {norm(m.group(2).split()[0]) for m in RE_TRAT.finditer(s.get("texto") or "")}
            s["texto"] = mascarar_v2(t, cont, lex, primeiros)
        for s in grupo:  # segunda passada: prenome sozinho, com os prenomes do documento inteiro
            if s["secao"] != "13.1":
                s["texto"] = prenomes_sozinhos(s["texto"], primeiros, lex, cont)
                s["texto"] = sobrenomes_familia(s["texto"], familias, lex, cont)
                # organograma() fica fora: na amostra, mascarou lugares e SPEs ("Hong Kong", "Melnick Leo") demais
            fs.write(json.dumps(s, ensure_ascii=False) + "\n")

    vistos = set()
    with open(ENTRADA, encoding="utf-8") as fe, open(SAIDA, "w", encoding="utf-8") as fs:
        grupo = []
        for l in fe:
            s = json.loads(l)
            if grupo and s["id_documento"] != grupo[0]["id_documento"]:
                assert grupo[0]["id_documento"] not in vistos, "documento fora de ordem"
                vistos.add(grupo[0]["id_documento"])
                processar(grupo, fs)
                grupo = []
            grupo.append(s)
        if grupo:
            processar(grupo, fs)
    rel = ["# Mascaramento de dados pessoais (cópia para publicação; só contagens)\n",
           f"Entrada: `{ENTRADA}` (congelado, sem alteração). Saída: `{SAIDA}` (local, para o pacote de publicação). "
           f"Versão 2: léxico de {lex['pessoas']} pessoas físicas da CVM (2023–2026), {len(lex['prim'])} prenomes.\n",
           "| Substituição | Quantidade |", "|---|---|"] + [f"| {k} | {v} |" for k, v in cont.items()]
    rel += ["\n## Itens com mais nomes mascarados\n", "| Item | Nomes |", "|---|---|"]
    rel += [f"| {i} | {n} |" for i, n in por_item.most_common(15)]
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel[:8]))


if __name__ == "__main__":
    main()
