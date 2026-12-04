"""Opção B da estratégia (seção 6.2): reconstitui o Formulário de Referência como texto,
seção por seção, na ordem do formulário.

  * seções narrativas: texto dos PDFs embutidos, já extraído pelo pipeline ia-fre-cvm
    (secoes_AAAA.jsonl, mesma versão do ZIP);
  * seções estruturadas: elementos do XML convertidos em texto ("Rótulo: valor") ou em
    tabela, com os valores no formato em que a CVM os grava (ex.: 450.000.000,00).

Dados pessoais (estratégia, seção 6.6): o texto reconstituído NÃO traz nome, CPF, data de
nascimento, passaporte nem experiência profissional de pessoas físicas. Acionistas pessoa
física aparecem como "[nome omitido]"; os membros de comitês aparecem só com o tipo de comitê
e o cargo; as relações familiares e os responsáveis pelo formulário (13.0) ficam de fora.
Isso é um desvio deliberado em relação ao PDF oficial, declarado no artigo.

A numeração das seções estruturadas foi conferida contra o menu do visualizador oficial da CVM.

Uso:
    python reconstituir.py ANO SAIDA.jsonl [--ids ids.txt] [--md PASTA]

Saída (JSONL, uma linha por seção):
    id_documento, arquivo, cd_cvm, empresa, versao, secao, titulo, origem, texto
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import config
import fre_xml
from secoes_fre import OUTRAS_POR_CAPITULO, TAG_SECAO

# --------------------------------------------------------------- mapas ---

CAPITULO_DO_CONTAINER = {
    "AtividadesEmissor": "1", "ComentariosDiretores": "2", "Projecoes": "3",
    "FatoresRisco": "4", "PoliticaGerenciamentoRiscosEControleInterno": "5",
    "ControleGrupoEconomico": "6", "AssembleiaGeralEAdm": "7",
    "RemuneracaoAdministradores": "8", "Auditores": "9", "RecursosHumanos": "10",
    "TransacoesPartesRelacionadas": "11", "CapitalSocialValoresMobiliarios": "12",
    "ResponsaveisFormulario": "13",
}

# blocos estruturados -> (seção, título). Numeração conferida em 12/11/2026 contra o menu do
# visualizador oficial do RAD (7.1D, 9.1/9.2, 10.1A e 10.3(d) são os nomes da própria CVM).
SECAO_ESTRUTURADA = {
    "PosicaoAcionaria": ("6.1", "Posição acionária"),
    "DistribuicaoCapital": ("6.3", "Distribuição de capital"),
    "ParticipacoesSociedades": ("6.4", "Participação em sociedades"),
    "DescricaoCaracteristicasOrgaosAdmECF": ("7.1D", "Características dos órgãos de administração (diversidade)"),
    "ComposicaoComites": ("7.4", "Composição dos comitês"),
    "RemuneracaoTotalOrgao": ("8.2", "Remuneração total por órgão"),
    "RemuneracaoVariavelOrgao": ("8.3", "Remuneração variável"),
    "RemuneracaoAcoesOrgao": ("8.5", "Remuneração baseada em ações"),
    "AcoesEntreguesOrgao": ("8.11", "Ações entregues"),
    "RemunMinMedMax": ("8.15", "Remuneração mínima, média e máxima"),
    "Auditor": ("9.1", "Identificação e remuneração dos auditores"),
    "DescricaoRHEmissor": ("10.1A", "Descrição dos recursos humanos (quadro de pessoal)"),
    "RemuneracaoEmpregadosEst": ("10.3(d)", "Remuneração dos empregados"),
    "TransacoesComPartesRelacionadas": ("11.2", "Transações com partes relacionadas"),
    "RemuneracaoOutrasFuncoesEst": ("8.18", "Remuneração por outras funções"),
    "RemuneracaoReconhecidaControladorEst": ("8.19", "Remuneração reconhecida do controlador"),
    "InformacoesCapitalSocial": ("12.1", "Informações sobre o capital social"),
    "OutrosValoresMobiliariosBR": ("12.3", "Outros valores mobiliários emitidos no Brasil"),
    "NumTitularesValoresMobiliarios": ("12.4", "Número de titulares de valores mobiliários"),
    "NegociacaoMercadoEstrangeiro": ("12.6", "Negociação em mercados estrangeiros"),
    "TitulosExterior": ("12.7", "Títulos emitidos no exterior"),
}

# blocos que não entram no texto reconstituído (só dados de pessoas físicas)
BLOCOS_EXCLUIDOS = {"RelacoesFamiliares", "RelacoesSubordinacaoPrestacaoServicoControle",
                    "Identificacao", "Identificacao132",
                    "ComposicaoEExperienciasProfissionaisAdmECF"}  # 7.3: nomes e currículos

# campos de pessoa física, removidos em qualquer lugar
CAMPOS_PESSOAIS = {"NomeCampo", "Cpf", "CPF", "DataNascimento", "Passaporte",
                   "PassaporteAcionista", "ExperienciaCriteriosComposicaoExpProfAGA",
                   "NomeEmpresario", "NomeRepresentante", "CpfCnpjRepresentante",
                   "RepresentanteLegalMandatorio", "EventualCondenacao", "TotalCondenacao",
                   "TotalAdministrador", "NumeroIdentificadorAcionista",
                   "NumeroIdentificadorAcionistaPai"}

# códigos do XML -> rótulo do CSV da CVM. Derivados em 12/11/2026 pareando 1.755
# membros de comitê (XML x fre_cia_aberta_membro_comite_2025.csv): mapeamento 1 para 1.
CODIGOS = {
    "TipoComite": {"1": "Comitê de Auditoria", "2": "Comitê de Risco", "3": "Comitê Financeiro",
                   "4": "Comitê de Remuneração", "9": "Outros Comitês"},
    "CargoOcupado": {"1": "Presidente do Comitê", "2": "Vice Presidente do Comitê",
                     "3": "Membro do Comitê (Efetivo)", "4": "Membro do Comitê (Suplente)",
                     "5": "Membro do Comitê (Coordenador)", "9": "Outros"},
}

ROTULOS = {
    # 6.1 / 6.3 / 6.4
    "Acionista": "Acionista", "NomeAcionista": "Acionista", "CpfCnpjAcionista": "CNPJ",
    "TipoPessoaAcionista": "Tipo de pessoa", "Nacionalidade": "Nacionalidade", "UF": "UF",
    "ParticipaAcordosAcionistas": "Participa de acordo de acionistas",
    "AcionistaControlador": "Acionista controlador", "UltimaAlteracao": "Última alteração",
    "QtdAcoesOrdinaria": "Quantidade de ações ordinárias",
    "QtdAcoesOrdinarias": "Quantidade de ações ordinárias",
    "AcoesOrdinariasPorcent": "Ações ordinárias (%)",
    "QtdAcoesPreferenciais": "Quantidade de ações preferenciais",
    "AcoesPreferenciaisPorcent": "Ações preferenciais (%)",
    "QtdTotalAcoes": "Quantidade total de ações", "TotalAcoesPorcent": "Total de ações (%)",
    "QtdAcionistaFisica": "Quantidade de acionistas pessoa física",  # como na tela oficial
    "QtdAcionistaJuridica": "Quantidade de acionistas pessoa jurídica",
    "QtdInvestimentosInstitucionais": "Quantidade de investidores institucionais",
    "DataUltimaAlteracao": "Data da última alteração",
    "AcoesCirculacao": "Ações em circulação",
    "PercentualAcoesOrdinarias": "Ações ordinárias em circulação (%)",
    "PercentualAcoesPreferenciais": "Ações preferenciais em circulação (%)",
    "PercentualTotalAcoes": "Total de ações em circulação (%)",
    "AcionistaResidenteExterior": "Acionistas residentes no exterior",
    "Participacao": "Sociedade", "DenominacaoSocial": "Razão social",
    "ParticipacaoEmissor": "Participação do emissor (%)",
    # 7.x
    "FuncionamentoCF": "Funcionamento do conselho fiscal", "TipoComite": "Tipo de comitê",
    "DescricaoOutrosComites": "Descrição de outros comitês", "CargoOcupado": "Cargo ocupado",
    "DescricaoOutrosCargos": "Descrição de outros cargos", "DataEleicao": "Data da eleição",
    "DataPosse": "Data da posse", "PrazoMandato": "Prazo do mandato",
    "DataInicioPrimeiroMandato": "Data de início do primeiro mandato",
    "OrgaoAdministracao": "Órgão de administração", "DescricaoInformacao": "Categoria",
    "DetalhamentoAcoes": "Detalhamento das ações", "OutrosBeneficiosRemun": "Outros benefícios",
    "RemunVariavelOrgao": "Remuneração variável do órgão", "ExerciciosSociais": "Exercício social",
    "ParticipacaoResultado": "Participação nos resultados",
    "ValorMinimoPrevistoPlanoRemuneracao": "Valor mínimo previsto no plano de remuneração",
    "ValorMaximoPrevistoPlanoRemuneracao": "Valor máximo previsto no plano de remuneração",
    "ValorPrevistoPlanoRemuneracaoMetaAtingida": "Valor previsto no plano, caso as metas sejam atingidas",
    "ValorReconhecidoUltimo3ExerciciosSociais": "Valor efetivamente reconhecido no resultado",
    # 8.x
    "ExercicioSocial": "Exercício social encerrado em", "ValorTotalRemun": "Valor total da remuneração",
    "RemunOrgao": "Remuneração por órgão", "OrgaoAdm": "Órgão", "NumTotalMembros": "Nº total de membros",
    "NumMembrosRemun": "Nº de membros remunerados",
    "ValorTotalRemunOrgao": "Total da remuneração do órgão",
    "RemunFixaAnual": "Remuneração fixa anual", "Salário": "Salário ou pró-labore",
    "Beneficios": "Benefícios diretos e indiretos", "ParticipacaoComites": "Participação em comitês",
    "Outros": "Outros", "RemunVariavel": "Remuneração variável", "Bonus": "Bônus",
    "ParticipacaoResultados": "Participação de resultados",
    "ParticipacaoReunioes": "Participação em reuniões", "Comissoes": "Comissões",
    "PosEmprego": "Pós-emprego", "CessacaoCargo": "Cessação do cargo",
    "BaseadoAcoes": "Baseada em ações (incluindo opções)",
    "MaiorRemun": "Valor da maior remuneração", "MenorRemun": "Valor da menor remuneração",
    "MediaRemun": "Valor médio da remuneração",
    # 9.x
    "PossuiaAuditor": "Possui auditor", "CodCVMAuditor": "Código CVM", "Nome": "Nome/razão social",
    "TipoAuditor": "Tipo de auditor", "CpfCnpj": "CNPJ",
    "DtContratacaoServico": "Data de contratação do serviço",
    "InicioPrestacaoServico": "Data de início da prestação de serviço",
    "DescricaoServicosPrestados": "Descrição do serviço contratado",
    "MontanteRemun": "Montante total da remuneração", "JustificativaSubstituicao": "Justificativa da substituição",
    "DiscordiaJustificativa": "Razão apresentada pelo auditor em caso de discordância",
    # 10.x
    "DescricaoCorRaca": "Empregados por cor ou raça", "DescricaoGenero": "Empregados por gênero",
    "DescricaoFaixaEtaria": "Empregados por faixa etária",
    "DescricaoPessoaComDeficiencia": "Empregados com deficiência",
    "DescricaoLocalizacaoGeografica": "Empregados por localização geográfica",
    "DescricaoLocGeolocalizacaoGenero": "Empregados por região e gênero",
    "DescricaoLocGeolocalizacaoCorRaca": "Empregados por região e cor ou raça",
    "DescricaoLocGeolocalizacaoFaixaEtaria": "Empregados por região e faixa etária",
    "FaixaAbaixo30": "Abaixo de 30 anos", "FaixaDe30a50": "De 30 a 50 anos", "FaixaAcima50": "Acima de 50 anos",
    "Norte": "Norte", "Nordeste": "Nordeste", "CentroOeste": "Centro-Oeste", "Sudeste": "Sudeste",
    "Sul": "Sul", "Exterior": "Exterior", "ComDeficiencia": "Com deficiência",
    "SemDeficiencia": "Sem deficiência", "PrefiroNaoResponder": "Prefere não responder",
    "PrefereNaoResponder": "Prefere não responder", "NaoBinario": "Não binário",
    "RemuneracaoMaior": "Maior remuneração individual", "RemuneracaoMediana": "Remuneração mediana",
    "RazaoRemuneracoes": "Razão entre a maior remuneração e a mediana",
    "MotivoEsclarecimento": "Esclarecimentos", "esclarecimentosTabelasRH": "Esclarecimentos sobre as tabelas",
    # 12.x
    "TipoCapital": "Tipo de capital", "DataAutorizacao": "Data da autorização ou aprovação",
    "ValorCapital": "Valor do capital (R$)", "PrazoIntegralizacao": "Prazo de integralização",
    # genéricos
    "Justificava": "Justificativa", "justificava": "Justificativa", "Esclarecimento": "Esclarecimento",
    "Observacao": "Observação",
}


def rotulo(tag):
    if tag in ROTULOS:
        return ROTULOS[tag]
    s = re.sub(r"(?<=[a-zà-ú])(?=[A-Z])", " ", tag)
    return s[:1].upper() + s[1:].lower()


def eh_registro(tag):
    """Tags-envelope geradas pelo serializador da CVM (ex.: XmlFormularioReferencia...CorRaca)."""
    return tag.startswith("XmlFormularioReferencia")


# --------------------------------------------------------------- render ---

def valor(elem):
    v = (elem.text or "").strip()
    if elem.tag in CODIGOS:
        v = CODIGOS[elem.tag].get(v, v)
    return v


def limpar(elem):
    """Remove campos pessoais; troca o nome de acionista pessoa física por um rótulo."""
    for pai in elem.iter():
        for filho in list(pai):
            if filho.tag in CAMPOS_PESSOAIS:
                pai.remove(filho)
        if pai.tag == "Acionista":
            tipo = (pai.findtext("TipoPessoaAcionista") or "").lower()
            if "sica" in tipo or tipo in ("pf", "1"):
                for t in ("NomeAcionista", "CpfCnpjAcionista"):
                    e = pai.find(t)
                    if e is not None:
                        # marcador neutro: "Pessoa física" repetido atraía a busca por "acionistas
                        # pessoas físicas" para a 6.1 (artefato visto na avaliação do BM25)
                        e.text = "[nome omitido]" if t == "NomeAcionista" else ""
        if pai.tag == "Auditor" and (pai.findtext("TipoAuditor") or "").lower().startswith("f"):
            for t in ("Nome", "CpfCnpj"):
                e = pai.find(t)
                if e is not None:
                    e.text = "[omitido]"
    if elem.tag == "ComposicaoComites":  # só membros de comitês (não a administração)
        for c in list(elem.findall("ComponenteComite")):
            cargos = c.findall(".//CargoComite/*")
            if not any((x.findtext("TipoPertence") or "") == "Comitê" for x in cargos):
                elem.remove(c)
            else:
                for p in c.findall("Participante"):
                    c.remove(p)
                for x in cargos:
                    if (x.findtext("TipoPertence") or "") != "Comitê":
                        c.find("CargoComite").remove(x)
                    else:
                        for t in ("TipoPertence", "OrgaoAdministracao", "OutrosCargosEmissor",
                                  "FoiEleitoPeloControladorComite"):
                            e = x.find(t)
                            if e is not None:
                                x.remove(e)
    return elem


def folhas(elem):
    return all(len(k) == 0 for k in elem)


ROTULOS_ADMINISTRACAO = {  # em 7.1D as mesmas tags descrevem membros dos órgãos, não empregados
    "DescricaoCorRaca": "Membros dos órgãos de administração por cor ou raça",
    "DescricaoGenero": "Membros dos órgãos de administração por gênero",
    "DescricaoPCD": "Membros dos órgãos de administração com deficiência",
    "NaoSeAplica": "Não se aplica",
}


def render(elem, nivel=0, rotulos=None):
    """Texto de um bloco estruturado: 'Rótulo: valor' por linha, tabela para listas curtas."""
    if elem.tag == "DescricaoCaracteristicasOrgaosAdmECF":
        rotulos = ROTULOS_ADMINISTRACAO
    rot = (lambda t: rotulos[t] if rotulos and t in rotulos else rotulo(t))
    linhas = []
    filhos = [k for k in elem if not (len(k) == 0 and not valor(k))]
    if not filhos:
        return linhas
    # lista de registros planos e curtos -> tabela
    tags = {k.tag for k in filhos}
    if len(filhos) > 1 and len(tags) == 1 and all(len(k) and folhas(k) for k in filhos):
        cols = []
        for k in filhos:
            for c in k:
                if c.tag not in cols and any(valor(x.find(c.tag)) for x in filhos if x.find(c.tag) is not None):
                    cols.append(c.tag)
        celulas = [[valor(k.find(c)) if k.find(c) is not None else "" for c in cols] for k in filhos]
        if cols and max(len(v) for linha in celulas for v in linha) <= 60:
            linhas.append("| " + " | ".join(rot(c) for c in cols) + " |")
            linhas.append("|" + "---|" * len(cols))
            for linha in celulas:
                linhas.append("| " + " | ".join(linha) + " |")
            return linhas
    for k in filhos:
        if len(k) == 0:
            linhas.append(f"{rot(k.tag)}: {valor(k)}")
        else:
            sub = render(k, nivel + 1, rotulos)
            if not sub:
                continue
            if not eh_registro(k.tag):
                linhas.append(f"{rot(k.tag)}:")
            linhas.extend(sub)
            if eh_registro(k.tag) or k.tag in ("Auditor", "RemunOrgao", "ComponenteComite",
                                                "PosicaoAcionaria", "Participacao"):
                linhas.append("")
    return linhas


# ---------------------------------------------------------- narrativas ---

def carregar_narrativas(ano, arquivos):
    """{arquivo: {secao: texto}} a partir do JSONL de seções (só os arquivos pedidos)."""
    out = defaultdict(lambda: defaultdict(list))
    with open(config.secoes_jsonl(ano), encoding="utf-8") as f:
        for linha in f:
            # filtro barato antes de decodificar o JSON
            m = re.match(r'\{"arquivo": "([^"]+)"', linha)
            if m and m.group(1) not in arquivos:
                continue
            r = json.loads(linha)
            if r["arquivo"] in arquivos:
                secao = r["secao"]
                # o JSONL de seções foi gerado antes de as tags *132 entrarem no mapa
                if secao == "?" and r["titulo_secao"] in TAG_SECAO:
                    secao = TAG_SECAO[r["titulo_secao"]][0]
                out[r["arquivo"]][secao].append((r["pagina"], r["texto"]))
    return {a: {s: "\n".join(t for _, t in sorted(p)) for s, p in d.items()} for a, d in out.items()}


# ------------------------------------------------------------ documento ---

def reconstituir(doc, narrativas):
    """Lista de seções [{secao, titulo, origem, texto}] de um documento, na ordem do formulário."""
    raiz = fre_xml.arvore(doc["caminho"])
    form = raiz.find("DadosFRE/Formulario")
    secoes, vistas = [], set()

    def add(secao, titulo, origem, texto):
        texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
        if not texto:
            return
        if secoes and secoes[-1]["secao"] == secao and secoes[-1]["origem"] == origem:
            secoes[-1]["texto"] += "\n\n" + texto
        else:
            secoes.append({"secao": secao, "titulo": titulo, "origem": origem, "texto": texto})

    for container in form:
        cap = CAPITULO_DO_CONTAINER.get(container.tag, "?")
        filhos = list(container)
        i = 0
        while i < len(filhos):
            el = filhos[i]
            if el.tag in BLOCOS_EXCLUIDOS:
                i += 1
                continue
            # narrativa: tem PDF embutido, ou é tag narrativa conhecida sem PDF (seção vazia)
            if (el.find("NomeArquivoPdf") is not None or el.find("ImagemObjetoArquivoPdf") is not None
                    or el.tag in TAG_SECAO or el.tag == "OutrasInfRelev"):
                if el.tag in TAG_SECAO:
                    secao, titulo = TAG_SECAO[el.tag]
                elif el.tag == "OutrasInfRelev":
                    secao, titulo = OUTRAS_POR_CAPITULO.get(cap, f"{cap}.?"), "Outras informações relevantes"
                else:
                    secao, titulo = "?", el.tag
                if secao not in vistas:  # 13.1 tem várias tags; o JSONL já junta as páginas
                    vistas.add(secao)
                    add(secao, titulo, "narrativa", narrativas.get(secao, ""))
                i += 1
                continue
            if el.tag in SECAO_ESTRUTURADA:
                secao, titulo = SECAO_ESTRUTURADA[el.tag]
                # registros repetidos lado a lado (Auditor, PosicaoAcionaria) viram um bloco só
                grupo = [el]
                while i + 1 < len(filhos) and filhos[i + 1].tag == el.tag:
                    i += 1
                    grupo.append(filhos[i])
                linhas = []
                for g in grupo:
                    linhas += render(limpar(g)) + ([""] if len(grupo) > 1 else [])
                add(secao, titulo, "estruturado", "\n".join(linhas))
            else:
                print(f"[aviso] {doc['arquivo']}: bloco sem seção: {container.tag}/{el.tag}",
                      file=sys.stderr)
            i += 1
    # narrativas do JSONL que não apareceram no XML (não deve acontecer)
    for s in narrativas:
        if s not in vistas and not s.startswith("antigo:"):
            print(f"[aviso] {doc['arquivo']}: seção {s} só no JSONL", file=sys.stderr)
    return secoes


def para_markdown(meta, secoes):
    out = [f"# Formulário de Referência {meta.get('ano', '')} — {meta['empresa']} (versão {meta['versao']})", ""]
    for s in secoes:
        out += [f"## {s['secao']} {s['titulo']}", "", s["texto"], ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ano", type=int)
    ap.add_argument("saida")
    ap.add_argument("--ids", help="arquivo com um ID_Documento por linha (padrão: todos)")
    ap.add_argument("--md", help="pasta para gravar também um .md legível por documento")
    a = ap.parse_args()

    docs = fre_xml.indice_documentos(a.ano)
    if a.ids:
        ids = [l.strip() for l in open(a.ids) if l.strip()]
        faltam = [i for i in ids if i not in docs]
        if faltam:
            print(f"[aviso] {len(faltam)} ids sem ZIP: {faltam[:5]}", file=sys.stderr)
        docs = {i: docs[i] for i in ids if i in docs}
    narr = carregar_narrativas(a.ano, {d["arquivo"] for d in docs.values()})
    if a.md:
        Path(a.md).mkdir(parents=True, exist_ok=True)
    n = 0
    with open(a.saida, "w", encoding="utf-8") as f:
        for idd, d in docs.items():
            try:
                secoes = reconstituir(d, narr.get(d["arquivo"], {}))
            except Exception as e:
                print(f"[erro] {d['arquivo']}: {e}", file=sys.stderr)
                continue
            base = {k: d[k] for k in ("id_documento", "arquivo", "cd_cvm", "empresa", "versao")}
            for s in secoes:
                f.write(json.dumps({**base, **s}, ensure_ascii=False) + "\n")
            if a.md:
                (Path(a.md) / d["arquivo"].replace(".zip", ".md")).write_text(
                    para_markdown({**base, "ano": a.ano}, secoes), encoding="utf-8")
            n += 1
    print(f"{n} documentos -> {a.saida}")


if __name__ == "__main__":
    main()
