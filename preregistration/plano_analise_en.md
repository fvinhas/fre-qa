# FRE-QA analysis plan (English translation)

> **Translation note.** This is a faithful English translation of `plano_analise.md`, the frozen file
> (Portuguese; its SHA-256 is in `congelamento.json`). The translation is not part of the frozen set. If the
> two versions differ, **the Portuguese original prevails**. File names, condition names and identifiers are
> kept in the original (e.g. `sem_recuperacao`), with an English gloss on first use. Decimal commas of the
> original are written here as decimal points.

**Status: approved by the author and frozen on 13/11/2026.** `congelar.py` recorded the date and the SHA-256
of the files listed in section 10 in `congelamento.json`; `python congelar.py --conferir` confirms that nothing
has changed before each test run. From here on, no rule changes without a dated deviation note (section 11).
Anything not stated here is **exploratory** analysis and is labelled as such in the article.

## 1. Questions and hypotheses

| | Question / hypothesis | Pre-specified contrast |
|---|---|---|
| RQ1 | Accuracy gap between local open-weight models and APIs | C1 |
| **H1** | With ideal retrieval, the gap between open-weight models and APIs **shrinks** relative to the best automatic retrieval | C1: difference of the gaps (ideal × automatic) |
| RQ2 | Cost and latency per answer; Pareto frontier | C5 |
| RQ3 | How much of the loss comes from retrieval and how much from the model | C3 |
| **H2** | Section-based chunking outperforms fixed windows (recall@k and final accuracy) | C2 |
| RQ4 / **H3** | Numeric, table and arithmetic questions concentrate the errors | C4 |
| **H4** | At least one local configuration lies on the accuracy × cost Pareto frontier | C5 |

## 2. Sets

- **Test:** `dados/freqa_v1/teste.jsonl`. 200 companies and 3,458 questions, all confirmed in the document
  text (`consolidar_freqa.py`). Used only once, with everything frozen.
- **Development:** `dados/freqa_v1/dev.jsonl` (34 companies, 585 questions). All choices were made here. No
  development figure enters the main results.
- **Retrieval without a generator:** the 11,612 confirmed questions, minus the development ones.

## 3. Models and conditions

- **Generators:** Qwen 3.5 4B and 9B and Gemma 4 12B (q4_K_M, Ollama, temperature 0, seed 20261112, reasoning
  off, JSON output); Claude Haiku 5.5 (reasoning off), Sonnet 5.5 (`between_tools`) and Opus 5.5 (effort
  `low`). Batch API, no fallback. Versions and dates recorded with each answer.
- **Prompt:** `prompts/resposta_v2.md`.
- **Conditions:**
  1. `sem_recuperacao` (no retrieval);
  2. `bm25_janela` (BM25 over fixed windows);
  3. `bm25_secao` (BM25 over sections);
  4. `automatica` (automatic: the best retrieval chosen on the development set, `perguntas/condicao_automatica.json`):
     dense Qwen3-Embedding 4B, section chunking, k = 5 (R@5 0.94 on the development set; same k as BM25);
  5. `ideal` (the correct section, up to 4,000 words).

## 4. Outcomes

**Primary:** exact accuracy per question (0/1), as in `avaliar.pontuar`:
- numbers equal up to display rounding (|Δ| ≤ 0.005 or relative ≤ 10⁻⁵);
- entities with token F1 ≥ 0.8, ignoring legal form and nicknames;
- yes/no by the first word, and "não informado" ("not reported") does **not** count as "não" ("no");
- unanswerable questions: correct if the model abstains or denies existence.

**Secondary:**
- tolerant accuracy (relative error ≤ 1%, scales written in words);
- correct cited section (conditions 3–5 only);
- **hallucination:** invented value or name on unanswerable questions;
- latency p50/p95;
- cost per thousand questions.

**Failures:** invalid JSON, refusal or error counts as an **error** in accuracy and is reported separately
(rate per model).

## 5. Main analysis

**Mixed-effects logistic regression.** Accuracy ~ model × condition + question type, with a random intercept
per company (and per question, if it converges). Effects reported as differences in marginal probability
with 95% CI.

Implementation: `statsmodels` (BinomialBayesMixedGLM) or, if it does not install on Python 3.15,
`lme4::glmer` in R. The choice of tool does not change the model.

## 6. Pre-specified contrasts (all paired on the same questions)

- **C1 (RQ1, H1).** For each (local, API) pair, the accuracy difference in conditions 4 and 5. H1 is supported
  if the mean local–API gap in condition 5 is smaller than in condition 4, with the 95% CI of the difference of
  the gaps (bootstrap by company) excluding zero.
- **C2 (H2).** `bm25_secao` × `bm25_janela`, per model (6 tests).
- **C3 (RQ3).** `ideal` × `automatica` (loss attributable to retrieval) and `automatica` × `bm25_secao`
  (gain from the retriever), per model.
- **C4 (H3).** Accuracy by type group:
  - **numeric, from tables:** capital, employees, shareholders, free float, ownership stake, compensation,
    members;
  - **arithmetic:** average compensation;
  - **entity or existence:** auditor, committee;
  - **abstention:** unanswerable.

  Test of the group × condition interaction in the mixed model.
- **C5 (RQ2, H4).** Pareto frontier of accuracy (condition 4) × cost per thousand questions and × p50
  latency. H4 is supported if at least one local configuration is not dominated.

**Paired tests:** exact McNemar (two-sided) for each contrast in C1–C3, with **Holm correction** within each
family (C1, C2, C3). α = 0.05.

**Accuracy CI:** bootstrap by company, 2,000 resamples, seed 20261112.

## 7. Retrieval without a generator (RQ3, H2)

Recall@1/3/5/10 and MRR@10 of the relevant chunk (covers the expected section and contains the value with a
nearby label):
- retrievers: BM25 (with and without plural reduction), BGE-M3, Qwen3-Embedding 4B, hybrids (RRF k = 60);
- chunking: section and fixed window (300 words, overlap of 50).

Excluded: unanswerable questions and committee questions whose answer is "no" (no chunk "contains" the
answer). Differences: bootstrap by company; McNemar on recall@5 between section and window.

## 8. Cost and latency

- **API:** cost = measured tokens (`usage`) × official list price on the run date, with Batch. Latency
  measured in direct mode (calibration and variability); Batch does not measure latency.
- **Local:** latency measured in batches on the MacBook Air M5 16 GB, on mains power, with pauses. Cost =
  machine time × declared average power × electricity tariff (source and value stated in the article).
  Hardware amortisation in a sensitivity analysis.

## 9. Variability and error analysis

- **API variability:** 300 test questions, sampled by type, × 3 repetitions × 3 models in condition 4.
  Reported: agreement between repetitions (% identical and Fleiss' κ on accuracy) and the spread of accuracy.
  The local models are deterministic (temperature 0, fixed seed); this is checked on 50 repeated questions.
- **Sensitivity to wording (included on 12/11/2026, before the freeze):** each question type has 3 fixed
  paraphrases, and the main run uses one of them per question, drawn by the content hash. The subset
  `dados/freqa_v1/parafrases.jsonl` (`gerar_parafrases.py`) has 350 test questions, 25 per type and at most
  one per company in each type (163 companies), with the 2 unused paraphrases (700 variants). The 3rd wording
  is the answer from the main run. The 6 models run under the `automatica` and `ideal` conditions, stored in
  `resultados/execucoes_parafrases/`. Under `automatica`, the wording changes both retrieval and reading;
  under `ideal`, only reading. Reported per model × condition:
  - accuracy per wording and the range (highest − lowest), with bootstrap-by-company CI;
  - **consistency**: % of questions with the same outcome (correct or wrong) across the 3 wordings;
  - Cochran's Q test (3 paired wordings), with Holm across the 12 model × condition combinations.

  For the APIs, part of the difference between wordings is run-to-run variation. Therefore consistency
  across wordings is compared with consistency across repetitions of the same request (variability, above).
  The analysis is secondary: it does not change the primary outcome or contrasts C1–C5.
- **Error taxonomy (author, manual):** 150 errors sampled from conditions 4 and 5, stratified by model.
  Closed categories:
  - retrieval failed;
  - table reading;
  - arithmetic;
  - unit or scale;
  - answer format;
  - debatable gold answer;
  - other.

  The article has a single author. If a colleague annotates a subsample as a second annotator (credited in the
  acknowledgements), Cohen's κ is reported; otherwise, single annotation is a stated limitation.

## 10. Frozen files (SHA-256 recorded at the freeze)

- `dados/freqa_v1/teste.jsonl` and `dev.jsonl`
- `dados/freqa_v1/parafrases.jsonl` (wording-sensitivity subset)
- `dados/reconstituidos_2025.jsonl`
- `prompts/resposta_v2.md`
- `perguntas/condicao_automatica.json`
- `rodar.py`, `rodar_api.py`, `indexar.py`, `denso.py`, `avaliar.py`, `avaliar_recuperacao.py`

## 11. Deviations

Any change after the freeze is recorded here, with date, reason and effect, and is cited in the article.
