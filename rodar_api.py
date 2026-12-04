"""Roda as perguntas do FRE-QA nos modelos Claude via API (planejamento, seções 4–6).

Mesmo prompt, mesmos contextos e mesmo formato de gravação de rodar.py (modelos locais), para que
avaliar.py compare tudo pergunta a pergunta.

Modos:
  direto  uma chamada por vez; mede latência. Usado na calibração (conjunto de desenvolvimento).
  lote    Message Batches API (-50% no preço; até 24 h). Usado na matriz de teste.
          --modo lote envia; --modo coletar busca os resultados dos lotes enviados.

Decisões de método:
  * endereço fixo da API oficial (https://api.anthropic.com), ignorando ANTHROPIC_BASE_URL do ambiente:
    as chamadas usam sempre a conta pessoal do autor;
  * SEM fallback automático em recusa: num benchmark, outro modelo respondendo contaminaria o resultado.
    Recusas são gravadas como recusas;
  * raciocínio desligado onde o modelo permite (Haiku 5.5: disabled; Sonnet 5.5: between_tools);
    Opus 5.5 não permite desligar: esforço "low". A API não aceita mais temperature (desde 21/10/2026);
  * saída estruturada (output_config.format) com o mesmo esquema JSON dos modelos locais.

Uso:
    .venv/bin/python rodar_api.py PERGUNTAS.jsonl DOCUMENTOS.jsonl --modelo claude-haiku-5-5 \
        --modo direto|lote|coletar [--condicoes ...] [--limite N] [--repeticao R] [--orcamento-usd X]
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

import config
from avaliar_recuperacao import carregar_secoes
import rodar
from rodar import CONDICOES, ESQUEMA, PROMPT_PADRAO, Contextos, interpretar, mensagem_usuario

API = "https://api.anthropic.com"

# preços por 1M de tokens (tabela oficial em cache de 03/11/2026); lote = metade
PRECOS = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00)}

ESQUEMA_API = {**ESQUEMA, "additionalProperties": False}
FORMATO = {"format": {"type": "json_schema", "schema": ESQUEMA_API}}
CONFIG = {
    "claude-haiku-5-5": {"max_tokens": 1024, "thinking": {"type": "disabled"}, "output_config": {**FORMATO}},
    "claude-sonnet-5-5": {"max_tokens": 1024, "thinking": {"type": "between_tools"},
                          "output_config": {**FORMATO}},
    "claude-opus-5-5": {"max_tokens": 8000, "output_config": {**FORMATO, "effort": "low"}},
}


def parametros(modelo, usuario):
    return {"model": modelo, "system": rodar.SISTEMA, "messages": [{"role": "user", "content": usuario}],
            **CONFIG[modelo]}


def custo(modelo, uso, lote):
    pe, ps = PRECOS[modelo]
    c = (uso["tokens_entrada"] * pe + uso["tokens_saida"] * ps) / 1e6
    return round(c / 2 if lote else c, 6)


def registro(q, modelo, cond, msg, contexto_ids, lote, latencia=None, repeticao=0):
    texto = next((b.text for b in msg.content if b.type == "text"), "")
    recusa = msg.stop_reason == "refusal"
    resp, sec, ok = interpretar(texto) if not recusa else ("", "", False)
    uso = {"tokens_entrada": msg.usage.input_tokens, "tokens_saida": msg.usage.output_tokens}
    return {
        "id": q["id"], "modelo": f"anthropic:{modelo}", "condicao": cond, "prompt": rodar.PROMPT_VERSAO,
        "repeticao": repeticao, "resposta": resp, "secao_citada": sec, "json_valido": ok, "bruto": texto,
        "stop_reason": msg.stop_reason, "recusa": recusa,
        "categoria_recusa": getattr(getattr(msg, "stop_details", None), "category", None) if recusa else None,
        "modelo_servido": msg.model, "fragmentos": contexto_ids, **uso,
        "custo_usd": custo(modelo, uso, lote), "lote": lote, "latencia_s": latencia,
        "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def arquivo_saida(pasta, modelo, cond, repeticao):
    p = Path(pasta) / re.sub(r"[^\w.-]", "_", f"anthropic:{modelo}")
    p.mkdir(parents=True, exist_ok=True)
    return p / (f"{cond}.jsonl" if repeticao == 0 else f"{cond}_rep{repeticao}.jsonl")


def feitos(arq):
    return {json.loads(l)["id"] for l in open(arq, encoding="utf-8")} if arq.exists() else set()


def estimar(modelo, pendentes, ctx, lote):
    """Custo estimado antes de enviar: tokens de entrada contados por aproximação (4 caracteres/token)."""
    total = 0.0
    for q, cond in pendentes:
        contexto, _ = ctx.montar(q, cond)
        n_in = (len(rodar.SISTEMA) + len(mensagem_usuario(q, contexto))) / 3.5
        n_out = 400 if modelo == "claude-opus-5-5" else 60
        total += custo(modelo, {"tokens_entrada": n_in, "tokens_saida": n_out}, lote)
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("perguntas")
    ap.add_argument("documentos")
    ap.add_argument("--modelo", required=True, choices=sorted(CONFIG))
    ap.add_argument("--modo", required=True, choices=["direto", "lote", "coletar"])
    ap.add_argument("--condicoes", default=",".join(CONDICOES))
    ap.add_argument("--limite", type=int)
    ap.add_argument("--repeticao", type=int, default=0, help="0 = rodada principal; 1, 2... = repetições")
    ap.add_argument("--orcamento-usd", type=float, default=5.0,
                    help="aborta antes de enviar se o custo estimado passar deste valor")
    ap.add_argument("--saida", default=str(config.RESULTADOS / "execucoes"))
    ap.add_argument("--prompt", default=PROMPT_PADRAO, help="versão em prompts/ (ex.: resposta_v1)")
    a = ap.parse_args()
    rodar.usar_prompt(a.prompt)

    cliente = anthropic.Anthropic(base_url=API, max_retries=5)
    estado = Path(a.saida) / re.sub(r"[^\w.-]", "_", f"anthropic:{a.modelo}") / "_lotes.json"

    if a.modo == "coletar":
        lotes = json.loads(estado.read_text()) if estado.exists() else []
        for info in lotes:
            if info.get("coletado"):
                continue
            b = cliente.messages.batches.retrieve(info["id"])
            print(f"lote {info['id']} ({info['condicao']}): {b.processing_status}, {b.request_counts}")
            if b.processing_status != "ended":
                continue
            mapa = info["mapa"]
            qs = {json.loads(l)["id"]: json.loads(l) for l in open(a.perguntas, encoding="utf-8")}
            arq = arquivo_saida(a.saida, a.modelo, info["condicao"], info.get("repeticao", 0))
            ja = feitos(arq)
            n_ok = n_err = 0
            with open(arq, "a", encoding="utf-8") as f:
                for r in cliente.messages.batches.results(info["id"]):
                    qid, frags = mapa[r.custom_id]
                    if qid in ja:
                        continue
                    if r.result.type == "succeeded":
                        f.write(json.dumps(registro(qs[qid], a.modelo, info["condicao"], r.result.message, frags,
                                                    True, repeticao=info.get("repeticao", 0)),
                                           ensure_ascii=False) + "\n")
                        n_ok += 1
                    else:
                        n_err += 1
            info["coletado"] = n_err == 0
            print(f"  gravadas {n_ok}, com erro {n_err} (as com erro voltam no próximo envio) -> {arq}")
        estado.write_text(json.dumps(lotes, indent=1))
        return

    qs = [json.loads(l) for l in open(a.perguntas, encoding="utf-8")][:a.limite]
    ctx = Contextos(carregar_secoes(a.documentos))
    condicoes = a.condicoes.split(",")
    pend = []
    for cond in condicoes:
        ja = feitos(arquivo_saida(a.saida, a.modelo, cond, a.repeticao))
        pend += [(q, cond) for q in qs if q["id"] not in ja]
    lote = a.modo == "lote"
    est = estimar(a.modelo, pend, ctx, lote)
    print(f"{a.modelo}: {len(pend)} chamadas pendentes; custo estimado US$ {est:.2f} "
          f"({'lote, -50%' if lote else 'direto'})")
    if est > a.orcamento_usd:
        sys.exit(f"Custo estimado acima do orçamento (--orcamento-usd {a.orcamento_usd}). Nada foi enviado.")

    if a.modo == "direto":
        gasto = 0.0
        for i, (q, cond) in enumerate(pend, 1):
            contexto, ids = ctx.montar(q, cond)
            t0 = time.monotonic()
            try:
                msg = cliente.messages.create(**parametros(a.modelo, mensagem_usuario(q, contexto)))
            except anthropic.BadRequestError as e:
                sys.exit(f"Requisição inválida ({q['id']}): {e.message}")
            except anthropic.APIStatusError as e:
                print(f"  [erro {e.status_code}] {q['id']}: {e.message[:150]}", file=sys.stderr)
                continue
            reg = registro(q, a.modelo, cond, msg, ids, False, round(time.monotonic() - t0, 3), a.repeticao)
            with open(arquivo_saida(a.saida, a.modelo, cond, a.repeticao), "a", encoding="utf-8") as f:
                f.write(json.dumps(reg, ensure_ascii=False) + "\n")
            gasto += reg["custo_usd"]
            if i % 20 == 0 or i == len(pend):
                print(f"  {i}/{len(pend)}  gasto até agora US$ {gasto:.3f}", flush=True)
        return

    # modo lote: um lote por condição
    lotes = json.loads(estado.read_text()) if estado.exists() else []
    for cond in condicoes:
        itens = [(q, c) for q, c in pend if c == cond]
        if not itens:
            continue
        reqs, mapa = [], {}
        for j, (q, c) in enumerate(itens):
            contexto, ids = ctx.montar(q, c)
            cid = f"q{j:05d}-{re.sub(r'[^A-Za-z0-9_-]', '_', q['id'])}"[:64]
            mapa[cid] = [q["id"], ids]
            reqs.append(Request(custom_id=cid, params=MessageCreateParamsNonStreaming(
                **parametros(a.modelo, mensagem_usuario(q, contexto)))))
        b = cliente.messages.batches.create(requests=reqs)
        lotes.append({"id": b.id, "condicao": cond, "repeticao": a.repeticao, "n": len(reqs), "mapa": mapa,
                      "enviado": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        estado.write_text(json.dumps(lotes, indent=1))
        print(f"  lote {b.id}: {cond}, {len(reqs)} pedidos")
    print("Depois rode com --modo coletar (lotes terminam em até 24 h; em geral, em 1 h).")


if __name__ == "__main__":
    main()
