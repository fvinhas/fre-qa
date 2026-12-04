"""Roda a matriz modelo × condição de recuperação sobre perguntas do FRE-QA (estratégia, seção 7).

Condições:
  sem_recuperacao  só a pergunta (mede contaminação: o modelo "sabe" a resposta sem o documento?)
  bm25_secao       5 fragmentos do BM25, fragmentação por seção (com cabeçalho "[seção título]")
  bm25_janela      5 fragmentos do BM25, janela fixa (sem cabeçalho de seção: baseline ingênuo)
  ideal            a seção certa inteira (até MAX_PALAVRAS_IDEAL palavras)

Cada chamada é gravada em disco assim que termina (resultados/execucoes/<modelo>/<condicao>.jsonl), com
resposta, tokens e tempos. Rodar de novo retoma de onde parou e nunca paga duas vezes a mesma chamada.

Backends:
  ollama:<tag>     modelo local via Ollama (temperatura 0, semente fixa, raciocínio desligado)
  (APIs comerciais: a implementar depois da decisão do autor sobre modelos e chaves pessoais)

Uso:
    python rodar.py PERGUNTAS.jsonl DOCUMENTOS.jsonl --modelo ollama:qwen3.5:9b \
        [--condicoes bm25_secao,ideal] [--limite N] [--saida resultados/execucoes]
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import config
from avaliar_recuperacao import carregar_secoes
from indexar import BM25, FRAGMENTADORES

PROMPT_PADRAO = "resposta_v2"  # v2 (12/11/2026): regra de mundo fechado para perguntas de existência
PROMPT_VERSAO = SISTEMA = None


def usar_prompt(versao):
    """Define a versão do prompt de sistema (prompts/<versao>.md) usada nesta execução."""
    global PROMPT_VERSAO, SISTEMA
    PROMPT_VERSAO = versao
    SISTEMA = (config.RAIZ / "prompts" / f"{versao}.md").read_text(encoding="utf-8")


usar_prompt(PROMPT_PADRAO)
K = 5
MAX_PALAVRAS_IDEAL = 4000
CONDICOES = ("sem_recuperacao", "bm25_janela", "bm25_secao", "automatica", "ideal")  # plano_analise.md, seção 3
ESQUEMA = {"type": "object", "properties": {"resposta": {"type": "string"}, "secao": {"type": "string"}},
           "required": ["resposta", "secao"]}


# ---------------------------------------------------------------- contexto ---

class Contextos:
    """Fragmentos e índices por documento, construídos uma vez e reaproveitados.

    Condições aceitas:
      sem_recuperacao | ideal
      bm25_secao | bm25_janela                 (atalhos de bm25@secao@k5 e bm25@janela@k5)
      <recuperador>@<fragmentacao>@k<N>        ex.: hibrido:bge-m3@secao@k5 (testes no desenvolvimento)
      automatica                               configuração congelada em perguntas/condicao_automatica.json
    """

    def __init__(self, docs):
        self.docs = docs
        self.frags = {}
        self.recs = {}

    @staticmethod
    def resolver(condicao):
        if condicao in ("bm25_secao", "bm25_janela"):
            return "bm25", condicao.split("_", 1)[1], K
        if condicao == "automatica":
            arq = config.RAIZ / "perguntas" / "condicao_automatica.json"
            if not arq.exists():
                raise SystemExit("condição 'automatica' ainda não foi congelada (perguntas/condicao_automatica.json)")
            c = json.loads(arq.read_text(encoding="utf-8"))
            return c["recuperador"], c["fragmentacao"], int(c["k"])
        rec, frag, k = condicao.split("@")
        return rec, frag, int(k.lstrip("k"))

    def _recuperador(self, idd, rec, frag):
        if (idd, frag) not in self.frags:
            fr = FRAGMENTADORES[frag](self.docs[idd])
            self.frags[(idd, frag)] = (fr, BM25(fr))
        fr, bm = self.frags[(idd, frag)]
        if (idd, frag, rec) not in self.recs:
            from denso import recuperador  # só carrega numpy/Ollama quando há recuperação densa
            self.recs[(idd, frag, rec)] = recuperador(rec, fr, frag, idd, bm25=bm)
        return fr, self.recs[(idd, frag, rec)]

    def montar(self, q, condicao):
        """(texto do contexto, ids dos fragmentos usados)"""
        idd = q["id_documento"]
        if condicao == "sem_recuperacao":
            return "", []
        if condicao == "ideal":
            # seção esperada; "sem resposta" (secao None) recebe a 6.4, onde a sociedade estaria
            sec = q["secao"] or "6.4"
            partes = [f"[{s} {t}]\n{tx}" for s, t, tx in self.docs[idd] if s == sec]
            palavras = "\n\n".join(partes).split(" ")
            return " ".join(palavras[:MAX_PALAVRAS_IDEAL]), [sec]
        rec, frag, k = self.resolver(condicao)
        frags, r = self._recuperador(idd, rec, frag)
        top = r.buscar(q["pergunta"], k=k)
        return "\n\n".join(f"### Trecho {i + 1}\n{frags[j]['texto']}" for i, j in enumerate(top)), top


def mensagem_usuario(q, contexto):
    if not contexto:
        return f"Pergunta: {q['pergunta']}\n\n(Nenhum trecho do formulário foi fornecido.)"
    return f"Pergunta: {q['pergunta']}\n\nTrechos do formulário:\n\n{contexto}"


# ---------------------------------------------------------------- backends ---

SEM_SAIDA_ESTRUTURADA = set()  # modelos que recusaram "format" (ex.: qwen3.5:9b nvfp4 no Ollama 0.40)


def chamar_ollama(tag, sistema, usuario):
    corpo = {
        "model": tag, "stream": False, "think": False, "keep_alive": "30m",
        "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
        "options": {"temperature": 0, "seed": config.SEMENTE, "num_ctx": 8192},
    }
    if tag not in SEM_SAIDA_ESTRUTURADA:
        corpo["format"] = ESQUEMA
    req = urllib.request.Request("http://localhost:11434/api/chat", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=600).read())
    except urllib.error.HTTPError as e:
        corpo_erro = e.read().decode("utf-8", "replace")
        if "structured output" in corpo_erro and tag not in SEM_SAIDA_ESTRUTURADA:
            print(f"  [aviso] {tag} não aceita saída estruturada; seguindo só com a instrução do prompt",
                  file=sys.stderr)
            SEM_SAIDA_ESTRUTURADA.add(tag)
            return chamar_ollama(tag, sistema, usuario)
        raise RuntimeError(f"HTTP {e.code}: {corpo_erro[:200]}") from e
    parede = time.monotonic() - t0
    ns = 1e9
    return {
        "bruto": r["message"]["content"],
        "tokens_entrada": r.get("prompt_eval_count"), "tokens_saida": r.get("eval_count"),
        "latencia_s": round(parede, 3),
        "prefill_s": round(r.get("prompt_eval_duration", 0) / ns, 3),
        "geracao_s": round(r.get("eval_duration", 0) / ns, 3),
        "carga_s": round(r.get("load_duration", 0) / ns, 3),
        "saida_estruturada": tag not in SEM_SAIDA_ESTRUTURADA,
    }


def backend(modelo):
    tipo, _, tag = modelo.partition(":")
    if tipo == "ollama":
        return lambda s, u: chamar_ollama(tag, s, u)
    raise SystemExit(f"backend não implementado: {tipo} (APIs aguardam a decisão do autor)")


def interpretar(bruto):
    try:
        j = json.loads(bruto)
        return str(j.get("resposta", "")).strip(), str(j.get("secao", "")).strip(), True
    except (json.JSONDecodeError, AttributeError):
        m = re.search(r'"resposta"\s*:\s*"([^"]*)"', bruto or "")
        return (m.group(1) if m else (bruto or "").strip()), "", False


# -------------------------------------------------------------------- main ---

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("documentos")
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--condicoes", default=",".join(CONDICOES))
    ap.add_argument("--limite", type=int)
    ap.add_argument("--saida", default=str(config.RESULTADOS / "execucoes"))
    ap.add_argument("--prompt", default=PROMPT_PADRAO, help="versão em prompts/ (ex.: resposta_v1)")
    a = ap.parse_args()
    usar_prompt(a.prompt)

    chamar = backend(a.modelo)
    perguntas = [json.loads(l) for l in open(a.perguntas, encoding="utf-8")][:a.limite]
    ctx = Contextos(carregar_secoes(a.documentos))
    pasta = Path(a.saida) / re.sub(r"[^\w.-]", "_", a.modelo)
    pasta.mkdir(parents=True, exist_ok=True)

    for cond in a.condicoes.split(","):
        arq = pasta / f"{cond}.jsonl"
        feitos = {json.loads(l)["id"] for l in open(arq, encoding="utf-8")} if arq.exists() else set()
        pend = [q for q in perguntas if q["id"] not in feitos]
        print(f"{a.modelo} | {cond}: {len(feitos)} já feitas, {len(pend)} a fazer", flush=True)
        lat = []
        with open(arq, "a", encoding="utf-8") as f:
            for i, q in enumerate(pend, 1):
                contexto, usados = ctx.montar(q, cond)
                try:
                    r = chamar(SISTEMA, mensagem_usuario(q, contexto))
                except Exception as e:
                    print(f"  [erro] {q['id']}: {e}", file=sys.stderr)
                    continue
                resp, sec, json_ok = interpretar(r["bruto"])
                f.write(json.dumps({
                    "id": q["id"], "modelo": a.modelo, "condicao": cond, "prompt": PROMPT_VERSAO,
                    "resposta": resp, "secao_citada": sec, "json_valido": json_ok,
                    "fragmentos": usados, **r, "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }, ensure_ascii=False) + "\n")
                f.flush()
                lat.append(r["latencia_s"])
                if i % 10 == 0 or i == len(pend):
                    print(f"  {i}/{len(pend)}  latência média {sum(lat) / len(lat):.1f} s", flush=True)


if __name__ == "__main__":
    main()
