#!/usr/bin/env python3
"""calc_horas_extras.py — horas extras, DSR e reflexos.

Mês a mês: valor da hora (salário de natureza salarial ÷ divisor), hora extra
com o adicional legal ou o da norma coletiva, DSR sobre as horas extras
habituais pelo calendário informado (ou aproximação marcada) e reflexos em
13º, férias + 1/3 e FGTS. O reflexo do DSR majorado segue a OJ 394 da SBDI-1
com a modulação do IRR Tema 9 do TST (horas extras trabalhadas a partir de
20/03/2023). Aviso prévio e multa do FGTS saem num bloco condicional à
rescisão, fora do total. Fontes e convenções em scripts/calc/README.md.

USO:
    python3 calc_horas_extras.py --entrada caso.json
    echo '{...}' | python3 calc_horas_extras.py

Saída: JSON no stdout. Exit 0 = calculado; 2 = entrada inválida;
3 = falta dado (março de 2023 sem a divisão das horas antes e depois de
20/03/2023): devolve os dois cenários, sem total único.

Só biblioteca padrão, Python 3.9+, sem rede.
"""

import argparse
import calendar
import datetime as dt
import json
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, getcontext
from pathlib import Path

getcontext().prec = 50

VERSAO = "0.1.1"
EXIT_OK, EXIT_ENTRADA, EXIT_FALTA_DADO = 0, 2, 3

CENT = Decimal("0.01")
ZERO = Decimal("0")
ADICIONAL_LEGAL = Decimal("50")

# Fronteira de entrada (README, "Fronteira de entrada"): datas e competências de 1900 a 2100;
# números com módulo até 1e15 e no máximo 6 casas decimais. Fora disso, exit 2 antes de qualquer conta.
DATA_MINIMA, DATA_MAXIMA = dt.date(1900, 1, 1), dt.date(2100, 12, 31)
VALOR_MAXIMO, PASSO_MINIMO = Decimal("1e15"), Decimal("0.000001")

MES_CORTE_OJ394 = (2023, 3)          # IRR Tema 9: horas extras trabalhadas a partir de 20/03/2023
CHAVE_SPLIT = "horas_extras_desde_2023_03_20"

CAMPOS = {"divisor", "jornada_semanal", "adicional", "adicional_fonte", "habitual", "meses", "rescisao"}
CAMPOS_MES = {"competencia", "salario", "horas_extras", "adicional", "adicional_fonte", "dias_uteis",
              "dias_repouso", CHAVE_SPLIT}
CAMPOS_RESCISAO = {"dias_aviso", "multa_fgts_pct"}

FUND_OJ394 = (
    "OJ 394 SBDI-1 TST, redação do IRR Tema 9 (IncJulgRREmbRep-10169-57.2013.5.05.0024, Tribunal Pleno, julgado "
    "em 20/03/2023, DEJT 31/03/2023): '1. A majoração do valor do repouso semanal remunerado, decorrente da "
    "integração das horas extras habituais, deve repercutir no cálculo, efetuado pelo empregador, das demais "
    "parcelas que têm como base de cálculo o salário, não se cogitando de bis in idem por sua incidência no "
    "cálculo das férias, da gratificação natalina, do aviso prévio e do FGTS. 2. O item 1 será aplicado às horas "
    "extras trabalhadas a partir de 20.03.2023.'")
FONTE_OJ394 = (
    "Tese conferida em 14/10/2026 na página do TRT6 que reproduz o acórdão do TST "
    "(trt6.jus.br/portal/jurisprudencia/temas-e-precedentes/14451). [VERIFICAR] a redação vigente da OJ 394 no "
    "site do TST antes de protocolar.")
ALERTA_FIXO = (
    "Conferir com os cartões de ponto e os contracheques. O script não aplica tolerância de marcação (CLT art. 58 "
    "§1º; Súmula 366 TST), intervalo intrajornada, banco de horas nem compensação: informe as horas já apuradas.")


class EntradaInvalida(Exception):
    pass


def q2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def txt(x, casas=2):
    if x is None:
        return None
    return format(x.quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP), "f")


def _dec(campo, v, minimo=ZERO):
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise EntradaInvalida(f"{campo}: esperado texto decimal com ponto (ex.: \"2200.00\")")
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise EntradaInvalida(f"{campo}: decimal inválido '{v}'")
    if not d.is_finite() or d < minimo:
        raise EntradaInvalida(f"{campo}: deve ser >= {minimo}")
    if abs(d) > VALOR_MAXIMO or d.quantize(PASSO_MINIMO) != d:
        raise EntradaInvalida(f"{campo}: fora da capacidade suportada (módulo até 1e15, no máximo 6 casas decimais)")
    return d


def _competencia(campo, v):
    if not isinstance(v, str) or len(v) != 7 or v[4] != "-":
        raise EntradaInvalida(f"{campo}: esperado AAAA-MM")
    try:
        ano, mes = int(v[:4]), int(v[5:])
        dt.date(ano, mes, 1)
    except ValueError:
        raise EntradaInvalida(f"{campo}: competência inválida '{v}'")
    if not DATA_MINIMA.year <= ano <= DATA_MAXIMA.year:
        raise EntradaInvalida(f"{campo}: fora do intervalo suportado "
                              f"({DATA_MINIMA.year}-01 a {DATA_MAXIMA.year}-12)")
    return ano, mes


def _adicional(campo, v, fonte, campo_fonte):
    ad = _dec(campo, v)
    if ad < ADICIONAL_LEGAL:
        raise EntradaInvalida(
            f"{campo}: {ad}% abaixo do mínimo constitucional de 50% (CF art. 7º XVI; CLT art. 59 §1º)")
    if ad != ADICIONAL_LEGAL and not (isinstance(fonte, str) and fonte.strip()):
        raise EntradaInvalida(
            f"{campo_fonte}: obrigatório quando o adicional difere de 50% (indique a norma coletiva e a cláusula)")
    return ad


def normaliza(bruto):
    if not isinstance(bruto, dict):
        raise EntradaInvalida("a entrada deve ser um objeto JSON")
    e = {k: v for k, v in bruto.items() if not k.startswith("_")}
    desconhecidos = sorted(set(e) - CAMPOS)
    if desconhecidos:
        raise EntradaInvalida(f"campo(s) desconhecido(s): {desconhecidos}")

    out = {}
    if e.get("divisor") is not None:
        out["divisor"] = _dec("divisor", e["divisor"])
        if out["divisor"] <= 0:
            raise EntradaInvalida("divisor: deve ser maior que zero")
        out["divisor_origem"] = "informado"
        if e.get("jornada_semanal") is not None:
            raise EntradaInvalida("informe divisor OU jornada_semanal, não os dois")
    elif e.get("jornada_semanal") is not None:
        js = _dec("jornada_semanal", e["jornada_semanal"])
        if not ZERO < js <= 44:
            raise EntradaInvalida("jornada_semanal: entre 0 e 44 horas (CF art. 7º XIII)")
        out["divisor"] = js * 5
        out["divisor_origem"] = "derivado"
        out["jornada_semanal"] = js
    else:
        raise EntradaInvalida("divisor ou jornada_semanal: obrigatório (um dos dois)")

    out["adicional"] = _adicional("adicional", e.get("adicional", "50"), e.get("adicional_fonte"),
                                  "adicional_fonte")
    out["adicional_fonte"] = e.get("adicional_fonte")
    hab = e.get("habitual", True)
    if not isinstance(hab, bool):
        raise EntradaInvalida("habitual: true ou false")
    out["habitual"] = hab

    meses = e.get("meses")
    if not isinstance(meses, list) or not meses:
        raise EntradaInvalida("meses: lista não vazia de competências")
    vistos, lista = set(), []
    for i, m in enumerate(meses):
        if not isinstance(m, dict):
            raise EntradaInvalida(f"meses[{i}]: objeto esperado")
        m = {k: v for k, v in m.items() if not k.startswith("_")}
        desc = sorted(set(m) - CAMPOS_MES)
        if desc:
            raise EntradaInvalida(f"meses[{i}]: campo(s) desconhecido(s): {desc}")
        for k in ("competencia", "salario", "horas_extras"):
            if m.get(k) is None:
                raise EntradaInvalida(f"meses[{i}].{k}: obrigatório")
        comp = _competencia(f"meses[{i}].competencia", m["competencia"])
        if comp in vistos:
            raise EntradaInvalida(f"meses[{i}]: competência {m['competencia']} repetida")
        vistos.add(comp)
        x = {"comp": comp, "rotulo": m["competencia"],
             "salario": _dec(f"meses[{i}].salario", m["salario"]),
             "horas": _dec(f"meses[{i}].horas_extras", m["horas_extras"])}
        if x["salario"] <= 0:
            raise EntradaInvalida(f"meses[{i}].salario: deve ser maior que zero")
        if m.get("adicional") is not None:
            x["adicional"] = _adicional(f"meses[{i}].adicional", m["adicional"], m.get("adicional_fonte"),
                                        f"meses[{i}].adicional_fonte")
            x["adicional_fonte"] = m.get("adicional_fonte")
        else:
            x["adicional"], x["adicional_fonte"] = out["adicional"], out["adicional_fonte"]
        du, dr = m.get("dias_uteis"), m.get("dias_repouso")
        if (du is None) != (dr is None):
            raise EntradaInvalida(f"meses[{i}]: informe dias_uteis e dias_repouso juntos")
        if du is not None:
            for campo, v in (("dias_uteis", du), ("dias_repouso", dr)):
                if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 31:
                    raise EntradaInvalida(f"meses[{i}].{campo}: inteiro entre 0 e 31")
            if du == 0:
                raise EntradaInvalida(f"meses[{i}].dias_uteis: deve ser maior que zero")
            dias_mes = calendar.monthrange(*comp)[1]
            if du + dr != dias_mes:
                raise EntradaInvalida(
                    f"meses[{i}]: dias_uteis {du} + dias_repouso {dr} = {du + dr}, mas a competência "
                    f"{m['competencia']} tem {dias_mes} dias (o calendário do DSR soma os dias do mês)")
            domingos = sum(1 for d in range(1, dias_mes + 1) if dt.date(comp[0], comp[1], d).weekday() == 6)
            if dr < domingos:
                raise EntradaInvalida(
                    f"meses[{i}]: dias_repouso {dr} abaixo dos {domingos} domingos da competência {m['competencia']}")
        x["dias_uteis"], x["dias_repouso"] = du, dr
        sp = m.get(CHAVE_SPLIT)
        if sp is not None:
            if comp != MES_CORTE_OJ394:
                raise EntradaInvalida(f"meses[{i}].{CHAVE_SPLIT}: só se usa na competência 2023-03")
            x["split"] = _dec(f"meses[{i}].{CHAVE_SPLIT}", sp)
            if x["split"] > x["horas"]:
                raise EntradaInvalida(f"meses[{i}].{CHAVE_SPLIT}: maior que horas_extras do mês")
        else:
            x["split"] = None
        lista.append(x)
    out["meses"] = sorted(lista, key=lambda z: z["comp"])

    r = e.get("rescisao")
    if r is not None:
        if not isinstance(r, dict) or set(r) - CAMPOS_RESCISAO:
            raise EntradaInvalida(f"rescisao: objeto com {sorted(CAMPOS_RESCISAO)}")
        da = r.get("dias_aviso")
        if da is not None and (isinstance(da, bool) or not isinstance(da, int) or not 30 <= da <= 90):
            raise EntradaInvalida("rescisao.dias_aviso: inteiro entre 30 e 90 (Lei 12.506/2011)")
        mp = r.get("multa_fgts_pct")
        if mp is not None and str(mp) not in ("40", "20", "0"):
            raise EntradaInvalida("rescisao.multa_fgts_pct: '40', '20' ou '0'")
        out["rescisao"] = {"dias_aviso": da, "multa": Decimal(str(mp)) if mp is not None else None}
    else:
        out["rescisao"] = None
    return out


def fase_oj394(m):
    """Fração do DSR do mês que repercute nos reflexos: 0 (antes do corte), 1 (depois) ou None (março/2023 sem divisão)."""
    if m["comp"] < MES_CORTE_OJ394:
        return ZERO
    if m["comp"] > MES_CORTE_OJ394:
        return Decimal("1")
    if m["split"] is None:
        return None
    return ZERO if m["horas"] == 0 else m["split"] / m["horas"]


def reflexos(base_reflexa_total, he_total, dsr_total, base_aviso_media, resc):
    d13 = q2(base_reflexa_total / 12)
    fer = q2(base_reflexa_total / 12)
    terco = q2(fer / 3)
    base_fgts = he_total + dsr_total + d13
    fgts = q2(base_fgts * Decimal("0.08"))
    out = {
        "decimo_terceiro": {
            "valor": txt(d13), "calculo": f"{txt(base_reflexa_total)} / 12 = {txt(d13)}",
            "fundamento": "Súmula 45 TST; Lei 4.090/62 art. 1º (1/12 da base reflexa por mês)"},
        "ferias": {
            "valor": txt(fer), "calculo": f"{txt(base_reflexa_total)} / 12 = {txt(fer)}",
            "fundamento": "CLT art. 142 §5º (as horas extras habituais integram a remuneração das férias)"},
        "terco_ferias": {
            "valor": txt(terco), "calculo": f"{txt(fer)} / 3 = {txt(terco)}",
            "fundamento": "CF art. 7º XVII"},
        "fgts": {
            "valor": txt(fgts),
            "calculo": f"8% x (HE {txt(he_total)} + DSR {txt(dsr_total)} + 13º {txt(d13)}) = 8% x {txt(base_fgts)} "
                       f"= {txt(fgts)}",
            "fundamento": "Lei 8.036/90 art. 15; Súmula 63 TST. Sem incidência sobre o reflexo em férias "
                          "indenizadas (OJ 195 SDI-1 TST); [VERIFICAR] se as férias foram gozadas"},
    }
    total = d13 + fer + terco + fgts
    cond = None
    if resc:
        cond = {"aviso": "Condicional à rescisão com aviso indenizado e multa do FGTS: fora do total."}
        fgts_cond = ZERO
        if resc["dias_aviso"]:
            av = q2(base_aviso_media * resc["dias_aviso"] / 30)
            fgts_av = q2(av * Decimal("0.08"))
            fgts_cond = fgts_av
            cond["aviso_previo"] = {
                "valor": txt(av),
                "calculo": f"média dos últimos 12 meses {txt(base_aviso_media)} x {resc['dias_aviso']} / 30 = {txt(av)}",
                "fundamento": "CLT art. 487 §5º (integração das horas extras habituais no aviso indenizado); "
                              "Lei 12.506/2011"}
            cond["fgts_sobre_aviso"] = {
                "valor": txt(fgts_av), "calculo": f"8% x {txt(av)} = {txt(fgts_av)}",
                "fundamento": "Súmula 305 TST"}
        if resc["multa"]:
            mu = q2(fgts * resc["multa"] / 100)
            cond["multa_fgts"] = {
                "valor": txt(mu), "percentual": format(resc["multa"], "f"),
                "calculo": f"{resc['multa']}% x FGTS dos reflexos {txt(fgts)} = {txt(mu)}"
                           + (f" (sem o FGTS do aviso, {txt(fgts_cond)})" if fgts_cond else ""),
                "fundamento": "Lei 8.036/90 art. 18 §1º (40%) ou §2º e CLT art. 484-A I b (20%); OJ 42 II SDI-1 TST "
                              "(o FGTS do aviso indenizado não entra na base da multa)"}
        cond["total_condicional"] = txt(sum((Decimal(v["valor"]) for k, v in cond.items()
                                             if isinstance(v, dict)), ZERO))
    return out, total, cond


def calcular(bruto):
    try:
        e = normaliza(bruto)
    except EntradaInvalida as err:
        return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": str(err)}

    alertas, regras = [ALERTA_FIXO], []
    div = e["divisor"]
    if e["divisor_origem"] == "derivado":
        div_bloco = {
            "valor": txt(div, 0) if div == div.to_integral_value() else txt(div, 4),
            "origem": f"derivado: jornada semanal {txt(e['jornada_semanal'], 2)} h x 5",
            "fundamento": "[VERIFICAR] Súmula 431 TST e IRR Tema 2 do TST (divisor = jornada semanal x 5; 44 h -> "
                          "220, 40 h -> 200, 36 h -> 180, 30 h -> 150). Confira norma coletiva e regras especiais "
                          "(bancário, 12x36, turnos)"}
        alertas.append("[VERIFICAR] Divisor derivado da jornada semanal x 5: confirme com o contrato, a norma "
                       "coletiva e a Súmula 431 / IRR Tema 2 do TST.")
    else:
        div_bloco = {"valor": format(div, "f"), "origem": "informado", "fundamento": "dado de entrada"}

    linhas, he_total, dsr_total, base_total = [], ZERO, ZERO, ZERO
    base_min, base_max, pendente = ZERO, ZERO, False
    aprox = False
    for m in e["meses"]:
        hora = m["salario"] / div
        he = q2(m["horas"] * hora * (1 + m["adicional"] / 100))
        linha = {
            "competencia": m["rotulo"],
            "valor_hora": txt(hora, 4),
            "calculo_hora": f"{txt(m['salario'])} / {format(div, 'f')} = {txt(hora, 4)}",
            "horas_extras": format(m["horas"], "f"),
            "adicional": format(m["adicional"], "f") + "%",
            "adicional_fundamento": ("CF art. 7º XVI; CLT art. 59 §1º" if m["adicional"] == ADICIONAL_LEGAL else
                                     f"norma coletiva: {m['adicional_fonte']} (CF art. 7º XXVI)"),
            "valor_he": txt(he),
            "calculo_he": f"{format(m['horas'], 'f')} x {txt(hora, 4)} x (1 + {format(m['adicional'], 'f')}%) = {txt(he)}",
        }
        dsr = ZERO
        if e["habitual"]:
            if m["dias_uteis"] is not None:
                dsr = q2(he / m["dias_uteis"] * m["dias_repouso"])
                linha["dsr"] = txt(dsr)
                linha["calculo_dsr"] = (f"{txt(he)} / {m['dias_uteis']} dias úteis x {m['dias_repouso']} domingos e "
                                        f"feriados = {txt(dsr)}")
                linha["dsr_metodo"] = "calendário informado"
            else:
                dsr = q2(he / 6)
                linha["dsr"] = txt(dsr)
                linha["calculo_dsr"] = f"{txt(he)} / 6 = {txt(dsr)} [APROXIMAÇÃO]"
                linha["dsr_metodo"] = "[APROXIMAÇÃO] 1/6 sem calendário do mês"
                aprox = True
        fase = fase_oj394(m)
        if e["habitual"]:
            if fase is None:
                pendente = True
                base_min += he
                base_max += he + dsr
                linha["base_reflexa"] = None
                linha["oj394"] = (f"2023-03 sem '{CHAVE_SPLIT}': base reflexa entre {txt(he)} (só HE) e "
                                  f"{txt(he + dsr)} (HE + DSR)")
            else:
                dsr_rep = q2(dsr * fase)
                br = he + dsr_rep
                base_min += br
                base_max += br
                linha["base_reflexa"] = txt(br)
                if fase == 0:
                    linha["oj394"] = "antes de 20/03/2023: DSR majorado não repercute (OJ 394, redação de 2010)"
                elif fase == 1:
                    linha["oj394"] = "a partir de 20/03/2023: DSR majorado repercute (OJ 394, IRR Tema 9)"
                else:
                    linha["oj394"] = (f"março/2023 dividido: DSR {txt(dsr)} x {format(m['split'], 'f')}/"
                                      f"{format(m['horas'], 'f')} h desde 20/03 = {txt(dsr_rep)} repercute")
        he_total += he
        dsr_total += dsr
        linhas.append(linha)

    if aprox:
        alertas.append("[APROXIMAÇÃO] DSR de algum mês calculado como 1/6 das horas extras, sem o calendário. "
                       "Informe dias_uteis e dias_repouso para a conta pelo calendário real (Lei 605/49 art. 7º).")
    regras.append("Súmula 264 TST: hora normal integrada pelas parcelas de natureza salarial, acrescida do adicional")
    if e["habitual"]:
        regras.append("Lei 605/49 art. 7º a e Súmula 172 TST: as horas extras habituais integram o DSR "
                      "(DSR = HE do mês / dias úteis x domingos e feriados)")
        regras.append(FUND_OJ394)
    else:
        alertas.append("Horas extras não habituais: sem DSR (Súmula 172 TST) e sem reflexos em 13º, férias e aviso "
                       "(Súmulas 45 e 376 II TST e CLT art. 142 §5º tratam da integração das habituais). O FGTS incide sobre o valor pago.")

    saida = {
        "versao": VERSAO,
        "divisor": div_bloco,
        "habitual": e["habitual"],
        "meses": linhas,
        "totais": {"horas_extras": txt(he_total), "dsr": txt(dsr_total)},
        "oj394": {"tese": FUND_OJ394, "fonte": FONTE_OJ394,
                  "regra_no_calculo": "base reflexa = HE (meses antes de 20/03/2023) ou HE + DSR (a partir de "
                                      "20/03/2023); em março de 2023, o DSR proporcional às horas desde 20/03"},
        "regra_aplicada": regras,
        "alertas": alertas,
        "convencao": "Decimal com ROUND_HALF_UP; valor da hora sem arredondamento interno (exibido com 4 casas); "
                     "HE e DSR de cada mês arredondados a 2 casas; reflexos sobre a soma das bases mensais.",
    }

    if not e["habitual"]:
        fgts = q2(he_total * Decimal("0.08"))
        saida["reflexos"] = {"fgts": {"valor": txt(fgts), "calculo": f"8% x {txt(he_total)} = {txt(fgts)}",
                                      "fundamento": "Lei 8.036/90 art. 15; Súmula 63 TST"}}
        saida["totais"]["reflexos"] = txt(fgts)
        saida["totais"]["total"] = txt(he_total + fgts)
        return EXIT_OK, saida

    ultimos = linhas[-12:]
    def media_aviso(usar_max):
        vals = []
        for ln in ultimos:
            if ln["base_reflexa"] is not None:
                vals.append(Decimal(ln["base_reflexa"]))
            else:
                he, dsr = Decimal(ln["valor_he"]), Decimal(ln["dsr"])
                vals.append(he + dsr if usar_max else he)
        return q2(sum(vals, ZERO) / len(vals))
    if e["rescisao"] and len(linhas) < 12:
        alertas.append(f"Média do aviso sobre {len(linhas)} mês(es) informados (menos de 12).")

    if pendente:
        cen = {}
        for nome, base, usar_max in (("minimo_dsr_nao_repercute", base_min, False),
                                     ("maximo_dsr_repercute", base_max, True)):
            refl, tot_refl, cond = reflexos(base, he_total, dsr_total, media_aviso(usar_max), e["rescisao"])
            cen[nome] = {"base_reflexa": txt(base), "reflexos": refl, "total_reflexos": txt(tot_refl),
                         "total": txt(he_total + dsr_total + tot_refl), "condicionais": cond}
        saida["cenarios"] = cen
        saida["totais"]["total"] = None
        saida["formula_aberta"] = [
            f"Informe '{CHAVE_SPLIT}' na competência 2023-03: horas extras trabalhadas de 20/03 a 31/03/2023. "
            "Sem a divisão, o total fica entre os dois cenários."]
        alertas.append("[VERIFICAR] Março de 2023 sem a divisão antes/depois de 20/03/2023: dois cenários, sem total "
                       "único (OJ 394, IRR Tema 9).")
        return EXIT_FALTA_DADO, saida

    refl, tot_refl, cond = reflexos(base_min, he_total, dsr_total, media_aviso(False), e["rescisao"])
    saida["base_reflexa_total"] = txt(base_min)
    saida["reflexos"] = refl
    saida["totais"]["reflexos"] = txt(tot_refl)
    saida["totais"]["total"] = txt(he_total + dsr_total + tot_refl)
    saida["totais"]["composicao"] = "HE + DSR + 13º + férias + 1/3 + FGTS; aviso e multa do FGTS fora (condicionais)"
    if cond:
        saida["condicionais"] = cond
    return EXIT_OK, saida


def main(argv=None):
    ap = argparse.ArgumentParser(description="Horas extras, DSR e reflexos. Entrada JSON por --entrada ou stdin.")
    ap.add_argument("--entrada", help="arquivo JSON de entrada (sem ele, lê o stdin)")
    args = ap.parse_args(argv)
    try:
        texto = Path(args.entrada).read_text(encoding="utf-8") if args.entrada else sys.stdin.read()
        bruto = json.loads(texto)
    except (OSError, json.JSONDecodeError) as err:
        codigo, saida = EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": f"JSON ilegível: {err}"}
    else:
        codigo, saida = calcular(bruto)
    json.dump(saida, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    if codigo == EXIT_ENTRADA:
        print(f"entrada inválida: {saida['detalhe']}", file=sys.stderr)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
