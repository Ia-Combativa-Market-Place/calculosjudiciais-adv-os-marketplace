---
name: calculo-atrasados-inss
description: >
  CALCULO-ATRASADOS-INSS — Calcula atrasados de beneficio
  previdenciario ou assistencial (concessao retroativa, revisao,
  restabelecimento) pelo Manual CJF (ed. jul./2026) e Tema 905 STJ.
  Ate 11/2021: INPC desde 09/2006 (IGP-DI 05/1996-08/2006) ou IPCA-E
  (LOAS) + juros 1% am ate 06/2009, 0,5% ate 04/2012 e poupanca depois;
  Selic de 12/2021 a 08/2025 (EC 113); desde 09/2025 ate a expedicao,
  INPC + taxa legal com deducao do INPC (Tema 1.419 STF); EC 136 depois.
  Juros desde a citacao. NUNCA gera indice de cabeca —
  consulta scripts/data/indices/. Use quando o advogado precisar
  quantificar atrasados em acao previdenciaria, conferir conta de
  liquidacao do INSS ou preparar cumprimento de sentenca/RPV.
---

# CALCULO-ATRASADOS-INSS — Atrasados Previdenciarios em Juizo

## 1. ESCOPO

Calcula **atrasados de beneficio previdenciario** apos sentenca
concessiva, revisao ou restabelecimento. Aplica o **Manual de
Calculos da Justica Federal (CJF)** — fonte oficial vinculante na JF.

Produz:

- Parcelas mensais devidas (DIB → data calculo)
- Correcao parcela a parcela: INPC (previdenciario) ou IPCA-E/IPCA-15
  (assistencial) — Tema 905 STJ; Manual CJF ed. jul./2026
- Juros por regime temporal (1% / 0,5% / poupanca / Selic / taxa legal)
- Total devido para RPV ou precatorio
- Honorarios sucumbenciais sobre os atrasados (regra: ate a sentenca)

NAO calcula: RMI (`calculo-rmi-beneficio`), reajuste de beneficio em
manutencao, atrasados de servidor (RPPS).

---

## 2. INPUT NECESSARIO

Perguntar (ou extrair):

1. **Tipo de acao e natureza:** concessao, revisao, restabelecimento
   ou tutela; previdenciario (RGPS) ou assistencial (BPC/LOAS)
2. **DIB judicial** (Data de Inicio do Beneficio fixada na sentenca)
3. **DCB** (Data de Cessacao do Beneficio — se restabelecimento)
4. **RMI ja calculada** (vide `calculo-rmi-beneficio`)
5. **Reajustes anuais aplicaveis** (INPC do periodo — Lei 11.430/06)
6. **Data da citacao** (termo inicial dos juros — Sum. 204 STJ)
7. **Data do calculo** (DD/MM/AAAA) — limita toda fatia
8. **Tipo de pagamento previsto:** RPV (ate 60 SM) ou precatorio

---

## 3. PROCESSAMENTO

### 3.1 Gerar parcelas mes a mes

```
Para cada mes entre DIB e data_calculo:
  parcela_mensal = RMI × (reajustes_acumulados_INPC ate o mes)
  registrar (mes/ano, valor_devido)
```

**Reajuste anual**: 1º de janeiro de cada ano pelo INPC do INSS (Lei
11.430/06). 13o salario integral em dezembro.

### 3.2 Correcao monetaria parcela a parcela (Tema 905 STJ)

REGRA DAS FATIAS: cada fatia termina em min(fim do regime,
data_calculo); parcela nascida depois do fim de uma fatia NAO recebe
aquela fatia (fator 1, juros zero).
```
Para CADA parcela:
  indice = INPC (previdenciario; inpc-mensal.json)
           ou IPCA-E (assistencial; ipca-e-mensal.json)
  fim1 = min(11/2021, data_calculo)
  fator = indice acumulado do mes da parcela ate fim1  # 1 se nasceu depois
  parcela_corrigida = parcela_mensal × fator
  # 12/2021 a 08/2025: so Selic (3.4), sem outro indice (Nota 5)
  # 09/2025 ate a expedicao: INPC (assistencial: IPCA-15) sobre principal
  #   e juros acumulados; expedicao em diante: EC 136 (rpv-precatorio)
```

**Base legal:** Tema 905 STJ; Manual CJF (ed. jul./2026), item 4.3.1.1:
INPC desde 09/2006 (art. 41-A Lei 8.213), IGP-DI de 05/1996 a 08/2006,
antes a tabela historica (IPC-R, URV, IRSM...); assistencial = IPCA-E
(Nota 3). Tema 810 STF afasta a TR.

### 3.3 Juros — regime temporal

| Periodo | Regra de juros |
|---------|----------------|
| Ate 06/2009 | 1% ao mes simples (DL 2.322/87) |
| 07/2009 a 04/2012 | 0,5% ao mes simples (art. 1º-F Lei 9.494, red. Lei 11.960/2009) |
| 05/2012 a 11/2021 | Poupanca (Lei 12.703/2012; Tema 905), sem a TR |
| 12/2021 a 08/2025 | Selic única, soma simples (EC 113 art. 3º); a de 08/2025 entra em 09/2025 |
| 09/2025 até a expedição | Taxa legal com dedução do INPC (ARE 1.557.312, Tema 1.419; Manual 4.3.2, Nota 3), a de cada mês entra no seguinte; LOAS: SGS 29543 |
| Expedição em diante | EC 136 + Res. CJF 983/2026 — ver `calculo-rpv-precatorio` |

**Termo inicial:** juros desde a **CITACAO** (CPC art. 240 + Sum. 204
STJ [VERIFICAR]).

### 3.4 Calculo dos juros

```
Por parcela (meses inteiros; exclui o mes inicial, inclui o da
conta: Manual 4.1.3 Nota 5, via 4.3.2):
  ate 06/2009: juros = parcela_corrigida × 1% × meses (simples)
  07/2009 a 04/2012: + parcela_corrigida × 0,5% × meses
  05/2012 a 11/2021: + parcela_corrigida × soma(poupanca_mes)

  12/2021 a 08/2025 (EC 113 art. 3º):
    ini = max(12/2021, mes da parcela)
    fim = min(08/2025, mes anterior ao do calculo); zero se ini > fim
    selic = base × soma(selic_mes de ini a fim)  # simples, Nota 4 a
    # base: valor em 11/2021 ou parcela; Selic do mes entra no
    # seguinte (Nota 4 b); colunas separadas (Nota 5)

  09/2025 ate a expedicao (Tema 1.419):
    ini = max(09/2025, mes da parcela); fim = mes anterior ao calculo
    fator = INPC de ini a fim
    ini_j = max(ini, inicio dos juros); zero se ini_j > fim
    juros_tl = principal × fator × soma(taxa legal INPC de ini_j a fim)
    total = (principal + juros ate 08/2025) × fator + juros_tl
```

### 3.5 Honorarios sucumbenciais

- CPC art. 85 §3º: 10-20% sobre a condenacao
- **Sum. 111 STJ:** nao incidem sobre prestacoes vencidas apos a
  sentenca → base = atrasados ATE A SENTENCA

### 3.6 RPV ou precatorio

- **RPV federal:** ate 60 SM (CF 100 §3º; Lei 10.259/01 art. 17),
  pelo valor atualizado ate a transmissao (Res. CJF 983 art. 3º §4º);
  acima, precatorio. Um RPV por beneficiario
- EC 136 desde max(expedição, 09/2025) ([VERIFICAR] ADI 7873).

---

## 4. OUTPUT — Memoria de Calculo

```markdown
## Memoria de calculo — atrasados INSS

**Beneficio:** [tipo + RMI R$ ___]
**DIB judicial:** [DD/MM/AAAA]
**Data citacao:** [DD/MM/AAAA] (termo inicial juros)
**Data calculo:** [DD/MM/AAAA]
**Periodo:** [N] meses + 13o salario × [N anos]

---

### Tabela 1 — Parcelas mensais (sem correcao/juros)

| Mes/Ano | RMI base | Reajuste acum (INPC) | Parcela devida |
|---------|----------|----------------------|----------------|
| [mes 1] | R$ ___ | 1,0000 | R$ ___ |
| Dezembro [ano] | R$ ___ | _____ | R$ ___ + 13o R$ ___ |
| ... | ... | ... | ... |
| **TOTAL nominal** | | | **R$ ___** |

---

### Tabela 2 — Correcao ate 11/2021 (Tema 905 STJ): [INPC previdenciario | IPCA-E assistencial]

| Parcela | Valor nominal | Indice ate min(11/2021, data_calculo); — se posterior | Valor corrigido |
|---------|---------------|------------------|-----------------|
| [mes 1] | R$ ___ | _____ | R$ ___ |
| ... | ... | ... | ... |
| **TOTAL corrigido** | **R$ ___** | | **R$ ___** |

**FONTE OBRIGATORIA:** Manual de Calculos da Justica Federal — CJF
https://www.cjf.jus.br/

---

### Tabela 3 — Juros (regime temporal)

| Parcela | Regime | Taxa | Meses | Juros |
|---------|--------|------|-------|-------|
| [parcela ate 30/06/2009] | 1% am simples | 1% | _____ | R$ ___ |
| [05/2012 -> 11/2021] | Poupanca (art. 1º-F), sem TR | _____ | _____ | R$ ___ |
| [07/2009 -> 04/2012] | 0,5% am simples | 0,5% | _____ | R$ ___ |
| [12/2021 ou nascimento -> 08/2025] | Selic (EC 113), soma simples | _____ | _____ | R$ ___ |
| [09/2025 -> expedicao] | Taxa legal com deducao do INPC | _____ | _____ | R$ ___ |
| **TOTAL juros** | | | | **R$ ___** |

**Termo inicial juros:** citacao [DD/MM/AAAA] (CPC 240 + Sum. 204 STJ)
Do inicio da EC 136: `calculo-rpv-precatorio`.

---

### Totalizacao

| Verba | Valor |
|-------|-------|
| Atrasados corrigidos | R$ ___ |
| Juros de mora | R$ ___ |
| **TOTAL DEVIDO** | **R$ ___** |
| Honorarios 10-20% (Sum. 111 STJ) | R$ ___ |
| Custas | R$ ___ |

---

### Forma de pagamento

| Cenario | Modalidade |
|---------|-----------|
| Total <= 60 SM federal | RPV |
| Total > 60 SM federal | Precatorio |

**Limite RPV [ano]:** R$ ___ (60 × SM vigente)
**Total calculado:** R$ ___
**Modalidade:** [RPV | PRECATORIO]
```

---

## 5. FUNDAMENTACAO LEGAL

| Norma | Cobertura |
|-------|-----------|
| Lei 8.213/91 art. 41 | Reajuste de beneficio em manutencao |
| Lei 8.213/91 art. 41-A (Lei 11.430/06) | INPC: reajuste anual e correcao dos atrasados previdenciarios |
| Lei 11.960/09 art. 5º | Juros da poupanca (art. 1º-F Lei 9.494); TR como correcao inconstitucional |
| Tema 810 STF (RE 870.947) | Afasta a TR como correcao |
| Tema 905 STJ | Ate 11/2021: INPC (previdenciario) ou IPCA-E (assistencial) + juros da poupanca |
| Sum. 111 STJ | Honorarios sobre atrasados ate a sentenca |
| Sum. 204 STJ | Juros previdenciarios desde citacao |
| CF art. 100 | RPV e precatorio |
| Lei 10.259/01 art. 17 | RPV federal — limite 60 SM |
| CPC art. 525 | Cumprimento de sentenca contra Fazenda |
| EC 113/2021 art. 3º | Selic única contra a Fazenda desde 12/2021 |
| ARE 1.557.312 (Tema 1.419 STF) | Desde 09/2025, pré-requisitório: INPC + taxa legal com dedução do INPC |
| EC 136/2025 + Res. CJF 983/2026 | Requisitório: IPCA + 2% a.a. ou Selic sobre o consolidado, o menor ([VERIFICAR] ADI 7873) |
| Manual CJF (ed. jul./2026) | Itens 4.3.1.1 e 4.3.2 (Res. CJF 990/2026) |

---

## 6. AVISOS OBRIGATORIOS NO OUTPUT

```
⚠️ VALIDACAO OBRIGATORIA ANTES DE PROTOCOLAR:

1. Manual de Calculos do CJF (ed. jul./2026) e a fonte VINCULANTE
   na JF. Conferir versao vigente em https://www.cjf.jus.br

2. Indices so ate o range_final de scripts/data/indices/;
   depois disso, conferir no IBGE (INPC/IPCA-E) e no BCB (SELIC).

3. Juros SEGMENTADOS (1% / 0,5% / poupanca / Selic / taxa legal
   INPC / EC 136), cada fatia limitada a data_calculo.

4. 13o: 1/12 por mes devido; integral em dezembro.

5. TUTELA ANTECIPADA: parcelas ja pagas por tutela NAO sao
   atrasados. Calcular apenas o GAP.
```

---

## 7. INTEGRACAO

**Upstream:**
- `calculo-rmi-beneficio` (fornece RMI base)
- `classificar-tipo-calculo` (roteador)

**Downstream:** `protocolo-p4-calculos` (auditoria R1-R4)

**Cross-link (sugestao soft):**

```markdown
## 💡 Proximos passos opcionais

| Proximo passo | Comando | Plugin |
|---|---|---|
| Cumprimento de sentenca contra INSS | /execucao cumprimento-sentenca | execucao-adv-os |
| Peticao de RPV / Precatorio | /previdenciario peticao-rpv-precatorio | previdenciario-adv-os |
| Pedido de tutela de urgencia para implantacao | /execucao pedido-tutela-urgencia | execucao-adv-os |
```

---

## 8. PROIBICOES

1. **NUNCA** gerar indice numerico de cabeca — sempre
   consultar `scripts/data/indices/`.
2. **NUNCA** aplicar juros uniformes — separar por periodo
   (1% / poupanca / SELIC).
3. **NUNCA** aplicar TR como correcao (Tema 810 STF).
4. **NUNCA** calcular honorarios sobre parcelas posteriores a
   sentenca (Sum. 111 STJ).
5. **NUNCA** ignorar tutela antecipada (parcelas ja pagas).
6. **NUNCA** usar IGP-M nem IPCA-E em beneficio previdenciario:
   INPC (IGP-DI so de 05/1996 a 08/2006); de 12/2021 a 08/2025 so Selic.
7. **NUNCA** somar atrasados de varios beneficiarios para definir
   RPV/precatorio — cada beneficiario tem seu limite (sucessores
   contam separadamente).
8. **NUNCA** aplicar contra o INSS, na previdenciaria, a taxa legal da
   SGS 29543 (deduz o IPCA-15): a dele deduz o INPC (Manual 4.3.2).
