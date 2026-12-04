# FRE-QA: question answering over Brazilian Reference Forms

FRE-QA is a benchmark for question answering and retrieval-augmented generation (RAG) over long Portuguese
regulatory documents: the 2025 Reference Forms (*Formulários de Referência*, FRE) that Brazilian listed companies file
with the securities regulator (Comissão de Valores Mobiliários, CVM).

- **11,606 questions** of 14 types over **683 companies**; frozen splits: dev (34 companies, 585 questions) and test
  (200 companies, 3,458 questions); the remaining 449 companies (7,563 questions) form the `pool`.
- **Gold answers without annotators:** each answer is the value the company reported in the CVM's structured open
  data for the same filing, kept only if that value is also found in the document text, in the expected item, near
  its label.
- **Validated:** 378 of 378 gold values matched the CVM's official viewer; 60 manual checks found no wrong value.

This repository holds the data (questions and gold answers) and the code that builds the benchmark, runs the
retrieval and generation experiments and scores them. The reconstructed document text and the model outputs are on
Zenodo (see [Data](#data)).

Paper: Vinhas, F. D. V. *FRE-QA: A Verifiable Question-Answering Benchmark over Brazilian Securities Filings, with an
Evaluation of Local and API Language Models*. [Submitted.]

## Data

| File | Content |
|---|---|
| `data/freqa_v1.0.jsonl` | All 11,606 questions, one JSON object per line, with the `split` field |
| `data/documents_v1.0.csv` | The 683 filings: CVM document id, company code, name, sector, split, number of questions and the CVM's official download link (`link_doc`) |

Zenodo (<https://doi.org/10.5281/zenodo.24842607>) also holds, for convenience, the reconstructed text of the 700 filings with personal
data masked (`reconstructed_text_masked_2025.jsonl.gz`), the outputs of all model runs reported in the paper, masked
the same way (`model_outputs_masked.tar.gz`), and the frozen dev and test files used in the preregistered analysis.

### Fields

`id`, `versao_freqa`, `ano`, `id_documento`, `arquivo`, `cd_cvm`, `empresa` (company), `macrossetor` (sector), `tipo`
(question type), `resposta_tipo` (answer type), `secao` (form item that holds the answer), `multiplos_saltos` (true for
the arithmetic type), `pergunta` (question used in the paper's main run), `parafrases` (three fixed phrasings),
`resposta` (gold answer), `respostas_aceitas` (accepted variants), `rotulos` (labels used to confirm the value in the
text), `origem` (source table and fields), `verificacao` (confirmation status), and:

- `split`: `dev`, `test` or `pool`. Splits are by company. Do not tune on `test`. The pool is for training or tuning
  retrievers and readers, or for additional evaluation; results on it are not comparable with the test split.
- `comite_ambiguo`: committee questions whose gold answer is "não" (no) although the text names a committee with the
  same function under another type (usually a mixed committee, e.g. "Comitê de Auditoria e Riscos"). 270 items, 77 in
  the test split.
- `dificil`: fixed hard subset, defined without any generator: the two compensation types plus items whose
  answer-bearing chunk the BM25 baseline (section chunks, k = 5) misses in the top five. 2,215 items, 657 in the test
  split.

### Official metric

Exact-match accuracy computed by `avaliar.py`: display rounding for numbers, token F1 ≥ 0.8 for entity names, first
word for yes/no ("não informado" never counts as "não"), abstention or denial for unanswerable items. **The official
v1.0 metric excludes the items flagged `comite_ambiguo`.** The paper's preregistered results include them; the
difference is at most 0.009.

## Reproducing

Python 3.9 or later. The benchmark pipeline uses only the standard library; `requirements.txt` lists what the
experiments and the analysis need. Local models and the dense retriever run through [Ollama](https://ollama.com);
API models through the Anthropic SDK with the user's own key.

**1. CVM data.** Download the structured FRE tables for 2025 (`fre_cia_aberta_2025.zip`) from
<https://dados.cvm.gov.br/dataset/cia_aberta-doc-fre> and the company register (`cad_cia_aberta.csv`) from
<https://dados.cvm.gov.br/dataset/cia_aberta-cad>. Download the exact filing versions used here and extract the
narrative sections with `extrair_secoes.py` from the [ia-fre-cvm](https://doi.org/10.5281/zenodo.23919753) pipeline:

```bash
python3 baixar_documentos.py data/documents_v1.0.csv DATA/zips_2025
python3 extrair_secoes.py DATA/zips_2025 DATA/secoes_2025.jsonl    # from ia-fre-cvm
export FRE_IA_DADOS=DATA    # holds fre_2025/, zips_2025/, secoes_2025.jsonl, cad_cia_aberta.csv
```

**2. Build the benchmark.**

```bash
python3 reconstituir.py 2025 dados/reconstituidos_2025.jsonl       # reconstructed text (personal fields excluded)
python3 gerar_freqa.py 2025 dados/freqa_2025_candidatas.jsonl      # candidate questions from the structured tables
python3 consolidar_freqa.py dados/freqa_2025_candidatas.jsonl dados/reconstituidos_2025.jsonl dados/freqa_2025_v1_rascunho
python3 mascarar_dados_pessoais.py                                 # masked copy of the text
```

The company-level split is fixed: it is the `split` column of `data/documents_v1.0.csv` (drawn once with
`dividir_freqa.py`). The `dificil` flag comes from `subconjunto_dificil_fixo.py`, after the BM25 run of
`recuperacao_rotulo_secao.py --rotulo-valor` (step 3). `montar_v1.py` assembles `freqa_v1.0.jsonl` and checks that
its dev and test items are identical to the frozen files.

**3. Retrieval and generation.**

```bash
python3 avaliar_recuperacao.py PERGUNTAS.jsonl DOCUMENTOS.jsonl SAIDA.csv --fragmentacao secao,janela
python3 rodar.py PERGUNTAS.jsonl DOCUMENTOS.jsonl --modelo ollama:qwen3.5:9b-q4_K_M --saida resultados/execucoes
python3 rodar_api.py PERGUNTAS.jsonl DOCUMENTOS.jsonl --modelo claude-haiku-5-5 --modo lote
python3 avaliar.py PERGUNTAS.jsonl resultados/execucoes SAIDA.csv --por-tipo
```

Conditions: `sem_recuperacao` (no context), `bm25_janela`, `bm25_secao`, `automatica` (dense retrieval, Qwen3-Embedding
4B, section chunks, k = 5) and `ideal` (the correct item). The prompt is `prompts/resposta_v2.md`; question templates
are in `perguntas/modelos_v1.json`.

**4. Analysis.** `analise_inferencial.py` (preregistered contrasts) and `modelo_misto.py` (mixed-effects model).

## Preregistration

The analysis plan was frozen on 13 November 2026 and registered at OSF (<https://osf.io/q7uc6>). The files that define
the experiment are published byte-identical to the frozen versions (code, prompt and configuration here; dev, test
and paraphrase files on Zenodo); `preregistration/congelamento.json` lists their SHA-256 hashes, which can be checked
with `sha256sum` or `shasum -a 256`. The hash of the reconstructed text refers to the unmasked file, which is not
distributed; it can be rebuilt with step 2. The plan is in Portuguese
(`preregistration/plano_analise.md`); an English translation is provided for convenience and does not supersede it.

## Personal data

No question is about an individual. The reconstructed text excludes the structured personal fields of the form
(names, taxpayer numbers, birth dates and résumés of individuals: items 7.3, 7.5–7.6 and 13). Mentions of individuals
in free text are masked by rules in the copy distributed on Zenodo (`[PESSOA]`, `[CPF]`, `[EMAIL]`, `[DATA]`, `[RG]`,
`[FAMÍLIA]`, `[ID]`), and the signed declarations of item 13.1 are omitted. Masking is rule-based and may miss names
that follow no pattern; please report any case through the issue tracker. The official filings remain available
from the CVM.

## License

- Code: MIT License (`LICENSE`).
- Data: Open Database License (ODbL) 1.0 (`DATA_LICENSE.md`). The data derive from the CVM open data, published under
  ODbL 1.0. The content of the filings belongs to the filing companies; rights holders may request removal through the
  issue tracker.

## Citation

See `CITATION.cff`.

- Data: Vinhas, F. D. V. (2026). *FRE-QA v1.0: question answering over Brazilian Reference Forms* [Data set]. Zenodo.
  <https://doi.org/10.5281/zenodo.24842607>
- Code: Vinhas, F. D. V. (2026). *FRE-QA: question answering over Brazilian Reference Forms (code)*, version 1.0.0
  [Software]. Zenodo. <https://doi.org/10.5281/zenodo.24843641> (all versions: <https://doi.org/10.5281/zenodo.24843640>)
