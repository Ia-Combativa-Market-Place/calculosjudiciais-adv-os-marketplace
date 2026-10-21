---
name: atualizador-indices-cache
description: >
  ATUALIZADOR-INDICES-CACHE — Atualiza um valor unico (R$) entre duas
  datas usando o cache local de indices oficiais. Aceita Selic, IPCA,
  IPCA-E, INPC, IGP-DI, TR e Taxa Legal (CC406 e INPC). Consulta
  scripts/data/indices/<indice>-mensal.json. Se as datas estao
  DENTRO do range da tabela, devolve valor atualizado final + memoria
  de calculo. Se estao FORA, devolve formula explicita, link oficial
  da fonte (BCB/IBGE) e placeholder. NUNCA "lembra" indice — sempre
  consulta a tabela commitada. Use SEMPRE que o usuario disser
  "atualizar valor", "atualizar de X a Y", "quanto vale hoje",
  "indice acumulado", "Selic acumulada", "IPCA do periodo",
  "/atualizar-valor", "trazer a valor presente".
---

# ATUALIZADOR-INDICES-CACHE — Atualizacao por Indice Oficial

## 1. ESCOPO

Recebe VALOR + DATA INICIAL + DATA FINAL + INDICE e devolve o valor
corrigido, a memoria e a fonte (data de extracao, range, url). Indices
so do JSON em `scripts/data/indices/`, nunca de memoria.

## 2. INPUT NECESSARIO

| Campo | Obrigatorio | Observacoes |
|---|---|---|
| `valor` | sim | Em R$, formato decimal (ex: 12500.00) |
| `data_inicial` | sim | YYYY-MM-DD ou YYYY-MM (mes/ano) |
| `data_final` | sim | YYYY-MM-DD ou YYYY-MM ou "hoje" |
| `indice` | sim | SELIC \| IPCA \| IPCA-E \| INPC \| IGP-DI \| TR \| TAXA_LEGAL_CC406 \| TAXA_LEGAL_INPC |
| `juros_complementar` | opcional | Se houver juros a adicionar (ex: taxa fixada no titulo/contrato) |
| `pro_rata_die` | opcional | true = aplica fracao do mes; false = mes cheio |

## 3. PROCESSAMENTO

### Passo 1 — Validar indice e carregar tabela

```python
indice_map = {
    "SELIC": "scripts/data/indices/selic-mensal.json",
    "IPCA": "scripts/data/indices/ipca-mensal.json",
    "IPCA-E": "scripts/data/indices/ipca-e-mensal.json",
    "INPC": "scripts/data/indices/inpc-mensal.json",
    "TR": "scripts/data/indices/tr-mensal.json",
    "TAXA_LEGAL_CC406": "scripts/data/indices/taxa-legal-cc406.json",
    "IGP-DI": "scripts/data/indices/igpdi-mensal.json",  # previd. 05/1996-08/2006
    "TAXA_LEGAL_INPC": "scripts/data/indices/taxa-legal-inpc-previdenciaria.json",
}
```

Se indice nao mapeado → erro com lista de validos.

Carregar JSON. Validar `range_inicial` <= `data_inicial`
e `data_final` <= `range_final`.

### Passo 2 — Classificar cenario

| Cenario | Acao |
|---|---|
| Datas DENTRO do range | Calcular valor final |
| Datas PARCIALMENTE fora (final > range_final) | Calcular ate range_final + aviso de extensao manual |
| Datas TOTALMENTE fora | Formula + placeholder + url_oficial |
| Indice mensal em data com dia (ex: 2024-03-15) | Decisao: usar mes cheio do mes inicial OU pro_rata_die |

### Passo 3 — Aplicar formula do indice

#### SELIC (capitalização SIMPLES — soma das taxas mensais)
Manual CJF (ed. jul./2026), item 4.2.1.1, Nota 4 a: "capitalizada de forma simples",
vedada a cumulação com juros de mora e com correção monetária.
```
soma_selic = soma(selic_mes for mes in periodo)   # nunca produto
valor_atualizado = valor * (1 + soma_selic/100)
```
- Devedor privado (Nota 4 b): do mês seguinte à citação até o mês
  anterior ao pagamento, + 1% no mês do pagamento.
- Fazenda Pública (Nota 4 c): a Selic de cada mês entra no mês seguinte,
  inclusive no mês do pagamento. Consolidação em 12/2021 com colunas
  "Juros até 12/2021" e "Juros Selic" separadas (Nota 5).

#### IPCA / IPCA-E / INPC / IGP-DI / TR (fatores encadeados)
```
fator_acumulado = produto((1 + indice_mes/100) for mes in periodo)
valor_atualizado = valor * fator_acumulado
```

#### TAXA_LEGAL_CC406 (CC 406 §§1º e 3º, Lei 14.905/2024; Res. CMN 5.171/2024)
NÃO é subtração Selic menos IPCA. Usar a série oficial do BCB (SGS 29543):
taxa mensal com 6 casas = razão Fator Selic / Fator IPCA-15 do mês
anterior − 1, zero se negativa (art. 406 §3º). Vigência 30/08/2024 (a
taxa de ago/2024 vale para 30 e 31/08). Só juros: SEMPRE cumulada com
IPCA (correção), nunca com Selic integral.
```
# art. 6º: soma simples; mês parcial entra só pela fração incidente
fracao = taxa_legal_mes * dias_incidentes / dias_corridos_mes
soma_tl = soma(fracao for mes in periodo)  # mês cheio: fração = taxa
juros = valor_corrigido_ipca * soma_tl/100  # ex.: ago/2024 = 2/31
# TAXA_LEGAL_INPC (previd. x Fazenda desde 09/2025, Manual 4.3.2 N. 3):
juros = valor_corrigido_inpc * soma_tl_inpc/100  # base INPC, não IPCA
```

Se `juros_complementar` informado:
```
juros_total = valor * taxa_juros_am * num_meses  # simples
# nunca composto sem cláusula expressa ou lei que o autorize
valor_atualizado_final = valor_atualizado + juros_total
```

### Passo 4 — Montar memoria de calculo

Tabela mes a mes com valor de inicio, indice aplicado, valor de fim.

### Passo 5 — Rastreabilidade

Sempre incluir:
- `fonte`: do JSON
- `url_oficial`: do JSON
- `data_extracao`: do JSON (ex: "2026-05-28")
- `release_plugin`: do JSON (ex: "v0.1.0")
- `range_valido`: range_inicial / range_final do JSON
- ⚠️ Aviso: "Validar contra fonte oficial antes de protocolar"

## 4. OUTPUT

### Cenario A — Dentro do range

```markdown
## 💰 Atualizacao por Indice — {{INDICE}}

**Valor original:** R$ 12.500,00
**Data inicial:** 2024-03-15
**Data final:** 2026-04-30
**Índice aplicado:** SELIC mensal, soma simples (Manual CJF, Nota 4 a)
**Periodo:** 25 meses + fracao

### Memoria de Calculo

| Mês | Selic (%) | Soma acumulada (%) |
|---|---:|---:|
| 2024-03 (15 dias) | 0,44 (pro rata) | 0,44 |
| 2024-04 | 0,89 | 1,33 |
| 2024-05 | 0,80 | 2,13 |
| ... | ... | ... |
| 2026-04 | 1,02 | **19,42** |

Valor final = 12.500,00 × (1 + 19,42%) = **R$ 14.927,50**

### Resultado Final

| Item | Valor |
|---|---:|
| Valor original | R$ 12.500,00 |
| Indice acumulado periodo | + 19,42% |
| Valor atualizado | **R$ 14.927,50** |

### Rastreabilidade

- **Indice:** SELIC mensal
- **Fonte:** Banco Central do Brasil
- **URL oficial:** https://www.bcb.gov.br/controleinflacao/historicotaxasjuros
- **Data extracao do cache:** 2026-05-28
- **Release plugin:** v0.1.0
- **Range valido do cache:** 2024-01 a 2026-04

> ⚠️ Validar contra fonte oficial antes de protocolar.
> Para datas posteriores a 2026-04 atualizar via release nova
> do plugin OU consultar diretamente a URL acima.
```

### Cenario B — Parcialmente fora do range

```markdown
## 💰 Atualizacao por Indice — {{INDICE}} (PARCIAL)

**Valor original:** R$ 12.500,00
**Data inicial:** 2024-03-15
**Data final solicitada:** 2026-08-31
**Data final calculada:** 2026-04-30 (limite do cache)

⚠️ **ATENCAO:** o cache local cobre ate 2026-04. Os 4 meses
restantes (2026-05 a 2026-08) precisam ser preenchidos
manualmente via URL oficial.

### Calculo parcial ate 2026-04
[memoria igual ao Cenario A]

### Periodo nao calculado (2026-05 a 2026-08)

| Mes | Indice (%) | Fonte |
|---|---|---|
| 2026-05 | __% | https://... (preencher) |
| 2026-06 | __% | https://... (preencher) |
| 2026-07 | __% | https://... (preencher) |
| 2026-08 | __% | https://... (preencher) |

**Formula a aplicar:** soma simples, cada taxa somada uma vez:
Selic integral: valor_original * (1 + soma_selic/100) (100; 10%+2% = 112,00).
Taxa legal: valor_corrigido_ipca * (1 + soma_tl/100), pro rata incluso
(100; IPCA 4%; 12% -> 104 * 1,12 = 116,48).
IPCA/INPC/TR = fatores encadeados sobre o valor de 2026-04.

> ⚠️ Validar contra fonte oficial antes de protocolar.
```

### Cenario C — Totalmente fora do range

```markdown
## ⚠️ Atualizacao por Indice — {{INDICE}} (FORA DO CACHE)

**Valor original:** R$ 12.500,00
**Data inicial:** 2019-05-20
**Data final:** 2023-11-15
**Range do cache:** 2024-01 a 2026-04 (NAO COBRE o periodo solicitado)

### Formula a aplicar

```
soma_selic = soma(selic_mes for mes in periodo)  # simples, Nota 4 a
valor_atualizado = valor_original * (1 + soma_selic/100)
```

### Fonte oficial a consultar manualmente

- **Indice:** SELIC mensal
- **URL oficial:** https://www.bcb.gov.br/controleinflacao/historicotaxasjuros
- **Periodo a coletar:** 2019-05 a 2023-11 (55 meses)

Sugestao: release nova do plugin ou calculadora oficial BCB/IBGE.

> ⚠️ Validar contra fonte oficial antes de protocolar.
```

## 5. FUNDAMENTACAO LEGAL

- **CC art. 406 §§1º e 3º** (red. Lei 14.905/2024) + **Res. CMN
  5.171/2024** — taxa legal = série BCB SGS 29543, zero se negativa
- **CTN art. 161** — Selic aplicavel em tributos federais
- **Lei 9.430/96** — Selic acumulada + 1% mes do recolhimento
- **EC 113/2021 art. 3º** — Selic única contra a Fazenda desde 12/2021
- **Manual CJF (ed. jul./2026)** — Selic simples (4.2.1.1, Notas 4 e 5); taxa legal INPC da previdenciária desde 09/2025 (4.3.2, Nota 3)
- **Tema 810 STF** — IPCA-E em condenacoes da Fazenda
- **Tema 905 STJ** — juros e correcao Fazenda Publica
- **Tema 1.368 STJ** — art. 406 antes de 30/08/2024 = Selic
- **ADC 58/59 STF** — trabalhista (Selic ate 29/08/2024)
- **Lei 8.245/91** — locacao, indice contratual

## 6. AVISOS OBRIGATORIOS NO OUTPUT

1. ⚠️ Validar contra fonte oficial antes de protocolar
2. ⚠️ Cache local tem range explicito — fora dele, formula +
   link
3. ⚠️ Para juros complementares, conferir se o titulo prevê
   (contrato, sentenca, lei)
4. ⚠️ Taxa Legal CC406 so a partir de 30/08/2024. Divida civil
   anterior: Selic (art. 406, Tema 1.368 STJ), salvo taxa fixada
   no titulo/contrato — nunca 1% am por padrao
5. ⚠️ Indice mensal nao captura variacao intra-mes —
   pro_rata_die e aproximacao

## 7. INTEGRACAO

### Upstream (quem dispara)
- `calculos-master` (orquestrador)
- Praticamente TODAS as skills Tier 2 (sempre que precisa
  atualizar um valor)
- `parser-auditor-pjecalc` (validar indice usado pelo PJE)
- `comparador-calculos` (normalizar datas)

### Downstream auto-disparado
- `protocolo-p4-calculos` — apos atualizacao para selo de
  qualidade

### Cross-link (plugins-irmaos)
- Nao precisa — skill standalone, encerra ciclo do calculo

## 8. PROIBICOES

1. **Nunca** "lembrar" indice de memoria — sempre ler JSON
2. **Nunca** calcular valor final fora do range do cache
   (so devolver formula + link)
3. **Nunca** apresentar valor sem rastreabilidade (fonte,
   url, data_extracao, range_valido)
4. **Nunca** misturar indices (ex: usar IPCA ate X e Selic
   apos) sem que skill upstream tenha mandado fazer
5. **Nunca** aplicar Taxa Legal CC406 a periodo anterior a
   30/08/2024
6. **Nunca** aplicar SELIC mensal como se fosse anual (erro
   classico — Selic do BCB e mensal capitalizada)
7. **Nunca** chamar API externa do BCB/IBGE em runtime
8. **Nunca** apresentar valor final sem aviso obrigatorio

## 💡 Proximos passos opcionais

| Proximo passo | Comando | Plugin |
|---|---|---|
| Auditar calculo do PJE-CALC do mesmo caso | `/auditar-pjecalc` | `calculosjudiciais-adv-os` (este) |
| Comparar com outro calculo | `/comparar-calculos` | `calculosjudiciais-adv-os` (este) |
| Gerar peca de cumprimento ou execucao | `/execucao cumprimento-sentenca` | `execucao-adv-os` |
| Validar jurisprudencia citada | `/juris validar "Tema 810 STF"` | `juris-adv-os` |

> Se plugin nao instalado, copiar memoria de atualizacao
> acima e usar manualmente.
