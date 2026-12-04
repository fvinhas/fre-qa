"""Caminhos e constantes do FRE-QA.

Os dados brutos da CVM (ZIPs, CSVs estruturados, texto das seções) são baixados e extraídos pelo pipeline do
repositório ia-fre-cvm (https://doi.org/10.5281/zenodo.23919753). Este módulo só aponta para eles: por padrão em
../fre-ia/dados; para usar outra pasta, defina FRE_IA_DADOS.
"""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

# dados brutos da CVM (somente leitura)
FRE_IA_DADOS = Path(os.environ.get("FRE_IA_DADOS", RAIZ.parent / "fre-ia" / "dados"))

# saídas geradas pelos scripts
DADOS = RAIZ / "dados"
RESULTADOS = RAIZ / "resultados"

SEMENTE = 20261112


def pasta_zips(ano):
    return FRE_IA_DADOS / f"zips_{ano}"


def csv_estruturado(tipo, ano):
    """Ex.: csv_estruturado('auditor', 2025) -> .../fre_2025/fre_cia_aberta_auditor_2025.csv"""
    return FRE_IA_DADOS / f"fre_{ano}" / f"fre_cia_aberta_{tipo}_{ano}.csv"


def secoes_jsonl(ano):
    return FRE_IA_DADOS / f"secoes_{ano}.jsonl"


CADASTRO = FRE_IA_DADOS / "cad_cia_aberta.csv"
