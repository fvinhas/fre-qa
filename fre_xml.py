"""Leitura dos Formulários de Referência da CVM: ZIP -> árvore XML, índice de documentos
e CSVs estruturados.

Fatos sobre o formato (verificados em 12/11/2026):
  * o ZIP traz <CD_CVM>FRE<data>v<versao>.xml + FormularioCadastral.xml;
  * o XML se declara utf-8, mas o texto livre costuma vir em windows-1252;
  * cada seção narrativa é um PDF em base64 (<ImagemObjetoArquivoPdf>); os campos
    estruturados (capital, auditores, empregados, remuneração...) vêm como elementos
    do próprio XML, na ordem das seções do formulário;
  * os ZIPs de 2025 baixados pelo pipeline ia-fre-cvm são a mesma versão (ID_Documento) dos CSVs
    estruturados da CVM em 698 de 701 companhias.
"""
import csv
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

import config

RE_PDF = re.compile(r"<ImagemObjetoArquivoPdf>(.*?)</ImagemObjetoArquivoPdf>", re.S)
RE_ZIP = re.compile(r"(\d+)_(\d{4})_v(\d+)\.zip$")


def ler_xml_bruto(caminho_zip):
    """Texto do XML principal do formulário (formato novo, Res. CVM 59)."""
    with zipfile.ZipFile(caminho_zip) as z:
        nomes = [n for n in z.namelist() if n.lower().endswith(".xml") and "FRE" in n.upper()]
        if not nomes:
            raise ValueError(f"{Path(caminho_zip).name}: sem XML do formulário (formato antigo?)")
        bruto = z.read(max(nomes, key=lambda n: z.getinfo(n).file_size))
    try:
        return bruto.decode("utf-8")
    except UnicodeDecodeError:
        return bruto.decode("cp1252", errors="replace")


def arvore(caminho_zip):
    """Raiz do XML sem o conteúdo base64 dos PDFs (troca por "1" se havia PDF, "" se vazio).

    Tirar o base64 reduz o XML de ~5 MB para ~100 KB e não muda nada da estrutura.
    """
    xml = ler_xml_bruto(caminho_zip)
    xml = RE_PDF.sub(lambda m: "<ImagemObjetoArquivoPdf>%s</ImagemObjetoArquivoPdf>"
                     % ("1" if m.group(1).strip() else ""), xml)
    xml = re.sub(r"^<\?xml[^>]*\?>", "", xml.lstrip("﻿").lstrip())
    return ET.fromstring(xml)


def texto(elem, tag):
    e = elem.find(tag)
    return (e.text or "").strip() if e is not None else ""


def metadados(raiz):
    emp, doc, fre = raiz.find("DadosEmpresa"), raiz.find("Documento"), raiz.find("DadosFRE")
    return {
        "cd_cvm": texto(emp, "CodigoCvm"),
        "empresa": texto(emp, "RazaoSocialEmpresa"),
        "cnpj": texto(emp, "CnpjEmpresa"),
        "versao": texto(doc, "VersaoDocumento"),
        "data_referencia": texto(fre, "DataReferencia"),
        "fim_ultimo_exercicio": texto(fre, "DtFimUltimoExercicioSocial"),
    }


# ------------------------------------------------------------ índice de documentos ---

def indice_documentos(ano):
    """ID_Documento -> {arquivo, caminho, cd_cvm, versao, cnpj, empresa}, a partir do log
    de download do pipeline ia-fre-cvm (cada ZIP é a versão mais recente da companhia na data do download)."""
    pasta = config.pasta_zips(ano)
    docs = {}
    with open(pasta / "_log.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r["resultado"].startswith("zip ok"):
                continue
            arq = f"{r['cd_cvm']}_{ano}_v{r['versao']}.zip"
            if (pasta / arq).exists():
                docs[r["id_doc"]] = {"id_documento": r["id_doc"], "arquivo": arq,
                                     "caminho": str(pasta / arq), "cd_cvm": r["cd_cvm"],
                                     "versao": r["versao"], "cnpj": r["cnpj"],
                                     "empresa": r["empresa"]}
    return docs


# ----------------------------------------------------------------- CSVs da CVM ---

def ler_csv(tipo, ano):
    """Linhas do CSV estruturado agrupadas por ID_Documento (separador ';', latin1)."""
    por_doc = defaultdict(list)
    with open(config.csv_estruturado(tipo, ano), encoding="latin1", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            por_doc[r["ID_Documento"]].append(r)
    return por_doc
