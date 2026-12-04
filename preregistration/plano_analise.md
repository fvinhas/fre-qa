# Plano de análise do FRE-QA

**Estado: aprovado pelo autor e congelado em 13/11/2026.** O `congelar.py` gravou a data e o SHA-256 dos
arquivos listados na seção 10 em `congelamento.json`; `python congelar.py --conferir` confirma que nada mudou
antes de cada rodada do teste. Daqui em diante, nenhuma regra muda sem uma nota de desvio datada (seção 11).
Tudo que não estiver aqui é análise **exploratória** e aparece no artigo com esse rótulo.

## 1. Perguntas e hipóteses

| | Pergunta / hipótese | Contraste pré-especificado |
|---|---|---|
| RQ1 | Distância de acerto entre modelos abertos locais e APIs | C1 |
| **H1** | Com a recuperação ideal, a distância entre abertos e APIs **diminui** em relação à melhor recuperação automática | C1: diferença das distâncias (ideal × automática) |
| RQ2 | Custo e latência por resposta; fronteira de Pareto | C5 |
| RQ3 | Quanto da perda vem da recuperação e quanto vem do modelo | C3 |
| **H2** | Fragmentação por seção supera janela fixa (recall@k e acerto final) | C2 |
| RQ4 / **H3** | Perguntas numéricas, de tabela e de conta concentram os erros | C4 |
| **H4** | Ao menos uma configuração local está na fronteira de Pareto acerto × custo | C5 |

## 2. Conjuntos

- **Teste:** `dados/freqa_v1/teste.jsonl`. São 200 companhias e 3.458 perguntas, todas confirmadas no
  texto do documento (`consolidar_freqa.py`). Usado uma única vez, com tudo congelado.
- **Desenvolvimento:** `dados/freqa_v1/dev.jsonl` (34 companhias, 585 perguntas). Todas as escolhas foram
  feitas aqui. Nenhum número do desenvolvimento entra nos resultados principais.
- **Recuperação sem gerador:** as 11.612 perguntas confirmadas, menos as do desenvolvimento.

## 3. Modelos e condições

- **Geradores:** Qwen 3.5 4B e 9B e Gemma 4 12B (q4_K_M, Ollama, temperatura 0, semente 20261112,
  raciocínio desligado, saída JSON); Claude Haiku 5.5 (raciocínio desligado), Sonnet 5.5 (`between_tools`)
  e Opus 5.5 (esforço `low`). Batch API, sem fallback. Versões e datas gravadas em cada resposta.
- **Prompt:** `prompts/resposta_v2.md`.
- **Condições:**
  1. `sem_recuperacao`;
  2. `bm25_janela`;
  3. `bm25_secao`;
  4. `automatica` (melhor recuperação escolhida no desenvolvimento, `perguntas/condicao_automatica.json`):
     Qwen3-Embedding 4B denso, fragmentação por seção, k = 5 (R@5 0,94 no desenvolvimento; mesmo k do BM25);
  5. `ideal` (seção certa, até 4.000 palavras).

## 4. Desfechos

**Principal:** acerto exato por pergunta (0/1), conforme `avaliar.pontuar`:
- números iguais até o arredondamento de exibição (|Δ| ≤ 0,005 ou relativo ≤ 10⁻⁵);
- entidades com F1 de tokens ≥ 0,8, sem forma jurídica e sem apelidos;
- sim/não pela primeira palavra, e "não informado" **não** conta como "não";
- perguntas sem resposta: acerto se o modelo se abstém ou nega a existência.

**Secundários:**
- acerto com tolerância (erro relativo ≤ 1%, escalas por extenso);
- seção citada correta (só nas condições 3–5);
- **alucinação:** valor ou nome inventado nas perguntas sem resposta;
- latência p50/p95;
- custo por mil perguntas.

**Falhas:** JSON inválido, recusa ou erro conta como **erro** no acerto e é reportado à parte (taxa por
modelo).

## 5. Análise principal

**Regressão logística de efeitos mistos.** Acerto ~ modelo × condição + tipo de pergunta, com intercepto
aleatório por companhia (e por pergunta, se convergir). Efeitos reportados como diferenças de
probabilidade marginal com IC de 95%.

Implementação: `statsmodels` (BinomialBayesMixedGLM) ou, se não instalar no Python 3.15, `lme4::glmer`
no R. A escolha da ferramenta não muda o modelo.

## 6. Contrastes pré-especificados (todos pareados nas mesmas perguntas)

- **C1 (RQ1, H1).** Para cada par (local, API), a diferença de acerto nas condições 4 e 5. A H1 é apoiada
  se a distância média local–API na condição 5 for menor que na 4, com o IC de 95% da diferença das
  distâncias (bootstrap por companhia) excluindo zero.
- **C2 (H2).** `bm25_secao` × `bm25_janela`, por modelo (6 testes).
- **C3 (RQ3).** `ideal` × `automatica` (perda atribuível à recuperação) e `automatica` × `bm25_secao`
  (ganho do recuperador), por modelo.
- **C4 (H3).** Acerto por grupo de tipo:
  - **numérico de tabela:** capital, empregados, acionistas, ações em circulação, participação,
    remuneração, membros;
  - **conta:** remuneração média;
  - **entidade ou existência:** auditor, comitê;
  - **abstenção:** sem resposta.

  Teste da interação grupo × condição no modelo misto.
- **C5 (RQ2, H4).** Fronteira de Pareto de acerto (condição 4) × custo por mil perguntas e × latência
  p50. A H4 é apoiada se ao menos uma configuração local não for dominada.

**Testes pareados:** McNemar exato (dois lados) para cada contraste de C1–C3, com **correção de Holm**
dentro de cada família (C1, C2, C3). α = 0,05.

**IC de acerto:** bootstrap por companhia, 2.000 reamostragens, semente 20261112.

## 7. Recuperação sem gerador (RQ3, H2)

Recall@1/3/5/10 e MRR@10 do fragmento relevante (cobre a seção esperada e contém o valor com rótulo
próximo):
- recuperadores: BM25 (com e sem redução de plural), BGE-M3, Qwen3-Embedding 4B, híbridos (RRF k = 60);
- fragmentações: seção e janela fixa (300 palavras, sobreposição de 50).

Ficam de fora as perguntas sem resposta e as de comitê com resposta "não" (não há trecho que "contenha"
a resposta). Diferenças: bootstrap por companhia; McNemar no recall@5 entre seção e janela.

## 8. Custo e latência

- **API:** custo = tokens medidos (`usage`) × preço da tabela oficial na data da rodada, com Batch.
  Latência medida no modo direto (calibração e variabilidade); o Batch não mede latência.
- **Local:** latência medida em lotes no MacBook Air M5 16 GB, na tomada, com pausas. Custo = tempo de
  máquina × potência média declarada × tarifa de energia (fonte e valor declarados no artigo).
  Amortização do hardware em análise de sensibilidade.

## 9. Variabilidade e análise de erros

- **Variabilidade das APIs:** 300 perguntas de teste, sorteadas por tipo, × 3 repetições × 3 modelos na
  condição 4. Reporta-se o acordo entre repetições (% idênticas e κ de Fleiss sobre o acerto) e o
  desvio do acerto. Os modelos locais são deterministas (temperatura 0, semente fixa); isso é conferido em
  50 perguntas repetidas.
- **Sensibilidade à formulação (incluída em 12/11/2026, antes do congelamento):** cada tipo de pergunta
  tem 3 paráfrases fixas, e a rodada principal usa uma delas por pergunta, sorteada pelo hash do conteúdo.
  O subconjunto `dados/freqa_v1/parafrases.jsonl` (`gerar_parafrases.py`) tem 350 perguntas de teste,
  25 por tipo e no máximo uma por companhia em cada tipo (163 companhias), com as 2 paráfrases não usadas
  (700 variantes). A 3ª formulação é a resposta da rodada principal. Rodam os 6 modelos nas condições
  `automatica` e `ideal`, gravados em `resultados/execucoes_parafrases/`. Na `automatica`, a formulação muda
  a recuperação e a leitura; na `ideal`, só a leitura. Reporta-se, por modelo × condição:
  - o acerto por formulação e a amplitude (maior − menor), com IC por bootstrap por companhia;
  - a **consistência**: % das perguntas com o mesmo resultado (acerto ou erro) nas 3 formulações;
  - o teste Q de Cochran (3 formulações pareadas), com Holm nas 12 combinações modelo × condição.

  Nas APIs, parte da diferença entre formulações é variação de execução. Por isso a consistência entre
  formulações é comparada com a consistência entre repetições do mesmo pedido (variabilidade, acima).
  A análise é secundária: não muda o desfecho principal nem os contrastes C1–C5.
- **Taxonomia de erros (autor, manual):** 150 erros sorteados das condições 4 e 5, estratificados por
  modelo. Categorias fechadas:
  - recuperação falhou;
  - leitura de tabela;
  - conta;
  - unidade ou escala;
  - formato da resposta;
  - gabarito discutível;
  - outro.

  O artigo tem autor único. Se um colega anotar uma subamostra como segundo anotador (citado nos
  agradecimentos), reporta-se o κ de Cohen; sem isso, a anotação única entra como limitação declarada.

## 10. Arquivos congelados (SHA-256 gravado no congelamento)

- `dados/freqa_v1/teste.jsonl` e `dev.jsonl`
- `dados/freqa_v1/parafrases.jsonl` (subconjunto de sensibilidade à formulação)
- `dados/reconstituidos_2025.jsonl`
- `prompts/resposta_v2.md`
- `perguntas/condicao_automatica.json`
- `rodar.py`, `rodar_api.py`, `indexar.py`, `denso.py`, `avaliar.py`, `avaliar_recuperacao.py`

## 11. Desvios

Qualquer mudança depois do congelamento entra aqui, com data, motivo e efeito, e é citada no artigo.
