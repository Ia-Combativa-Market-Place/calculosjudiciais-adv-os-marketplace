---
name: calculo-rpv-precatorio
description: >
  CALCULO-RPV-PRECATORIO — Estrutura memoria de calculo de RPV
  (Requisicao de Pequeno Valor) e precatorio contra Fazenda Publica
  (CPC 534-535, CF 100, ADCT 97). Ate 12/2021 (Tema 905): INPC
  previdenciario, IPCA-E assistencial/adm.; Selic da EC 113 ate 08/2025;
  de 09/2025 a expedicao, correcao + taxa legal (Tema 1.419; Manual CJF
  jul./2026); depois, EC 136 + Res. CJF 983/2026: IPCA + 2% a.a. ou
  Selic sobre o consolidado, o menor. Define rito (RPV ate 60 SM
  federal, limites estaduais/municipais por lei local). NUNCA gera indices hardcoded — sempre consulta
  scripts/data/indices/*.json. Use quando o advogado mencionar
  "RPV", "precatorio", "execucao contra Fazenda", "cumprimento contra
  ente publico", "Uniao/Estado/Municipio", "expedir oficio
  requisitorio" ou variacoes.
---

# CALCULO-RPV-PRECATORIO — Cumprimento contra Fazenda Publica

## 1. ESCOPO

Skill estrutura memoria de calculo da fase de cumprimento de
sentenca contra **Fazenda Publica** (Uniao, Estados, DF, Municipios,
autarquias, fundacoes publicas) com expedicao de RPV ou Precatorio.

Cobre:
- Correcao pela natureza (Tema 905; Manual CJF ed. jul./2026): INPC
  previdenciario; IPCA-E/IPCA-15 assistencial/adm.; Selic tributario
- Juros por natureza e marcos (Lei 11.960/2009, EC 113, Tema 1.419,
  EC 136, Res. CJF 983/2026)
- Triagem RPV vs Precatorio conforme valor + ente
- Memoria pronta para expedicao do oficio requisitorio (CPC 535 §3º)

NAO cobre: requisicoes administrativas previas, FGTS, FUNRURAL,
verbas trabalhistas (essas podem ter regime proprio).

---

## 2. INPUT NECESSARIO

1. **Ente devedor** (Uniao / Estado-X / Municipio-Y / autarquia)
2. **Natureza do credito** (alimentar ou comum; tributario ou nao
   tributario) — define indices
3. **Valor da condenacao** + data-base + transito em julgado
4. **Houve impugnacao? Resultado?** (CPC 535)
5. **Lei local do teto de RPV** (se nao federal)
6. **Quantidade de exequentes** (RPV por credor se valor ≤ teto)
7. **Houve fracionamento indevido?** (CF art. 100 §8º)

---

## 3. PROCESSAMENTO — CHECKLIST

### 3.1 Definir indice de correcao ate 12/2021 (Tema 905 STJ)

| Natureza do credito | Indice aplicavel | Fonte |
|---|---|---|
| **Tributario** (repeticao indebito federal) | SELIC | scripts/data/indices/selic-mensal.json |
| **Previdenciario** (RGPS) | INPC desde 09/2006; IGP-DI 05/1996-08/2006 (Manual 4.3.1.1) | inpc-mensal.json, igpdi-mensal.json |
| **Nao tributario, alimentar** (assistencial, servidor) | IPCA-E | scripts/data/indices/ipca-e-mensal.json |
| **Nao tributario, comum** | IPCA-E (Tema 810) | scripts/data/indices/ipca-e-mensal.json |

### 3.2 Definir juros moratorios (Tema 905 STJ + marcos)

| Periodo | Juros aplicaveis |
|---|---|
| Ate 06/2009 | Previdenciária: 1% am (DL 2.322/87); demais: Manual 4.2.2 |
| 07/2009 a 04/2012 | 0,5% am simples (Lei 11.960/2009 art. 1º-F) |
| 05/2012 a 11/2021 | Poupança (Lei 12.703/2012) |
| 12/2021 a 08/2025 | Selic única, soma simples (EC 113 art. 3º); a do mês entra no seguinte (a de 08/2025 em 09/2025); consolidar em 12/2021 (Nota 5) |
| 09/2025 até a expedição | Previdenciária: INPC + taxa legal com dedução do INPC; assist./adm.: IPCA-15 + taxa legal SGS 29543 (Tema 1.419; Manual 4.2.2 e 4.3.2); a do mês entra no seguinte |
| Expedição -> pagamento (União, desde 09/2025) | IPCA sobre principal + juros e 2% a.a. simples só sobre o principal, OU Selic sobre o consolidado (principal + juros não Selic): o MENOR (Res. CJF 983 art. 7º §3º III). Selic nunca sobre juros Selic (§4º). Sem juros no art. 100 §5º CF (§2º) |
| Idem — Est./DF/Mun. (desde 08/2025) | ADCT 97 §§16 e 16-A; Res. 983 art. 7º §7º III |
| Tributário | Selic em todas as fases (art. 3º §2º) |

⚠️ Requisição federal com data-base entre 12/2021 e 08/2025: Selic até
08/2025 (Res. 983 art. 7º §3º II), depois §3º III. Estadual/municipal
expedido antes de 08/2025: Res. CNJ 303. Limite de RPV pelo valor
atualizado até a transmissão (art. 3º §4º). [VERIFICAR] ADI 7873.

### 3.3 Triagem RPV x Precatorio (CF 100 + leis especificas)

| Ente | Teto RPV padrao | Norma |
|---|---|---|
| Uniao | 60 SM (R$ depende ano-base) | Lei 10.259/2001 art. 17 §1º |
| Estados/DF | Lei estadual define (geralmente 40 SM, mas varia) | ADCT 97 + lei estadual |
| Municipios | Lei municipal define (geralmente 30 SM, mas varia) | ADCT 97 + lei municipal |

⚠️ Se nao houver lei estadual/municipal: aplica-se 40 SM (Estados) e
30 SM (Municipios) por forca do ADCT art. 87.

⚠️ **CF art. 100 §8º:** vedado fracionar a execucao para enquadrar
em RPV; em litisconsorcio, RPV por credor se valor ≤ teto.

### 3.4 Atualizar e compor

Fatiar pelos marcos de 3.2 (cada fatia, seu regime). Total =
principal corrigido + juros - pagamentos parciais (ver tabelas em 4).

---

## 4. OUTPUT — Memoria de Calculo

```markdown
## Memoria de Calculo — RPV / Precatorio

**Processo:** [numero]
**Exequente:** {{ADVOGADO_NOME}} (OAB/{{ADVOGADO_UF}} {{ADVOGADO_OAB}}) representando [parte]
**Executado:** [Uniao / Estado / Municipio / autarquia]
**Natureza:** [alimentar / comum] · [tributario / nao tributario]
**Juizo:** [vara/comarca/UF]

### Premissas

| Campo | Valor |
|---|---|
| Valor da condenacao | R$ [X] em [data-base] |
| Transito em julgado | [data] |
| Correcao ate 12/2021 (Tema 905) | [INPC previdenciario / IPCA-E assistencial-adm. / SELIC tributario] |
| Marco EC 113/2021 atravessa? | [sim/nao] — segmentar se sim |
| Teto RPV aplicavel | [X SM] = R$ [valor] (lei [Lei 10.259/2001 art. 17 ou estadual/municipal X]) |
| Lei estadual/municipal | [link] |

### Tabela 1 — Atualizacao monetaria

| Mes/Ano | Indice [INPC/IPCA-E/SELIC] | Acumulado | Valor corrigido |
|---|---|---|---|
| [data-base] | _____ | 1,000000 | R$ [valor original] |
| ... | _____ | _____ | _____ |
| 08/12/2021 (marco EC 113) | _____ | _____ | R$ ___ |
| 12/2021 -> 08/2025 | Selic (engloba juros, soma simples) | _____ | _____ |
| 09/2025 -> expedição | INPC (previd.) ou IPCA-15 | _____ | _____ |
| expedição -> pagamento | IPCA (2% a.a. na Tabela 2) | _____ | _____ |
| [data final] | _____ | _____ | **R$ ___** |

**Fonte:** scripts/data/indices/[inpc / ipca-e / selic]-mensal.json

### Tabela 2 — Juros moratorios

| Periodo | Taxa | Base | Juros |
|---|---|---|---|
| [transito] -> 29/06/2009 | 1% am / 6% aa (CC) | [base] | R$ ___ |
| 30/06/2009 -> 08/12/2021 | Poupanca | [base] | R$ ___ |
| 12/2021 -> 08/2025 | (englobado pela SELIC) | — | zero |
| 09/2025 -> expedição | taxa legal (INPC ou SGS 29543) | principal corrigido | R$ ___ |
| expedição -> pagamento | 2% a.a. simples; zero no art. 100 §5º CF | principal | R$ ___ |
| **Total juros separados** | | | **R$ ___** |

**O menor no período** (Res. CJF 983 art. 7º §3º III): V_ipca =
(principal + juros) × fator IPCA + principal × fator × 2%/12 por mês fora
da graça; V_selic = (principal + juros não Selic) × (1 + soma Selic) +
juros Selic. Vale o menor. O Prov. CNJ 207 art. 2º III compara no mês e
põe a Selic só sobre o principal: [VERIFICAR] se o tribunal o seguir.

**Fonte:** Tema 905 STJ + EC 113/2021 + Tema 1.419 STF + EC 136/2025 + Res. CJF 983/2026

### Triagem RPV vs Precatorio

| Calculo | Valor | Resultado |
|---|---|---|
| Valor final por exequente | R$ ___ | [< teto RPV / > teto = precatorio] |
| Salario minimo data-base | R$ ___ | [referencia] |
| Teto aplicavel | R$ ___ ([X SM]) | [norma] |

**CONCLUSAO:** [Expedir RPV / Expedir Precatorio]

Caminho: peticionar [CPC 535 §3º] requerendo expedicao do
[oficio requisitorio de RPV / precatorio] perante [orgao].

### Totalizacao

| Verba | Valor |
|---|---|
| Principal corrigido (Tabela 1) | R$ ___ |
| Juros ate 12/2021 + Selic + taxa legal (Nota 5) | R$ ___ |
| Juros EC 136 (Tabela 2; ou Selic sobre o consolidado, se menor) | R$ ___ |
| Pagamentos parciais (-) | -R$ ___ |
| **TOTAL EM [data]** | **R$ ___** |
```

---

## 5. FUNDAMENTACAO LEGAL

- **CF art. 100** + paragrafos — precatorios em geral
- **ADCT art. 87 e 97** — regime de RPV
- **CPC art. 534-535** — cumprimento de sentenca contra Fazenda
- **Lei 10.259/2001 art. 17** — RPV federal (60 SM)
- **Lei 12.153/2009** — juizado fazenda estadual/municipal
- **Lei 11.960/2009** — remuneracao da poupanca (vigente 30/06/2009 a 08/12/2021)
- **EC 113/2021** — SELIC engloba correcao + juros para Fazenda
- **Lei 14.905/2024** + **ARE 1.557.312 (Tema 1.419 STF)** — taxa legal contra a Fazenda desde 09/2025, até a expedição (Manual CJF ed. jul./2026)
- **EC 136/2025** + **Res. CJF 983/2026 art. 7º** + **Provimento CNJ 207/2025** — requisitório ([VERIFICAR] ADI 7873)
- **Tema 810 STF** — IPCA-E em debitos nao tributarios (previdenciario: INPC)
- **Tema 905 STJ** — ate 12/2021: INPC previdenciario, IPCA-E assistencial, + poupanca
- **CF art. 100 §8º** — vedacao de fracionamento p/ RPV
- **SV 47 STF** — honorarios: verba alimentar, RPV/precatorio
- **Sumula Vinculante 17 STF** — juros entre expedicao e pagamento de precatorio (regime ate EC 113)

---

## 6. AVISOS OBRIGATORIOS NO OUTPUT

```
⚠️ CONFERIR INDICES CONTRA TABELA OFICIAL VIGENTE ANTES DE PROTOCOLAR

1. INPC/IPCA-E — conferir contra IBGE (range do cache local).

2. SELIC — conferir contra BCB (bcb.gov.br/controleinflacao).

3. SEGMENTAR em 12/2021 (EC 113), 09/2025 (Tema 1.419) e na
   expedicao (EC 136). Sem indice + juros em duplicidade com a Selic.

4. Teto de RPV estadual/municipal: lei local publicada (3.3).

5. Salario minimo de referencia: o vigente na expedicao do
   requisitorio (majoritario), nao o da data-base.

6. CF art. 100 §8º (ver 3.3).
```

---

## 7. INTEGRACAO

- **Upstream:** `identificar-tj-aplicavel` (JF vs Justica Comum vs Juizado Especial Fazendario), `classificar-tipo-calculo`
- **Downstream:** `protocolo-p4-calculos` (auditoria), `gestao-prazo-impugnacao` (Fazenda tem 30 dias uteis — CPC 535)
- **Cross-link:** `atualizador-indices-cache` para sub-rotinas de atualizacao

---

## 💡 Proximos passos opcionais

| Proximo passo | Comando | Plugin necessario |
|---|---|---|
| Peticionar cumprimento contra Fazenda | `/execucao cumprimento-sentenca` | `execucao-adv-os` (Kirvano) |
| Defender Fazenda (impugnacao CPC 535) | `/execucao embargos-execucao` | `execucao-adv-os` (Kirvano) |
| Auditar com Suprema Corte R1-R4 | `/ia-combativa suprema-corte-r1-r4` | `ia-combativa-adv-os` (Kirvano) |

> Se plugin nao instalado, copiar memoria de calculo acima e usar manualmente.

---

## 8. PROIBICOES

1. NUNCA aplicar indice + poupanca em duplicidade pos EC 113/2021;
   nem IPCA-E em credito previdenciario ate 12/2021 (INPC, Tema 905)
2. NUNCA usar SELIC para credito nao tributario de 07/2009 a 11/2021
   (Tema 810; Manual 4.2.2)
3. NUNCA fracionar valor da execucao para enquadrar RPV (CF art. 100 §8º)
4. NUNCA inventar teto estadual/municipal sem consultar lei local
5. NUNCA gerar indice de memoria — sempre consultar
   `scripts/data/indices/*.json`
6. NUNCA omitir aviso obrigatorio de validacao final
