#!/usr/bin/env python3
"""calc_rescisao.py — verbas rescisórias (CLT, doméstico LC 150, intermitente).

Saldo de salário, aviso prévio proporcional (Lei 12.506/2011) com a projeção
do contrato, 13º proporcional, férias vencidas e proporcionais + 1/3, depósito
do FGTS sobre as verbas rescisórias e multa de 40% ou 20% (ou a indenização
compensatória do doméstico). As multas dos arts. 477 §8º e 467 da CLT saem num
bloco próprio, fora do total. INSS e IRRF ficam fora: a saída traz só as bases.
Fontes e convenções em scripts/calc/README.md.

USO:
    python3 calc_rescisao.py --entrada caso.json
    echo '{...}' | python3 calc_rescisao.py

Saída: JSON no stdout. Exit 0 = calculado; 2 = entrada inválida;
3 = falta dado que a conta exige (o saldo do FGTS, por exemplo): a verba sai
como fórmula, nunca estimada.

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
UM_DIA = dt.timedelta(days=1)

# Fronteira de entrada (README, "Fronteira de entrada"): datas e competências de 1900 a 2100;
# números com módulo até 1e15 e no máximo 6 casas decimais. Fora disso, exit 2 antes de qualquer conta.
DATA_MINIMA, DATA_MAXIMA = dt.date(1900, 1, 1), dt.date(2100, 12, 31)
VALOR_MAXIMO, PASSO_MINIMO = Decimal("1e15"), Decimal("0.000001")

MODALIDADES = {
    # aviso: fração do aviso indenizado devida pelo empregador; d13 e fprop: fração do 13º e das férias
    # proporcionais; multa: % sobre o saldo do FGTS; saque: movimentação da conta vinculada.
    "sem-justa-causa": {
        "aviso": Decimal("1"), "d13": Decimal("1"), "fprop": Decimal("1"), "multa": Decimal("40"),
        "saque": "integral (Lei 8.036/90 art. 20 I)",
        "fundamento": "CLT arts. 477 e 487; Lei 8.036/90 art. 18 §1º",
    },
    "rescisao-indireta": {
        "aviso": Decimal("1"), "d13": Decimal("1"), "fprop": Decimal("1"), "multa": Decimal("40"),
        "saque": "integral (Lei 8.036/90 art. 20 I)",
        "fundamento": "CLT art. 483 e art. 487 §4º (aviso devido na rescisão indireta); Lei 8.036/90 art. 18 §1º",
    },
    "pedido-demissao": {
        "aviso": ZERO, "d13": Decimal("1"), "fprop": Decimal("1"), "multa": ZERO,
        "saque": "não há (Lei 8.036/90 art. 20)",
        "fundamento": "CLT art. 487 §2º; Súmula 261 TST (férias proporcionais mesmo com menos de 1 ano)",
    },
    "justa-causa": {
        "aviso": ZERO, "d13": ZERO, "fprop": ZERO, "multa": ZERO,
        "saque": "não há (Lei 8.036/90 art. 20)",
        "fundamento": "CLT art. 482; Lei 4.090/62 art. 3º (13º proporcional só na dispensa sem justa causa); "
                      "Súmula 171 TST e CLT art. 146 parágrafo único (sem férias proporcionais)",
    },
    "acordo-484a": {
        "aviso": Decimal("0.5"), "d13": Decimal("1"), "fprop": Decimal("1"), "multa": Decimal("20"),
        "saque": "até 80% do saldo (CLT art. 484-A §1º); sem seguro-desemprego (§2º)",
        "fundamento": "CLT art. 484-A I (aviso indenizado e multa do FGTS pela metade) e II (demais verbas integrais)",
    },
    "termino-prazo": {
        "aviso": ZERO, "d13": Decimal("1"), "fprop": Decimal("1"), "multa": ZERO,
        "saque": "integral (Lei 8.036/90 art. 20 IX)",
        "fundamento": "CLT art. 443 §§1º e 2º (contrato a prazo extinto no termo); Lei 4.090/62 art. 1º §3º; "
                      "CLT art. 147",
    },
    "culpa-reciproca": {
        "aviso": Decimal("0.5"), "d13": Decimal("0.5"), "fprop": Decimal("0.5"), "multa": Decimal("20"),
        "saque": "integral (Lei 8.036/90 art. 20 I)",
        "fundamento": "CLT art. 484; Súmula 14 TST (50% do aviso, do 13º e das férias proporcionais); "
                      "Lei 8.036/90 art. 18 §2º (multa de 20%)",
    },
}
REGIMES = ("clt", "domestico", "intermitente")
AVISOS = ("indenizado", "trabalhado", "nao-cumprido", "dispensado")

CAMPOS = {
    "modalidade", "regime", "data_admissao", "data_saida", "data_aviso", "aviso", "salario",
    "media_variaveis", "dias_saldo", "ferias_vencidas_simples", "ferias_vencidas_dobro",
    "inicio_periodo_aquisitivo", "adiantamento_13", "saldo_fgts", "saldo_indenizacao_compensatoria",
    "ferias_13_quitados",
}
OBRIGATORIOS = ("modalidade", "data_admissao", "data_saida", "salario")

ALERTA_FIXO = (
    "Conferir com o TRCT, o extrato analítico do FGTS (CEF) e os contracheques antes de protocolar. "
    "O script não conhece faltas injustificadas (CLT art. 130), compensações nem verbas variáveis não informadas."
)
ALERTA_TRIBUTOS = (
    "INSS e IRRF não foram descontados: o bloco 'bases_tributarias' traz só as bases. Faça a conta dos "
    "descontos à parte e confira as tabelas vigentes na data do pagamento."
)


class EntradaInvalida(Exception):
    pass


def q2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def txt(x):
    return None if x is None else format(q2(x), "f")


def _dec(campo, v, minimo=ZERO):
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise EntradaInvalida(f"{campo}: esperado texto decimal com ponto (ex.: \"3000.00\")")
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


def _opcao(campo, v, opcoes):
    if not isinstance(v, str) or v not in opcoes:
        raise EntradaInvalida(f"{campo}: '{v}' fora de {list(opcoes)}")
    return v


def _inteiro(campo, v, maximo):
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= maximo:
        raise EntradaInvalida(f"{campo}: inteiro entre 0 e {maximo}")
    return v


def soma_meses(d, n):
    m = d.month - 1 + n
    ano, mes = d.year + m // 12, m % 12 + 1
    return dt.date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def anos_completos(inicio, fim):
    """Anos completos de serviço entre a admissão e a data de referência (inclusive o aniversário)."""
    anos = fim.year - inicio.year
    if soma_meses(inicio, 12 * anos) > fim:
        anos -= 1
    return max(anos, 0)


# ------------------------------------------------------------------ entrada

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

    mod = _opcao("modalidade", e["modalidade"], MODALIDADES)
    regime = _opcao("regime", e.get("regime", "clt"), REGIMES)
    if regime == "domestico" and mod == "acordo-484a":
        raise EntradaInvalida(
            "regime 'domestico' com 'acordo-484a': a LC 150/2015 não prevê a extinção por acordo e a aplicação "
            "subsidiária da CLT (LC 150 art. 19) ao art. 484-A, com a indenização compensatória do art. 22, não "
            "tem regra de cálculo assentada. Calcule à mão e registre a tese adotada")

    out = {
        "modalidade": mod, "regime": regime,
        "admissao": _data("data_admissao", e["data_admissao"]),
        "saida": _data("data_saida", e["data_saida"]),
        "salario": _dec("salario", e["salario"]),
        "variaveis": _dec("media_variaveis", e.get("media_variaveis", "0")),
    }
    if out["saida"] < out["admissao"]:
        raise EntradaInvalida("data_saida antes de data_admissao")
    if out["salario"] <= 0:
        raise EntradaInvalida("salario: deve ser maior que zero")
    out["data_aviso_informada"] = e.get("data_aviso") is not None
    out["data_aviso"] = _data("data_aviso", e["data_aviso"]) if out["data_aviso_informada"] else out["saida"]
    if not out["admissao"] <= out["data_aviso"] <= out["saida"]:
        raise EntradaInvalida("data_aviso: deve estar entre a admissão e a saída")

    tem_aviso = MODALIDADES[mod]["aviso"] > 0
    aviso = e.get("aviso")
    if aviso is None:
        aviso = "indenizado" if tem_aviso else ("trabalhado" if mod == "pedido-demissao" else "dispensado")
    _opcao("aviso", aviso, AVISOS)
    if aviso == "nao-cumprido" and mod != "pedido-demissao":
        raise EntradaInvalida("aviso 'nao-cumprido': só se usa no pedido de demissão (CLT art. 487 §2º)")
    if aviso in ("indenizado", "trabalhado") and not tem_aviso and mod != "pedido-demissao":
        aviso = "dispensado"
    out["aviso"] = aviso

    if e.get("dias_saldo") is not None:
        out["dias_saldo"] = _inteiro("dias_saldo", e["dias_saldo"], 30)
        out["dias_saldo_informado"] = True
    else:
        inicio_mes = max(out["admissao"], out["saida"].replace(day=1))
        out["dias_saldo"] = 0 if regime == "intermitente" else min((out["saida"] - inicio_mes).days + 1, 30)
        out["dias_saldo_informado"] = False

    out["venc_simples"] = _inteiro("ferias_vencidas_simples", e.get("ferias_vencidas_simples", 0), 10)
    out["venc_dobro"] = _inteiro("ferias_vencidas_dobro", e.get("ferias_vencidas_dobro", 0), 10)
    ipa = e.get("inicio_periodo_aquisitivo")
    out["inicio_pa"] = _data("inicio_periodo_aquisitivo", ipa) if ipa else None
    if out["inicio_pa"] and not out["admissao"] <= out["inicio_pa"] <= out["saida"]:
        raise EntradaInvalida("inicio_periodo_aquisitivo: deve estar entre a admissão e a saída")
    out["adiant13"] = _dec("adiantamento_13", e["adiantamento_13"]) if e.get("adiantamento_13") is not None else ZERO
    out["saldo_fgts"] = _dec("saldo_fgts", e["saldo_fgts"]) if e.get("saldo_fgts") is not None else None
    sic = e.get("saldo_indenizacao_compensatoria")
    if sic is not None and regime != "domestico":
        raise EntradaInvalida("saldo_indenizacao_compensatoria: só no regime 'domestico' (LC 150 art. 22)")
    out["saldo_ic"] = _dec("saldo_indenizacao_compensatoria", sic) if sic is not None else None
    f13 = e.get("ferias_13_quitados")
    if f13 is not None and regime != "intermitente":
        raise EntradaInvalida("ferias_13_quitados: só no regime 'intermitente' (CLT art. 452-A §6º)")
    if f13 is not None and not isinstance(f13, bool):
        raise EntradaInvalida("ferias_13_quitados: true ou false")
    out["f13_quitados"] = True if f13 is None else f13
    return out


# ------------------------------------------------------------------ cálculo

def avos_13(inicio, fim):
    """Avos do 13º por ano civil: mês com 15 dias ou mais trabalhados conta (Lei 4.090/62 art. 1º §2º)."""
    por_ano = {}
    for ano in range(inicio.year, fim.year + 1):
        meses = []
        for mes in range(1, 13):
            a = max(inicio, dt.date(ano, mes, 1))
            b = min(fim, dt.date(ano, mes, calendar.monthrange(ano, mes)[1]))
            if b < a:
                continue
            dias = (b - a).days + 1
            meses.append({"mes": f"{ano}-{mes:02d}", "dias": dias, "conta": dias >= 15})
        por_ano[ano] = meses
    return por_ano


def avos_ferias(inicio_pa, fim):
    """Períodos aquisitivos de inicio_pa até fim: completos e o avo proporcional (CLT art. 146 p.ú.)."""
    completos, inicio = [], inicio_pa
    while soma_meses(inicio, 12) - UM_DIA <= fim:
        completos.append((inicio, soma_meses(inicio, 12) - UM_DIA))
        inicio = soma_meses(inicio, 12)
    avos, k, meses = 0, 0, []
    while True:
        a, b = soma_meses(inicio, k), soma_meses(inicio, k + 1) - UM_DIA
        if a > fim:
            break
        if b <= fim:
            avos += 1
            meses.append(f"{a.isoformat()} a {b.isoformat()}: mês completo")
        else:
            dias = (fim - a).days + 1
            conta = dias > 14
            avos += conta
            meses.append(f"{a.isoformat()} a {fim.isoformat()}: {dias} dias ({'conta' if conta else 'não conta'}, "
                         "fração superior a 14 dias)")
        k += 1
    return completos, inicio, avos, meses


def item(valor, formula, calculo, fundamento, natureza, **extra):
    d = {"valor": txt(valor), "formula": formula, "calculo": calculo, "fundamento": fundamento,
         "natureza": natureza}
    d.update(extra)
    return d


def calcular(bruto):
    try:
        e = normaliza(bruto)
    except EntradaInvalida as err:
        return EXIT_ENTRADA, {"erro": "entrada_invalida", "detalhe": str(err)}

    mod, regime = MODALIDADES[e["modalidade"]], e["regime"]
    alertas, regras, formula_aberta = [ALERTA_FIXO, ALERTA_TRIBUTOS], [mod["fundamento"]], []
    sal, rem = e["salario"], e["salario"] + e["variaveis"]
    base_txt = (f"salário {txt(sal)}" if e["variaveis"] == 0
                else f"remuneração {txt(rem)} (salário {txt(sal)} + média de variáveis {txt(e['variaveis'])})")
    if regime == "intermitente":
        alertas.append(
            "[VERIFICAR] Intermitente: o 'salario' informado deve ser a média dos valores recebidos no contrato "
            "(Portaria MTP 671/2021, que consolidou a Portaria MTb 349/2018). O aviso prévio e a multa do FGTS "
            "seguem a regra geral, pois a MP 808/2017 (art. 452-E) caducou: confira a tese do juízo.")
        regras.append("CLT art. 452-A (contrato intermitente)")
    if regime == "domestico":
        regras.append("LC 150/2015 (doméstico): aviso proporcional (art. 23), FGTS (art. 21) e indenização "
                      "compensatória de 3,2% no lugar da multa de 40% (art. 22)")

    verbas = {}
    pendente_aviso = False

    # ---- aviso prévio (Lei 12.506/2011)
    anos = anos_completos(e["admissao"], e["data_aviso"])
    dias_brutos = 30 + 3 * anos
    dias_aviso = min(dias_brutos, 90)
    aviso_bloco = {
        "anos_completos": anos,
        "conta": f"30 + 3 x {anos} = {dias_brutos} dias" + (" -> limitado a 90" if dias_brutos > 90 else ""),
        "dias": dias_aviso,
        "modo": e["aviso"],
        "fundamento": ("Lei 12.506/2011 art. 1º: 30 dias até 1 ano de serviço, mais 3 dias por ano completo, "
                       "até 90 dias; anos completos contados da admissão à data do aviso"),
    }
    projecao = e["saida"]
    if mod["aviso"] > 0 and e["aviso"] == "indenizado":
        projecao = e["data_aviso"] + dt.timedelta(days=dias_aviso)
        valor_aviso = q2(rem / 30 * dias_aviso * mod["aviso"])
        frac = "" if mod["aviso"] == 1 else f" x {mod['aviso']}"
        verbas["aviso_previo_indenizado"] = item(
            valor_aviso, f"remuneração / 30 x dias de aviso{frac}",
            f"{txt(rem)} / 30 x {dias_aviso}{frac} = {txt(valor_aviso)}",
            aviso_bloco["fundamento"] + "; CLT art. 487 §1º" + (
                "; CLT art. 484-A I a (pela metade)" if e["modalidade"] == "acordo-484a" else
                "; Súmula 14 TST (50%)" if e["modalidade"] == "culpa-reciproca" else ""),
            "indenizatoria")
        aviso_bloco["data_fim_projetada"] = projecao.isoformat()
        aviso_bloco["projecao"] = (
            f"{e['data_aviso'].isoformat()} + {dias_aviso} dias = {projecao.isoformat()} (Súmula 380 TST: exclui o "
            "dia do começo e inclui o do vencimento; OJ 82 SDI-1: a projeção conta para 13º e férias)")
        if mod["aviso"] < 1:
            alertas.append(
                "[VERIFICAR] Aviso devido pela metade: a projeção do contrato usou os dias integrais do aviso. "
                "Há quem projete só a metade; confira a tese do juízo.")
        if regime == "intermitente":
            alertas.append("[VERIFICAR] Aviso prévio do intermitente calculado sobre a média informada.")
    elif mod["aviso"] > 0 and e["aviso"] == "trabalhado":
        aviso_bloco["observacao"] = (
            "Aviso trabalhado: os dias do aviso decorridos até a saída já foram pagos como salário; os dias do aviso "
            "proporcional que restam depois da saída são indenizados e projetam o contrato (Lei 12.506/2011; CLT "
            "art. 487 §1º; o empregado só pode ser obrigado a trabalhar 30 dias de aviso).")
        if not e["data_aviso_informada"]:
            pendente_aviso = True
            formula_aberta.append(
                f"aviso trabalhado: dias indenizados = {dias_aviso} - dias decorridos entre a comunicação do aviso e a "
                f"saída; valor = {txt(rem)} / 30 x dias indenizados" + (f" x {mod['aviso']}" if mod["aviso"] < 1 else "")
                + "; se os dias decorridos passarem de 30, o excedente é indenizado à parte (remuneração / 30 x "
                "(dias decorridos - 30)) — informe data_aviso (data da comunicação)")
            aviso_bloco["dias_indenizados"] = None
        else:
            trabalhados = (e["saida"] - e["data_aviso"]).days
            indenizados = max(dias_aviso - trabalhados, 0)
            excedente = max(min(trabalhados, dias_aviso) - 30, 0)
            aviso_bloco["dias_trabalhados"] = trabalhados
            aviso_bloco["dias_indenizados"] = indenizados
            aviso_bloco["dias_excedentes_30"] = excedente
            aviso_bloco["conta_trabalhado"] = (
                f"{e['saida'].isoformat()} - {e['data_aviso'].isoformat()} = {trabalhados} dias decorridos (Súmula "
                f"380 TST); {dias_aviso} - {trabalhados} = {indenizados} dias indenizados; "
                f"max({min(trabalhados, dias_aviso)} - 30, 0) = {excedente} dias trabalhados além de 30")
            if trabalhados > dias_aviso:
                # Trabalho depois do fim do aviso: o contrato pode ter continuado (CLT art. 489) — não fecha.
                pendente_aviso = True
                aviso_bloco["dias_excedentes_30"] = None
                formula_aberta.append(
                    f"aviso trabalhado por {trabalhados} dias, mais que os {dias_aviso} do aviso proporcional: "
                    f"indenização do excedente = {txt(rem)} / 30 x ({dias_aviso} - 30) se o aviso valeu até a saída; "
                    "confira se houve reconsideração ou continuidade do contrato (CLT art. 489) e corrija data_aviso "
                    "ou data_saida")
            elif excedente:
                frac = "" if mod["aviso"] == 1 else f" x {mod['aviso']}"
                valor_exc = q2(rem / 30 * excedente * mod["aviso"])
                verbas["aviso_excedente_30_indenizado"] = item(
                    valor_exc, f"remuneração / 30 x (dias de aviso trabalhados - 30){frac}",
                    f"{txt(rem)} / 30 x ({min(trabalhados, dias_aviso)} - 30){frac} = {txt(valor_exc)}",
                    "Lei 12.506/2011 e CLT art. 487 §1º: o empregado só pode ser obrigado a trabalhar 30 dias do aviso; "
                    "os dias trabalhados além de 30 são indenizados, além do salário já pago por eles — TST, acórdão "
                    "publicado em 05/02/2021 [VERIFICAR o número do processo]",
                    "indenizatoria", dias=excedente)
                alertas.append(
                    f"[VERIFICAR] Aviso trabalhado por {trabalhados} dias: os {excedente} dia(s) além de 30 foram "
                    "indenizados à parte (sem nova projeção, pois já foram trabalhados). A incidência de FGTS sobre "
                    "essa indenização não entrou na conta (Súmula 305 TST trata do aviso); confira a tese do juízo.")
                if mod["aviso"] < 1:
                    alertas.append("[VERIFICAR] Excedente indenizado pela metade, como o aviso desta modalidade.")
            if indenizados:
                projecao = e["saida"] + dt.timedelta(days=indenizados)
                frac = "" if mod["aviso"] == 1 else f" x {mod['aviso']}"
                valor_aviso = q2(rem / 30 * indenizados * mod["aviso"])
                verbas["aviso_previo_indenizado"] = item(
                    valor_aviso, f"remuneração / 30 x dias do aviso não trabalhados{frac}",
                    f"{txt(rem)} / 30 x ({dias_aviso} - {trabalhados}){frac} = {txt(valor_aviso)}",
                    aviso_bloco["fundamento"] + "; CLT art. 487 §1º (dias do aviso proporcional não trabalhados)",
                    "indenizatoria")
                aviso_bloco["data_fim_projetada"] = projecao.isoformat()
                aviso_bloco["projecao"] = (
                    f"{e['saida'].isoformat()} + {indenizados} dias = {projecao.isoformat()} (OJ 82 SDI-1: a "
                    "projeção conta para 13º e férias)")
                if mod["aviso"] < 1:
                    alertas.append(
                        "[VERIFICAR] Aviso trabalhado em modalidade com aviso pela metade: os dias restantes foram "
                        "indenizados pela metade e projetados integralmente; confira a tese do juízo.")
    else:
        aviso_bloco["observacao"] = "Aviso não devido pelo empregador nesta modalidade."
    descontos_possiveis = {}
    if e["modalidade"] == "pedido-demissao":
        aviso_bloco["observacao"] = (
            "Pedido de demissão: o empregado deve 30 dias de aviso; a proporcionalidade da Lei 12.506/2011 "
            "favorece só o empregado.")
        if e["aviso"] == "nao-cumprido":
            v = q2(sal)
            descontos_possiveis["aviso_nao_cumprido"] = item(
                v, "salário de 30 dias", f"{txt(sal)} / 30 x 30 = {txt(v)}",
                "CLT art. 487 §2º: o empregador pode descontar o salário do prazo do aviso não cumprido",
                "desconto")

    # ---- saldo de salário
    if e["dias_saldo"] > 0:
        v = q2(sal / 30 * e["dias_saldo"])
        inicio_mes = max(e["admissao"], e["saida"].replace(day=1))
        dias_desc = ("dias_saldo informado" if e["dias_saldo_informado"] else
                     f"de {inicio_mes.isoformat()} a {e['saida'].isoformat()}"
                     + (" (admissão no mês)" if inicio_mes == e["admissao"] else "") + ", limitado a 30")
        verbas["saldo_salario"] = item(
            v, "salário / 30 x dias trabalhados no mês", f"{txt(sal)} / 30 x {e['dias_saldo']} = {txt(v)}",
            "CLT art. 462 e art. 64 (mês comercial de 30 dias)", "salarial", dias=e["dias_saldo"],
            contagem_dias=dias_desc)
    elif regime == "intermitente" and not e["dias_saldo_informado"]:
        alertas.append("Intermitente: saldo de salário não calculado; informe 'dias_saldo' se houver convocação "
                       "trabalhada e não paga.")

    # ---- 13º proporcional
    pagar_13_fer = not (regime == "intermitente" and e["f13_quitados"])
    if regime == "intermitente" and e["f13_quitados"]:
        alertas.append("Intermitente: 13º e férias + 1/3 proporcionais considerados pagos a cada convocação "
                       "(CLT art. 452-A §6º). Informe ferias_13_quitados: false se não foram.")
    if mod["d13"] > 0 and pagar_13_fer:
        ini13 = max(e["admissao"], dt.date(e["saida"].year, 1, 1))
        for ano, meses in avos_13(ini13, projecao).items():
            n = sum(m["conta"] for m in meses)
            v = q2(rem / 12 * n * mod["d13"])
            chave = "decimo_terceiro_proporcional" if ano == e["saida"].year else f"decimo_terceiro_{ano}"
            frac = "" if mod["d13"] == 1 else f" x {mod['d13']}"
            desconto = e["adiant13"] if ano == e["saida"].year else ZERO
            calc = f"{txt(rem)} / 12 x {n}{frac} = {txt(v)}"
            bruto13 = v
            if desconto:
                calc += f" - adiantamento {txt(desconto)} = {txt(v - desconto)}"
                v = v - desconto
            extra13 = {"valor_bruto": txt(bruto13), "adiantamento": txt(desconto)} if desconto else {}
            verbas[chave] = item(
                v, f"remuneração / 12 x avos{frac}", calc,
                "Lei 4.090/62 art. 1º §§1º e 2º e art. 3º (fração igual ou superior a 15 dias conta como mês); "
                "Decreto 57.155/65 art. 1º p.ú." + ("; Lei 4.749/65 art. 2º (adiantamento)" if desconto else ""),
                "salarial", avos=n, **extra13,
                meses=[f"{m['mes']}: {m['dias']} dias ({'conta' if m['conta'] else 'não conta'})" for m in meses])

    # ---- férias vencidas
    um_terco_fund = "CF art. 7º XVII (terço constitucional)"
    if e["venc_simples"]:
        v = q2(rem * e["venc_simples"])
        verbas["ferias_vencidas"] = item(
            v, "remuneração x períodos vencidos", f"{txt(rem)} x {e['venc_simples']} = {txt(v)}",
            "CLT arts. 130 e 146 caput", "indenizatoria", periodos=e["venc_simples"])
        verbas["terco_ferias_vencidas"] = item(
            q2(v / 3), "férias vencidas / 3", f"{txt(v)} / 3 = {txt(q2(v / 3))}", um_terco_fund, "indenizatoria")
    if e["venc_dobro"]:
        v = q2(rem * 2 * e["venc_dobro"])
        verbas["ferias_vencidas_em_dobro"] = item(
            v, "remuneração x 2 x períodos", f"{txt(rem)} x 2 x {e['venc_dobro']} = {txt(v)}",
            "CLT art. 137 (período concessivo vencido sem concessão)", "indenizatoria", periodos=e["venc_dobro"])
        verbas["terco_ferias_vencidas_em_dobro"] = item(
            q2(v / 3), "férias em dobro / 3", f"{txt(v)} / 3 = {txt(q2(v / 3))}",
            um_terco_fund + "; Súmula 328 TST", "indenizatoria")

    # ---- férias proporcionais (e período completado pela projeção)
    if pagar_13_fer:
        inicio_pa = e["inicio_pa"]
        if inicio_pa is None:
            inicio_pa = e["admissao"]
            while soma_meses(inicio_pa, 12) <= e["saida"]:
                inicio_pa = soma_meses(inicio_pa, 12)
        completos, ini_prop, avos, meses = avos_ferias(inicio_pa, projecao)
        if completos:
            n = len(completos)
            v = q2(rem * n)
            periodos = [f"{a.isoformat()} a {b.isoformat()}" for a, b in completos]
            if mod["fprop"] == 0:
                alertas.append(f"Período aquisitivo completo não pago ({', '.join(periodos)}): informe-o em "
                               "ferias_vencidas_simples se não foi gozado.")
            else:
                verbas["ferias_periodo_completo"] = item(
                    v, "remuneração x períodos completados", f"{txt(rem)} x {n} = {txt(v)}",
                    "CLT art. 146 caput (período aquisitivo completo até o fim do contrato); CLT art. 487 §1º e OJ 82 SDI-1 TST "
                    "(o tempo do aviso indenizado conta para completar o período)",
                    "indenizatoria", periodos=periodos)
                verbas["terco_ferias_periodo_completo"] = item(
                    q2(v / 3), "férias / 3", f"{txt(v)} / 3 = {txt(q2(v / 3))}", um_terco_fund, "indenizatoria")
        if mod["fprop"] > 0 and avos:
            frac = "" if mod["fprop"] == 1 else f" x {mod['fprop']}"
            v = q2(rem / 12 * avos * mod["fprop"])
            verbas["ferias_proporcionais"] = item(
                v, f"remuneração / 12 x avos{frac}", f"{txt(rem)} / 12 x {avos}{frac} = {txt(v)}",
                "CLT art. 146 parágrafo único e art. 147 (1/12 por mês ou fração superior a 14 dias); "
                + ("Súmula 261 TST" if e["modalidade"] == "pedido-demissao" else
                   "Súmula 14 TST (50%)" if e["modalidade"] == "culpa-reciproca" else "Súmula 171 TST"),
                "indenizatoria", avos=avos, periodo_aquisitivo_desde=ini_prop.isoformat(), meses=meses)
            verbas["terco_ferias_proporcionais"] = item(
                q2(v / 3), "férias proporcionais / 3", f"{txt(v)} / 3 = {txt(q2(v / 3))}", um_terco_fund,
                "indenizatoria")
        elif mod["fprop"] == 0:
            regras.append("Súmula 171 TST: na justa causa não há férias proporcionais (só as vencidas)")

    total_verbas = sum((Decimal(x["valor"]) for x in verbas.values()), ZERO)

    # ---- FGTS
    chaves_base = [k for k, x in verbas.items()
                   if k == "saldo_salario" or k.startswith("decimo_terceiro") or k == "aviso_previo_indenizado"]
    base_fgts = sum((Decimal(verbas[k]["valor"]) for k in chaves_base), ZERO)
    dep8 = q2(base_fgts * Decimal("0.08"))
    aviso_ind = Decimal(verbas["aviso_previo_indenizado"]["valor"]) if "aviso_previo_indenizado" in verbas else ZERO
    dep8_multa = q2((base_fgts - aviso_ind) * Decimal("0.08"))
    fgts = {
        "base_deposito_rescisorio": txt(base_fgts),
        "verbas_na_base": chaves_base,
        "deposito_rescisorio_8": item(
            dep8, "8% x (saldo de salário + 13º + aviso indenizado)", f"8% x {txt(base_fgts)} = {txt(dep8)}",
            "Lei 8.036/90 art. 15; Súmula 305 TST (incide sobre o aviso indenizado); OJ 195 SDI-1 TST (não incide "
            "sobre férias indenizadas)", "fgts"),
        "saque": mod["saque"],
    }
    if aviso_ind:
        fgts["deposito_na_base_da_multa"] = item(
            dep8_multa, "8% x (saldo de salário + 13º), sem o aviso indenizado",
            f"8% x ({txt(base_fgts)} - aviso {txt(aviso_ind)}) = 8% x {txt(base_fgts - aviso_ind)} = {txt(dep8_multa)}",
            "OJ 42 II SDI-1 TST (multa sobre o saldo na data do pagamento, desconsiderada a projeção do aviso "
            "prévio indenizado)", "fgts")
    multa = None
    if regime == "domestico":
        dep32 = q2(base_fgts * Decimal("0.032"))
        fgts["deposito_rescisorio_3_2"] = item(
            dep32, "3,2% x a mesma base", f"3,2% x {txt(base_fgts)} = {txt(dep32)}",
            "LC 150/2015 art. 22 caput", "fgts")
        destino = {
            "sem-justa-causa": (Decimal("1"), "integral ao empregado"),
            "rescisao-indireta": (Decimal("1"), "integral ao empregado"),
            "culpa-reciproca": (Decimal("0.5"), "metade ao empregado (art. 22 §2º)"),
        }.get(e["modalidade"], (ZERO, "movimentada pelo empregador (art. 22 §1º)"))
        if destino[0] == 0:
            fgts["indenizacao_compensatoria"] = {"valor": "0.00", "destino": destino[1],
                                                 "fundamento": "LC 150/2015 art. 22 §1º"}
            multa = ZERO
        elif e["saldo_ic"] is None:
            formula_aberta.append(
                f"indenização compensatória = {destino[0]} x (saldo da conta de 3,2% + {txt(dep32)}) — informe "
                "saldo_indenizacao_compensatoria (extrato do eSocial/CEF)")
            fgts["indenizacao_compensatoria"] = {"valor": None, "destino": destino[1],
                                                 "fundamento": "LC 150/2015 art. 22"}
        else:
            multa = q2((e["saldo_ic"] + dep32) * destino[0])
            fgts["indenizacao_compensatoria"] = item(
                multa, "fração x (saldo da conta de 3,2% + depósito rescisório de 3,2%)",
                f"{destino[0]} x ({txt(e['saldo_ic'])} + {txt(dep32)}) = {txt(multa)}",
                "LC 150/2015 art. 22 (substitui a multa de 40% no doméstico)", "indenizatoria", destino=destino[1])
        regras.append("LC 150/2015 art. 22: no doméstico não há multa de 40%; a indenização é a conta de 3,2%")
    else:
        pct = mod["multa"]
        if pct == 0:
            fgts["multa"] = {"valor": "0.00", "percentual": "0",
                             "fundamento": "sem multa nesta modalidade (Lei 8.036/90 art. 18)"}
            multa = ZERO
        elif e["saldo_fgts"] is None:
            formula_aberta.append(
                f"multa do FGTS = {pct}% x (saldo do FGTS para fins rescisórios + {txt(dep8_multa)}) — informe "
                "saldo_fgts (extrato analítico da CEF); o script nunca estima o saldo")
            fgts["multa"] = {"valor": None, "percentual": format(pct, "f"),
                             "formula": f"{pct}% x (saldo_fgts + depósito rescisório sem o FGTS do aviso indenizado)",
                             "fundamento": "Lei 8.036/90 art. 18 §§1º e 2º; OJ 42 II SDI-1 TST"}
        else:
            base_multa = e["saldo_fgts"] + dep8_multa
            multa = q2(base_multa * pct / 100)
            fgts["multa"] = item(
                multa, f"{pct}% x (saldo do FGTS + depósito rescisório sem o FGTS do aviso indenizado)",
                f"{pct}% x ({txt(e['saldo_fgts'])} + {txt(dep8_multa)}) = {pct}% x {txt(base_multa)} = {txt(multa)}",
                ("Lei 8.036/90 art. 18 §1º (40%)" if pct == 40 else
                 ("CLT art. 484-A I b (20%)" if e["modalidade"] == "acordo-484a" else "Lei 8.036/90 art. 18 §2º (20%)"))
                + "; OJ 42 II SDI-1 TST (o FGTS do aviso indenizado não entra na base da multa)",
                "indenizatoria", percentual=format(pct, "f"))
            alertas.append("O saldo_fgts informado deve ser o saldo para fins rescisórios (todos os depósitos do "
                           "contrato, atualizados), conferido no extrato analítico da CEF.")

    # ---- condicionais (fora do total)
    v467 = q2(total_verbas / 2)
    condicionais = {
        "aviso": "Multas condicionais: dependem de fato a provar (atraso, controvérsia) e NUNCA entram no total bruto.",
        "multa_477_par8": item(
            q2(rem), "um salário (parcelas de natureza salarial informadas)",
            f"{txt(rem)}" if e["variaveis"] == 0 else f"salário {txt(sal)} + média de variáveis {txt(e['variaveis'])} "
                                                      f"= {txt(rem)}",
            "CLT art. 477 §8º: devida se as verbas não forem pagas no prazo de 10 dias do §6º, salvo mora do "
            "empregado; Tema 142 TST (base = parcelas de natureza salarial, não só o salário-base)", "condicional"),
        "multa_467": item(
            v467, "50% x verbas rescisórias incontroversas não pagas na 1ª audiência",
            f"50% x {txt(total_verbas)} = {txt(v467)} (sobre todas as verbas do TRCT; ajuste à parte incontroversa)",
            "CLT art. 467", "condicional",
            observacao="[VERIFICAR] Se a multa do FGTS integra a base do art. 467 depende do entendimento do juízo."),
    }

    # ---- bases tributárias (informativas)
    bases = {
        "aviso": ALERTA_TRIBUTOS,
        "inss_salario": txt(sum((Decimal(verbas[k]["valor"]) for k in verbas if k == "saldo_salario"), ZERO)),
        "inss_13": txt(sum((Decimal(verbas[k].get("valor_bruto") or verbas[k]["valor"]) for k in verbas
                            if k.startswith("decimo_terceiro")), ZERO)),
        "nao_incidem_inss": [k for k in verbas if k.startswith(("ferias", "terco", "aviso"))],
        "fundamento": ("Lei 8.212/91 art. 28 I e §7º (salário e 13º; a base do 13º é o valor bruto, sem deduzir o "
                       "adiantamento — IN RFB 2.110/2022) e §9º d (férias indenizadas e terço); aviso "
                       "indenizado sem contribuição (STJ, Tema 478). IRRF: férias indenizadas + 1/3 isentas "
                       "(Súmula 386 STJ); [VERIFICAR] as demais pela legislação vigente"),
    }

    if multa is None or pendente_aviso:
        total = None
        alertas.append("Total bruto em aberto: falta dado (ver formula_aberta).")
    else:
        total = total_verbas + dep8 + multa
    totais = {
        "verbas_trct": txt(total_verbas),
        "fgts_deposito_rescisorio_8": txt(dep8),
        "multa_fgts_ou_indenizacao": txt(multa),
        "total_bruto": txt(total),
        "composicao": "verbas do TRCT + depósito de 8% sobre as verbas rescisórias + multa do FGTS (ou indenização "
                      "compensatória do doméstico, que já inclui o depósito de 3,2%); multas condicionais fora",
    }
    if total is None and not pendente_aviso:
        totais["total_sem_multa"] = txt(total_verbas + dep8)
    elif pendente_aviso:
        totais["parcial_sem_aviso_restante"] = txt(total_verbas + dep8 + (multa or ZERO))
        totais["parcial_aviso"] = ("parcial: faltam a indenização do aviso trabalhado (dias restantes e excedente de "
                                   "30) e a projeção no 13º e nas férias (ver formula_aberta)")

    saida = {
        "versao": VERSAO,
        "modalidade": e["modalidade"],
        "regime": regime,
        "contrato": {"admissao": e["admissao"].isoformat(), "saida": e["saida"].isoformat(),
                     "data_aviso": e["data_aviso"].isoformat(), "fim_projetado": projecao.isoformat(),
                     "base": base_txt},
        "aviso_previo": aviso_bloco,
        "verbas": verbas,
        "fgts": fgts,
        "totais": totais,
        "condicionais": condicionais,
        "descontos_possiveis": descontos_possiveis,
        "bases_tributarias": bases,
        "regra_aplicada": regras,
        "alertas": alertas,
        "formula_aberta": formula_aberta,
        "convencao": "Decimal com ROUND_HALF_UP; cada verba arredondada a 2 casas e o terço calculado sobre a verba "
                     "já arredondada; totais somam as verbas arredondadas.",
    }
    return (EXIT_FALTA_DADO if formula_aberta else EXIT_OK), saida


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Verbas rescisórias (modalidades: " + ", ".join(MODALIDADES) + "; regimes: "
                    + ", ".join(REGIMES) + "). Entrada JSON por --entrada ou stdin.")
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
