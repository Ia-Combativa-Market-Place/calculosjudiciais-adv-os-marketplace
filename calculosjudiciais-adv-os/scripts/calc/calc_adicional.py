#!/usr/bin/env python3
"""calc_adicional.py — adicionais de insalubridade e de periculosidade.

Insalubridade de 10%, 20% ou 40% sobre o salário mínimo (ou sobre a base
convencional mais favorável, como dado); periculosidade de 30% sobre o
salário-base. Retroativo limitado à prescrição quinquenal contada do
ajuizamento, com as competências cortadas listadas. Reflexos em 13º,
férias + 1/3 e FGTS, sem DSR para o mensalista; aviso e multa do FGTS num
bloco condicional à rescisão. O salário mínimo é sempre dado de entrada.
Fontes e convenções em scripts/calc/README.md.

USO:
    python3 calc_adicional.py --entrada caso.json
    echo '{...}' | python3 calc_adicional.py

Saída: JSON no stdout. Exit 0 = calculado; 2 = entrada inválida;
3 = falta a base de alguma competência: o mês sai como fórmula e o total
fica em aberto, nunca estimado.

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
GRAUS = {"minimo": Decimal("10"), "medio": Decimal("20"), "maximo": Decimal("40")}
PERCENTUAL_PERICULOSIDADE = Decimal("30")

# Fronteira de entrada (README, "Fronteira de entrada"): datas e competências de 1900 a 2100;
# números com módulo até 1e15 e no máximo 6 casas decimais. Fora disso, exit 2 antes de qualquer conta.
DATA_MINIMA, DATA_MAXIMA = dt.date(1900, 1, 1), dt.date(2100, 12, 31)
VALOR_MAXIMO, PASSO_MINIMO = Decimal("1e15"), Decimal("0.000001")

TIPOS = ("insalubridade", "periculosidade")
BASES_TIPO = {"insalubridade": ("salario-minimo", "convencional"), "periculosidade": ("salario-base",)}

CAMPOS = {"tipo", "grau", "inicio", "fim", "bases", "base_tipo", "base_fonte", "data_ajuizamento",
          "data_extincao", "mensalista", "rescisao"}
OBRIGATORIOS = ("tipo", "inicio", "fim", "bases", "data_ajuizamento")
CAMPOS_RESCISAO = {"dias_aviso", "multa_fgts_pct"}

FUND_BASE = {
    "salario-minimo": (
        "CLT art. 192 (10%, 20% ou 40% do salário mínimo); Súmula Vinculante 4 STF e Súmula 228 TST com eficácia "
        "suspensa pelo STF (Rcl 6.266): o salário mínimo segue como base até lei ou norma coletiva que fixe outra"),
    "salario-base": (
        "CLT art. 193 §1º (30% sobre o salário, sem acréscimos de gratificações, prêmios ou participações nos "
        "lucros); Súmula 191 I TST (só o salário básico, não acrescido de outros adicionais)"),
}
ALERTA_PERICIA = (
    "Insalubridade e periculosidade dependem de perícia (CLT art. 195). O grau e o enquadramento vêm do laudo; o "
    "script só faz a conta.")


class EntradaInvalida(Exception):
    pass


def q2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def txt(x):
    return None if x is None else format(q2(x), "f")


def _dec(campo, v, minimo=ZERO):
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise EntradaInvalida(f"{campo}: esperado texto decimal com ponto (ex.: \"1518.00\")")
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise EntradaInvalida(f"{campo}: decimal inválido '{v}'")
    if not d.is_finite() or d < minimo:
        raise EntradaInvalida(f"{campo}: deve ser >= {minimo}")
    if abs(d) > VALOR_MAXIMO or d.quantize(PASSO_MINIMO) != d:
        raise EntradaInvalida(f"{campo}: fora da capacidade suportada (módulo até 1e15, no máximo 6 casas decimais)")
    return d


def _data(campo, v):
    if not isinstance(v, str):
        raise EntradaInvalida(f"{campo}: esperado texto AAAA-MM-DD")
    try:
        d = dt.date.fromisoformat(v)
    except ValueError:
        raise EntradaInvalida(f"{campo}: data inválida '{v}' (formato AAAA-MM-DD)")
    if not DATA_MINIMA <= d <= DATA_MAXIMA:
        raise EntradaInvalida(f"{campo}: fora do intervalo suportado ({DATA_MINIMA} a {DATA_MAXIMA})")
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


def menos_anos(d, n):
    ano = d.year - n
    return dt.date(ano, d.month, min(d.day, calendar.monthrange(ano, d.month)[1]))


def competencias(ini, fim):
    a, m = ini
    while (a, m) <= fim:
        yield a, m
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)


def normaliza(bruto):
    if not isinstance(bruto, dict):
        raise EntradaInvalida("a entrada deve ser um objeto JSON")
    e = {k: v for k, v in bruto.items() if not k.startswith("_")}
    desconhecidos = sorted(set(e) - CAMPOS)
    if desconhecidos:
        raise EntradaInvalida(f"campo(s) desconhecido(s): {desconhecidos}")
    for k in OBRIGATORIOS:
        if e.get(k) is None:
            raise EntradaInvalida(f"{k}: obrigatório")

    tipo = e["tipo"]
    if not isinstance(tipo, str) or tipo not in TIPOS:
        raise EntradaInvalida(f"tipo: '{tipo}' fora de {list(TIPOS)} (um adicional por cálculo; a cumulação é "
                              "vedada pela CLT art. 193 §2º)")
    out = {"tipo": tipo}
    if tipo == "insalubridade":
        grau = e.get("grau")
        if not isinstance(grau, str) or grau not in GRAUS:
            raise EntradaInvalida(f"grau: obrigatório na insalubridade, um de {list(GRAUS)} (NR-15)")
        out["grau"], out["percentual"] = grau, GRAUS[grau]
    else:
        if e.get("grau") is not None:
            raise EntradaInvalida("grau: só na insalubridade; a periculosidade é 30% (CLT art. 193 §1º)")
        out["grau"], out["percentual"] = None, PERCENTUAL_PERICULOSIDADE

    bt = e.get("base_tipo", BASES_TIPO[tipo][0])
    if not isinstance(bt, str) or bt not in BASES_TIPO[tipo]:
        raise EntradaInvalida(f"base_tipo: '{bt}' não serve para {tipo}; use {list(BASES_TIPO[tipo])}")
    out["base_tipo"] = bt
    fonte = e.get("base_fonte")
    if bt == "convencional" and not (isinstance(fonte, str) and fonte.strip()):
        raise EntradaInvalida("base_fonte: obrigatório com base_tipo 'convencional' (norma coletiva e cláusula)")
    out["base_fonte"] = fonte

    out["inicio"] = _competencia("inicio", e["inicio"])
    out["fim"] = _competencia("fim", e["fim"])
    if out["fim"] < out["inicio"]:
        raise EntradaInvalida("fim antes de inicio")

    bases = e["bases"]
    if not isinstance(bases, list) or not bases:
        raise EntradaInvalida("bases: lista de {desde: AAAA-MM, valor} (salário mínimo ou salário-base de cada "
                              "período; nunca embutido no script)")
    tab = []
    for i, b in enumerate(bases):
        if not isinstance(b, dict) or set(b) - {"desde", "valor", "fonte"} or not {"desde", "valor"} <= set(b):
            raise EntradaInvalida(f"bases[{i}]: esperado {{desde, valor}} (fonte opcional)")
        v = _dec(f"bases[{i}].valor", b["valor"])
        if v <= 0:
            raise EntradaInvalida(f"bases[{i}].valor: deve ser maior que zero")
        tab.append((_competencia(f"bases[{i}].desde", b["desde"]), v, b.get("fonte")))
    tab.sort(key=lambda z: z[0])
    if len({t[0] for t in tab}) != len(tab):
        raise EntradaInvalida("bases: competência 'desde' repetida")
    out["bases"] = tab

    out["ajuizamento"] = _data("data_ajuizamento", e["data_ajuizamento"])
    out["extincao"] = _data("data_extincao", e["data_extincao"]) if e.get("data_extincao") else None
    mens = e.get("mensalista", True)
    if not isinstance(mens, bool):
        raise EntradaInvalida("mensalista: true ou false")
    out["mensalista"] = mens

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


def base_do_mes(tab, comp):
    atual = None
    for desde, v, fonte in tab:
        if desde <= comp:
            atual = (v, fonte, desde)
    return atual


def calcular(bruto):
    try:
        e = normaliza(bruto)
    except EntradaInvalida as err:
        return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": str(err)}

    pct = e["percentual"]
    alertas, regras, formula_aberta = [ALERTA_PERICIA], [], []
    if e["base_tipo"] == "convencional":
        fund_base = (f"norma coletiva mais favorável: {e['base_fonte']} (CF art. 7º XXVI); CLT art. 192 "
                     "(percentuais)")
    else:
        fund_base = FUND_BASE[e["base_tipo"]]
    regras.append(fund_base)
    if e["tipo"] == "insalubridade":
        regras.append(f"NR-15: grau {e['grau']} = {pct}%")
        alertas.append("EPI eficaz comprovado elimina a insalubridade (CLT art. 191 II; Súmula 80 TST). A "
                       "cumulação com a periculosidade é vedada (CLT art. 193 §2º): o empregado opta.")
        if e["base_tipo"] == "salario-minimo":
            alertas.append("Salário mínimo é dado de entrada: confira que cada reajuste do período está em 'bases' "
                           "(o script usa o último valor informado até a competência).")
    else:
        regras.append("NR-16: atividade perigosa = 30%")

    # prescrição quinquenal
    marco = menos_anos(e["ajuizamento"], 5)
    marco_comp = (marco.year, marco.month)
    presc = {
        "data_ajuizamento": e["ajuizamento"].isoformat(),
        "marco_quinquenal": marco.isoformat(),
        "conta": f"{e['ajuizamento'].isoformat()} - 5 anos = {marco.isoformat()}",
        "fundamento": "CF art. 7º XXIX; Súmula 308 I TST (pretensões anteriores a 5 anos do ajuizamento)",
        "competencias_cortadas": [],
    }
    if e["extincao"]:
        limite_bienal = e["extincao"].replace(year=e["extincao"].year + 2) if not (
            e["extincao"].month == 2 and e["extincao"].day == 29) else dt.date(e["extincao"].year + 2, 2, 28)
        presc["limite_bienal"] = limite_bienal.isoformat()
        if e["ajuizamento"] > limite_bienal:
            alertas.append(
                f"PRESCRIÇÃO BIENAL: ajuizamento ({e['ajuizamento'].isoformat()}) depois de 2 anos da extinção do "
                f"contrato ({e['extincao'].isoformat()} -> {limite_bienal.isoformat()}). CF art. 7º XXIX: a "
                "pretensão pode estar inteira prescrita; a conta abaixo é só referência.")

    linhas, soma, falta = [], ZERO, False
    for comp in competencias(e["inicio"], e["fim"]):
        rot = f"{comp[0]}-{comp[1]:02d}"
        if comp < marco_comp:
            presc["competencias_cortadas"].append(rot)
            continue
        dias_mes = calendar.monthrange(*comp)[1]
        frac, frac_txt = Decimal("1"), None
        if comp == marco_comp and marco.day > 1:
            dias = dias_mes - marco.day + 1
            frac = Decimal(dias) / Decimal(dias_mes)
            frac_txt = f"{dias}/{dias_mes} (de {marco.isoformat()} ao fim do mês)"
        b = base_do_mes(e["bases"], comp)
        if b is None:
            falta = True
            formula_aberta.append(f"{rot}: valor = base de {rot} x {pct}%" + (f" x {frac_txt}" if frac_txt else "")
                                  + " — informe a base em 'bases'")
            linhas.append({"competencia": rot, "base": None, "valor": None})
            continue
        v = q2(b[0] * pct / 100 * frac)
        calc = f"{txt(b[0])} x {pct}%" + (f" x {frac_txt}" if frac_txt else "") + f" = {txt(v)}"
        linha = {"competencia": rot, "base": txt(b[0]), "percentual": format(pct, "f") + "%", "valor": txt(v),
                 "calculo": calc}
        if b[1]:
            linha["fonte_base"] = b[1]
        if frac_txt:
            linha["prescricao"] = "mês do marco: proporcional aos dias não prescritos"
        linhas.append(linha)
        soma += v
    if presc["competencias_cortadas"]:
        alertas.append(f"Prescrição quinquenal: {len(presc['competencias_cortadas'])} competência(s) anteriores a "
                       f"{marco.isoformat()} cortadas ({presc['competencias_cortadas'][0]} a "
                       f"{presc['competencias_cortadas'][-1]}).")
    if any("prescricao" in ln for ln in linhas):
        alertas.append("[VERIFICAR] Mês do marco prescricional calculado por dias corridos do mês. Há quem conte "
                       "pela exigibilidade do salário (CLT art. 459 §1º); confira o critério do juízo.")

    saida = {
        "versao": VERSAO,
        "tipo": e["tipo"],
        "grau": e["grau"],
        "percentual": format(pct, "f") + "%",
        "base_tipo": e["base_tipo"],
        "fundamento_base": fund_base,
        "prescricao": presc,
        "meses": linhas,
        "regra_aplicada": regras,
        "alertas": alertas,
        "formula_aberta": formula_aberta,
        "convencao": "Decimal com ROUND_HALF_UP; valor de cada competência arredondado a 2 casas; mês do marco "
                     "prescricional proporcional aos dias corridos; reflexos sobre a soma das competências.",
    }
    if falta:
        saida["totais"] = {"adicional": None, "total": None}
        alertas.append("Total em aberto: falta a base de alguma competência (ver formula_aberta).")
        return EXIT_FALTA_DADO, saida

    dsr = ZERO
    refl = {}
    if e["mensalista"]:
        regras.append("Mensalista: sem reflexo em DSR — o salário mensal já remunera o repouso (Lei 605/49 art. 7º "
                      "§2º" + ("; OJ 103 SDI-1 TST" if e["tipo"] == "insalubridade" else "") + ")")
    else:
        dsr = q2(soma / 6)
        refl["dsr"] = {"valor": txt(dsr), "calculo": f"{txt(soma)} / 6 = {txt(dsr)} [APROXIMAÇÃO]",
                       "fundamento": "Lei 605/49 art. 7º (horista ou diarista)"}
        alertas.append("[APROXIMAÇÃO] Não mensalista: DSR estimado em 1/6 do adicional; a base dos reflexos usa só "
                       "o adicional, sem o DSR. Refaça pelo calendário se o caso pedir.")
    d13 = q2(soma / 12)
    fer = q2(soma / 12)
    terco = q2(fer / 3)
    base_fgts = soma + dsr + d13
    fgts = q2(base_fgts * Decimal("0.08"))
    integra = "Súmula 139 TST" if e["tipo"] == "insalubridade" else "Súmula 132 I TST"
    refl.update({
        "decimo_terceiro": {"valor": txt(d13), "calculo": f"{txt(soma)} / 12 = {txt(d13)}",
                            "fundamento": f"Lei 4.090/62 art. 1º; {integra} (o adicional integra a remuneração)"},
        "ferias": {"valor": txt(fer), "calculo": f"{txt(soma)} / 12 = {txt(fer)}",
                   "fundamento": "CLT art. 142 §5º (adicional insalubre ou perigoso computado nas férias)"},
        "terco_ferias": {"valor": txt(terco), "calculo": f"{txt(fer)} / 3 = {txt(terco)}",
                         "fundamento": "CF art. 7º XVII"},
        "fgts": {"valor": txt(fgts),
                 "calculo": f"8% x (adicional {txt(soma)}" + (f" + DSR {txt(dsr)}" if dsr else "")
                            + f" + 13º {txt(d13)}) = 8% x {txt(base_fgts)} = {txt(fgts)}",
                 "fundamento": "Lei 8.036/90 art. 15; Súmula 63 TST; sem incidência sobre o reflexo em férias "
                               "indenizadas (OJ 195 SDI-1 TST)"},
    })
    tot_refl = sum((Decimal(v["valor"]) for v in refl.values()), ZERO)
    saida["reflexos"] = refl
    saida["totais"] = {"adicional": txt(soma), "reflexos": txt(tot_refl), "total": txt(soma + tot_refl),
                       "composicao": "adicional + reflexos (13º, férias + 1/3, FGTS" +
                                     (", DSR" if dsr else "") + "); aviso e multa do FGTS fora (condicionais)"}

    if e["rescisao"]:
        validos = [ln for ln in linhas if ln["valor"] is not None][-12:]
        media = q2(sum((Decimal(ln["valor"]) for ln in validos), ZERO) / len(validos)) if validos else ZERO
        cond = {"aviso": "Condicional à rescisão com aviso indenizado e multa do FGTS: fora do total."}
        fgts_av = ZERO
        if e["rescisao"]["dias_aviso"]:
            av = q2(media * e["rescisao"]["dias_aviso"] / 30)
            fgts_av = q2(av * Decimal("0.08"))
            cond["aviso_previo"] = {
                "valor": txt(av),
                "calculo": f"média das últimas {len(validos)} competências {txt(media)} x "
                           f"{e['rescisao']['dias_aviso']} / 30 = {txt(av)}",
                "fundamento": "CLT art. 487 §1º; Lei 12.506/2011"}
            cond["fgts_sobre_aviso"] = {"valor": txt(fgts_av), "calculo": f"8% x {txt(av)} = {txt(fgts_av)}",
                                        "fundamento": "Súmula 305 TST"}
        if e["rescisao"]["multa"]:
            mu = q2(fgts * e["rescisao"]["multa"] / 100)
            cond["multa_fgts"] = {"valor": txt(mu), "percentual": format(e["rescisao"]["multa"], "f"),
                                  "calculo": f"{e['rescisao']['multa']}% x FGTS dos reflexos {txt(fgts)} = {txt(mu)}"
                                             + (f" (sem o FGTS do aviso, {txt(fgts_av)})" if fgts_av else ""),
                                  "fundamento": "Lei 8.036/90 art. 18 §1º (40%) ou §2º e CLT art. 484-A I b (20%); "
                                                "OJ 42 II SDI-1 TST (o FGTS do aviso indenizado não entra na base "
                                                "da multa)"}
        cond["total_condicional"] = txt(sum((Decimal(v["valor"]) for k, v in cond.items() if isinstance(v, dict)),
                                            ZERO))
        saida["condicionais"] = cond
    return EXIT_OK, saida


def main(argv=None):
    ap = argparse.ArgumentParser(description="Adicionais de insalubridade e periculosidade. Entrada JSON por "
                                             "--entrada ou stdin.")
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
