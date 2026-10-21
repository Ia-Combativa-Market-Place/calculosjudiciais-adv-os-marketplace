# Engine A: `calc_atualizacao.py`

Atualiza um valor entre duas datas pelo regime do caso. Só biblioteca padrão (Python 3.9+), sem rede. Lê o cache de `scripts/data/indices/`, achado pela pasta do próprio script (`CLAUDE_PLUGIN_ROOT` chega vazio no Cowork).

```bash
python3 scripts/calc/calc_atualizacao.py --entrada caso.json
echo '{"valor":"1000.00","data_inicial":"2025-03-01","data_final":"2025-04-01","regime":"civil-cc406"}' \
  | python3 scripts/calc/calc_atualizacao.py
python3 tests/test_calc_atualizacao.py        # casos de ouro
```

`--indices-dir` troca a pasta do cache. Existe para os testes; no uso normal, não passe.

## Entrada (JSON)

| Campo | Tipo | Quando |
|---|---|---|
| `valor` | texto decimal com ponto (`"1000.00"`) | sempre |
| `data_inicial`, `data_final` | `AAAA-MM-DD` | sempre |
| `regime` | ver abaixo | sempre |
| `data_citacao` | data | `selic-integral-privado` (obrigatória); `civil-cc406` (início dos juros; sem ela, os juros correm de `data_inicial`) |
| `taxa_titulo` | texto decimal, % ao mês | `civil-cc406`: taxa de juros do título ou do contrato até 29/08/2024 (exceção do STJ Tema 1.368); sai marcada `[TÍTULO]` |
| `data_ajuizamento` | data | `trabalhista-adc58` (obrigatória) |
| `data_expedicao` | data | `fazenda-requisitorio-ec136` (obrigatória); em `fazenda-ec113`, fatia o período: EC 113 até a expedição, EC 136 depois (exige `ente`) |
| `ente` | `federal` / `estadual` / `municipal` | `fazenda-requisitorio-ec136` (obrigatório); `fazenda-ec113` com expedição antes de `data_final` |
| `natureza` | `previdenciaria` / `assistencial` / `administrativa` / `tributaria` | `fazenda-ec113` (e a fase antes da expedição em `fazenda-requisitorio-ec136`): define o índice até 12/2021 (STJ Tema 905) e, desde 09/2025, a correção e a taxa legal (Tema 1.419); sem ela, esses trechos saem em fórmula. `tributaria` equivale a `natureza_tributaria: true` |
| `natureza_tributaria` | bool | `fazenda-requisitorio-ec136`: só Selic |
| `valor_consolidado_12_2021` | texto decimal (principal) ou `{"principal": "...", "juros": "..."}` | `fazenda-ec113` com `data_inicial` até 12/2021 (inclusive); substitui `valor` |
| `juros_consolidados_12_2021` | texto decimal | `fazenda-ec113`: "Juros até 12/2021" da Nota 5, separados do principal |
| `valor_juros` | texto decimal | `fazenda-requisitorio-ec136`: juros já apurados no requisitório que **não** são Selic (até 12/2021, do título) |
| `valor_juros_selic` | texto decimal | `fazenda-requisitorio-ec136`: juros Selic já apurados ("valor Selic" da requisição). A Selic nunca incide sobre eles (Res. CJF 983/2026 art. 7º §4º) |
| `periodo_graca` | `{"inicio": data, "fim": data}` | `fazenda-requisitorio-ec136`: período do art. 100 §5º da CF, sem juros |
| `acumulacao_selic` | `simples` (padrão) / `composta` | regimes com Selic; `composta` sai marcada nos alertas. No requisitório (`fazenda-requisitorio-ec136` e `fazenda-ec113` com expedição antes do fim) é recusada com exit 2: Res. CJF 983/2026 art. 7º §4º |

Campo obrigatório ausente ou `null` e campo desconhecido são recusados (exit 2), para que um erro de digitação não passe calado. Chaves que começam com `_` são comentário e ficam de fora.

## Saída (JSON no stdout)

`valor_final` (2 casas, ou `null`), `fatias[]` (regime, período, índice, tipo, fórmula, fundamento, fator ou percentual e `memoria` mês a mês), `componentes`, `fonte_indice[]` (arquivo, `fonte`, `data_extracao` = `data_captura` do cache, `range` = `intervalo`), `alertas[]` e `formula_aberta`.

| Exit | Quando |
|---|---|
| 0 | calculado |
| 2 | entrada inválida (`{"erro": "entrada_invalida", "detalhe": ...}`) |
| 3 | falta índice (mês fora do cache, IPCA-E antes de 01/2001, juros da poupança do Tema 905, correção previdenciária anterior a 05/1996, natureza não informada depois de 09/2025, critérios da Res. CNJ 303): `valor_final` nulo e `formula_aberta` com os termos que faltam. Nunca estima |

Contas em `Decimal`, `ROUND_HALF_UP`, arredondadas só na saída: 2 casas no valor, 6 no percentual, 10 no fator.

## Convenções

- **Índice de correção** (IPCA, IPCA-E): produto dos meses do mês de `data_inicial` até o mês anterior ao de `data_final`. É a convenção dos coeficientes do Manual CJF: o produto do IPCA-15 de 01/2020 a 11/2021 dá 1,1420100005, igual à tabela da Nota 5, e o de 09/2025 a 05/2026 dá 1,0417234826, o coeficiente do 2º exemplo da Nota 6 (ed. jul./2026).
- **Juros por dia** (1% a.m., taxa legal, Selic trabalhista): taxa do mês ÷ dias corridos do mês × dias apropriados, no intervalo `[início, fim)`. O dia final não conta. Mês inteiro entra com a taxa cheia (Res. CMN 5.171/2024, art. 6º).
- **Juros sobre o valor corrigido** em `data_final` (Res. CMN 5.171, art. 7º).
- **Selic simples:** soma das taxas mensais (Manual CJF ed. jul./2026, item 4.2.1.1, Nota 4 a).
- **Competência × aplicação, contra a Fazenda:** a Selic e a taxa legal de cada competência são computadas no mês seguinte, inclusive no do pagamento. A Selic da EC 113 vai até a competência 08/2025 (computada em 09/2025); a taxa legal de 09/2025 entra em 10/2025. Índice de correção: do mês de início ao anterior ao do pagamento.
- **Juros previdenciários antes de 05/2012:** por mês inteiro, excluído o mês da citação (ou do vencimento, se posterior) e incluído o mês final (Manual CJF, item 4.1.3, Nota 5, remetida pelo 4.3.2).
- **Requisitório federal com data-base antes de 09/2025:** a Selic do trecho anterior à EC 136 para em `data_final`; se `data_final` não passa de 09/2025, não há trecho da EC 136.
- **Expedição:** nada da EC 136 corre antes dela; o mês da expedição é o primeiro do regime do requisitório. Na expedição, principal = principal corrigido e os juros ficam separados em juros não Selic (até 12/2021, taxa legal) e juros Selic (separação da Nota 5), porque a Selic do requisitório nunca incide sobre juros Selic. Requisição federal com data-base entre 12/2021 e 08/2025: Selic até 08/2025 (Res. CJF 983/2026 art. 7º §3º II). Data-base federal anterior a 12/2021, ou estadual/municipal anterior a 08/2025: fórmula aberta (Res. CJF 983 art. 7º §3º I; Res. CNJ 303).
- **Marcos por data, não por mês:** ajuizamento no mesmo mês do vencimento ainda tem fase pré-judicial (índice do mês pro rata pelos dias).

## Regimes

| Regime | Conta | Fundamento |
|---|---|---|
| `civil-cc406` | Mora antes de 30/08/2024: IPCA até a citação, Selic pro rata (sem IPCA) até 29/08/2024; com `taxa_titulo`, IPCA no período todo + a taxa do título até 29/08/2024. Desde 30/08/2024: IPCA + taxa legal (SGS 29543), soma simples e pro rata | CC 389 p.ú. e 406 (Lei 14.905/2024); STJ Tema 1.368; Res. CMN 5.171/2024 |
| `selic-integral-privado` | Correção pelo IPCA-E do cache do mês de `data_inicial` ao anterior ao da citação (com `[VERIFICAR]`: o título pode fixar outro índice); depois, Selic do mês seguinte à citação ao mês anterior ao pagamento, mais 1% no mês do pagamento | Manual CJF (ed. jul./2026), item 4.2.1.1, Nota 4 b |
| `fazenda-ec113` | **Até 12/2021:** consolidação por dado de entrada (`valor_consolidado_12_2021` + `juros_consolidados_12_2021`) ou, sem ele, pela `natureza`: IPCA-E (IPCA-15 desde 01/2001) na assistencial e administrativa; na previdenciária, INPC desde 09/2006, IGP-DI de 05/1996 a 08/2006 e, antes, a tabela histórica do Manual (fora do cache: fórmula), com juros de 1% a.m. até 06/2009 e 0,5% a.m. de 07/2009 a 04/2012. Juros da poupança (05/2012 em diante na previdenciária; desde a citação nas demais) não estão no cache: fórmula, salvo citação posterior a 12/2021. Período que termina antes de 12/2021: só esses critérios até `data_final`. **12/2021 a 08/2025:** Selic simples. **Desde 09/2025** (Tema 1.419): previdenciária INPC + taxa legal com dedução do INPC (`taxa-legal-inpc-previdenciaria.json`); assistencial e administrativa IPCA-15 + taxa legal SGS 29543; o índice corrige o principal e os juros acumulados, e a taxa legal incide sobre o principal corrigido desde o mês da citação; tributária segue na Selic; sem natureza, fórmula. Com expedição antes do fim, encadeia a EC 136 | EC 113/2021 art. 3º; STJ Tema 905; ARE 1.557.312/SP (Tema 1.419); Manual CJF (ed. jul./2026), itens 4.2.1.1, 4.2.2, 4.3.1.1 e 4.3.2 |
| `fazenda-requisitorio-ec136` | Da expedição em diante: V_ipca = (principal + juros) × fator IPCA + principal × fator × 2/12 por mês fora do período de graça; V_selic = (principal + juros não Selic) × (1 + soma Selic) + juros Selic; vale o **menor**, comparado no período. Federal desde 09/2025 (data-base entre 12/2021 e 08/2025: Selic até 08/2025), estadual e municipal desde 08/2025. Data-base anterior à expedição: a fase pré-requisitório do `fazenda-ec113` até ela; período todo antes dela: exit 2. Tributário: só Selic. `composta`: exit 2 | EC 113 art. 3º (redação da EC 136/2025); ADCT 97 §§16 e 16-A; Res. CJF 983/2026 art. 3º §4º e art. 7º; Provimento CNJ 207/2025 |
| `trabalhista-adc58` | Fase pré-judicial: IPCA-E do cache (IPCA-15 desde 01/2001, Manual CJF ed. jul./2026, item 4.2.1.1; meses antes de 01/2001 ou fora do cache saem em fórmula) + juros da TRD acumulada (TR SGS 7811, composta, pro rata), calculados e mostrados na fatia; Selic pro rata do ajuizamento até 29/08/2024; desde 30/08/2024, IPCA (a partir de 09/2024 quando houve fase Selic) e taxa legal por soma simples | STF ADC 58/59; Lei 8.177/91 art. 39 caput; TST E-ED-RR-713-03.2010.5.04.0029; Lei 14.905/2024 |

Todo resultado do regime EC 136 traz o alerta "[VERIFICAR] ADI 7873 pendente" e o lembrete do limite de RPV pelo valor atualizado até a transmissão ao tribunal (Res. CJF 983/2026 art. 3º §4º).

## Antes de protocolar

O script não substitui a conferência do título. Os alertas `[VERIFICAR]` apontam escolhas de convenção que o advogado deve confrontar com a decisão e com a fonte oficial. Sem Python, a skill usa a seção "conta aberta" e diz que o número não foi conferido por script.

---

# Engine B: `calc_prazo.py`

Conta a data-limite de um prazo processual nos ritos `cpc`, `clt`, `jec` e `penal`. Só biblioteca padrão (Python 3.9+), sem rede. Os feriados fixos vêm de `scripts/calc/data/feriados-nacionais.json`, achado pela pasta do próprio script; os móveis saem da Páscoa, calculada no código (computus gregoriano). Feriado estadual, municipal ou do tribunal é sempre entrada do usuário.

```bash
python3 scripts/calc/calc_prazo.py --entrada prazo.json
echo '{"marco":"2026-03-06","meio":"dje","prazo":15,"unidade":"uteis","rito":"cpc"}' \
  | python3 scripts/calc/calc_prazo.py
python3 tests/test_calc_prazo.py              # casos de ouro
```

`--feriados` troca a tabela de feriados. Existe para os testes; no uso normal, não passe.

## Entrada (JSON)

| Campo | Tipo | Quando |
|---|---|---|
| `marco` | `AAAA-MM-DD` | sempre. O que ele significa depende do `meio` (abaixo) |
| `meio` | `dje` / `sistema` / `ar` / `oficial` / `edital` / `ciencia-expressa` | sempre |
| `marco_portal` | `consulta` / `envio` | obrigatório com `meio: sistema`; recusado nos outros meios |
| `prazo` | inteiro (1 a 3650) | sempre |
| `unidade` | `uteis` / `corridos` / `meses` / `anos` | sempre (`penal` não aceita `uteis`; `cpc`, `clt` e `jec` só aceitam `corridos` com `natureza: material`) |
| `rito` | `cpc` / `clt` / `jec` / `penal` | sempre |
| `natureza` | `processual` (padrão) / `material` | `material` (decadência, prescrição, prazo de direito material): sem recesso, sem dias úteis, marco não protraído (CC 132); no `penal`, CP art. 10 (inclui o dia do começo, sem prorrogação); recusa `uteis` |
| `excecao_recesso_penal` | `reu-preso` / `maria-da-penha` / `medida-urgente` | só no `penal`: afasta a suspensão do recesso (CPP 798-A, incisos I, II e III) |
| `dobro` | `{"motivo": "fazenda" \| "mp" \| "defensoria" \| "litisconsortes-procuradores-distintos"}` | opcional |
| `processo_eletronico` | bool | obrigatório com dobro de litisconsortes no `cpc` (art. 229 §2º) |
| `feriados_locais` | lista de `AAAA-MM-DD` ou `{"data", "motivo"}` | opcional; dia sem expediente forense |
| `suspensoes` | lista de `[inicio, fim]` ou `{"inicio", "fim", "motivo"}`, inclusivos | opcional; dias que não contam |
| `incluir_pontos_forenses` | bool, padrão `true` | exclui Carnaval (seg e ter), Sexta-feira da Paixão e Corpus Christi; com `false`, os três contam como úteis |
| `uf` | sigla | só informativo |

Campo obrigatório ausente, campo desconhecido e combinação sem base legal (penal em dias úteis, dobro da Fazenda ou do MP no penal, `corridos` processual no `cpc`/`clt`/`jec`, `material` em dias úteis, `excecao_recesso_penal` fora do penal) são recusados com exit 2. Chaves que começam com `_` são comentário.

### O que é o `marco` em cada meio

| Meio | `marco` | Dia do começo (excluído da contagem) | Fundamento |
|---|---|---|---|
| `dje` | disponibilização | publicação = 1º dia útil seguinte; o prazo começa no útil seguinte a ela | Lei 11.419 art. 4º §§3º e 4º; CPC 224 §§2º e 3º |
| `sistema` + `consulta` | dia da consulta | a consulta (em dia não útil, o 1º útil seguinte) | Lei 11.419 art. 5º §§1º e 2º; CPC 231 V |
| `sistema` + `envio` | dia do envio | envio + 10 dias corridos (em dia não útil, o 1º útil seguinte, com `[VERIFICAR]`) | Lei 11.419 art. 5º §3º |
| `ar` / `oficial` | juntada aos autos | a juntada (protraída se cair em dia não útil) | CPC 231 I e II; 224 §1º |
| `edital` | dia útil seguinte ao fim da dilação | o próprio marco (protraído se não for útil) | CPC 231 IV; 224 §1º |
| `ciencia-expressa` | dia da ciência | o próprio marco (protraído se não for útil) | CPC 231; 224 §1º |

No `penal`, o marco é a data da intimação (Súmula 710 STF: não a juntada) e a contagem começa no primeiro dia útil seguinte (Súmula 310 STF).

Com `natureza: material` a protração do CPC 224 §1º não se aplica: nos meios `ar`, `oficial`, `edital` e `ciencia-expressa` o dia do começo é o próprio marco, ainda que sábado, domingo ou feriado (CC 132 caput). Os meios `dje` e `sistema` mantêm as regras da Lei 11.419 que fixam quando a intimação se considera feita.

## Saída (JSON no stdout)

`data_inicio_contagem` (primeiro dia contado), `data_limite`, `dia_semana_limite`, `marcos` (disponibilização, publicação, fim dos 10 dias, dia do começo), `prazo_informado`, `dobro` (`motivo`, `aplicado`, `fundamento`), `prazo_contado`, `contagem[]` (cada dia contado, numerado), `dias_excluidos[{data, motivo}]`, `pontos_forenses`, `regra_aplicada[]` (com artigo), `alertas[]` e `fonte_feriados`. Todo resultado traz o alerta "Conferir feriados locais e atos do tribunal".

| Exit | Quando |
|---|---|
| 0 | calculado |
| 2 | entrada inválida (`{"erro": "entrada_invalida", "detalhe": ...}`) |

## Regras por rito

| Rito | Dias | Recesso 20/12–20/01 | Vencimento em dia não útil | Fundamento |
|---|---|---|---|---|
| `cpc` | úteis (dia útil = não sábado, não domingo, não feriado) | suspende | não ocorre em `uteis`; em `corridos`, `meses` e `anos` passa ao 1º útil | CPC 219, 220, 224 |
| `clt` | úteis | suspende | idem | CLT 775 e 775-A |
| `jec` | úteis | suspende (CPC 220, com `[VERIFICAR]`) | idem | Lei 9.099 art. 12-A |
| `penal` | corridos (feriado e fim de semana contam) | suspende, salvo réu preso, Lei Maria da Penha ou medida urgente fundamentada (`excecao_recesso_penal`) | passa ao 1º útil | CPP 798 caput, §§1º e 3º; 798-A (Lei 14.365/2022); Súmula 310 STF |

- **Meses e anos:** vence no dia de igual número ao do começo; se ele não existir no mês, no primeiro dia seguinte (CC 132 §3º; Lei 810/1949 art. 3º). Se o prazo é processual (padrão), o recesso suspende também os prazos em meses e anos (CPC 220 não distingue a unidade): o vencimento avança um dia por dia suspenso. Prazo `material` não se suspende.
- **Natureza:** o recesso e os dias úteis são regras do prazo processual. Com `natureza: material` nenhum dos dois se aplica, o marco não é deslocado para dia útil, exclui-se o dia do começo, inclui-se o do vencimento, e só o vencimento em dia não útil passa ao útil seguinte (CC 132 caput e §1º): marco no sábado 07/03/2026 + 5 corridos → 12/03/2026.
- **Penal material** (decadência, prescrição): CP art. 10. Inclui o dia do começo, conta pelo calendário comum, não prorroga o vencimento e não suspende no recesso; em meses e anos, acaba na véspera do dia de igual número. Exemplo: 05/03/2026 + 5 dias → 09/03/2026; 18/12/2025 + 11 dias → domingo 28/12/2025. Suspensão informada em `suspensoes` continua valendo. A saída traz `[VERIFICAR]` para o caso de o ato ter de ser praticado em juízo.
- **Dobro:** `cpc` pelos arts. 180 (MP), 183 (Fazenda), 186 (Defensoria) e 229 (litisconsortes, nunca em processo eletrônico, §2º). `clt`: Fazenda pelo DL 779/1969 art. 1º III (recurso); litisconsortes não (TST OJ 310 SBDI-1). `jec`: Fazenda não (Lei 12.153 art. 7º; Lei 10.259 art. 9º); litisconsortes não, com `[VERIFICAR]`. `penal`: só a Defensoria (LC 80/1994).
- **Feriados nacionais:** Lei 662/1949 (redação da Lei 10.607/2002), Lei 6.802/1980 (12/10) e Lei 14.759/2023 (20/11, só a partir de 2024). Sexta-feira da Paixão **não** é feriado nacional por lei: é feriado religioso da Lei 9.093/1995 art. 2º, que depende de lei municipal (na Justiça Federal, Lei 5.010/1966 art. 62 II). Por isso segue `incluir_pontos_forenses` como Carnaval e Corpus Christi (`[VERIFICAR] ponto facultativo/forense`): os três são excluídos e listados por padrão e contados como úteis com `false`, sempre com alerta.
- **Feriado local:** entra por `feriados_locais` e gera o alerta da Lei 14.939/2024 (CPC 1.003 §6º: comprovação no recurso, vício sanável).

## Antes de protocolar

O script não conhece feriado estadual, municipal ou forense, nem a indisponibilidade do sistema (CPC 224 §1º): tudo isso precisa entrar como `feriados_locais` ou `suspensoes`. Os alertas `[VERIFICAR]` apontam escolhas de interpretação que o advogado deve conferir com o tribunal. Sem Python, a skill conta à mão pelo mesmo roteiro e diz que a data não foi conferida por script.

---

# Scripts trabalhistas: `calc_rescisao.py`, `calc_horas_extras.py`, `calc_adicional.py`

Três scripts do mesmo contrato dos Engines A e B: só biblioteca padrão (Python 3.9+), sem rede, `Decimal` com `ROUND_HALF_UP`, JSON por `--entrada` ou stdin, campo desconhecido recusado, chaves com `_` tratadas como comentário. Cada número da saída traz a fórmula, a conta e o fundamento. **Nenhum embute salário mínimo, saldo de FGTS ou índice:** tudo isso é dado de entrada. Correção monetária e juros ficam com o Engine A (`trabalhista-adc58`).

```bash
python3 scripts/calc/calc_rescisao.py --entrada rescisao.json
python3 scripts/calc/calc_horas_extras.py --entrada he.json
python3 scripts/calc/calc_adicional.py --entrada adicional.json
python3 tests/test_calc_trabalhista.py        # casos de ouro + controles negativos (aviso 54 x 51 e excedente ignorado)
```

| Exit | Quando |
|---|---|
| 0 | calculado |
| 2 | entrada inválida (`{"erro": "entrada_invalida", "detalhe": ...}`) |
| 3 | falta dado que a conta exige: a parcela sai como fórmula em `formula_aberta` e o total fica `null`. Nunca estima |

Parcelas **condicionais** (multas dos arts. 477 §8º e 467, aviso e multa do FGTS como reflexo) ficam num bloco `condicionais` e **nunca entram no total**.

Nos três scripts, a multa de 40% ou 20% do FGTS **não** inclui o FGTS sobre o aviso prévio indenizado (OJ 42 II SDI-1 TST: saldo na data do pagamento, desconsiderada a projeção do aviso). Campo com tipo errado (lista no lugar de texto, por exemplo) dá exit 2 com JSON de erro, nunca exceção.

## `calc_rescisao.py`

| Campo | Tipo | Quando |
|---|---|---|
| `modalidade` | `sem-justa-causa` / `pedido-demissao` / `justa-causa` / `acordo-484a` / `rescisao-indireta` / `termino-prazo` / `culpa-reciproca` | sempre |
| `regime` | `clt` (padrão) / `domestico` / `intermitente` | opcional |
| `data_admissao`, `data_saida` | `AAAA-MM-DD` | sempre. `data_saida` = último dia trabalhado |
| `data_aviso` | data | comunicação do aviso (padrão: `data_saida`). Obrigatória no aviso `trabalhado` com mais de 30 dias de direito: sem ela, os dias restantes saem como fórmula (exit 3) |
| `aviso` | `indenizado` / `trabalhado` / `nao-cumprido` / `dispensado` | padrão `indenizado` onde há aviso; `nao-cumprido` só no pedido de demissão |
| `salario` | decimal | sempre (no intermitente, a média do contrato) |
| `media_variaveis` | decimal | soma ao salário no aviso, no 13º, nas férias e na multa do 477 §8º |
| `dias_saldo` | inteiro 0–30 | padrão: dias de max(admissão, 1º dia do mês) até a saída, limitado a 30 |
| `ferias_vencidas_simples`, `ferias_vencidas_dobro` | inteiro | períodos vencidos não gozados (dobro: CLT 137) |
| `inicio_periodo_aquisitivo` | data | padrão: último aniversário da admissão até a saída |
| `adiantamento_13` | decimal | descontado do 13º do ano a pagar; a base do INSS continua sendo o 13º bruto |
| `saldo_fgts` | decimal | saldo para fins rescisórios (extrato CEF). Sem ele, a multa sai como fórmula (exit 3) |
| `saldo_indenizacao_compensatoria` | decimal | doméstico: conta de 3,2% (LC 150 art. 22) |
| `ferias_13_quitados` | bool, padrão `true` | intermitente: férias e 13º pagos a cada convocação (CLT 452-A §6º) |

| Modalidade | Aviso | 13º prop. | Férias prop. | Multa FGTS | Fundamento |
|---|---|---|---|---|---|
| sem justa causa / rescisão indireta | integral | sim | sim | 40% | CLT 477, 483, 487 §4º; Lei 8.036 art. 18 §1º |
| pedido de demissão | não (empregado deve 30 dias) | sim | sim | não | CLT 487 §2º; Súm. 261 TST |
| justa causa | não | não | não (só as vencidas) | não | CLT 482; Lei 4.090 art. 3º; Súm. 171 TST |
| acordo (484-A) | metade | sim | sim | 20% | CLT 484-A I e II; saque de 80% (§1º) |
| término do contrato a prazo | não | sim | sim | não | CLT 443; Lei 8.036 art. 20 IX |
| culpa recíproca | metade | metade | metade | 20% | Súm. 14 TST; Lei 8.036 art. 18 §2º |

- **Aviso proporcional (Lei 12.506/2011):** `30 + 3 x anos completos`, até 90; anos completos da admissão até a data do aviso. A saída mostra a conta (`"30 + 3 x 7 = 51 dias"`). A projeção vai de `data_aviso` + dias (Súm. 380 TST: exclui o dia do começo) e conta para o 13º e as férias (OJ 82 SDI-1). No aviso `trabalhado`, os dias decorridos de `data_aviso` até `data_saida` foram pagos como salário e os que faltam para completar o aviso proporcional são indenizados e projetados a partir da saída (`51 - 30 = 21 dias`). Se o aviso foi trabalhado por mais de 30 dias, o excedente sai em `aviso_excedente_30_indenizado` (`remuneração / 30 x (dias trabalhados - 30)`), além do salário já pago por esses dias e sem nova projeção (Lei 12.506/2011; acórdão do TST com `[VERIFICAR]` do número). Se os dias decorridos passam do próprio aviso proporcional, o total fica em aberto (exit 3): pode ter havido continuidade do contrato (CLT 489). Quando o aviso é devido pela metade (484-A, culpa recíproca), a projeção usa os dias integrais, com `[VERIFICAR]`.
- **13º:** por ano civil, mês com 15 dias ou mais conta como avo (Lei 4.090/62 art. 1º §2º).
- **Férias proporcionais:** por mês do período aquisitivo, fração superior a 14 dias conta (CLT 146 p.ú.). Se a projeção completa o período, ele sai como `ferias_periodo_completo` (12/12). Terço sobre a verba já arredondada (CF 7º XVII).
- **FGTS:** depósito de 8% sobre saldo de salário + 13º + aviso indenizado (Súm. 305 TST; OJ 195 SDI-1: não incide sobre férias indenizadas). A multa incide sobre `saldo_fgts` + o depósito sobre saldo de salário e 13º, sem o FGTS do aviso indenizado (OJ 42 II SDI-1; `fgts.deposito_na_base_da_multa`). No doméstico não há 40%: a indenização é a conta de 3,2% + o depósito de 3,2% sobre as rescisórias, integral na dispensa sem justa causa e na indireta, metade na culpa recíproca, do empregador nas demais (LC 150 art. 22 §§1º e 2º). Doméstico com `acordo-484a` é recusado (sem regra de cálculo assentada).
- **Fora do total:** multa do 477 §8º (um salário: as parcelas de natureza salarial informadas, salário + `media_variaveis`; Tema 142 TST) e do 467 (50% das verbas do TRCT, com `[VERIFICAR]` sobre a base). `descontos_possiveis` traz o aviso não cumprido do pedido de demissão.
- **INSS e IRRF:** não descontados. `bases_tributarias` traz só as bases e o alerta. A base do INSS do 13º é o valor bruto, sem deduzir o adiantamento (IN RFB 2.110/2022).
- `totais.total_bruto` = verbas do TRCT + depósito rescisório de 8% + multa (ou indenização do doméstico).

## `calc_horas_extras.py`

| Campo | Tipo | Quando |
|---|---|---|
| `divisor` | decimal | ou `jornada_semanal` (um dos dois) |
| `jornada_semanal` | decimal ≤ 44 | divisor = jornada × 5, com `[VERIFICAR]` (Súm. 431 TST; IRR Tema 2) |
| `adicional` | decimal, % (padrão `50`) | abaixo de 50 é recusado (CF 7º XVI); diferente de 50 exige `adicional_fonte` (norma coletiva) |
| `habitual` | bool, padrão `true` | `false`: sem DSR e sem reflexos; FGTS sobre o valor pago (Súm. 63) |
| `meses[]` | `{competencia, salario, horas_extras, adicional?, adicional_fonte?, dias_uteis?, dias_repouso?, horas_extras_desde_2023_03_20?}` | sempre. `salario` = parcelas de natureza salarial (Súm. 264 TST) |
| `rescisao` | `{dias_aviso, multa_fgts_pct}` | opcional: reflexos condicionais |

- **Hora extra:** `horas x salário / divisor x (1 + adicional)`. Hora sem arredondamento interno.
- **DSR** (Lei 605/49 art. 7º a; Súm. 172 TST): `HE / dias úteis x domingos e feriados`, quando `dias_uteis` e `dias_repouso` vêm informados; sem eles, `HE / 6` marcado `[APROXIMAÇÃO]`. O calendário informado é conferido contra a competência: `dias_uteis + dias_repouso` igual aos dias do mês e repousos não abaixo do número de domingos (exit 2 se não fechar).
- **Reflexos:** 13º e férias = soma das bases reflexas / 12 (Súm. 45 TST; CLT 142 §5º), terço sobre as férias, FGTS de 8% sobre HE + DSR + 13º. Condicionais: aviso = média dos últimos 12 meses × dias / 30 (CLT 487 §5º), FGTS sobre ele (Súm. 305) e multa sobre o FGTS dos reflexos, sem o FGTS do aviso (OJ 42 II).
- **OJ 394 SBDI-1, redação do IRR Tema 9** (IncJulgRREmbRep-10169-57.2013.5.05.0024, julgado em 20/03/2023, DEJT 31/03/2023): o DSR majorado repercute nas férias, no 13º, no aviso e no FGTS para as horas extras **trabalhadas a partir de 20/03/2023**. Base reflexa = HE nos meses anteriores; HE + DSR a partir de abril de 2023; em março de 2023, o DSR proporcional a `horas_extras_desde_2023_03_20`. Sem essa divisão, a saída traz os cenários mínimo e máximo, `total` nulo e exit 3. Texto conferido em 14/10/2026 na página do TRT6 que reproduz o acórdão; a saída mantém `[VERIFICAR]` para a redação vigente no site do TST.

## `calc_adicional.py`

| Campo | Tipo | Quando |
|---|---|---|
| `tipo` | `insalubridade` / `periculosidade` | sempre (um por cálculo; cumulação vedada, CLT 193 §2º) |
| `grau` | `minimo` / `medio` / `maximo` (10/20/40%) | insalubridade |
| `base_tipo` | insalubridade: `salario-minimo` (padrão) / `convencional`; periculosidade: `salario-base` | opcional |
| `base_fonte` | texto | obrigatório com `convencional` (norma coletiva e cláusula) |
| `inicio`, `fim` | `AAAA-MM` | sempre |
| `bases[]` | `{desde: AAAA-MM, valor, fonte?}` | sempre: salário mínimo de cada período (insalubridade) ou salário-base (periculosidade). Competência sem base dá exit 3 |
| `data_ajuizamento` | data | sempre (prescrição quinquenal) |
| `data_extincao` | data | opcional: alerta de prescrição bienal |
| `mensalista` | bool, padrão `true` | `false`: DSR de 1/6 marcado `[APROXIMAÇÃO]` |
| `rescisao` | `{dias_aviso, multa_fgts_pct}` | opcional: reflexos condicionais |

- **Insalubridade:** `base x grau` sobre o salário mínimo informado (CLT 192; SV 4 STF; Súm. 228 TST suspensa na Rcl 6.266) ou sobre a base convencional mais favorável (CF 7º XXVI). A Súm. 191 do TST não se aplica à insalubridade e não aparece nessa saída.
- **Periculosidade:** 30% do salário-base (CLT 193 §1º; Súm. 191 I TST).
- **Prescrição:** marco = ajuizamento − 5 anos (CF 7º XXIX; Súm. 308 I TST). Competências anteriores ao mês do marco são cortadas e listadas em `prescricao.competencias_cortadas`; o mês do marco entra proporcional aos dias corridos não prescritos, com `[VERIFICAR]`.
- **Reflexos:** mensalista sem DSR (Lei 605/49 art. 7º §2º; OJ 103 SDI-1 na insalubridade); 13º e férias = soma / 12, terço, FGTS de 8% sobre adicional + 13º (Súm. 139 / 132 I TST; CLT 142 §5º; Súm. 63).

## Antes de protocolar

Os scripts não substituem a conferência com TRCT, cartões de ponto, laudo pericial e extrato do FGTS. Os alertas `[VERIFICAR]` e `[APROXIMAÇÃO]` apontam escolhas que o advogado deve confrontar com o título e a jurisprudência do tribunal. Sem Python, a skill usa a conta aberta e diz que o número não foi conferido por script.

---

# Liquidação trabalhista: `calc_liquidacao_trabalhista.py`

Liquidação por cálculos (CLT art. 879) sobre os dois motores: **não reimplementa a atualização**. Cada competência vai ao Engine A (`calc_atualizacao.calcular`, regime `trabalhista-adc58`) e o prazo de impugnação ao Engine B (`calc_prazo.calcular`). Os dois são importados da pasta do próprio script. Mesmo contrato dos demais: só biblioteca padrão, sem rede, `Decimal` com `ROUND_HALF_UP`, JSON por `--entrada` ou stdin, campo desconhecido recusado (também dentro das verbas e dos objetos), chaves com `_` são comentário. **Tabela de INSS, faixas de IR e salário mínimo nunca são embutidos.**

```bash
python3 scripts/calc/calc_liquidacao_trabalhista.py --entrada liquidacao.json
python3 tests/test_calc_liquidacao.py         # casos de ouro + controle negativo (taxa legal composta)
```

| Exit | Quando |
|---|---|
| 0 | calculado |
| 2 | entrada inválida (`{"erro": "entrada_invalida", "detalhe": ...}`), inclusive erro devolvido pelo Engine A ou pelo Engine B |
| 3 | falta índice (o Engine A devolveu exit 3 numa verba) ou falta dado (alíquota do INSS, acréscimos previdenciários, IRRF, custas): os totais que dependem dele ficam `null` e cada termo sai em `formula_aberta[]`. Os totais que não dependem continuam calculados |

## Entrada (JSON)

| Campo | Tipo | Quando |
|---|---|---|
| `verbas[]` | `{descricao, competencia: AAAA-MM, vencimento?, valor, natureza: salarial \| indenizatoria, fgts: bool}` | sempre. Sem `vencimento`, a correção corre do dia 1º do mês seguinte à competência (Súm. 381 TST); verbas rescisórias: informe o vencimento do CLT 477 §6º |
| `data_ajuizamento`, `data_atualizacao` | `AAAA-MM-DD` | sempre; a data-base não pode ser anterior ao ajuizamento |
| `fgts_multa_pct` | `40` ou `20` | só quando o título prevê a multa (Lei 8.036 art. 18 §§1º e 2º; CLT 484-A) |
| `honorarios_sucumbenciais` | objeto ou lista de `{percentual, base: bruto \| liquido \| informada, valor_base?, devedor: reclamada \| reclamante, fonte?}` | opcional. `bruto` = verbas atualizadas + FGTS e multa; `liquido` = bruto − INSS do empregado − IRRF; `informada` exige `valor_base` e é obrigatória quando o devedor é o reclamante (pedidos rejeitados) |
| `inss_empregado` | um entre `{aliquota_efetiva}`, `{aliquotas_por_competencia: {AAAA-MM: %}}` e `{valor}` | obrigatório havendo verba salarial (senão, fórmula) |
| `inss_empregador` | `{rat, terceiros, empresa?, empresa_fonte?, acrescimos_legais?}` | obrigatório havendo verba salarial. `empresa` padrão 20 (Lei 8.212 art. 22 I); outro valor exige `empresa_fonte`. Sem `acrescimos_legais` (juros e multa previdenciários, Súm. 368 V), o total da reclamada sai em fórmula |
| `irrf` | `{valor, meses_rra?}` | calculado fora pela regra do RRA (Lei 7.713/88 art. 12-A; Súm. 368 VI) e informado. Sem ele, havendo verba salarial, o líquido sai em fórmula |
| `custas` | decimal | sem ele, o total da reclamada sai em fórmula (CLT 789 e 789-A); `"0.00"` se pagas ou isentas |
| `deposito_recursal` | decimal | opcional; abatido do total (CLT 899 §1º) |
| `intimacao` | `{marco, meio, marco_portal?, feriados_locais?, suspensoes?, incluir_pontos_forenses?, uf?}` | opcional; repassado ao Engine B com `prazo: 8`, `unidade: uteis`, `rito: clt` (fixos: o campo `prazo` é recusado) |

## Conta

- **Atualização:** o Engine A devolve, por verba, o principal ao fim de cada fase e os juros. A saída decompõe em `pre_judicial` (correção IPCA-E e juros da TRD), `selic` (Selic integral do ajuizamento a 29/08/2024, que engloba correção e juros e não se separa) e `ipca_taxa_legal` (correção IPCA e juros da taxa legal desde 30/08/2024). `residuo_arredondamento` mostra a diferença de centavo entre o final do motor e a soma das partes arredondadas; o valor que vale é o do motor.
- **FGTS:** 8% do valor **atualizado** das verbas com `fgts: true` (OJ 302 SDI-1: mesmos critérios do débito trabalhista); multa = percentual do título sobre esse depósito. Vai para a conta vinculada (Lei 8.036 art. 26-A), fora do líquido.
- **INSS:** base = valor **histórico** das verbas salariais (fato gerador = competência, Súm. 368 V; mês a mês, Súm. 368 III). O empregador (20% + RAT + terceiros, mais acréscimos informados) é destacado e nunca sai do crédito do reclamante. Competência até 03/2009 gera alerta da Súm. 368 IV.
- **Líquido do reclamante** = verbas atualizadas − INSS do empregado − IRRF − honorários devidos pelo reclamante.
- **Total devido pela reclamada** = verbas atualizadas + FGTS e multa + honorários sucumbenciais a seu cargo + INSS do empregador com acréscimos + custas; `saldo_a_pagar` = total − depósito recursal (negativo: o excedente volta à reclamada).
- Cada linha é arredondada a 2 casas e as seguintes partem do valor arredondado.

O controle negativo copia o Engine A para um diretório temporário com a taxa legal somada de forma **composta** (a Res. CMN 5.171/2024, art. 6º, manda somar) e roda a suíte da liquidação contra ele: o teste falha se os casos que cruzam 30/08/2024 passarem.

# Fronteira de entrada (todos os scripts)

O que está fora da capacidade suportada é recusado na leitura da entrada, **antes de qualquer conta**, com exit 2 e `{"erro": "entrada_invalida", "detalhe": ...}`. Nunca exceção, nunca stdout vazio.

| Entrada | Suportado | Fora disso |
|---|---|---|
| data `AAAA-MM-DD` | 1900-01-01 a 2100-12-31 | `fora do intervalo suportado` |
| competência `AAAA-MM` | 1900-01 a 2100-12 | `fora do intervalo suportado` |
| número decimal (valores, alíquotas, horas, percentuais) | módulo até 1e15 (R$ 1.000.000.000.000.000,00) e no máximo 6 casas decimais | `fora da capacidade suportada` |

O teto vale para qualquer campo numérico porque o script não distingue reais de alíquota na fronteira; 6 casas acomodam alíquotas efetivas fracionárias, e dinheiro continua arredondado a 2 casas na saída. Nos limites, inclusive com todos os campos numéricos no teto ao mesmo tempo, a conta fecha em `Decimal` sem estouro. O `calc_prazo.py` já tinha fronteira própria e mais estreita: `marco` de 1990 a 2100 (cobertura do calendário de feriados) e `prazo` inteiro de 1 a 3650. Cada suíte trava os dois lados com casos de ouro marcados `fronteira-data` e `fronteira-magnitude`.
