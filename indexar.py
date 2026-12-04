"""Fragmentação e recuperação léxica (BM25) sobre um documento do FRE-QA (estratégia, seção 7).

A recuperação é POR DOCUMENTO: a pergunta fala de "a companhia", e o sistema sabe de qual formulário
se trata (cenário realista de RAG sobre um documento longo). O desafio é achar o trecho certo entre
dezenas de milhares de palavras do próprio formulário.

Duas fragmentações, com o mesmo tamanho-alvo para a comparação ser justa (RQ3, H2):
  * "janela": janela fixa de N palavras com sobreposição, ignorando a estrutura do formulário;
  * "secao":  nunca atravessa seções; seções longas são quebradas em pedaços de até N palavras
              nos limites de linha, e cada pedaço leva o cabeçalho "[seção título]".

Só biblioteca padrão + numpy.
"""
import math
import re
import unicodedata
from collections import Counter

TAMANHO = 300      # palavras por fragmento (alvo)
SOBREPOSICAO = 50  # palavras, só na janela fixa

STOP = set("""a o as os um uma uns umas de do da dos das em no na nos nas por pelo pela pelos pelas
para com sem sob sobre entre ate e ou que se ao aos à às é ser foi são qual quais quanto quantos
quanta quantas como onde quem cujo cuja este esta estes estas esse essa isso isto aquele aquela
seu sua seus suas lhe lhes companhia emissor informe""".split())


def tokens(texto):
    t = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    # números no formato brasileiro viram um token só, sem pontos de milhar: 450.000.000,00 -> 450000000,00
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", t)
    return [reduzir(w) for w in re.findall(r"[a-z0-9]+(?:,[0-9]+)?", t) if w not in STOP]


def reduzir(w):
    """Redução leve de plural do português (sem dicionário): "acionistas" -> "acionista",
    "fisicas" -> "fisica", "remuneracoes" -> "remuneracao". Números ficam como estão.
    Sem isso, "pessoa física" na pergunta não casa com "pessoas físicas" no texto."""
    if len(w) <= 4 or w[0].isdigit():
        return w
    for suf, rep in (("coes", "cao"), ("soes", "sao"), ("oes", "ao"), ("aes", "ao"), ("ais", "al"),
                     ("eis", "el"), ("ns", "m"), ("res", "r"), ("zes", "z"), ("s", "")):
        if w.endswith(suf):
            return w[: -len(suf)] + rep
    return w


# ------------------------------------------------------------- fragmentação ---

def _palavras_com_linhas(texto):
    """Palavras preservando quebras de linha (para cortar em limites de linha)."""
    linhas = [l.split() for l in texto.split("\n")]
    return [l for l in linhas if l]


def fragmentar_secao(secoes, tamanho=TAMANHO):
    """secoes: [(secao, titulo, texto)] em ordem. Retorna [{texto, secoes:{secao}}]."""
    out = []
    for sec, titulo, texto in secoes:
        cab = f"[{sec} {titulo}]".strip()
        atual, n = [], 0
        for linha in _palavras_com_linhas(texto):
            # linha muito longa (parágrafo de PDF): quebra em pedaços
            while len(linha) > tamanho:
                if atual:
                    out.append({"texto": cab + "\n" + "\n".join(atual), "secoes": {sec}})
                    atual, n = [], 0
                out.append({"texto": cab + "\n" + " ".join(linha[:tamanho]), "secoes": {sec}})
                linha = linha[tamanho:]
            if n + len(linha) > tamanho and atual:
                out.append({"texto": cab + "\n" + "\n".join(atual), "secoes": {sec}})
                atual, n = [], 0
            atual.append(" ".join(linha))
            n += len(linha)
        if atual:
            out.append({"texto": cab + "\n" + "\n".join(atual), "secoes": {sec}})
    return out


def fragmentar_janela(secoes, tamanho=TAMANHO, sobreposicao=SOBREPOSICAO):
    """Janela fixa sobre o documento inteiro (sem cabeçalhos de seção)."""
    palavras, sec_de = [], []
    for sec, _titulo, texto in secoes:
        for linha in _palavras_com_linhas(texto):
            palavras += linha
            sec_de += [sec] * len(linha)
            palavras.append("\n")
            sec_de.append(sec)
    out, passo = [], tamanho - sobreposicao
    for i in range(0, max(1, len(palavras) - sobreposicao), passo):
        bloco = palavras[i:i + tamanho + palavras[i:i + tamanho].count("\n")]
        texto = " ".join(bloco).replace(" \n ", "\n").strip()
        if texto:
            out.append({"texto": texto, "secoes": set(sec_de[i:i + len(bloco)])})
    return out


FRAGMENTADORES = {"secao": fragmentar_secao, "janela": fragmentar_janela}


# --------------------------------------------------------------------- BM25 ---

class BM25:
    def __init__(self, fragmentos, k1=1.5, b=0.75):
        self.docs = [Counter(tokens(f["texto"])) for f in fragmentos]
        self.len = [sum(d.values()) for d in self.docs]
        self.media = sum(self.len) / max(1, len(self.len))
        self.k1, self.b = k1, b
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def pontuar(self, consulta):
        q = tokens(consulta)
        out = []
        for d, ln in zip(self.docs, self.len):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.media))
            out.append(s)
        return out

    def buscar(self, consulta, k=10):
        s = self.pontuar(consulta)
        return sorted(range(len(s)), key=lambda i: -s[i])[:k]
