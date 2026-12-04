"""Baixa da CVM exatamente as versões dos Formulários de Referência usadas no FRE-QA v1.0.

Lê `documents_v1.0.csv` (uma linha por documento, com o link oficial `link_doc` do Portal de Dados Abertos da CVM)
e grava cada ZIP com o nome da coluna `arquivo`, que é o nome esperado por reconstituir.py e gerar_freqa.py.
Retomável: arquivos já baixados e válidos são pulados.

    python3 baixar_documentos.py data/documents_v1.0.csv PASTA_ZIPS [--limite N]

Depois, extraia o texto das seções narrativas com `extrair_secoes.py` do pipeline ia-fre-cvm
(https://doi.org/10.5281/zenodo.23919753) e aponte FRE_IA_DADOS para a pasta com `zips_2025/`, `secoes_2025.jsonl`,
`fre_2025/` (CSVs estruturados) e `cad_cia_aberta.csv`.
"""
import argparse
import csv
import time
import urllib.request
import zipfile
from pathlib import Path


def valido(p):
    try:
        with zipfile.ZipFile(p) as z:
            return z.testzip() is None
    except (zipfile.BadZipFile, OSError):
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("documentos")
    ap.add_argument("pasta")
    ap.add_argument("--limite", type=int)
    a = ap.parse_args()
    pasta = Path(a.pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    linhas = list(csv.DictReader(open(a.documentos, encoding="utf-8")))[:a.limite]
    falhas = 0
    for i, r in enumerate(linhas, 1):
        destino = pasta / r["arquivo"]
        if destino.exists() and valido(destino):
            continue
        for tentativa in range(3):
            try:
                url = r["link_doc"].replace("http://", "https://")
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (academic research; CVM open data)"})
                with urllib.request.urlopen(req, timeout=600) as resp:
                    destino.write_bytes(resp.read())
                if valido(destino):
                    break
            except OSError as e:
                print(f"tentativa {tentativa + 1} de {r['id_documento']}: {e.__class__.__name__}: {e}")
            time.sleep(5 * (tentativa + 1))
        else:
            falhas += 1
            print(f"falhou: {r['id_documento']} ({r['empresa']})")
        if i % 25 == 0:
            print(f"{i}/{len(linhas)}")
    print(f"concluído: {len(linhas) - falhas} de {len(linhas)} documentos; falhas: {falhas} (rode de novo para retomar)")


if __name__ == "__main__":
    main()
