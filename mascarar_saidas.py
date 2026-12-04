"""Mascara as saídas dos modelos antes da publicação.

Aplica o mesmo mascaramento do texto (`mascarar_dados_pessoais.mascarar`, com os nomes da companhia de cada
pergunta) aos campos `resposta` e `bruto` de todas as execuções gravadas em `resultados/execucoes*`. Escreve cópias em
`dados/publicacao/execucoes/` (local; os originais não mudam) e um relatório só com contagens.

    python3 mascarar_saidas.py   # -> dados/publicacao/execucoes/, resultados/privacidade/mascaramento_saidas.md
"""
import json
from collections import Counter
from pathlib import Path

from mascarar_dados_pessoais import mascarar, montar_regex

SAIDA = Path("dados/publicacao/execucoes")
RELATORIO = Path("resultados/privacidade/mascaramento_saidas.md")


def main():
    rx = montar_regex()
    cont, arquivos, registros = Counter(), 0, 0
    for arq in sorted(Path("resultados").glob("execucoes*/*/*.jsonl")):
        destino = SAIDA / arq.relative_to("resultados")
        destino.parent.mkdir(parents=True, exist_ok=True)
        with open(arq, encoding="utf-8") as fe, open(destino, "w", encoding="utf-8") as fs:
            for l in fe:
                r = json.loads(l)
                doc = str(r.get("id", "")).split("-")[1] if "-" in str(r.get("id", "")) else ""
                for campo in ("resposta", "bruto", "raciocinio"):
                    if isinstance(r.get(campo), str):
                        r[campo] = mascarar(r[campo], rx.get(doc), cont)
                fs.write(json.dumps(r, ensure_ascii=False) + "\n")
                registros += 1
        arquivos += 1
    rel = ["# Mascaramento das saídas dos modelos (cópia para publicação; só contagens)\n",
           f"Arquivos: {arquivos}; registros: {registros}. Saída: `{SAIDA}` (local).\n",
           "| Substituição | Quantidade |", "|---|---|"] + [f"| {k} | {v} |" for k, v in cont.items()]
    RELATORIO.write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("\n".join(rel))


if __name__ == "__main__":
    main()
