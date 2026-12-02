---
name: parser-auditor-pjecalc
description: >
  PARSER-AUDITOR-PJECALC — Killer feature do plugin. Le PDF do PJE-Calc
  Cidadao (qualquer versao 2.x.x) via script Python local
  (scripts/parsers/pjecalc_pdf_parser.py) e devolve dois blocos: (1)
  resumo estruturado do calculo (metadata, verbas, totais, criterios) e
  (2) auditoria automatica com checks de conformidade legal — ADC 58/59
  STF, Lei 14.905/2024, Sumula 368 TST itens IV/V, IRPF Lei 7.713/88 art
  12-A, deducao de contribuicao social antes dos juros, conferencia de
  indices contra o cache local. Use SEMPRE que o usuario disser
  "auditar PJE-CALC", "PDF do PJE", "calculo do PJE-CALC esta certo",
  "PJE-CALC errado", "/auditar-pjecalc", anexar PDF do PJE-Calc ou
  passar caminho de arquivo PJE-Calc.
---

# PARSER-AUDITOR-PJECALC — Auditor Automatico do PJE-Calc Cidadao

## 1. ESCOPO

PJE-Calc Cidadao e o gerador oficial CSJT/CNJ da liquidacao
trabalhista. Esta skill le o PDF local, estrutura metadata, verbas e
criterios, audita matematica e fundamentacao, quantifica divergencias
(R$) e entrega memoria pronta pra impugnacao (CLT 879 § 2º — 8 dias).

NAO substitui contadoria — poupa o advogado de conferir pagina por pagina.

## 2. INPUT NECESSARIO

| Campo | Obrigatorio | Observacoes |
|---|---|---|
| `pdf_path` | sim | Caminho absoluto do PDF (PJE-Calc Cidadao 2.x.x) |
| `parametros_sentenca` | desejavel | Para auditoria comparativa: indice de correcao, marco juros, periodo, verbas deferidas |
| `polo_cliente` | desejavel | reclamante \| reclamado — molda o framing do output |
| `calculo_referencia_path` | opcional | Outro PDF/texto pra auto-disparar `comparador-calculos` |

Se faltar `parametros_sentenca`, ainda assim audita os checks
estruturais (ADC 58/59, Sum. 368 TST, IRPF, juros pos-deducao
INSS) — sao independentes da sentenca.

## 3. PROCESSAMENTO

### Passo 1 — Execucao do parser Python

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/parsers/pjecalc_pdf_parser.py" "<pdf_path>"
```

Windows: `py -3`, **nunca** `python3` (README, secao Windows).

O parser tenta `pdfplumber`, `PyPDF2` e `pdftotext`, fica com o texto
de menos U+FFFD (`qualidade_extracao`) e devolve JSON no stdout. Sem
extrator → `pip install pdfplumber` (README, secao Windows).

### Passo 2 — Validacao do parse

- `metadata.processo` ausente → layout nao reconhecido: texto bruto + aviso
- `resumo.verbas` vazia → "Resumo do Calculo" nao achado: conferir pag. 3-5
- `criterios` vazio → versao antiga do PJE-Calc? auditoria parcial
- **VERIFICAR** (criterios ilegiveis; ADC/IPCA-E/SELIC sem datas; ADC,
  Sum. 368, IRPF ou Lei 14.905 negada na frase)
  → "conferir no bloco Criterio de Calculo", **nunca** ausente nem OK
- `resumo.total_geral` null → linha Total nao localizada; nao usar a soma

### Passo 3 — Auditoria automatica (checklist canonico)

#### Check 1 — ADC 58/59 STF + Lei 14.905/2024 (correcao + juros)
- Pre-ajuizamento com **IPCA-E + juros do art. 39 caput Lei
  8.177/91 (TRD acumulada)** → OK; sem esses juros, salvo titulo
  diverso → 🔴 ALERTA. 🟢 so com evidencia dos juros TRD (ou da
  excecao do titulo): 100, IPCA-E 0, TRD 1% → 101,00, nao 100,00
- Se `criterios.indice_correcao_pos` mencionar **Selic a partir
  do ajuizamento** ATE 29/08/2024 → OK
- Se ha verba com periodo posterior a 30/08/2024 e `criterios.
  fundamento_juros_pos_2024` NAO menciona CC 406 §1º
  (Lei 14.905/2024) → 🔴 ALERTA
- TR como correcao, ou taxa antiga → 🔴 ALERTA grave (TRD so
  como juros pre-judiciais)

#### Check 2 — Sumula 368 TST itens IV/V (contribuicao social)
- Contribuicao previdenciaria deduzida ANTES dos juros → OK
- Contribuicao deduzida DEPOIS dos juros → 🔴 ALERTA
  (sobrevaloriza juros, prejudica reclamado)
- Sem deducao de previdenciaria do empregado → 🔴 ALERTA

#### Check 3 — IRPF (Lei 7.713/88 art. 12-A + IN RFB 1500)
- IRPF aplicado pela **tabela progressiva acumulada** (regime
  de competencia) e nao mes a mes → OK
- IRPF aplicado mes-a-mes (regime de caixa) sobre verbas em
  atraso → 🔴 ALERTA (Sum. 368 TST item II +
  REsp 1118429 [VERIFICAR] rito repetitivo)

#### Check 4 — Juros pos-deducao de contribuicao social
- Juros sobre base APOS deducao da previdenciaria do empregado → OK
- Juros sobre valor BRUTO antes da deducao → 🔴 ALERTA

#### Check 5 — Indices conferem com cache local
- Cruzar cada indice do calculo com `scripts/data/indices/<indice>-mensal.json`
- Fora do range_final da tabela → 🟡 AVISO (validar via url_oficial)
- Divergencia > 0.05 p.p. do cache → 🔴 ALERTA (provavel digitacao errada)

#### Check 6 — Marcos intertemporais (ajuizamento e 30/08/2024)
- Mesmas fatias do Check 1 para toda verba, pre ou pos-Reforma
  (ADC 58/59): IPCA-E + juros TRD ate o ajuizamento; Selic simples, sem
  correcao a parte, ate 29/08/2024; IPCA + taxa legal desde 30/08/2024
- 1% am apos o ajuizamento, ou Selic sem corte em 30/08/2024 → 🔴 ALERTA

#### Check 7 — Aliquota INSS empresarial
- Confirmar `criterios.aliquota_inss_empresa` = 0.20 (default)
- Se especial (entidade beneficente, MEI, etc) → exigir
  fundamentacao

#### Check 8 — Total bruto vs Total geral
- `soma_verbas` == `total_geral` e `sum(valor_corrigido) + sum(juros)`
  == `total_geral` (tolerancia R$ 1,00 cada)

### Passo 4 — Quantificar divergencias

Para cada 🔴 ALERTA, estimar **gap em R$** contra o calculo
correto (ex.: juros sobre bruto, nao pos-INSS → R$ 1.247,33 a maior).

### Passo 5 — Sugestao de proximos passos

- 0 alertas → 🟢 aceitavel, impugnacao apenas formal
- 1-2 alertas pontuais → 🟡 impugnar topicos especificos
- 3+ estruturais → 🔴 impugnacao completa + novos calculos

## 4. OUTPUT

```markdown
## 📊 Auditoria PJE-Calc — Processo {{numero}}

**Calculo nº:** [786]
**Versao PJE-Calc detectada:** [2.13.2]
**Reclamante:** [...]
**Reclamado:** [...]
**Periodo:** [06/01/2020 a 28/07/2022]
**Data liquidacao:** [31/05/2025]
**Polo cliente:** [{{POLO}}]

### Resumo do Calculo

| Verba | Valor Corrigido | Juros | Total |
|---|---:|---:|---:|
| ADICIONAL DE INSALUBRIDADE 20% | R$ 6.757,70 | R$ 279,37 | R$ 7.037,07 |
| ... | ... | ... | ... |
| **TOTAL GERAL** | **R$ ...** | **R$ ...** | **R$ ...** |

### Criterios Aplicados

| Item | Valor |
|---|---|
| Ajuizamento | [10/10/2022] |
| Pre-ajuizamento | IPCA-E + juros TRD ate 09/10/2022 |
| Indice pos-ajuizamento | Selic simples de 10/10/2022 a 29/08/2024 |
| Desde 30/08/2024 | IPCA + taxa legal BCB SGS 29543 (soma simples) |
| Sumula aplicada | Sumula 381 TST |
| Aliquota INSS empresa | 20% |
| Marco juros pos Lei 14.905 | 30/08/2024 |
| Fundamento juros pos-2024 | CC 406 §§1º e 3º (Lei 14.905/2024) |

### ✅ Checklist de Auditoria

| # | Check | Status | Observacao |
|---|---|---|---|
| 1 | ADC 58/59 STF | 🟢 OK | Fatias do Check 1 conferidas |
| 2 | Sumula 368 TST IV/V (INSS) | 🟢 OK | Deducao antes dos juros |
| 3 | IRPF tabela acumulada | 🟢 OK | Lei 7.713/88 art 12-A |
| 4 | Juros pos-deducao INSS | 🟢 OK | |
| 5 | Indices x cache local | 🟢 OK | selic-mensal.json, taxa-legal-cc406.json |
| 6 | Marcos ajuizamento e 30/08/2024 | 🟢 OK | |
| 7 | Aliquota INSS empresa | 🟢 OK | 20% |
| 8 | Aritmetica | 🟢 OK | Tolerancia R$ 1,00 |

### 🔴 Alertas Detectados

[lista de alertas, ou "Nenhum alerta — calculo aceitavel."]

### 💰 Impacto Financeiro Estimado das Divergencias

[ se ha alertas: tabela quantificando R$ a mais/a menos por alerta ]

### 📝 Sugestao de Proximo Passo

[🟢 aceitar / 🟡 impugnar topicos / 🔴 impugnar completo + novos calculos]

### Modelo de manifestacao (esqueleto)

```
EXMO. SR. DR. JUIZ DA ___ VARA DO TRABALHO DE [CIDADE/UF]

Processo: {{numero}}

[{{POLO}}], ja qualificado(a), vem, no prazo do art. 879 § 2º
da CLT (8 dias), MANIFESTAR-SE SOBRE OS CALCULOS DE LIQUIDACAO:

[premissas + alertas detectados acima + pedido de retificacao]
```

> ⚠️ **Validar contra fonte oficial antes de protocolar.** Esta
> auditoria automatizada nao substitui contadoria judicial nem
> revisao do advogado responsavel.
```

## 5. FUNDAMENTACAO LEGAL

- **CLT 879 e § 2º** — liquidacao + prazo 8 dias
- **Lei 8.177/91 art. 39 caput** — juros pre-judiciais (TRD
  acumulada) + IPCA-E (TST, SBDI-1, E-ED-RR-713-03.2010.5.04.0029
  (j. 17/10/2024; conferir no portal do TST antes de citar em peça))
- **CF 100** — precatorios
- **ADC 58 e 59 STF** (DJe 07/04/2021) — IPCA-E (+ juros art. 39 caput) ate ajuizamento + Selic apos
- **Lei 14.905/2024** — Taxa Legal CC 406 (vigencia 30/08/2024)
- **Sumula 368 TST** itens II, IV e V — INSS + IRPF
- **Lei 7.713/88 art. 12-A** — IRPF acumulado em RRA
- **REsp 1.118.429/SP [VERIFICAR]** (repetitivo) — competencia IRPF
- **CC 406 §§1º e 3º** (Lei 14.905) + **Res. CMN 5.171/2024** — taxa legal = série BCB SGS 29543, zero se negativa
- **NBC PP 01 (CFC)** — base pericia contabil

## 6. AVISOS OBRIGATORIOS NO OUTPUT

1. ⚠️ Validar contra fonte oficial; nao substitui contadoria
2. ⚠️ Prazo CLT 879 § 2º — 8 dias uteis (CLT 775)
3. ⚠️ Dobrar atencao nos alertas que favorecem a parte contraria
   (reclamado: INSS omitido, IRPF mes a mes; reclamante: verbas
   faltantes, indice ou juros errados)

## 7. INTEGRACAO

- **Upstream:** `calculos-master`, `calculos-onboarding`
- **Downstream auto:** `comparador-calculos` (se ha 2º calculo),
  `gestao-prazo-impugnacao` (8 dias CLT), `protocolo-p4-calculos`
- **Cross-link:** plugins da tabela abaixo

## 8. PROIBICOES

1. **Nunca** chamar API externa do PJE-CALC oficial em runtime
2. **Nunca** "lembrar" indice — sempre cruzar com cache local
3. **Nunca** apresentar valor final sem aviso de validacao
4. **Nunca** afirmar calculo correto sem rodar os 8 checks
5. **Nunca** ignorar alerta pequeno — quantificar gap em R$
6. **Nunca** modificar o PDF original
7. **Nunca** assumir versao sem `metadata.versao_pjecalc`
8. **Nunca** rodar sem o script do parser — abortar se faltar

## 💡 Proximos passos opcionais

| Proximo passo | Comando | Plugin |
|---|---|---|
| Comparar com calculo do reclamado/autor | `/comparar-calculos` | `calculosjudiciais-adv-os` (este) |
| Gerar peca de manifestacao | `/trabalhista manifestacao-calculos` | `trabalhista-adv-os` |
| Embargar execucao trabalhista | `/execucao embargos-execucao-trabalhista` | `execucao-adv-os` |
| Auditoria Suprema Corte R1-R4 da peca | `/ia-combativa suprema-corte-r1-r4` | `ia-combativa-adv-os` |
| Validar Sumula 368 TST citada | `/juris validar "Sumula 368 TST"` | `juris-adv-os` |

> Se plugin nao instalado, copiar memoria de auditoria acima e
> usar manualmente.
