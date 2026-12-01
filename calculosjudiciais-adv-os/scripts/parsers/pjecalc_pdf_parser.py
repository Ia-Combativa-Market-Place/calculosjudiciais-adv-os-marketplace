#!/usr/bin/env python3
"""
pjecalc_pdf_parser.py — Parser do PDF do PJE-Calc Cidadao (CSJT/CNJ).

Le PDF gerado pelo PJE-Calc Cidadao (qualquer versao 2.x.x) e retorna
dict Python estruturado com:

- metadata: numero do processo, calculo, partes, periodo, versao
- resumo: lista de verbas + totais (bruto, juros, geral)
- criterios: indices aplicados + sumulas + aliquotas + marco juros
- auditoria: checks automaticos (ADC 58/59, Sum. 368 TST, IRPF, etc)
- qualidade_extracao: extrator usado + caracteres ilegiveis (U+FFFD)

USO MANUAL:
    macOS/Linux:  python3 pjecalc_pdf_parser.py <pdf_path>
    Windows:      py -3 pjecalc_pdf_parser.py <pdf_path>   (ou: python ...)
    No Windows, nunca `python3`: abre o atalho da Microsoft Store.

INTEGRACAO:
    A skill `parser-auditor-pjecalc` aciona este script via subprocess
    e consome o stdout (JSON dumpado, sempre em UTF-8).

DEPENDENCIAS (em ordem de preferencia):
    1. pdfplumber (pip install pdfplumber) — mais robusto pra tabelas
    2. PyPDF2 ou pypdf (pip install pypdf) — fallback
    3. pdftotext (poppler-utils — CLI) — fallback final

Se o texto do primeiro extrator vier com caracteres ilegiveis (U+FFFD,
fonte sem mapa de caracteres), os demais disponiveis tambem sao
tentados e vale o que tiver menos; no empate, vale a ordem acima.

PROIBICOES:
- Nao chama API externa em runtime
- Nao modifica o PDF original
- Nao assume layout — sempre confere antes de extrair
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any


# Caractere que o extrator devolve quando a fonte do PDF nao traz o mapa
# do glifo (acentos e "º" do PJE-Calc offline saem assim em alguns PDFs).
ILEGIVEL = "�"

AVISO_INSTALACAO = (
    "Nenhuma estrategia de extracao funcionou. Instale uma das opcoes:\n"
    "  - pdfplumber (RECOMENDADO):\n"
    "      macOS/Linux: python3 -m pip install pdfplumber\n"
    "      Windows:     py -3 -m pip install pdfplumber\n"
    "  - pypdf (mesmo comando, trocando pdfplumber por pypdf)\n"
    "  - poppler (pdftotext): brew install poppler  (ou apt install poppler-utils)"
)


# ---------------------------------------------------------------------------
# EXTRACAO DE TEXTO — 3 estrategias com fallback
# ---------------------------------------------------------------------------


def _extract_text_pdfplumber(pdf_path: str) -> str | None:
    """Tenta extrair texto via pdfplumber (preferido pra tabelas)."""
    try:
        import pdfplumber  # type: ignore
    except ImportError:
        return None
    try:
        paginas: list[str] = []
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                txt = page.extract_text(x_tolerance=2, y_tolerance=2) or ""
                paginas.append(txt)
        return "\n\n--- PAGINA ---\n\n".join(paginas)
    except Exception as exc:  # pragma: no cover
        print(f"[parser] pdfplumber falhou: {exc}", file=sys.stderr)
        return None


def _extract_text_pypdf2(pdf_path: str) -> str | None:
    """Fallback via PyPDF2."""
    try:
        from PyPDF2 import PdfReader  # type: ignore
    except ImportError:
        try:
            from pypdf import PdfReader  # type: ignore
        except ImportError:
            return None
    try:
        reader = PdfReader(pdf_path)
        paginas = [page.extract_text() or "" for page in reader.pages]
        return "\n\n--- PAGINA ---\n\n".join(paginas)
    except Exception as exc:  # pragma: no cover
        print(f"[parser] PyPDF2 falhou: {exc}", file=sys.stderr)
        return None


def _extract_text_pdftotext_cli(pdf_path: str) -> str | None:
    """Fallback final via CLI pdftotext (poppler-utils)."""
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", pdf_path, "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if result.returncode == 0 and result.stdout:
            return result.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:  # pragma: no cover
        print(f"[parser] pdftotext CLI falhou: {exc}", file=sys.stderr)
    return None


def extract_text(pdf_path: str) -> tuple[str, str]:
    """
    Tenta extrair texto do PDF usando 3 estrategias em ordem.

    Fica com o primeiro texto sem caracteres ilegiveis (U+FFFD). Se todos
    tiverem, fica com o de menor contagem; no empate, vale a ordem
    (pdfplumber, PyPDF2/pypdf, pdftotext). O texto sai em NFC (acentos
    compostos), para "a" + til solto nao quebrar as buscas.

    Retorna: (texto_extraido, metodo_utilizado).
    Levanta RuntimeError se nenhuma das 3 funcionar.
    """
    pdf = Path(pdf_path)
    if not pdf.exists():
        raise FileNotFoundError(f"PDF nao encontrado: {pdf_path}")

    melhor: tuple[str, str, int] | None = None
    for metodo, fn in (
        ("pdfplumber", _extract_text_pdfplumber),
        ("PyPDF2/pypdf", _extract_text_pypdf2),
        ("pdftotext-cli", _extract_text_pdftotext_cli),
    ):
        txt = fn(pdf_path)
        if not txt or len(txt.strip()) <= 50:
            continue
        ilegiveis = txt.count(ILEGIVEL)
        if melhor is None or ilegiveis < melhor[2]:
            melhor = (txt, metodo, ilegiveis)
        if ilegiveis == 0:
            break

    if melhor is None:
        raise RuntimeError(AVISO_INSTALACAO)
    return unicodedata.normalize("NFC", melhor[0]), melhor[1]


# ---------------------------------------------------------------------------
# TEXTO NORMALIZADO — so para busca
# ---------------------------------------------------------------------------
#
# As buscas rodam sobre uma copia do texto do MESMO tamanho, caractere a
# caractere: sem acentos, "º"/"°" viram "o", "ª" vira "a", tracos viram
# "-" e U+FFFD vira "?". Por isso as regex abaixo aceitam "?" no lugar de
# letra acentuada (ex.: "vers[a?]o") e "nº" como "n[o?.]". Como as posicoes
# batem, o que e exibido sai do texto original pelo mesmo intervalo.

_TRACOS = "‐‑‒–—−"


@lru_cache(maxsize=None)
def _normalizar_char(c: str) -> str:
    if c == ILEGIVEL:
        return "?"
    if c in "º°":
        return "o"
    if c == "ª":
        return "a"
    if c in _TRACOS:
        return "-"
    base = "".join(ch for ch in unicodedata.normalize("NFD", c) if not unicodedata.combining(ch))
    return base if len(base) == 1 else c


def normalizar(texto: str) -> str:
    """Copia do texto, do mesmo tamanho, so para busca (ver acima)."""
    return "".join(_normalizar_char(c) for c in texto)


def _preparar(texto: str) -> tuple[str, str]:
    """Texto em NFC e sua copia normalizada (acento decomposto viraria 2 caracteres)."""
    texto = unicodedata.normalize("NFC", texto)
    return texto, normalizar(texto)


# ---------------------------------------------------------------------------
# REGEX — rodam sobre o texto normalizado
# ---------------------------------------------------------------------------

# "nº", "n.º", "n°", "no", "n?" (º ilegivel) ou nada.
_NUM = r"(?:n[o?.]{0,2}\W{0,3})?"

# Valor monetario BR estrito: 1.234,56 (nunca 1234,56 nem 1,0234).
_MOEDA = r"(?<![\d.,])\d{1,3}(?:\.\d{3})*,\d{2}(?!\d)"

RE_CNJ = re.compile(r"\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}")
RE_PROCESSO = re.compile(r"Processo[^\d]{0,40}?(" + RE_CNJ.pattern + ")", re.IGNORECASE)
# Rotulo de identificacao: "Calculo:" ou "Calculo n(o|.o|?)" e o numero na MESMA
# linha. "Resumo do Calculo" seguido de "13o SALARIO" (titulo de secao) nao vale.
RE_CALCULO_NRO = re.compile(
    r"C[a?]lculo[ \t]*(?::|n[o?.]{0,2})[ \t.:]*(\d+)(?![\d/])", re.IGNORECASE
)
# So com dois-pontos: "Reclamante"/"Reclamado" sem ":" e cabecalho de tabela
# ("Descricao do Bruto Devido ao Reclamante ...").
RE_RECLAMANTE = re.compile(r"Reclamante[ \t]*:[ \t]*(.+?)(?:\n|Reclamado)", re.IGNORECASE | re.DOTALL)
RE_RECLAMADO = re.compile(
    r"Reclamado[ \t]*:[ \t]*(.+?)(?:\n|Per[i?]odo|Data)", re.IGNORECASE | re.DOTALL
)
RE_PERIODO = re.compile(
    r"Per[i?]odo[^:\n]*:?\s*(\d{2}/\d{2}/\d{4})\s*(?:a|at[e?]|-)\s*(\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
RE_DATA_AJUIZ = re.compile(
    r"(?:Data\s+(?:do\s+)?ajuizamento|Ajuizamento)[:\s]+(\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
RE_DATA_LIQ = re.compile(
    r"(?:Data\s+(?:da\s+)?liquida[c?][a?]o|Liquida[c?][a?]o)[:\s]+(\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
# "versao do PJE-Calc: 2.11.0" e o rodape "Calculo liquidado por offline na versao 2.12.0".
# Palavra inteira ("conversao" nao conta) e numero que nao e valor ("1.234.567,89").
RE_VERSAO_PJE = re.compile(
    r"\bvers[a?]o[^\d\n]{0,40}?(\d+\.\d+\.\d+)(?!\d|,\d)", re.IGNORECASE
)

# Bloco do resumo e suas linhas.
RE_RESUMO = re.compile(r"Resumo\s+do\s+C[a?]lculo", re.IGNORECASE)
# Linha de verba: nome + exatamente 3 valores (corrigido, juros, total) no fim.
RE_VERBA_LINHA = re.compile(
    r"^(?P<nome>.+?)\s+(?P<corrigido>" + _MOEDA + r")\s+(?P<juros>" + _MOEDA
    + r")\s+(?P<total>" + _MOEDA + r")\s*$"
)
RE_MOEDA_NO_FIM = re.compile(r"\s" + _MOEDA + r"$")
RE_LINHA_TOTAL = re.compile(r"^total\b.*?(" + _MOEDA + r")\s*$", re.IGNORECASE)
RE_LETRA = re.compile(r"[^\W\d_]|" + ILEGIVEL)

# Criterios — titulo do bloco, indices e marcos
RE_CRITERIOS_TITULO = re.compile(r"Crit[e?]rios?\s+de\s+C[a?]lculo", re.IGNORECASE)
RE_IPCA_E_ATE = re.compile(r"IPCA\s*-?\s*E\s+at[e?]\s+(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
RE_SELIC_APOS = re.compile(
    r"Selic\s+a\s+partir\s+de\s+(\d{2}/\d{2}/\d{4})", re.IGNORECASE
)
RE_IPCA_E = re.compile(r"\bIPCA\s*-?\s*E\b", re.IGNORECASE)
RE_SELIC = re.compile(r"\bSELIC\b", re.IGNORECASE)
RE_ADC = re.compile(r"\bADCs?\b\W{0,6}" + _NUM + r"5[89]\b", re.IGNORECASE)
# Negacao na frase da ocorrencia ("Nao foi aplicado IPCA-E ate ...", "Sumula 368 nao aplicada",
# "inaplicavel", "incabivel", "descabido").
RE_NEGACAO = re.compile(
    r"\b(?:n[a?]o|nem|sem|deixou\s+de)\b|\b(?:afastad|inaplic|incab|descab)", re.IGNORECASE
)
# Item numerado ("2. ...", "3) ...") abre frase nova.
RE_ITEM_NUMERADO = re.compile(r"^\s*\d{1,3}[.)]\s")
# "Sumula 368", "Sumulas 368", "Sumula n? 368", "Sum. 368", "SUM-368"; o tribunal vem logo depois, se vier.
RE_SUMULA = re.compile(
    r"\bS[u?]m(?:ulas?)?\.?[\s-]*" + _NUM + r"(\d{1,3})\b(?=([^\n]{0,40}))", re.IGNORECASE
)
RE_TRIBUNAL = re.compile(r"\b(TST|STJ|STF)\b", re.IGNORECASE)
RE_ALIQ_INSS = re.compile(
    r"al[i?]quota\s+INSS\s+(?:empresa)?[:\s]+(\d+(?:[,.]\d+)?)\s*%", re.IGNORECASE
)
RE_LEI_14905 = re.compile(r"\bLei\W{0,3}" + _NUM + r"14\.?905\b", re.IGNORECASE)
RE_CC_406 = re.compile(
    r"(?:\bCC\b|C[o?]digo\s+Civil)\W{0,5}(?:art(?:igo|\.)?\W{0,3})?406\b"
    r"|\bart(?:igo|\.)?\W{0,3}406\b[^\n]{0,15}?(?:\bCC\b|C[o?]digo\s+Civil)",
    re.IGNORECASE,
)
RE_IRPF = (
    re.compile(r"IRPF[^\n]*tabela\s+progressiva\s+acumulada", re.IGNORECASE),
    re.compile(r"\bLei\W{0,3}" + _NUM + r"7\.?713\b", re.IGNORECASE),
    re.compile(r"\bart(?:igo|\.)?\W{0,3}12\s*-?\s*A\b", re.IGNORECASE),
)


# ---------------------------------------------------------------------------
# FRASE DA OCORRENCIA — para conferir negacao
# ---------------------------------------------------------------------------


# Palavras que terminam em ponto sem fechar sentenca ("art. 5", "Dec. Federal").
_ABREVIATURAS = frozenset(
    "art arts n no nos inc incs sum fl fls dec res lei ex etc p pag cf al obs proc "
    "dr dra sr sra par vol min rel des ed op cit "
    "excmo excma exmo exma ilmo ilma prov ltda ac resp rr arr ag agr ml tp".split()
)
# Ponto + espaco/quebra + maiuscula (texto normalizado: acento ja saiu).
RE_FIM_SENTENCA = re.compile(r"(\S*)\.(\s+)(?=[A-Z])")


def _frase_com_pos(norm: str, inicio: int, fim: int) -> tuple[str, int]:
    """
    Frase da ocorrencia norm[inicio:fim] e a posicao em norm onde ela comeca.

    A frase e feita das linhas onde a ocorrencia comeca e termina,
    estendidas para tras e para a frente (no maximo 2 linhas de cada lado)
    enquanto a vizinha continua a mesma frase: a linha anterior nao termina
    em ".", ";" ou ":", a propria linha nao termina nesses sinais. Linha em
    branco e item numerado ("2. ...") abrem frase nova.
    """
    linhas = norm.split("\n")
    i = norm.count("\n", 0, inicio)
    j = norm.count("\n", 0, max(fim - 1, inicio))

    def _fecha(linha: str) -> bool:
        linha = linha.rstrip()
        return not linha or linha[-1] in ".;:"

    def _abre(linha: str) -> bool:
        return not linha.strip() or bool(RE_ITEM_NUMERADO.match(linha))

    for _ in range(2):
        if i == 0 or _abre(linhas[i]) or _fecha(linhas[i - 1]):
            break
        i -= 1
    for _ in range(2):
        if j + 1 >= len(linhas) or _fecha(linhas[j]) or _abre(linhas[j + 1]):
            break
        j += 1
    pos = sum(len(linha) + 1 for linha in linhas[:i])
    return "\n".join(linhas[i : j + 1]), pos


# Sentenca que ABRE negando ("Nao aplicada.", "6. Sem incidencia ...") e fala da menção anterior.
# Negacao FORTE em qualquer posicao da sentenca seguinte. "sem" fica de fora: no meio da
# frase e o do item 5 real do PJe-Calc ("... inclusive, sem juros e multa de mora").
RE_NEGACAO_FORTE = re.compile(
    r"\b(?:n[a?]o|nem|deixou\s+de)\b|(?:afastad|inaplic|incab|descab)", re.IGNORECASE
)
RE_ABRE_NEGANDO = re.compile(
    r"\s*(?:\d{1,3}[.)]\s+)?\W*(?:\b(?:n[a?]o|nem|sem|nenhum[a]?|deixou\s+de)\b|(?:afastad|inaplic|incab|descab))",
    re.IGNORECASE,
)


def _cortes(texto: str) -> list[int]:
    """Posicoes (inicio de sentenca) em texto: 0, cada fronteira valida e o fim."""
    cortes = [0]
    for m in RE_FIM_SENTENCA.finditer(texto):
        palavra = re.sub(r"^\W+", "", m.group(1)).lower()
        if palavra not in _ABREVIATURAS:
            cortes.append(m.end())
    cortes.append(len(texto))
    return cortes


def _sentenca(norm: str, inicio: int, fim: int) -> str:
    """
    Sentenca(s) da ocorrencia dentro da frase. Fronteira = ponto + espaco/
    quebra + maiuscula, exceto depois de abreviatura ("art.", "Dec.", "n.").
    Ponto dentro de numero ("7.713/88") nao tem espaco depois, entao nunca
    corta; ";" e "," nunca cortam. Ocorrencia que atravessa fronteira leva
    todas as sentencas que toca. Em duvida, nao corta.

    A sentenca SEGUINTE (mesmo em outra linha ou item numerado) entra junto
    quando ABRE com negacao ("Nao aplicada.", "6. Sem incidencia") ou quando
    CONTEM negacao forte em qualquer posicao ("Para salarios, nao aplicada.").
    "sem" no meio dela nao conta (e o item 5 real do PJe-Calc). Falso positivo
    e aceito, falso negativo nao.
    """
    frase, pos = _frase_com_pos(norm, inicio, fim)
    cortes = _cortes(frase)
    ini, fi = inicio - pos, max(fim - pos, inicio - pos + 1)
    primeira = max(k for k in range(len(cortes) - 1) if cortes[k] <= max(ini, 0))
    ultima = min(k for k in range(1, len(cortes)) if cortes[k] >= min(fi, len(frase))) - 1
    trecho = frase[cortes[primeira] : cortes[ultima + 1]]
    resto = norm[pos + cortes[ultima + 1] :]
    # Sentenca seguinte sem o numero do item ("6. ") e sem espaco na frente.
    seguinte = re.sub(r"^\s*(?:\d{1,3}[.)]\s+)?", "", resto)
    seguinte = seguinte[: _cortes(seguinte)[1]]
    if RE_ABRE_NEGANDO.match(resto) or RE_NEGACAO_FORTE.search(seguinte):
        return trecho + " " + seguinte
    return trecho


def _alguma_negada(norm: str, ocorrencias: list[re.Match[str]]) -> bool:
    """Alguma ocorrencia tem negacao na sua sentenca."""
    return any(RE_NEGACAO.search(_sentenca(norm, m.start(), m.end())) for m in ocorrencias)


def _ocorrencias(norm: str, *regexes: re.Pattern[str]) -> list[re.Match[str]]:
    return [m for regex in regexes for m in regex.finditer(norm)]


# ---------------------------------------------------------------------------
# PARSE PRINCIPAL
# ---------------------------------------------------------------------------


def _br_to_float(valor_str: str) -> float:
    """Converte '6.757,70' (BR) em 6757.70 (float)."""
    clean = valor_str.strip().replace(".", "").replace(",", ".")
    try:
        return float(clean)
    except ValueError:
        return 0.0


def parse_metadata(texto: str) -> dict[str, Any]:
    """Extrai metadata do PDF."""
    texto, norm = _preparar(texto)

    def _grupo_seguro(regex: re.Pattern[str], default: str = "") -> str:
        m = regex.search(norm)
        return m.group(1).strip() if m else default

    def _trecho_original(regex: re.Pattern[str]) -> str:
        m = regex.search(norm)
        return texto[m.start(1) : m.end(1)].strip()[:200] if m else ""

    # Processo: numero CNJ, de preferencia o que vem logo depois de "Processo".
    m_proc = RE_PROCESSO.search(norm) or RE_CNJ.search(norm)
    processo = m_proc.group(m_proc.lastindex or 0) if m_proc else ""

    periodo_match = RE_PERIODO.search(norm)
    periodo_calculo = (
        f"{periodo_match.group(1)} a {periodo_match.group(2)}" if periodo_match else ""
    )

    return {
        "processo": processo,
        "calculo_nro": _grupo_seguro(RE_CALCULO_NRO),
        "reclamante": _trecho_original(RE_RECLAMANTE),
        "reclamado": _trecho_original(RE_RECLAMADO),
        "periodo_calculo": periodo_calculo,
        "data_ajuizamento": _grupo_seguro(RE_DATA_AJUIZ),
        "data_liquidacao": _grupo_seguro(RE_DATA_LIQ),
        "versao_pjecalc": _grupo_seguro(RE_VERSAO_PJE),
    }


def parse_resumo(texto: str) -> dict[str, Any]:
    """
    Extrai as verbas do "Resumo do Calculo" e o total da linha "Total".

    Verba = linha com nome + 3 valores (corrigido, juros, total) no fim.
    O total geral sai da ultima coluna da linha "Total" que fecha a
    tabela, na mesma linha, depois de ao menos uma verba; se nao houver,
    fica None (nunca a soma).
    """
    texto, norm = _preparar(texto)
    idx_resumo = RE_RESUMO.search(norm)
    inicio = idx_resumo.end() if idx_resumo else 0

    verbas: list[dict[str, Any]] = []
    total_geral: float | None = None
    for linha_norm, linha in zip(norm[inicio:].splitlines(), texto[inicio:].splitlines()):
        linha_norm, linha = linha_norm.strip(), linha.strip()

        m_total = RE_LINHA_TOTAL.match(linha_norm)
        if m_total:
            # So vale a linha Total que fecha a tabela de verbas; antes da
            # primeira verba ("Total de horas extras 220,00") nao e o total.
            if verbas:
                total_geral = _br_to_float(m_total.group(1))
                break
            continue

        m = RE_VERBA_LINHA.match(linha)
        if not m:
            continue
        nome = m.group("nome").strip()
        # Exatamente 3 valores: nome que termina em valor = linha com 4+ colunas.
        if len(nome) < 3 or not RE_LETRA.search(nome) or RE_MOEDA_NO_FIM.search(nome):
            continue
        verbas.append(
            {
                "nome": nome.replace(ILEGIVEL, "?"),
                "nome_com_caracteres_ilegiveis": ILEGIVEL in nome,
                "valor_corrigido": _br_to_float(m.group("corrigido")),
                "juros": _br_to_float(m.group("juros")),
                "total": _br_to_float(m.group("total")),
            }
        )

    return {
        "verbas": verbas,
        "total_bruto": round(sum(v["valor_corrigido"] for v in verbas), 2),
        "total_juros": round(sum(v["juros"] for v in verbas), 2),
        "soma_verbas": round(sum(v["total"] for v in verbas), 2),
        "total_geral": total_geral,
    }


def parse_criterios(texto: str) -> dict[str, Any]:
    """Extrai criterios do calculo."""
    _, norm = _preparar(texto)
    criterios: dict[str, Any] = {}

    m_ipca = RE_IPCA_E_ATE.search(norm)
    if m_ipca:
        criterios["indice_correcao_pre"] = f"IPCA-E ate {m_ipca.group(1)}"

    m_selic = RE_SELIC_APOS.search(norm)
    if m_selic:
        criterios["indice_correcao_pos"] = f"Selic a partir de {m_selic.group(1)}"
        criterios["juros_taxa_legal_inicio"] = m_selic.group(1)

    sumulas: list[str] = []
    for m in RE_SUMULA.finditer(norm):
        trib = RE_TRIBUNAL.search(m.group(2))
        rotulo = f"Sumula {m.group(1)}" + (f" {trib.group(1).upper()}" if trib else "")
        if rotulo not in sumulas:
            sumulas.append(rotulo)
    if sumulas:
        criterios["sumula_aplicada"] = ", ".join(sumulas[:5])

    m_aliq = RE_ALIQ_INSS.search(norm)
    if m_aliq:
        criterios["aliquota_inss_empresa"] = _br_to_float(m_aliq.group(1)) / 100

    # Fundamento negado ("... nao aplicados") nao entra como aplicado.
    if (
        RE_LEI_14905.search(norm)
        and RE_CC_406.search(norm)
        and not _alguma_negada(norm, _ocorrencias(norm, RE_LEI_14905, RE_CC_406))
    ):
        criterios["fundamento_juros_pos_2024"] = (
            "CC 406 paragrafo unico (Lei 14.905/2024)"
        )

    return criterios


def auditar(
    metadata: dict[str, Any],
    resumo: dict[str, Any],
    criterios: dict[str, Any],
    texto: str,
) -> dict[str, Any]:
    """Aplica checks de auditoria automatica."""
    checks: list[dict[str, str]] = []
    alertas: list[dict[str, str]] = []
    texto, norm = _preparar(texto)
    # Conta so os ilegiveis do bloco de criterios em diante: um glifo de
    # logotipo ou de nome de verba nao esconde mencao a criterio.
    m_bloco = RE_CRITERIOS_TITULO.search(norm)
    ilegiveis = texto[m_bloco.start() :].count(ILEGIVEL) if m_bloco else 0

    def _nao_encontrado(item_alerta: str, item_verificar: str, recomendacao: str) -> None:
        # Com caracteres ilegiveis nos criterios, a mencao pode estar entre
        # eles: nunca afirmar ausencia, pedir conferencia. Sem eles, ALERTA.
        if ilegiveis:
            alertas.append(
                {
                    "item": item_verificar,
                    "status": "VERIFICAR",
                    "recomendacao": (
                        f"O bloco de critérios tem {ilegiveis} caracteres ilegíveis na extração; a "
                        "menção pode estar entre eles. Conferir no bloco 'Critério de Cálculo e "
                        "Fundamentação Legal' do PDF."
                    ),
                }
            )
        else:
            alertas.append({"item": item_alerta, "status": "ALERTA", "recomendacao": recomendacao})

    def _mencao_negada(item: str, oque: str) -> None:
        alertas.append(
            {
                "item": f"{item} — menção negada; conferir no PDF",
                "status": "VERIFICAR",
                "recomendacao": (
                    f"O texto cita {oque}, mas com negação na mesma sentença ('não', 'nem', 'sem', "
                    "'afastado', 'deixou de'). Conferir no bloco 'Critério de Cálculo e "
                    "Fundamentação Legal' do PDF se foi de fato aplicado."
                ),
            }
        )

    # Regra dos checks 1 a 4: se qualquer ocorrencia tiver negacao na sua
    # sentenca (ver _sentenca), VERIFICAR, nunca OK.

    # Check 1 — ADC 58/59 STF aplicada: OK so com "IPCA-E ate <data>" e
    # "Selic a partir de <data>", sem negacao na frase deles nem da ADC.
    # Mencao solta ou negada ("ADC 58/59 nao aplicada", "IPCA-E em todo o
    # periodo", "nao foi aplicado IPCA-E ate ..."): VERIFICAR, nunca OK.
    datada_negada = _alguma_negada(norm, _ocorrencias(norm, RE_IPCA_E_ATE, RE_SELIC_APOS, RE_ADC))
    if (
        criterios.get("indice_correcao_pre")
        and criterios.get("indice_correcao_pos")
        and not datada_negada
    ):
        checks.append(
            {
                "item": "ADC 58/59 STF aplicada (IPCA-E ate ajuizamento + Selic apos)",
                "status": "OK",
            }
        )
    elif RE_ADC.search(norm) or RE_IPCA_E.search(norm) or RE_SELIC.search(norm):
        alertas.append(
            {
                "item": "ADC 58/59 STF — menção sem as datas de corte ou negada; conferir no PDF (IPCA-E até o ajuizamento + Selic após)",
                "status": "VERIFICAR",
                "recomendacao": (
                    "O texto cita a ADC 58/59, o IPCA-E ou a SELIC, mas sem 'IPCA-E até <data>' e "
                    "'Selic a partir de <data>', ou com negação na mesma sentença ('não', 'nem', "
                    "'sem', 'afastado', 'deixou de'). Conferir no bloco 'Critério de Cálculo e "
                    "Fundamentação Legal': TR, IPCA-E em todo o período ou juros de 1% a.m. "
                    "após o ajuizamento são ALERTA."
                ),
            }
        )
    else:
        _nao_encontrado(
            "ADC 58/59 STF — indices pre/pos NAO foram detectados explicitamente",
            "ADC 58/59 STF — conferir no PDF (IPCA-E até o ajuizamento + Selic após)",
            "Confirmar manualmente no laudo do calculo",
        )

    # Check 2 — Sumula 368 TST
    sumula_368 = [m for m in RE_SUMULA.finditer(norm) if m.group(1) == "368"]
    if _alguma_negada(norm, sumula_368):
        _mencao_negada("Súmula 368 TST itens IV/V", "a Súmula 368 do TST")
    elif sumula_368:
        checks.append(
            {
                "item": "Sumula 368 TST itens IV/V (contribuicao social)",
                "status": "OK",
            }
        )
    else:
        _nao_encontrado(
            "Sumula 368 TST itens IV/V NAO mencionada explicitamente",
            "Súmula 368 TST itens IV/V — conferir no PDF",
            "Confirmar se INSS empregado deduzido antes dos juros",
        )

    # Check 3 — IRPF tabela progressiva acumulada
    irpf = _ocorrencias(norm, *RE_IRPF)
    if _alguma_negada(norm, irpf):
        _mencao_negada(
            "IRPF tabela progressiva acumulada (Lei 7.713/88 art. 12-A)",
            "a tabela progressiva acumulada, a Lei 7.713/88 ou o art. 12-A",
        )
    elif irpf:
        checks.append(
            {
                "item": "IRPF tabela progressiva acumulada (Lei 7.713/88 art. 12-A)",
                "status": "OK",
            }
        )
    else:
        _nao_encontrado(
            "IRPF — nao foi detectada aplicacao explicita do regime de competencia (Lei 7.713/88 art. 12-A)",
            "IRPF tabela progressiva acumulada (Lei 7.713/88 art. 12-A) — conferir no PDF",
            "Confirmar se IRPF aplicado pela tabela acumulada e nao mes a mes",
        )

    # Check 4 — Fundamento dos juros pos 2024 (Lei 14.905 + CC 406); ausente
    # nao gera alerta.
    if _alguma_negada(norm, _ocorrencias(norm, RE_LEI_14905, RE_CC_406)):
        _mencao_negada(
            "Fundamento dos juros pós 2024-08-30 (Lei 14.905/CC 406 par. único)",
            "a Lei 14.905/2024 ou o art. 406 do CC",
        )
    elif criterios.get("fundamento_juros_pos_2024"):
        checks.append(
            {
                "item": "Fundamento dos juros pos 2024-08-30 (Lei 14.905/CC 406 par. unico)",
                "status": "OK",
            }
        )

    # Check 5 — Aliquota INSS empresarial
    aliq = criterios.get("aliquota_inss_empresa")
    if aliq is not None:
        if abs(aliq - 0.20) < 0.001:
            checks.append(
                {
                    "item": "Aliquota INSS empresa (20% padrao)",
                    "status": "OK",
                }
            )
        else:
            alertas.append(
                {
                    "item": f"Aliquota INSS divergente do padrao (lida: {aliq * 100:.2f}%)",
                    "status": "ALERTA",
                    "recomendacao": "Confirmar fundamentacao (entidade beneficente, MEI, etc)",
                }
            )

    # Check 6 — Total do resumo e aritmetica: a coluna Total das verbas e
    # corrigido + juros, cada uma contra a linha Total.
    total_geral = resumo.get("total_geral")
    soma = resumo.get("soma_verbas", 0.0)
    corrigido_juros = round(resumo.get("total_bruto", 0.0) + resumo.get("total_juros", 0.0), 2)
    if total_geral is None:
        alertas.append(
            {
                "item": "Total do resumo não localizado",
                "status": "ALERTA",
                "recomendacao": (
                    f"Conferir a linha 'Total' do Resumo do Cálculo no PDF. Soma das "
                    f"verbas lidas: R$ {soma:.2f} (não usada como total)."
                ),
            }
        )
    elif resumo["verbas"]:
        for rotulo, valor in (("soma das verbas", soma), ("corrigido + juros", corrigido_juros)):
            diff = abs(valor - total_geral)
            if diff < 1.0:
                checks.append(
                    {
                        "item": f"Aritmética: {rotulo} == linha Total do resumo (tolerância R$ 1,00)",
                        "status": "OK",
                    }
                )
            else:
                alertas.append(
                    {
                        "item": f"Aritmética divergente: {rotulo} R$ {valor:.2f} vs Total do resumo R$ {total_geral:.2f} (diff R$ {diff:.2f})",
                        "status": "ALERTA",
                        "recomendacao": "Conferir manualmente — possível verba não lida, linha Total mal lida ou verba com corrigido + juros diferente do total",
                    }
                )

    return {
        "checks": checks,
        "alertas": alertas,
        "total_checks_ok": len(checks),
        "total_alertas": len(alertas),
    }


def parse_pjecalc_pdf(pdf_path: str) -> dict[str, Any]:
    """
    Le PDF gerado pelo PJE-Calc Cidadao (versao 2.x.x).

    Retorna dict estruturado com metadata, resumo, criterios, auditoria
    e qualidade_extracao. Em caso de layout nao reconhecido, devolve dump
    de texto bruto + aviso para validacao manual.
    """
    try:
        texto, metodo = extract_text(pdf_path)
    except (FileNotFoundError, RuntimeError) as exc:
        return {
            "ok": False,
            "erro": str(exc),
            "metadata": {},
            "resumo": {"verbas": [], "total_geral": None},
            "criterios": {},
            "auditoria": {"checks": [], "alertas": [{"item": str(exc)}]},
        }

    qualidade = {"metodo": metodo, "caracteres_ilegiveis": texto.count(ILEGIVEL)}
    metadata = parse_metadata(texto)
    resumo = parse_resumo(texto)
    criterios = parse_criterios(texto)

    # Fallback gracioso: layout nao reconhecido
    layout_ok = bool(metadata.get("processo") or resumo.get("verbas"))
    if not layout_ok:
        return {
            "ok": False,
            "metodo_extracao": metodo,
            "qualidade_extracao": qualidade,
            "aviso": (
                "Layout do PDF nao reconhecido — pode ser versao do PJE-Calc "
                "diferente da esperada (2.x.x), ou PDF escaneado sem OCR. "
                "Veja texto bruto abaixo para validacao manual."
            ),
            "metadata": metadata,
            "resumo": resumo,
            "criterios": criterios,
            "auditoria": {"checks": [], "alertas": []},
            "texto_bruto_amostra": texto[:3000],
        }

    auditoria = auditar(metadata, resumo, criterios, texto)

    return {
        "ok": True,
        "metodo_extracao": metodo,
        "qualidade_extracao": qualidade,
        "metadata": metadata,
        "resumo": resumo,
        "criterios": criterios,
        "auditoria": auditoria,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _main() -> int:
    # JSON sempre em UTF-8: no Windows o stdout em pipe usa a pagina de
    # codigo local (cp1252), que nao tem U+FFFD e derrubaria o print.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) < 2:
        print(
            "USO:\n"
            "  macOS/Linux: python3 pjecalc_pdf_parser.py <pdf_path>\n"
            "  Windows:     py -3 pjecalc_pdf_parser.py <pdf_path>   (ou: python pjecalc_pdf_parser.py <pdf_path>)\n"
            "  No Windows, nunca python3: abre o atalho da Microsoft Store.\n\n"
            "Dependencia (pdfplumber):\n"
            "  macOS/Linux: python3 -m pip install pdfplumber\n"
            "  Windows:     py -3 -m pip install pdfplumber",
            file=sys.stderr,
        )
        return 2

    pdf_path = sys.argv[1]
    resultado = parse_pjecalc_pdf(pdf_path)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0 if resultado.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_main())
