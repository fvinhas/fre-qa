"""Recuperação densa (embeddings via Ollama) e híbrida (BM25 + denso por RRF), por documento.

Os embeddings dos fragmentos ficam em cache em disco (dados/embeddings/<modelo>/<fragmentação>/<id>.npy),
validados pelo hash do texto dos fragmentos: mudou a fragmentação ou o texto, recalcula.

Prefixos de consulta seguem a recomendação de cada modelo:
  * bge-m3: sem prefixo;
  * qwen3-embedding: instrução em inglês antes da consulta (como no cartão do modelo); os documentos vão sem.
"""
import hashlib
import json
import re
import urllib.error
import urllib.request

import numpy as np

import config
from indexar import BM25

PREFIXO_CONSULTA = {
    "qwen3-embedding": ("Instruct: Given a question about a Brazilian listed company's annual regulatory "
                        "filing (Formulário de Referência), retrieve the passages that answer it\nQuery: "),
}
LOTE = 32
RRF_K = 60
_CONSULTAS = {}


def _prefixo(modelo):
    return next((p for m, p in PREFIXO_CONSULTA.items() if modelo.startswith(m)), "")


RE_PUA = re.compile("[\ue000-\uf8ff]")  # glifos de área privada (PDF com fonte sem mapa), lixo para o modelo
AJUSTADOS = []  # (modelo, caracteres originais, caracteres enviados): fragmentos que precisaram de ajuste


def _post(modelo, textos):
    corpo = {"model": modelo, "input": textos, "truncate": True, "keep_alive": "30m"}
    req = urllib.request.Request("http://localhost:11434/api/embed", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=900).read())["embeddings"]


def _um(modelo, texto):
    """Um fragmento que excedeu o contexto mesmo com truncate (o Ollama não trunca alguns modelos BERT):
    tira os glifos de área privada e, se ainda exceder, corta pela metade até caber. Registra o ajuste."""
    t = texto
    try:
        return _post(modelo, [t])[0]
    except urllib.error.HTTPError as e:
        if e.code != 413:
            raise
    t = RE_PUA.sub("", t)
    while True:
        try:
            v = _post(modelo, [t])[0]
            AJUSTADOS.append((modelo, len(texto), len(t)))
            return v
        except urllib.error.HTTPError as e:
            if e.code != 413 or len(t) < 200:
                raise
            t = t[:len(t) // 2]


def embutir(modelo, textos):
    """Lista de vetores normalizados (numpy float32)."""
    out = []
    for i in range(0, len(textos), LOTE):
        lote = textos[i:i + LOTE]
        try:
            out.extend(_post(modelo, lote))
        except urllib.error.HTTPError as e:
            if e.code != 413:  # "input length exceeds the context length": refaz um a um
                raise
            out.extend(_um(modelo, t) for t in lote)
    m = np.asarray(out, dtype=np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


def _caminho(modelo, fragmentacao, idd):
    pasta = config.DADOS / "embeddings" / re.sub(r"[^\w.-]", "_", modelo) / fragmentacao
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta / f"{idd}.npy", pasta / f"{idd}.hash"


class Denso:
    def __init__(self, modelo, fragmentos, fragmentacao, idd):
        self.modelo = modelo
        textos = [f["texto"] for f in fragmentos]
        h = hashlib.sha1("\x1e".join(textos).encode()).hexdigest()
        arq, arq_h = _caminho(modelo, fragmentacao, idd)
        if arq.exists() and arq_h.exists() and arq_h.read_text() == h:
            self.m = np.load(arq)
        else:
            self.m = embutir(modelo, textos)
            np.save(arq, self.m)
            arq_h.write_text(h)

    def pontuar(self, consulta):
        chave = (self.modelo, consulta)
        if chave not in _CONSULTAS:  # a mesma pergunta é usada pelo denso e pelo híbrido
            _CONSULTAS[chave] = embutir(self.modelo, [_prefixo(self.modelo) + consulta])[0]
        return self.m @ _CONSULTAS[chave]

    def buscar(self, consulta, k=10):
        s = self.pontuar(consulta)
        return [int(i) for i in np.argsort(-s)[:k]]


class Hibrido:
    """Reciprocal Rank Fusion de BM25 e denso: pontuação = soma de 1/(RRF_K + posição)."""

    def __init__(self, bm25, denso, profundidade=100):
        self.bm25, self.denso, self.prof = bm25, denso, profundidade

    def buscar(self, consulta, k=10):
        pont = {}
        for ranking in (self.bm25.buscar(consulta, self.prof), self.denso.buscar(consulta, self.prof)):
            for pos, i in enumerate(ranking):
                pont[i] = pont.get(i, 0.0) + 1.0 / (RRF_K + pos + 1)
        return sorted(pont, key=lambda i: -pont[i])[:k]


def recuperador(nome, fragmentos, fragmentacao, idd, bm25=None):
    """nome: 'bm25' | 'denso:<modelo>' | 'hibrido:<modelo>'"""
    tipo, _, modelo = nome.partition(":")
    bm25 = bm25 or BM25(fragmentos)
    if tipo == "bm25":
        return bm25
    d = Denso(modelo, fragmentos, fragmentacao, idd)
    return d if tipo == "denso" else Hibrido(bm25, d)
