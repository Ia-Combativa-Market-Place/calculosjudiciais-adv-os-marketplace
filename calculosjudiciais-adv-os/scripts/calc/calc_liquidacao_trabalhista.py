#!/usr/bin/env python3
"""calc_liquidacao_trabalhista.py — liquidação de sentença trabalhista (CLT art. 879).

Atualiza cada competência pelo Engine A (calc_atualizacao, regime
trabalhista-adc58), apura FGTS, multa do FGTS, honorários sucumbenciais,
contribuição previdenciária das duas partes, IRRF informado, líquido do
reclamante e total devido pela reclamada; conta o prazo de impugnação do
art. 879 §2º da CLT pelo Engine B (calc_prazo). Contrato em scripts/calc/README.md.

USO:
    python3 calc_liquidacao_trabalhista.py --entrada liquidacao.json
    echo '{...}' | python3 calc_liquidacao_trabalhista.py

Saída: JSON no stdout. Exit 0 = calculado; 2 = entrada inválida; 3 = falta
índice ou dado (alíquota de INSS, IRRF, custas...): os totais que dependem dele
ficam null e a conta sai em formula_aberta. Nunca estima.

Só biblioteca padrão, Python 3.9+, sem rede. Tabela de INSS, faixas de IR e
salário mínimo nunca são embutidas: são entrada. Os motores são importados da
pasta deste arquivo; --indices-dir troca a pasta do cache (uso em testes).
"""

import argparse
import datetime as dt
import json
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calc_atualizacao as engine_a  # noqa: E402  (Engine A: atualização)
import calc_prazo as engine_b  # noqa: E402  (Engine B: prazo)

VERSAO = "0.1.0"
EXIT_OK, EXIT_ENTRADA, EXIT_FALTA = 0, 2, 3
REGIME = "trabalhista-adc58"
CEM, ZERO = Decimal(100), Decimal(0)
ALIQUOTA_FGTS = Decimal(8)
ALIQUOTA_EMPRESA_LEGAL = Decimal(20)

# Fronteira de entrada (README, "Fronteira de entrada"): datas e competências de 1900 a 2100;
# números com módulo até 1e15 e no máximo 6 casas decimais. Fora disso, exit 2 antes de qualquer conta.
DATA_MINIMA, DATA_MAXIMA = dt.date(1900, 1, 1), dt.date(2100, 12, 31)
VALOR_MAXIMO, PASSO_MINIMO = Decimal("1e15"), Decimal("0.000001")

CAMPOS = {
    "verbas", "data_ajuizamento", "data_atualizacao", "fgts_multa_pct", "honorarios_sucumbenciais",
    "inss_empregado", "inss_empregador", "irrf", "custas", "deposito_recursal", "intimacao",
}
CAMPOS_VERBA = {"descricao", "competencia", "vencimento", "valor", "natureza", "fgts"}
NATUREZAS = ("salarial", "indenizatoria")
BASES_HONORARIOS = ("bruto", "liquido", "informada")
DEVEDORES = ("reclamada", "reclamante")
CAMPOS_INTIMACAO = {"marco", "meio", "marco_portal", "feriados_locais", "suspensoes",
                    "incluir_pontos_forenses", "uf"}

ALERTA_FIXO = ("Validar contra o título executivo e a fonte oficial antes de protocolar: o script não "
               "substitui a conferência dos parâmetros da sentença.")


class EntradaInvalida(Exception):
    pass


# ---------------------------------------------------------------- entrada

def _dec(campo, texto):
    if isinstance(texto, bool) or not isinstance(texto, (str, int)):
        raise EntradaInvalida(f"{campo}: esperado número em texto, ex. \"1000.00\"")
    try:
        v = Decimal(str(texto).strip())
    except InvalidOperation:
        raise EntradaInvalida(f"{campo}: número inválido '{texto}' (use ponto decimal)")
    if not v.is_finite() or v < 0:
        raise EntradaInvalida(f"{campo}: valor deve ser finito e não negativo")
    if abs(v) > VALOR_MAXIMO or v.quantize(PASSO_MINIMO) != v:
        raise EntradaInvalida(f"{campo}: fora da capacidade suportada (módulo até 1e15, no máximo 6 casas decimais)")
    return v


def _data(campo, texto):
    if not isinstance(texto, str):
        raise EntradaInvalida(f"{campo}: esperado texto AAAA-MM-DD")
    try:
        d = dt.date.fromisoformat(texto)
    except ValueError:
        raise EntradaInvalida(f"{campo}: data inválida '{texto}' (formato AAAA-MM-DD)")
    if not DATA_MINIMA <= d <= DATA_MAXIMA:
        raise EntradaInvalida(f"{campo}: fora do intervalo suportado ({DATA_MINIMA} a {DATA_MAXIMA})")
    return d


def _competencia(campo, texto):
    if not isinstance(texto, str) or len(texto) != 7 or texto[4] != "-":
        raise EntradaInvalida(f"{campo}: esperado AAAA-MM")
    try:
        d = dt.date(int(texto[:4]), int(texto[5:]), 1)
    except ValueError:
        raise EntradaInvalida(f"{campo}: competência inválida '{texto}'")
    if not DATA_MINIMA.year <= d.year <= DATA_MAXIMA.year:
        raise EntradaInvalida(f"{campo}: fora do intervalo suportado "
                              f"({DATA_MINIMA.year}-01 a {DATA_MAXIMA.year}-12)")
    return d


def _objeto(campo, v, permitidos):
    if not isinstance(v, dict):
        raise EntradaInvalida(f"{campo}: esperado objeto JSON")
    v = {k: x for k, x in v.items() if not k.startswith("_")}
    extras = sorted(set(v) - permitidos)
    if extras:
        raise EntradaInvalida(f"{campo}: campo(s) desconhecido(s): {', '.join(extras)}")
    return v


def _texto(campo, v):
    if not isinstance(v, str) or not v.strip():
        raise EntradaInvalida(f"{campo}: esperado texto não vazio")
    return v.strip()


def mes_seguinte(d):
    return dt.date(d.year + d.month // 12, d.month % 12 + 1, 1)


def normaliza(bruto):
    if not isinstance(bruto, dict):
        raise EntradaInvalida("a entrada deve ser um objeto JSON")
    b = {k: v for k, v in bruto.items() if not k.startswith("_")}
    extras = sorted(set(b) - CAMPOS)
    if extras:
        raise EntradaInvalida(f"campo(s) desconhecido(s): {', '.join(extras)}")
    for obrig in ("verbas", "data_ajuizamento", "data_atualizacao"):
        if b.get(obrig) is None:
            raise EntradaInvalida(f"campo obrigatório ausente ou nulo: {obrig}")
    e = {"data_ajuizamento": _data("data_ajuizamento", b["data_ajuizamento"]),
         "data_atualizacao": _data("data_atualizacao", b["data_atualizacao"])}
    if e["data_atualizacao"] < e["data_ajuizamento"]:
        raise EntradaInvalida("data_atualizacao anterior a data_ajuizamento: a liquidação é posterior ao ajuizamento")

    if not isinstance(b["verbas"], list) or not b["verbas"]:
        raise EntradaInvalida("verbas: esperada lista com ao menos uma verba")
    e["verbas"] = []
    for i, v in enumerate(b["verbas"]):
        c = f"verbas[{i}]"
        v = _objeto(c, v, CAMPOS_VERBA)
        for obrig in ("descricao", "competencia", "valor", "natureza", "fgts"):
            if v.get(obrig) is None:
                raise EntradaInvalida(f"{c}: campo obrigatório ausente ou nulo: {obrig}")
        if v["natureza"] not in NATUREZAS:
            raise EntradaInvalida(f"{c}.natureza: use {' ou '.join(NATUREZAS)}")
        if not isinstance(v["fgts"], bool):
            raise EntradaInvalida(f"{c}.fgts: esperado true ou false")
        comp = _competencia(f"{c}.competencia", v["competencia"])
        venc_inf = v.get("vencimento") is not None
        venc = _data(f"{c}.vencimento", v["vencimento"]) if venc_inf else mes_seguinte(comp)
        if venc < comp:
            raise EntradaInvalida(f"{c}.vencimento anterior à própria competência")
        if venc > e["data_atualizacao"]:
            raise EntradaInvalida(f"{c}.vencimento posterior a data_atualizacao")
        e["verbas"].append({
            "descricao": _texto(f"{c}.descricao", v["descricao"]), "competencia": v["competencia"],
            "vencimento": venc, "vencimento_informado": venc_inf, "valor": _dec(f"{c}.valor", v["valor"]),
            "natureza": v["natureza"], "fgts": v["fgts"],
        })

    if b.get("fgts_multa_pct") is not None:
        pct = _dec("fgts_multa_pct", b["fgts_multa_pct"])
        if pct not in (Decimal(20), Decimal(40)):
            raise EntradaInvalida("fgts_multa_pct: use 40 (Lei 8.036 art. 18 §1º) ou 20 (§2º; CLT 484-A I b)")
        e["fgts_multa_pct"] = pct

    hon = b.get("honorarios_sucumbenciais")
    e["honorarios"] = []
    if hon is not None:
        lista = hon if isinstance(hon, list) else [hon]
        for i, h in enumerate(lista):
            c = f"honorarios_sucumbenciais[{i}]"
            h = _objeto(c, h, {"percentual", "base", "devedor", "valor_base", "fonte"})
            for obrig in ("percentual", "base"):
                if h.get(obrig) is None:
                    raise EntradaInvalida(f"{c}: campo obrigatório ausente ou nulo: {obrig}")
            if h["base"] not in BASES_HONORARIOS:
                raise EntradaInvalida(f"{c}.base: use {', '.join(BASES_HONORARIOS)}")
            dev = h.get("devedor", "reclamada")
            if dev not in DEVEDORES:
                raise EntradaInvalida(f"{c}.devedor: use reclamada ou reclamante")
            pct = _dec(f"{c}.percentual", h["percentual"])
            if pct > CEM:
                raise EntradaInvalida(f"{c}.percentual acima de 100")
            if (h["base"] == "informada") != (h.get("valor_base") is not None):
                raise EntradaInvalida(f"{c}: valor_base só e sempre com base 'informada'")
            if dev == "reclamante" and h["base"] != "informada":
                raise EntradaInvalida(f"{c}: honorários devidos pelo reclamante incidem sobre os pedidos "
                                      "rejeitados; use base 'informada' com valor_base")
            e["honorarios"].append({
                "percentual": pct, "base": h["base"], "devedor": dev,
                "valor_base": _dec(f"{c}.valor_base", h["valor_base"]) if h.get("valor_base") is not None else None,
                "fonte": _texto(f"{c}.fonte", h["fonte"]) if h.get("fonte") is not None else None,
            })

    ie = b.get("inss_empregado")
    if ie is not None:
        ie = _objeto("inss_empregado", ie, {"aliquota_efetiva", "aliquotas_por_competencia", "valor"})
        dados = [k for k in ("aliquota_efetiva", "aliquotas_por_competencia", "valor") if ie.get(k) is not None]
        if len(dados) != 1:
            raise EntradaInvalida("inss_empregado: informe exatamente um entre aliquota_efetiva, "
                                  "aliquotas_por_competencia e valor")
        k = dados[0]
        if k == "aliquotas_por_competencia":
            if not isinstance(ie[k], dict):
                raise EntradaInvalida("inss_empregado.aliquotas_por_competencia: esperado objeto {AAAA-MM: %}")
            val = {}
            for comp, al in ie[k].items():
                _competencia(f"inss_empregado.aliquotas_por_competencia.{comp}", comp)
                val[comp] = _dec(f"inss_empregado.aliquotas_por_competencia.{comp}", al)
                if val[comp] > CEM:
                    raise EntradaInvalida("inss_empregado: alíquota acima de 100")
        else:
            val = _dec(f"inss_empregado.{k}", ie[k])
            if k == "aliquota_efetiva" and val > CEM:
                raise EntradaInvalida("inss_empregado: alíquota acima de 100")
        e["inss_empregado"] = (k, val)

    ir = b.get("inss_empregador")
    if ir is not None:
        ir = _objeto("inss_empregador", ir, {"empresa", "empresa_fonte", "rat", "terceiros", "acrescimos_legais"})
        for obrig in ("rat", "terceiros"):
            if ir.get(obrig) is None:
                raise EntradaInvalida(f"inss_empregador.{obrig}: obrigatório (use \"0\" se o título ou o "
                                      "enquadramento afastar)")
        emp = _dec("inss_empregador.empresa", ir["empresa"]) if ir.get("empresa") is not None \
            else ALIQUOTA_EMPRESA_LEGAL
        if emp != ALIQUOTA_EMPRESA_LEGAL and ir.get("empresa_fonte") is None:
            raise EntradaInvalida("inss_empregador.empresa diferente de 20 exige empresa_fonte "
                                  "(ex.: Simples Nacional, LC 123/2006)")
        e["inss_empregador"] = {
            "empresa": emp, "rat": _dec("inss_empregador.rat", ir["rat"]),
            "terceiros": _dec("inss_empregador.terceiros", ir["terceiros"]),
            "empresa_fonte": _texto("inss_empregador.empresa_fonte", ir["empresa_fonte"])
            if ir.get("empresa_fonte") is not None else None,
            "acrescimos_legais": _dec("inss_empregador.acrescimos_legais", ir["acrescimos_legais"])
            if ir.get("acrescimos_legais") is not None else None,
        }
        if e["inss_empregador"]["empresa"] + e["inss_empregador"]["rat"] + e["inss_empregador"]["terceiros"] > CEM:
            raise EntradaInvalida("inss_empregador: soma das alíquotas acima de 100")

    irrf = b.get("irrf")
    if irrf is not None:
        irrf = _objeto("irrf", irrf, {"valor", "meses_rra"})
        if irrf.get("valor") is None:
            raise EntradaInvalida("irrf.valor: obrigatório quando irrf é informado")
        meses = irrf.get("meses_rra")
        if meses is not None and (isinstance(meses, bool) or not isinstance(meses, int) or meses < 1):
            raise EntradaInvalida("irrf.meses_rra: inteiro positivo")
        e["irrf"] = (_dec("irrf.valor", irrf["valor"]), meses)

    for campo in ("custas", "deposito_recursal"):
        if b.get(campo) is not None:
            e[campo] = _dec(campo, b[campo])

    if b.get("intimacao") is not None:
        it = _objeto("intimacao", b["intimacao"], CAMPOS_INTIMACAO)
        for obrig in ("marco", "meio"):
            if it.get(obrig) is None:
                raise EntradaInvalida(f"intimacao.{obrig}: obrigatório")
        e["intimacao"] = it
    return e


# ---------------------------------------------------------------- conta

def q2(v):
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def s(v):
    return None if v is None else str(q2(v))


def soma(*xs):
    return None if any(x is None for x in xs) else sum(xs, ZERO)


def atualiza_verba(e, v, pasta_indices):
    """Chama o Engine A para a verba. Devolve (exit, saida_engine)."""
    entrada = {"valor": str(v["valor"]), "data_inicial": v["vencimento"].isoformat(),
               "data_final": e["data_atualizacao"].isoformat(),
               "data_ajuizamento": e["data_ajuizamento"].isoformat(), "regime": REGIME}
    return engine_a.calcular(entrada, pasta_indices)


def fatias_da_verba(v, out_a):
    """Decompõe o resultado do Engine A nas três fases da ADC 58/59 e na Lei 14.905/2024."""
    c = {k: Decimal(x) for k, x in out_a["componentes"].items()}
    v1, v2, v3 = c["valor_pre_judicial_corrigido"], c["valor_no_marco_selic"], c["valor_corrigido_ipca"]
    jtrd, jtl = c["juros_pre_judiciais_trd"], c["juros_taxa_legal"]
    final = Decimal(out_a["valor_final"])
    return {
        "pre_judicial": {"correcao_ipca_e": v1 - v["valor"], "juros_trd": jtrd, "principal_ao_fim": v1},
        "selic": {"selic_integral": v2 - v1, "principal_ao_fim": v2},
        "ipca_taxa_legal": {"correcao_ipca": v3 - v2, "juros_taxa_legal": jtl, "principal_ao_fim": v3},
        "residuo_arredondamento": final - (v3 + jtl + jtrd),
        "valor_atualizado": final,
    }


def fmt_fatias(f):
    out = {}
    for k, x in f.items():
        out[k] = {kk: s(vv) for kk, vv in x.items()} if isinstance(x, dict) else s(x)
    return out


def calcular(bruto, pasta_indices=engine_a.DIR_INDICES_PADRAO):
    """Devolve (codigo_de_saida, dict_de_saida)."""
    try:
        e = normaliza(bruto)
    except EntradaInvalida as err:
        return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": str(err)}

    regras, alertas, abertas, fontes = [], [], [], []

    def alerta(t):
        if t not in alertas:
            alertas.append(t)

    def abre(termo, expressao, instrucao):
        abertas.append({"termo": termo, "expressao": expressao, "instrucao": instrucao})

    regras.append("CLT art. 879: liquidação por cálculos; correção e juros pelo Engine A, regime trabalhista-adc58 "
                  "(STF ADC 58/59; Lei 8.177/91 art. 39 caput; Lei 14.905/2024)")

    # 1. Atualização de cada competência pelo Engine A.
    verbas_out, falta_indice = [], False
    tot = {k: ZERO for k in ("historico", "correcao_ipca_e", "juros_trd", "selic_integral", "correcao_ipca",
                             "juros_taxa_legal", "residuo_arredondamento", "atualizado")}
    for i, v in enumerate(e["verbas"]):
        cod, out_a = atualiza_verba(e, v, pasta_indices)
        if cod == engine_a.EXIT_ENTRADA:
            return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": f"verbas[{i}]: {out_a['detalhe']}"}
        for f in out_a["fonte_indice"]:
            if f not in fontes:
                fontes.append(f)
        for a in out_a["alertas"]:
            alerta(a)
        item = {"descricao": v["descricao"], "competencia": v["competencia"],
                "vencimento": v["vencimento"].isoformat(), "natureza": v["natureza"], "fgts": v["fgts"],
                "valor_historico": s(v["valor"]),
                "engine_a": {"exit": cod, "fatias": [
                    {k: x for k, x in f.items() if k != "memoria"} for f in out_a["fatias"]]}}
        tot["historico"] += v["valor"]
        if cod == engine_a.EXIT_FORA_DO_CACHE:
            falta_indice = True
            item["valor_atualizado"] = None
            item["formula_aberta"] = out_a["formula_aberta"]
            abre(f"verbas[{i}] ({v['descricao']}, {v['competencia']})", out_a["formula_aberta"]["expressao"],
                 "índice fora do cache: " + "; ".join(
                     f"{x['indice']} {', '.join(x['meses'])}" for x in out_a["formula_aberta"]["faltando"]))
        else:
            fat = fatias_da_verba(v, out_a)
            item["fatias"] = fmt_fatias({k: fat[k] for k in ("pre_judicial", "selic", "ipca_taxa_legal")})
            item["residuo_arredondamento"] = s(fat["residuo_arredondamento"])
            item["valor_atualizado"] = s(fat["valor_atualizado"])
            v["atualizado"] = fat["valor_atualizado"]
            tot["correcao_ipca_e"] += fat["pre_judicial"]["correcao_ipca_e"]
            tot["juros_trd"] += fat["pre_judicial"]["juros_trd"]
            tot["selic_integral"] += fat["selic"]["selic_integral"]
            tot["correcao_ipca"] += fat["ipca_taxa_legal"]["correcao_ipca"]
            tot["juros_taxa_legal"] += fat["ipca_taxa_legal"]["juros_taxa_legal"]
            tot["residuo_arredondamento"] += fat["residuo_arredondamento"]
            tot["atualizado"] += fat["valor_atualizado"]
        verbas_out.append(item)
    if any(not v["vencimento_informado"] for v in e["verbas"]):
        regras.append("Súmula 381 TST: sem vencimento informado, a correção corre do dia 1º do mês subsequente "
                      "ao da competência")
        alerta("[VERIFICAR] Vencimento padrão = dia 1º do mês seguinte à competência (Súmula 381 TST). Verbas "
               "rescisórias vencem no prazo do CLT art. 477 §6º: informe 'vencimento' nelas.")

    bruto_ = None if falta_indice else tot["atualizado"]
    principal = {
        "historico": s(tot["historico"]),
        "atualizado": s(bruto_),
        "por_fatia": None if falta_indice else {
            "pre_judicial": {"correcao_ipca_e": s(tot["correcao_ipca_e"]), "juros_trd": s(tot["juros_trd"])},
            "selic": {"selic_integral": s(tot["selic_integral"])},
            "ipca_taxa_legal": {"correcao_ipca": s(tot["correcao_ipca"]),
                                "juros_taxa_legal": s(tot["juros_taxa_legal"])},
        },
        "juros": None if falta_indice else {
            "juros_trd": s(tot["juros_trd"]), "juros_taxa_legal": s(tot["juros_taxa_legal"]),
            "total": s(tot["juros_trd"] + tot["juros_taxa_legal"]),
            "obs": "A Selic da fase judicial engloba correção e juros e não se decompõe (ADC 58/59): sai à parte.",
        },
        "residuo_arredondamento": None if falta_indice else s(tot["residuo_arredondamento"]),
    }

    # 2. FGTS (8%) e multa, sobre o valor atualizado (OJ 302 SDI-1).
    base_fgts = None if falta_indice else sum((v["atualizado"] for v in e["verbas"] if v["fgts"]), ZERO)
    fgts = None if base_fgts is None else q2(base_fgts * ALIQUOTA_FGTS / CEM)
    multa = ZERO
    if "fgts_multa_pct" in e:
        multa = None if fgts is None else q2(fgts * e["fgts_multa_pct"] / CEM)
        regras.append(f"Multa de {e['fgts_multa_pct']}% do FGTS prevista no título (Lei 8.036/90 art. 18 "
                      f"{'§1º' if e['fgts_multa_pct'] == 40 else '§2º'})")
        alerta("[VERIFICAR] A multa incide aqui só sobre o FGTS desta condenação; diferença de multa sobre o saldo "
               "já depositado entra como verba própria.")
    if any(v["fgts"] for v in e["verbas"]):
        regras.append("FGTS de 8% (Lei 8.036/90 art. 15) sobre as verbas que o têm, atualizado pelos mesmos "
                      "critérios do débito trabalhista (OJ 302 SDI-1 TST): 8% do valor atualizado")
        alerta("FGTS deferido deve ser depositado na conta vinculada (Lei 8.036/90 art. 26-A); sai fora do "
               "líquido do reclamante.")
    fgts_total = soma(fgts, multa) if base_fgts is not None else None
    fgts_out = {"base_atualizada": s(base_fgts), "aliquota": "8", "deposito": s(fgts),
                "multa": {"percentual": str(e["fgts_multa_pct"]) if "fgts_multa_pct" in e else None,
                          "valor": s(multa)},
                "total": s(fgts_total),
                "formula": "deposito = 8% x soma(valor atualizado das verbas com FGTS); multa = pct x deposito"}

    # 3. Contribuição previdenciária (Súmula 368 TST): base = valor histórico das verbas salariais.
    salariais = [v for v in e["verbas"] if v["natureza"] == "salarial"]
    base_inss = sum((v["valor"] for v in salariais), ZERO)
    inss_emp, inss_emp_out = ZERO, {"base_historica": s(base_inss), "valor": "0.00"}
    if salariais:
        regras.append("Súmula 368 TST, itens III e V: contribuição do empregado mês a mês, com a alíquota e o "
                      "teto da competência (Decreto 3.048/99 art. 276 §4º); fato gerador = prestação do serviço "
                      "desde 05/03/2009")
        alerta("[VERIFICAR] Base do INSS = valor histórico da competência (fato gerador, Súm. 368 V), sem juros "
               "nem correção. Teto do salário de contribuição e tabela progressiva não são aplicados pelo "
               "script: a alíquota efetiva é entrada.")
        if any(v["competencia"] <= "2009-03" for v in salariais):
            alerta("[VERIFICAR] Competência até 03/2009: o fato gerador é o pagamento do crédito (Súm. 368 IV TST), "
                   "não a prestação do serviço; acréscimos legais só após o prazo da citação.")
        if "inss_empregado" not in e:
            inss_emp = None
            inss_emp_out = {"base_historica": s(base_inss), "valor": None}
            abre("inss_empregado", "inss_empregado = soma por competência(base_salarial_m x aliquota_efetiva_m/100), "
                 "respeitado o teto do salário de contribuição de cada competência",
                 "informe inss_empregado.aliquota_efetiva, aliquotas_por_competencia ou valor (tabela da "
                 "Portaria MPS/MF vigente em cada competência)")
        else:
            k, val = e["inss_empregado"]
            if k == "valor":
                inss_emp = val
                inss_emp_out = {"base_historica": s(base_inss), "valor": s(val), "origem": "valor informado"}
            elif k == "aliquota_efetiva":
                inss_emp = q2(base_inss * val / CEM)
                inss_emp_out = {"base_historica": s(base_inss), "aliquota_efetiva": str(val), "valor": s(inss_emp),
                                "formula": f"{s(base_inss)} x {val}% "}
            else:
                por_comp, inss_emp, faltam = [], ZERO, []
                for comp in sorted({v["competencia"] for v in salariais}):
                    b_m = sum((v["valor"] for v in salariais if v["competencia"] == comp), ZERO)
                    al = val.get(comp)
                    if al is None:
                        faltam.append(comp)
                        por_comp.append({"competencia": comp, "base": s(b_m), "aliquota": None, "valor": None})
                        continue
                    c_m = q2(b_m * al / CEM)
                    inss_emp += c_m
                    por_comp.append({"competencia": comp, "base": s(b_m), "aliquota": str(al), "valor": s(c_m)})
                if faltam:
                    inss_emp = None
                    abre("inss_empregado", "base_salarial_m x aliquota_efetiva_m/100",
                         f"alíquota ausente nas competências {', '.join(faltam)}")
                inss_emp_out = {"base_historica": s(base_inss), "por_competencia": por_comp, "valor": s(inss_emp)}

    inss_pat, inss_pat_out = ZERO, {"base_historica": s(base_inss), "valor": "0.00", "acrescimos_legais": "0.00",
                                    "total": "0.00"}
    if salariais:
        if "inss_empregador" not in e:
            inss_pat = None
            inss_pat_out = {"base_historica": s(base_inss), "valor": None, "total": None}
            abre("inss_empregador", "base_salarial x (20% + RAT + terceiros)/100 + acréscimos legais",
                 "informe inss_empregador.rat e terceiros (e empresa, se diferente de 20%) e os acréscimos legais")
        else:
            p = e["inss_empregador"]
            aliq = p["empresa"] + p["rat"] + p["terceiros"]
            cota = q2(base_inss * aliq / CEM)
            regras.append("Contribuição do empregador: 20% (Lei 8.212/91 art. 22 I) + RAT (art. 22 II) + terceiros "
                          "informados; destacada, nunca deduzida do crédito do reclamante")
            if p["empresa"] != ALIQUOTA_EMPRESA_LEGAL:
                alerta(f"[VERIFICAR] Cota patronal de {p['empresa']}% em vez de 20%: {p['empresa_fonte']}.")
            acr = p["acrescimos_legais"]
            if acr is None:
                abre("inss_empregador.acrescimos_legais",
                     "juros de mora (Selic) desde o fato gerador e multa após o prazo da citação "
                     "(Súm. 368 V TST; Lei 8.212/91 art. 35; Lei 9.430/96 art. 61)",
                     "informe acrescimos_legais (\"0.00\" se o título ou o juízo os afastar)")
            inss_pat = soma(cota, acr)
            inss_pat_out = {"base_historica": s(base_inss),
                            "aliquotas": {"empresa": str(p["empresa"]), "rat": str(p["rat"]),
                                          "terceiros": str(p["terceiros"])},
                            "valor": s(cota), "formula": f"{s(base_inss)} x {aliq}%",
                            "acrescimos_legais": s(acr), "total": s(inss_pat)}

    # 4. IRRF (RRA, Lei 7.713/88 art. 12-A): sempre informado.
    if "irrf" in e:
        irrf, meses = e["irrf"]
        irrf_out = {"valor": s(irrf), "meses_rra": meses, "origem": "valor informado"}
        regras.append("IRRF pelos rendimentos recebidos acumuladamente (Lei 7.713/88 art. 12-A; Súm. 368 VI TST): "
                      "valor informado; juros de mora fora da base (OJ 400 SDI-1 TST)")
    elif salariais:
        irrf, irrf_out = None, {"valor": None}
        abre("irrf", "IR = tabela progressiva mensal do mês do pagamento x número de meses (RRA, Lei 7.713/88 "
             "art. 12-A), sobre os rendimentos tributáveis sem juros de mora e deduzido o INSS do empregado",
             "informe irrf.valor (e meses_rra); o script não embute faixas de IR")
    else:
        irrf, irrf_out = ZERO, {"valor": "0.00", "origem": "sem verba salarial: nada informado"}
        alerta("[VERIFICAR] Sem verba salarial, IRRF considerado zero; se houver rendimento tributável indenizatório "
               "informe irrf.valor.")

    # 5. Honorários sucumbenciais (CLT art. 791-A).
    credito_bruto = soma(bruto_, fgts_total)
    credito_liquido = None if None in (credito_bruto, inss_emp, irrf) else credito_bruto - inss_emp - irrf
    hon_out, hon_reclamada, hon_reclamante = [], ZERO, ZERO
    for h in e["honorarios"]:
        base_h = {"bruto": credito_bruto, "liquido": credito_liquido, "informada": h["valor_base"]}[h["base"]]
        val_h = None if base_h is None else q2(base_h * h["percentual"] / CEM)
        hon_out.append({"devedor": h["devedor"], "base": h["base"], "valor_base": s(base_h),
                        "percentual": str(h["percentual"]), "valor": s(val_h), "fonte": h["fonte"]})
        if h["devedor"] == "reclamada":
            hon_reclamada = soma(hon_reclamada, val_h)
        else:
            hon_reclamante = soma(hon_reclamante, val_h)
        if not Decimal(5) <= h["percentual"] <= Decimal(15):
            alerta(f"[VERIFICAR] Honorários de {h['percentual']}%: fora da faixa de 5% a 15% do CLT art. 791-A.")
    if e["honorarios"]:
        regras.append("Honorários sucumbenciais (CLT art. 791-A) sobre a base fixada no título: 'bruto' = verbas "
                      "atualizadas + FGTS e multa; 'liquido' = bruto - INSS do empregado - IRRF")
        if any(h["base"] == "liquido" for h in e["honorarios"]):
            alerta("[VERIFICAR] Base 'liquido' = crédito menos INSS do empregado e IRRF. A OJ 348 SDI-1 TST chama de "
                   "'valor líquido' a condenação SEM dedução dos descontos fiscais e previdenciários: confira o "
                   "sentido do título.")
        if any(h["devedor"] == "reclamante" for h in e["honorarios"]):
            alerta("[VERIFICAR] Honorários devidos pelo reclamante retidos do crédito. Com gratuidade, ficam sob "
                   "condição suspensiva e não podem ser retidos (CLT 791-A §4º, na leitura da ADI 5766 STF): "
                   "nesse caso, não os informe aqui.")

    # 6. Totais.
    liquido = None if None in (bruto_, inss_emp, irrf, hon_reclamante) else bruto_ - inss_emp - irrf - hon_reclamante
    if "custas" in e:
        custas = e["custas"]
    else:
        custas = None
        abre("custas", "custas = 2% x valor da condenação, observados mínimo e máximo do CLT art. 789 caput "
             "(conhecimento) e as custas da execução do art. 789-A", "informe custas (\"0.00\" se já pagas ou isentas)")
    total = soma(bruto_, fgts_total, hon_reclamada, inss_pat, custas)
    dep = e.get("deposito_recursal")
    saldo = None if total is None else (total - dep if dep is not None else total)
    if dep is not None:
        regras.append("Depósito recursal abatido do total devido (CLT art. 899 §1º: levantamento pelo vencedor)")
        alerta("[VERIFICAR] Abatido o valor informado do depósito recursal; use o saldo atualizado da conta judicial.")
        if saldo is not None and saldo < 0:
            alerta("Depósito recursal maior que o total devido: o excedente volta à reclamada.")

    totais = {
        "verbas_atualizadas": s(bruto_),
        "fgts_e_multa": s(fgts_total),
        "credito_bruto_reclamante": s(credito_bruto),
        "inss_empregado": s(inss_emp),
        "irrf": s(irrf),
        "honorarios_devidos_pelo_reclamante": s(hon_reclamante),
        "liquido_reclamante": s(liquido),
        "fgts_conta_vinculada": s(fgts_total),
        "total_devido_reclamada": {
            "verbas_atualizadas": s(bruto_), "fgts_e_multa": s(fgts_total),
            "honorarios_sucumbenciais": s(hon_reclamada), "inss_empregador": s(inss_pat),
            "custas": s(custas), "total": s(total),
            "deposito_recursal": s(dep), "saldo_a_pagar": s(saldo),
            "obs": "INSS do empregado e IRRF estão dentro das verbas atualizadas: retidos do reclamante e "
                   "recolhidos pela reclamada.",
        },
        "formula": {
            "liquido_reclamante": "verbas atualizadas - INSS do empregado - IRRF - honorários devidos pelo reclamante",
            "total_devido_reclamada": "verbas atualizadas + FGTS e multa + honorários sucumbenciais + INSS do "
                                      "empregador (com acréscimos) + custas",
        },
    }

    # 7. Prazo de impugnação (CLT art. 879 §2º) pelo Engine B.
    prazo_out = None
    if "intimacao" in e:
        entrada_b = dict(e["intimacao"], prazo=8, unidade="uteis", rito="clt")
        cod_b, out_b = engine_b.calcular(entrada_b)
        if cod_b != engine_b.EXIT_OK:
            return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": f"intimacao: {out_b['detalhe']}"}
        prazo_out = {k: out_b[k] for k in ("data_inicio_contagem", "data_limite", "dia_semana_limite", "marcos",
                                           "dias_excluidos", "regra_aplicada", "alertas", "fonte_feriados")}
        prazo_out["prazo"] = "8 dias úteis, comum às partes (CLT art. 879 §2º)"
        regras.append("CLT art. 879 §2º: prazo comum de 8 dias úteis para impugnação fundamentada (Engine B)")
    else:
        alerta("Prazo de impugnação (CLT 879 §2º, 8 dias úteis) não contado: informe 'intimacao' com marco e meio.")
    alerta(ALERTA_FIXO)

    saida = {
        "versao": VERSAO,
        "regime_atualizacao": REGIME,
        "entrada": {"data_ajuizamento": e["data_ajuizamento"].isoformat(),
                    "data_atualizacao": e["data_atualizacao"].isoformat(), "verbas": len(e["verbas"])},
        "verbas": verbas_out,
        "principal": principal,
        "fgts": fgts_out,
        "honorarios_sucumbenciais": hon_out,
        "contribuicao_previdenciaria": {"empregado": inss_emp_out, "empregador": inss_pat_out},
        "irrf": irrf_out,
        "totais": totais,
        "prazo_impugnacao": prazo_out,
        "fonte_indice": fontes,
        "regra_aplicada": regras,
        "alertas": alertas,
        "formula_aberta": abertas or None,
    }
    if abertas:
        return EXIT_FALTA, saida
    return EXIT_OK, saida


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Liquidação de sentença trabalhista (CLT 879) sobre o Engine A (trabalhista-adc58) e o "
                    "Engine B (prazo do 879 §2º). Entrada JSON por --entrada ou stdin.")
    ap.add_argument("--entrada", help="arquivo JSON de entrada (sem ele, lê o stdin)")
    ap.add_argument("--indices-dir", default=str(engine_a.DIR_INDICES_PADRAO),
                    help="pasta do cache de índices (padrão: ../data/indices; uso em testes)")
    args = ap.parse_args(argv)
    try:
        texto = Path(args.entrada).read_text(encoding="utf-8") if args.entrada else sys.stdin.read()
        bruto = json.loads(texto)
    except (OSError, json.JSONDecodeError) as err:
        codigo, saida = EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": f"JSON ilegível: {err}"}
    else:
        codigo, saida = calcular(bruto, args.indices_dir)
    json.dump(saida, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if codigo == EXIT_ENTRADA:
        print(f"entrada inválida: {saida['detalhe']}", file=sys.stderr)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
