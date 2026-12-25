"""DANFSe v2.1 — Documento Auxiliar da NFS-e (modelo Padrão) da NT 008 v1.03.01 (CGNFS-e).

Desde 03/08/2026 a API oficial que devolvia o PDF está suspensa: quem gera o
DANFSe é o sistema emissor, obrigatoriamente no "Modelo de DANFSe" do Anexo I
da nota técnica. Este módulo é esse gerador. Fica fora do núcleo (`nfse_core`)
porque depende do `reportlab`: instale com `pip install nfse-nacional-kit[danfse]`.

Regra de ouro (NT 2.1): "Não poderão ser impressas informações que não constem
do arquivo da NFS-e". Todo campo vem de uma tag do XML; campo ausente vira "-"
(nota 14 da NT). Entrada: o XML da NFS-e autorizada (raiz `NFSe`) ou, quando a
nota ainda não existe (conferência antes de transmitir, rascunho, rejeição), o
XML da DPS (raiz `DPS`) — nesse caso os campos que só a SEFIN preenche (chave,
número da NFS-e, valores apurados) saem "-".

Lê os dois leiautes em uso: no 1.02 `finNFSe`, `indDest` e `dest` ficam em
`infDPS` e o CST direto em `IBSCBS/valores/trib`; no 1.01 ficavam dentro de
`IBSCBS` (e o CST em `trib/gIBSCBS`). Os ajustes da base de cálculo também
mudaram de nome (`vDedRed`/`vCalcDR` → `vAjusteBC`/`vCalcAjusteBCISSQN`).

A NT 008 v1.03.01 cita campos que o XSD 1.02 ainda não tem (`regApIBSCBSSN`,
`cAtvSN`, `vReceitaBrutaSN`, grupo `gTribSN`): o gerador os imprime quando
vierem no XML e segue a regra de supressão da nota quando não vierem. Como o
leiaute publicado não traz a descrição das opções desses campos, sai o código.

O que NÃO está aqui: o DANFSe Especial (seção 3 da NT, novos fatos geradores
do IBS/CBS).

Posições, fontes e tamanhos: item 2.4 da NT (rótulos 6 pt, conteúdo 7 pt,
títulos de bloco 7 pt, cabeçalho 9/8/6 pt) e Anexo I. Onde o texto da NT e o
PDF que o próprio Emissor Nacional gerava (v2.0) divergiam, este gerador ficou
com o PDF do emissor do governo (medido em 10/2026):
  - "Município:" do cabeçalho sai "Nome - UF" (a NT diz "CCCC / CC");
  - "Tipo de Tributação do ISSQN" fica na 2ª coluna da linha do título do bloco;
  - "Descrição Contrib. Sociais - Retidas" sai com código e descrição
    ("0 - PIS/COFINS/CSLL Não Retidos");
  - o código IBGE sai "nn.nnnnn" (a NT diz "nnnnnnn");
  - regime especial de tributação "0" (nenhum) conta como campo sem dado, e a
    linha some quando só ele viria preenchido.

Conferido em 12/2026, campo a campo, contra dois DANFSe v2.0 reais do emissor do
governo (o mesmo XML dos dois lados): nos campos que as duas versões têm, o
texto sai igual e a posição coincide (menos de 0,02 cm até o bloco do tomador;
dali para baixo o v2.1 desce pelo que acrescenta). O que sai diferente do v2.0 é
de propósito, porque a NT v1.03.01 mudou a regra ou manda de outro jeito:
  - "VALOR LÍQUIDO DA NFS-e + IBS/CBS" de nota sem o grupo IBSCBS repete o `vLiq`
    (regra nova da tabela 2.4.5; o v2.0 imprimia "R$ 0,00");
  - a frase dos totais segue a nota 12 ao pé da letra ("Totais Aproximados dos
    Tributos cfe. Lei nº 12.741/2012: ..."; o v2.0 usava minúscula e ";" no fim);
  - o QR Code leva o endereço da NT, com barra antes do "?" (o emissor do governo
    codifica sem a barra; o portal responde aos dois);
  - cada frase de bloco ausente ocupa 0,34 cm (mínimo da NT: 0,32; o v2.0 usava 0,30).
Conferido também contra o DANFSe v2.0 de uma nota substituta e cancelada
(12/2026): "NFS-e Subst.: chave" sai igual; a marca d'água segue a do governo
(72 pt a 45°, no centro, mesmo tom na página); e a situação 101 o emissor do
governo imprime como o número "101", sem descrição (ver `_SITUACAO`).
Ainda não foi calibrado contra um PDF "v2.1" do emissor do governo: em
25/12/2026 o portal continuava gerando o v2.0.

Fontes: Arial / Microsoft Sans Serif não existem em servidor Linux — usa-se
Helvetica / Helvetica-Bold do reportlab, de métrica compatível com Arial.
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from lxml import etree
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import CMYKColor, Color
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas

NFSE_NS = "http://www.sped.fazenda.gov.br/nfse"
QR_URL = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave="
_ASSETS = Path(__file__).with_name("assets")
LOGO_PATH = _ASSETS / "logo_nfse_horizontal.png"   # logomarca oficial (NT 2.4.3), sem alteração
_IBGE_PATH = _ASSETS / "ibge_municipios_nome_uf.json"  # tabela IBGE (API de localidades): código → [nome, UF]

CM = 72 / 2.54
PAGE_W, PAGE_H = 595.0, 842.0
ROW = 19.2 / CM                  # altura de linha de campos: 19,2 pt (medida no PDF oficial)
BOLD, NORMAL = "Helvetica-Bold", "Helvetica"
CINZA_BLOCO = Color(0.949, 0.949, 0.949)   # "cinza claro 5%" (242/255 no PDF oficial)
VERMELHO = CMYKColor(0, 1, 1, 0)           # M100/Y100 (NT 2.4.3)
CINZA_MARCA = CMYKColor(0, 0, 0, 0.35)     # K35 (NT 2.5.1 e 2.5.2)
_LIMITE_INF = 1997                         # caracteres das informações complementares (NT 2.4.5)

# ── enumerações do leiaute (Anexo I v1.02, aba "LEIAUTE DPS_NFS-e 1.02") ─────
# 101: a SEFIN grava esse código na NFS-e que substitui outra (medido em
# 25/12/2026, produção e produção restrita), mas nem o XSD nem o Anexo I o
# listam — a nota substituta real não passa na enumeração do XSD oficial. A
# descrição segue a do leiaute da NFS-e Via (NT 006: "101 - NFS-e Via de
# Substituição Gerada"). O emissor do governo não tem descrição para ele:
# no DANFSe v2.0 de uma nota substituta real (12/2026) o campo sai "101".
# Aqui fica o texto, que diz ao leitor o que a nota é.
_SITUACAO = {
    "100": "NFS-e Gerada", "101": "NFS-e de Substituição Gerada",
    "102": "NFS-e de Decisão Judicial ou Administrativa", "103": "NFS-e Avulsa", "107": "NFS-e MEI",
}
_EMITENTE = {"1": "Prestador", "2": "Tomador", "3": "Intermediário"}
_FINALIDADE = {"0": "NFS-e regular", "1": "NFS-e de crédito", "2": "NFS-e de débito"}
_SIMPLES = {
    "1": "Não Optante",
    "2": "Optante - Microempreendedor Individual (MEI)",
    "3": "Optante - Microempresa ou Empresa de Pequeno Porte (ME/EPP)",
}
_REG_AP_SN = {
    "1": "Regime de apuração dos tributos federais e municipal pelo Simples Nacional",
    "2": "Regime de apuração dos tributos federais pelo SN e ISSQN por fora do SN conforme respectiva legislação municipal do tributo",
    "3": "Regime de apuração dos tributos federais e municipal por fora do SN conforme respectivas legislações federal e municipal de cada tributo",
}
_REG_ESP = {
    "1": "Ato Cooperado (Cooperativa)", "2": "Estimativa", "3": "Microempresa Municipal",
    "4": "Notário ou Registrador", "5": "Profissional Autônomo", "6": "Sociedade de Profissionais", "9": "Outros",
}
_TRIB_ISSQN = {"1": "Operação Tributável", "2": "Imunidade", "3": "Exportação de Serviço", "4": "Não Incidência"}
_IMUNIDADE = {
    "0": "Imunidade (tipo não informado)",
    "1": "Patrimônio, renda ou serviços, uns dos outros (CF88, Art 150, VI, a)",
    "2": "Templos de qualquer culto (CF88, Art 150, VI, b)",
    "3": "Patrimônio, renda ou serviços dos partidos políticos, inclusive suas fundações, das entidades sindicais dos trabalhadores, das instituições de educação e de assistência social, sem fins lucrativos, atendidos os requisitos da lei (CF88, Art 150, VI, c)",
    "4": "Livros, jornais, periódicos e o papel destinado a sua impressão (CF88, Art 150, VI, d)",
    "5": "Fonogramas e videofonogramas musicais produzidos no Brasil (CF88, Art 150, VI, e)",
}
_SUSPENSAO = {"1": "Exigibilidade Suspensa por Decisão Judicial", "2": "Exigibilidade Suspensa por Processo Administrativo"}
_BM = {"1": "Isenção", "2": "Redução da BC em %", "3": "Redução da BC em R$", "4": "Alíquota Diferenciada"}
_RET_ISSQN = {"1": "Não Retido", "2": "Retido pelo Tomador", "3": "Retido pelo Intermediário"}
_RET_PISCOFINS = {
    "0": "PIS/COFINS/CSLL Não Retidos", "1": "PIS/COFINS Retido", "2": "PIS/COFINS Não Retido",
    "3": "PIS/COFINS/CSLL Retidos", "4": "PIS/COFINS Retidos, CSLL Não Retido",
    "5": "PIS Retido, COFINS/CSLL Não Retido", "6": "COFINS Retido, PIS/CSLL Não Retido",
    "7": "PIS Não Retido, COFINS/CSLL Retidos", "8": "PIS/COFINS Não Retidos, CSLL Retido",
    "9": "COFINS Não Retido, PIS/CSLL Retidos",
}


# ── leitura do XML (sem depender de prefixo de namespace) ────────────────────

class _No:
    """Nó do XML navegável por caminho de nomes locais ("a/b/c"); nó ausente é
    um `_No` vazio — `t()` devolve None, nunca levanta."""

    __slots__ = ("el",)

    def __init__(self, el):
        self.el = el

    def __bool__(self) -> bool:
        return self.el is not None

    def no(self, path: str) -> "_No":
        cur = self.el
        for parte in path.split("/"):
            if cur is None:
                break
            cur = next((c for c in cur if isinstance(c.tag, str) and etree.QName(c).localname == parte), None)
        return _No(cur)

    def t(self, path: str) -> str | None:
        n = self.no(path).el
        txt = (n.text or "").strip() if n is not None else ""
        return txt or None

    def fundo(self, nome: str) -> str | None:
        """Primeira tag `nome` em qualquer profundidade (tags únicas no leiaute)."""
        if self.el is None:
            return None
        for c in self.el.iter():
            if isinstance(c.tag, str) and etree.QName(c).localname == nome:
                txt = (c.text or "").strip()
                if txt:
                    return txt
        return None

    def filhos(self, nome: str) -> list["_No"]:
        """Filhos diretos chamados `nome` (grupos que repetem)."""
        if self.el is None:
            return []
        return [_No(c) for c in self.el if isinstance(c.tag, str) and etree.QName(c).localname == nome]

    def todos(self, nome: str) -> list[str]:
        """Texto de todas as tags `nome`, em qualquer profundidade (tags que repetem)."""
        if self.el is None:
            return []
        return [
            (c.text or "").strip() for c in self.el.iter()
            if isinstance(c.tag, str) and etree.QName(c).localname == nome and (c.text or "").strip()
        ]


@lru_cache(maxsize=1)
def _tabela_ibge() -> dict[str, list[str]]:
    return json.loads(_IBGE_PATH.read_text(encoding="utf-8"))


def _municipio_uf(cod: str | None) -> tuple[str | None, str | None]:
    """(nome, UF) do código IBGE de 7 dígitos — a NT manda usar a descrição do código."""
    item = _tabela_ibge().get((cod or "").strip())
    return (item[0], item[1]) if item else (None, None)


# ── formatação ───────────────────────────────────────────────────────────────

def _digitos(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")


def _doc(v: _No) -> str | None:
    cnpj, cpf, nif = v.t("CNPJ"), v.t("CPF"), v.t("NIF")
    d = re.sub(r"[^0-9A-Za-z]", "", cnpj or "").upper()      # o CNPJ pode ter letras (leiaute 1.02)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if cpf and len(_digitos(cpf)) == 11:
        d = _digitos(cpf)
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return cnpj or cpf or nif


def _fone(v: str | None) -> str | None:
    d = _digitos(v)
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return v


def _cep(v: str | None) -> str | None:
    d = _digitos(v)
    return f"{d[:2]}.{d[2:5]}-{d[5:]}" if len(d) == 8 else v


def _ibge(v: str | None) -> str | None:
    d = _digitos(v)
    return f"{d[:2]}.{d[2:]}" if len(d) == 7 else v


def _data(v: str | None) -> str | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v).strftime("%d/%m/%Y")
    except ValueError:
        return v


def _data_hora(v: str | None) -> str | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v).strftime("%d/%m/%Y %H:%M:%S")   # hora local do documento, sem converter fuso
    except ValueError:
        return v


def _decimal(v: str | None) -> Decimal | None:
    """Número do XML como Decimal, ou None quando não é um número plausível. O leiaute só
    admite dígitos e ponto (até 15 inteiros); "1E+1000000" ou "Infinity" estourariam a
    formatação ou a deixariam lenta."""
    try:
        q = Decimal(v) if v else None
    except InvalidOperation:
        return None
    if q is None or not q.is_finite() or q.adjusted() > 17:
        return None
    return q


def _num(v: str | None, casas: int = 2) -> str | None:
    if v is None:
        return None
    q = _decimal(v)
    if q is None:
        return v                    # não é número do leiaute: sai como veio, sem formatar
    s = f"{q:,.{casas}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _brl(v: str | None) -> str | None:
    n = _num(v)
    return f"R$ {n}" if n is not None else None


def _pct(v: str | None) -> str | None:
    n = _num(v)
    return f"{n} %" if n is not None else None


def _soma(*valores: str | None) -> Decimal:
    total = Decimal("0")
    for v in valores:
        q = _decimal(v)
        if q is not None:
            total += q
    return total


def _cortar(s: str | None, limite: int) -> str | None:
    """Reticências quando passa do limite da NT (item 2.4.5, coluna "Outros campos")."""
    if s is not None and len(s) > limite:
        return s[:limite] + "..."
    return s


def _juntar(sep: str, *partes: str | None) -> str | None:
    cheias = [p for p in partes if p]
    return sep.join(cheias) if cheias else None


def _cp1252(s: str) -> str:
    """As fontes padrão do PDF só têm o conjunto WinAnsi: o que não couber vira
    letra base (NFKD) ou "?" — nunca derruba a geração por causa de um nome."""
    saida = []
    for ch in s:
        try:
            ch.encode("cp1252")
            saida.append(ch)
        except UnicodeEncodeError:
            base = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
            saida.append(base or "?")
    return "".join(saida)


# ── modelo de dados extraído do XML ──────────────────────────────────────────

def _endereco(end: _No) -> dict:
    """`end` pode ser `end` da DPS (filhos endNac/endExt + xLgr…) ou `enderNac`/
    `enderExt` do emitente da NFS-e (tudo no mesmo nível)."""
    mun = uf = ibge = cep = None
    if end.no("endNac"):
        ibge, cep = end.t("endNac/cMun"), end.t("endNac/CEP")
    elif end.no("endExt"):
        mun, uf, cep = end.t("endExt/xCidade"), end.t("endExt/xEstProvReg"), end.t("endExt/cEndPost")
    else:
        ibge, cep, uf = end.t("cMun"), end.t("CEP"), end.t("UF")
        mun = mun or end.t("xCidade")
        cep = cep or end.t("cEndPost")
    if ibge:
        nome, uf_tab = _municipio_uf(ibge)
        mun = mun or nome
        uf = uf or uf_tab
    return {
        "municipio": _juntar(" / ", mun, uf),
        "ibge_cep": (_juntar(" / ", _ibge(ibge) or "-", _cep(cep) or "-") if (ibge or cep) else None),
        "linha": _juntar(", ", end.t("xLgr"), end.t("nro"), end.t("xCpl"), end.t("xBairro")),
    }


def _pessoa(*nos: _No, end: _No | None = None) -> dict:
    """Dados de uma pessoa do documento; `nos` em ordem de preferência (ex.: emitente
    da NFS-e antes do prestador da DPS)."""
    def pegar(tag):
        return next((n.t(tag) for n in nos if n.t(tag)), None)

    doc_no = next((n for n in nos if _doc(n)), _No(None))
    e = _endereco(end) if end else {"municipio": None, "ibge_cep": None, "linha": None}
    return {
        "doc": _doc(doc_no), "im": pegar("IM"), "fone": _fone(pegar("fone")), "nome": pegar("xNome"),
        "email": pegar("email"), **e,
    }


class _Dados:
    """Tudo que o DANFSe imprime, já em texto. None = "-"."""

    def __init__(self, xml: str | bytes, cadastro_prestador: dict | None = None):
        self.cadastro_prestador = cadastro_prestador
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        try:
            # sem comentário nem instrução de processamento: `<vServ>8<!---->50.00</vServ>` seria
            # lido como "8". Entidade só existe com DOCTYPE, que uma NFS-e nunca tem: recusa.
            raiz = etree.fromstring(xml, etree.XMLParser(
                resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True,
            ))
        except etree.XMLSyntaxError as exc:
            raise ValueError(f"XML inválido para o DANFSe: {exc}") from exc
        if raiz.getroottree().docinfo.doctype:
            raise ValueError("XML com DOCTYPE não é NFS-e nem DPS do padrão nacional")
        nome_raiz, ns = etree.QName(raiz).localname, etree.QName(raiz).namespace
        if ns != NFSE_NS or nome_raiz not in ("NFSe", "DPS"):
            raise ValueError("O DANFSe só se aplica a XML de NFS-e ou de DPS do padrão nacional")
        raiz = _No(raiz)
        if nome_raiz == "NFSe":
            self.nfse = True
            inf = raiz.no("infNFSe")
            dps = inf.no("DPS/infDPS")
        else:
            self.nfse = False
            inf = _No(None)
            dps = raiz.no("infDPS")
        if not dps:
            raise ValueError("XML sem o grupo infDPS — não há o que imprimir no DANFSe")
        self.inf, self.dps = inf, dps
        self._extrair()

    def _completar_prestador_do_cadastro(self) -> None:
        """Prévia (raiz DPS): a DPS não leva nome/endereço do prestador (a SEFIN os
        preenche no `emit` da autorização). Completa SÓ o que o XML não trouxe, com o
        cadastro; o que o cadastro também não tem continua None ("-")."""
        cad, p = self.cadastro_prestador, self.prestador
        ibge = cad.get("ibge") or self.dps.t("cLocEmi")
        mun, uf = cad.get("municipio"), cad.get("uf")
        if ibge:
            nome_tab, uf_tab = _municipio_uf(ibge)
            mun, uf = mun or nome_tab, uf or uf_tab
        novos = {
            "nome": cad.get("nome"),
            "fone": _fone(cad.get("fone")),
            "email": cad.get("email"),
            "linha": cad.get("endereco"),
            "municipio": _juntar(" / ", mun, uf),
            "ibge_cep": (_juntar(" / ", _ibge(ibge) or "-", _cep(cad.get("cep")) or "-")
                         if (ibge and cad.get("cep")) else None),
        }
        for chave, valor in novos.items():
            if valor and not p.get(chave):
                p[chave] = valor
                self.prestador_do_cadastro = True

    def _extrair(self) -> None:
        inf, dps = self.inf, self.dps
        # Chave: Id da NFS-e sem o prefixo "NFS" (NT 2.4.5)
        id_nfse = (inf.el.get("Id") if inf else None) or ""
        self.chave = id_nfse[3:] if id_nfse.startswith("NFS") else (id_nfse or None)
        self.tp_amb = dps.t("tpAmb")
        self.amb_ger = inf.t("ambGer")
        self.c_trib_nac = dps.t("serv/cServ/cTribNac")

        # Cabeçalho: município do emitente
        _, uf_emi = _municipio_uf(dps.t("cLocEmi"))
        nome_emi = inf.t("xLocEmi") or _municipio_uf(dps.t("cLocEmi"))[0]
        uf_emi = inf.t("emit/enderNac/UF") or uf_emi
        self.municipio_emitente = None
        if nome_emi and not (self.c_trib_nac or "").startswith("99"):   # NT: não exibir no item 99
            self.municipio_emitente = f"{nome_emi} - {uf_emi}" if uf_emi else nome_emi

        # Identificação
        self.nfse_numero = inf.t("nNFSe")
        self.competencia = _data(dps.t("dCompet"))
        self.dh_nfse = _data_hora(inf.t("dhProc"))
        self.dps_numero, self.dps_serie = dps.t("nDPS"), dps.t("serie")
        self.dh_dps = _data_hora(dps.t("dhEmi"))
        self.emitente = _EMITENTE.get(dps.t("tpEmit") or "", dps.t("tpEmit"))
        self.situacao = _cortar(_SITUACAO.get(inf.t("cStat") or "", inf.t("cStat")), 37)
        fin = dps.t("finNFSe") or dps.t("IBSCBS/finNFSe")       # 1.02: infDPS; 1.01: IBSCBS
        self.finalidade = _cortar(_FINALIDADE.get(fin or "", fin), 37)

        # Pessoas
        # `emit` é o EMITENTE da NFS-e: só é o prestador quando tpEmit=1 (com 2 ou 3 é o tomador
        # ou o intermediário). A NT manda ler o prestador de infDPS/prest; o `emit` completa o
        # que a DPS do próprio prestador não leva (nome e endereço, que a SEFIN tira do cadastro).
        emit = inf.no("emit") if (dps.t("tpEmit") or "1") == "1" else _No(None)
        prest = dps.no("prest")
        end_prest = prest.no("end") or emit.no("enderNac")
        self.prestador = _pessoa(prest, emit, end=end_prest if end_prest else None)
        self.prestador_do_cadastro = False
        if not self.nfse and any((self.cadastro_prestador or {}).values()):
            self._completar_prestador_do_cadastro()
        op_sn = prest.t("regTrib/opSimpNac")
        self.optante_sn = op_sn in ("2", "3")
        self.simples = _cortar(_SIMPLES.get(op_sn or ""), 37)
        self.reg_ap_sn = _cortar(_REG_AP_SN.get(prest.t("regTrib/regApTribSN") or ""), 77)
        # campo da NT 008 v1.03.01 sem descrição das opções no leiaute publicado: sai o código
        self.reg_ap_ibscbs_sn = _cortar(prest.t("regTrib/regApIBSCBSSN"), 37)
        toma = dps.no("toma")
        self.tomador = _pessoa(toma, end=toma.no("end")) if toma else None
        dest = dps.no("dest") or dps.no("IBSCBS/dest")          # 1.02: infDPS; 1.01: IBSCBS
        self.destinatario = _pessoa(dest, end=dest.no("end")) if dest else None
        ind_dest = dps.t("indDest") or dps.t("IBSCBS/indDest")
        self.dest_proprio_tomador = ind_dest == "0" and not dest
        interm = dps.no("interm")
        self.intermediario = _pessoa(interm, end=interm.no("end")) if interm else None

        # Serviço
        c_trib_mun = dps.t("serv/cServ/cTribMun")
        nac = self.c_trib_nac
        nac_fmt = f"{nac[:2]}.{nac[2:4]}.{nac[4:]}" if nac and len(nac) == 6 else nac
        self.cod_trib = _juntar(" / ", nac_fmt or "-", c_trib_mun or "-") if (nac or c_trib_mun) else None
        nbs = _digitos(dps.t("serv/cServ/cNBS"))
        self.nbs = f"{nbs[0]}.{nbs[1:5]}.{nbs[5:7]}.{nbs[7:]}" if len(nbs) == 9 else (nbs or None)
        c_loc = dps.t("serv/locPrest/cLocPrestacao")
        nome_loc, uf_loc = _municipio_uf(c_loc)
        nome_loc = inf.t("xLocPrestacao") or nome_loc
        self.local_prest = (
            _juntar(" / ", nome_loc, uf_loc, dps.t("serv/locPrest/cPaisPrestacao") or "-") if (nome_loc or uf_loc) else None
        )
        self.desc_trib = _cortar(inf.t("xTribMun") or inf.t("xTribNac"), 167)
        self.atv_sn = _cortar(dps.t("serv/cServ/cAtvSN"), 167)     # NT v1.03.01; sem descrição no leiaute publicado
        self.desc_servico = _cortar(dps.t("serv/cServ/xDescServ"), 1297)

        # ISSQN
        trib_mun = dps.no("valores/trib/tribMun")
        self.sem_issqn = not trib_mun       # nota 4 da NT: sem o grupo, o bloco vira uma frase
        self.trib_issqn = _TRIB_ISSQN.get(trib_mun.t("tribISSQN") or "", trib_mun.t("tribISSQN"))
        nome_inc, uf_inc = _municipio_uf(inf.t("cLocIncid"))
        nome_inc = inf.t("xLocIncid") or nome_inc
        self.mun_incidencia = (
            _juntar(" / ", nome_inc, uf_inc, trib_mun.t("cPaisResult") or "-") if (nome_inc or uf_inc) else None
        )
        reg_esp = prest.t("regTrib/regEspTrib")
        self.reg_esp = _REG_ESP.get(reg_esp or "")                       # "0" (nenhum) = sem dado, como no PDF oficial
        self.imunidade = _cortar(_IMUNIDADE.get(trib_mun.t("tpImunidade") or ""), 37)
        self.suspensao = _cortar(_SUSPENSAO.get(trib_mun.t("exigSusp/tpSusp") or ""), 37)
        self.proc_suspensao = trib_mun.t("exigSusp/nProcesso")
        tp_bm = inf.t("valores/tpBM") or trib_mun.t("BM/tpBM")
        self.beneficio = _BM.get(tp_bm or "")
        self.calc_bm = _brl(inf.t("valores/vCalcBM") or inf.t("valores/vRedBCBM") or trib_mun.t("BM/vRedBCBM"))
        # "Total de Ajustes (Deduções/Reduções)": no 1.02 é a soma do informado na DPS com o
        # apurado pela SEFIN; no 1.01 os campos eram vDR / vCalcDR.
        aj_dps, aj_nfse = dps.t("valores/vAjusteBC/vAjusteBCISSQN"), inf.t("valores/vCalcAjusteBCISSQN")
        if aj_dps or aj_nfse:
            self.ded_red = _brl(str(_soma(aj_dps, aj_nfse)))
        else:
            self.ded_red = _brl(dps.t("valores/vDedRed/vDR") or inf.t("valores/vCalcDR"))
        self.desc_incond = _brl(dps.t("valores/vDescCondIncond/vDescIncond"))
        self.desc_cond = _brl(dps.t("valores/vDescCondIncond/vDescCond"))
        self.bc_issqn = _brl(inf.t("valores/vBC"))
        self.aliq = _pct(inf.t("valores/pAliqAplic"))
        self.ret_issqn = _RET_ISSQN.get(trib_mun.t("tpRetISSQN") or "", trib_mun.t("tpRetISSQN"))
        self.issqn = _brl(inf.t("valores/vISSQN"))

        # Federal
        fed = dps.no("valores/trib/tribFed")
        pc = fed.no("piscofins")
        tp_ret = pc.t("tpRetPisCofins")
        v_pis, v_cofins = pc.t("vPis"), pc.t("vCofins")
        v_csll = fed.t("vRetCSLL")          # filho de tribFed (TCTribFederal), não de piscofins
        pis_xml, cofins_xml = v_pis, v_cofins
        if tp_ret == "1":      # PIS/COFINS retido: a NT manda somar e zerar o débito próprio
            self.csll_ret = _brl(str(_soma(v_csll, v_pis, v_cofins)))
            v_pis = v_cofins = "0.00"
        else:
            self.csll_ret = _brl(v_csll)
        self.irrf, self.cp_ret = _brl(fed.t("vRetIRRF")), _brl(fed.t("vRetCP"))
        self.pis, self.cofins = _brl(v_pis), _brl(v_cofins)
        # o PDF oficial imprime "<código> - <descrição>" (ex.: "0 - PIS/COFINS/CSLL Não Retidos")
        self.desc_contrib = f"{tp_ret} - {_cortar(_RET_PISCOFINS[tp_ret], 35)}" if tp_ret in _RET_PISCOFINS else tp_ret
        self.mostrar_federal_pis = bool((dps.t("dCompet") or "0000")[:4] <= "2026")   # nota 7 da NT

        # IBS/CBS
        ib = inf.no("IBSCBS")
        trib_ibs = dps.no("IBSCBS/valores/trib")                 # 1.02: CST direto; 1.01: dentro de gIBSCBS
        cst = trib_ibs.t("CST") or trib_ibs.t("gIBSCBS/CST")
        c_class = trib_ibs.t("cClassTrib") or trib_ibs.t("gIBSCBS/cClassTrib")
        self.cst_class = _juntar(" / ", cst or "-", c_class or "-") if (cst or c_class) else None
        nome_li, uf_li = _municipio_uf(ib.t("cLocalidadeIncid"))
        self.indicador_op = _juntar(
            " / ", dps.t("IBSCBS/cIndOp") or "-", ib.t("cLocalidadeIncid") or "-",
            ib.t("xLocalidadeIncid") or nome_li or "-", uf_li or "-",
        ) if (dps.t("IBSCBS/cIndOp") or ib) else None
        if self.nfse:
            # "Ajustes da Base de Cálculo": soma dos componentes, impressa SEM sinal (o ajuste de
            # comércio exterior pode deixá-la negativa — NT 2.4.5). "R$ 0,00" quando não há nada,
            # como no PDF do emissor do governo. `vCalcReeRepRes` é o nome do 1.01.
            self.ajustes_bc = _brl(str(abs(_soma(
                dps.t("valores/vDescCondIncond/vDescIncond"),
                ib.t("valores/vCalcAjusteBCIBSCBS") or ib.t("valores/vCalcReeRepRes"),
                inf.t("valores/vISSQN"), pis_xml, cofins_xml,
                dps.t("valores/vAjusteBC/vAjusteBCIBSCBSComExt"),
            ))))
        else:
            self.ajustes_bc = None
        self.bc_ibscbs = _brl(ib.t("valores/vBC"))
        self.red_aliq = _juntar(
            " / ", _pct(ib.t("valores/uf/pRedAliqUF")) or "-", _pct(ib.t("valores/mun/pRedAliqMun")) or "-",
            _pct(ib.t("valores/fed/pRedAliqCBS")) or "-",
        ) if ib else None
        self.aliq_ibs = _juntar(
            " / ", _pct(ib.t("valores/uf/pIBSUF")) or "-", _pct(ib.t("valores/mun/pIBSMun")) or "-",
        ) if ib else None
        self.aliq_efet_mun = _pct(ib.t("valores/mun/pAliqEfetMun"))
        self.v_ibs_mun = _brl(ib.t("totCIBS/gIBS/gIBSMunTot/vIBSMun"))
        self.aliq_efet_uf = _pct(ib.t("valores/uf/pAliqEfetUF"))
        self.v_ibs_uf = _brl(ib.t("totCIBS/gIBS/gIBSUFTot/vIBSUF"))
        self.v_ibs = _brl(ib.t("totCIBS/gIBS/vIBSTot"))
        self.aliq_cbs = _pct(ib.t("valores/fed/pCBS"))
        self.aliq_efet_cbs = _pct(ib.t("valores/fed/pAliqEfetCBS"))
        self.v_cbs = _brl(ib.t("totCIBS/gCBS/vCBS"))

        # Simples Nacional (bloco da NT 008 v1.03.01; campos ainda fora do XSD 1.02)
        sn = ib.no("totCIBS/gTribSN")
        self.sn_receita = _brl(ib.t("valores/vReceitaBrutaSN"))
        self.sn_aliq_ibs, self.sn_v_ibs = _pct(sn.t("pIBSSN")), _brl(sn.t("vIBSSN"))
        self.sn_aliq_cbs, self.sn_v_cbs = _pct(sn.t("pCBSSN")), _brl(sn.t("vCBSSN"))

        # Valor total
        self.v_serv = _brl(dps.t("valores/vServPrest/vServ"))
        self.total_ret = _brl(inf.t("valores/vTotalRet"))
        self.v_liq = _brl(inf.t("valores/vLiq"))
        if self.nfse:
            # sem o grupo IBSCBS: total "R$ 0,00" (como no PDF do emissor do governo) e o
            # "valor líquido + IBS/CBS" reflete o vLiq (regra explícita da NT v1.03.01)
            self.total_ibscbs = _brl(str(_soma(ib.t("totCIBS/gIBS/vIBSTot"), ib.t("totCIBS/gCBS/vCBS"))))
            self.liq_mais_ibscbs = _brl(ib.t("totCIBS/vTotNF") or inf.t("valores/vLiq"))
        else:
            self.total_ibscbs = self.liq_mais_ibscbs = None

        self.informacoes = self._informacoes_complementares()

    def _informacoes_complementares(self) -> tuple[str | None, str]:
        """(itens separados por pipe, linha fixa dos totais de tributos).

        Ordem e rótulos: NT 2.4.5 e notas 8 a 12. Tudo sai por completo, menos o
        texto livre do contribuinte (`xInfComp`), que é abreviado primeiro para o
        conjunto caber nos 1997 caracteres."""
        d, inf = self.dps, self.inf
        obra, imovel = d.no("serv/obra"), d.no("IBSCBS/imovel")
        demais = [
            ("NFS-e Subst.: ", d.fundo("chSubstda")),
            ("Doc. Ref.: ", d.fundo("docRef")),
            ("Inf. Obra - Cód. Obra: ", obra.fundo("cObra")),
            ("Inf. Obra - CIB: ", obra.fundo("cCIB")),
            ("Inf. Obra - CEP: ", _cep(obra.fundo("CEP"))),
            ("Inf. Obra - CEP Ext.: ", obra.fundo("cEndPost")),
            ("Insc. Imob.: ", obra.fundo("inscImobFisc")),
        ]
        # imóvel: até 99 unidades no 1.02 (gUnidImob); os dados de cada uma ficam juntos, para
        # não casar o CEP de uma com a inscrição de outra. No 1.01 os campos vêm direto no grupo.
        for unidade in imovel.filhos("gUnidImob") or ([imovel] if imovel else []):
            demais += [
                ("Inf. Imóvel - CIB: ", unidade.fundo("cCIB")),
                ("Inf. Imóvel - CEP: ", _cep(unidade.fundo("CEP"))),
                ("Insc. Imob.: ", unidade.fundo("inscImobFisc")),
            ]
        demais += [
            ("Cod. Evt.: ", d.fundo("idAtvEvt")),
            ("Doc. Tec.: ", d.fundo("idDocTec")),
            ("Núm. Ped.: ", d.fundo("xPed")),
            ("Item Ped.: ", ", ".join(d.todos("xItemPed")) or None),
            ("Inf. A. T. Mun.: ", inf.fundo("xOutInf")),
        ]
        resto = " | ".join(rot + val for rot, val in demais if val)
        livre = d.fundo("xInfComp")
        if livre:
            espaco = _LIMITE_INF - len("Inf. Cont.: ") - (len(resto) + 3 if resto else 0)
            if len(livre) > espaco:
                livre = livre[:max(espaco - 3, 0)] + "..."
            livre = "Inf. Cont.: " + livre
        texto = " | ".join(parte for parte in (livre, resto) if parte) or None

        tot = d.no("valores/trib/totTrib")
        if tot.t("pTotTribSN"):          # optante do Simples: a nota 12 troca a frase
            return texto, f"Alíquota no Simples Nacional: {_pct(tot.t('pTotTribSN'))}"
        if tot.no("vTotTrib"):
            f, e, m = (_brl(tot.t(f"vTotTrib/vTotTrib{x}")) for x in ("Fed", "Est", "Mun"))
        elif tot.no("pTotTrib"):
            f, e, m = (_pct(tot.t(f"pTotTrib/pTotTrib{x}")) for x in ("Fed", "Est", "Mun"))
        else:
            f = e = m = None
        totais = (
            f"Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: Federais: {f or '-'}; "
            f"Estaduais: {e or '-'}; Municipais: {m or '-'}"
        )
        return texto, totais


# ── desenho ──────────────────────────────────────────────────────────────────

class _Folha:
    """Canvas com coordenadas em cm a partir do canto superior esquerdo."""

    def __init__(self, c: rl_canvas.Canvas):
        self.c = c

    @staticmethod
    def y(cm: float) -> float:
        return PAGE_H - cm * CM

    def texto(self, x: float, base: float, s: str, *, fonte=NORMAL, tam=7.0, centro: float | None = None, cor=None) -> None:
        s = _cp1252(s)
        self.c.setFont(fonte, tam)
        self.c.setFillColor(cor or Color(0, 0, 0))
        if centro is not None:
            self.c.drawCentredString(centro * CM, self.y(base), s)
        else:
            self.c.drawString(x * CM, self.y(base), s)

    def cabe(self, s: str, fonte: str, tam: float, largura_cm: float) -> str:
        """Garante que o texto cabe na célula (a NT sugere limites de caracteres, mas a
        largura real depende do conteúdo) cortando com reticências."""
        s = _cp1252(s[:400])     # nenhuma célula comporta 400 caracteres; evita o corte letra a letra em texto gigante
        limite = largura_cm * CM
        if stringWidth(s, fonte, tam) <= limite:
            return s
        while s and stringWidth(s + "...", fonte, tam) > limite:
            s = s[:-1]
        return s + "..."

    def linha(self, y_cm: float, x0=0.30, x1=20.70) -> None:
        self.c.setStrokeColor(Color(0, 0, 0))
        self.c.setLineWidth(0.5)
        self.c.line(x0 * CM, self.y(y_cm), x1 * CM, self.y(y_cm))

    def sombra(self, x: float, topo: float, larg: float, alt: float) -> None:
        self.c.setFillColor(CINZA_BLOCO)
        self.c.rect(x * CM, self.y(topo + alt), larg * CM, alt * CM, stroke=0, fill=1)

    def titulo(self, topo: float, s: str) -> None:
        """Célula de título do bloco (7 pt negrito, caixa alta, fundo cinza) na 1ª coluna."""
        self.sombra(0.30, topo + 0.01, 5.09, ROW - 0.02)
        self.texto(0.42, topo + 0.24, s, fonte=BOLD, tam=7)

    def campo(self, x: float, topo: float, larg: float, rotulo: str, valor: str | None) -> None:
        """Rótulo 6 pt negrito + conteúdo 7 pt normal; ausente = "-" (nota 12)."""
        self.texto(x + 0.11, topo + 0.21, rotulo, fonte=BOLD, tam=6)
        self.texto(x + 0.11, topo + 0.48, self.cabe(valor or "-", NORMAL, 7, larg - 0.2))


def _desenhar(d: _Dados, c: rl_canvas.Canvas, *, previa: bool, marca: str | None) -> None:
    f = _Folha(c)
    sem_validade = previa or d.tp_amb == "2"

    # borda da página (1 pt) e cabeçalho sombreado
    c.setLineWidth(1)
    c.setStrokeColor(Color(0, 0, 0))
    c.rect(0.17 * CM, f.y(29.53), (21.0 - 0.34) * CM, (29.7 - 0.34) * CM, stroke=1, fill=0)
    f.sombra(0.18, 0.18, 21.0 - 0.36, 1.22)
    f.linha(1.40, 0.17, 20.83)

    c.drawImage(str(LOGO_PATH), 0.41 * CM, f.y(0.35 + 0.83), width=4.1 * CM, height=0.83 * CM, mask="auto")
    if sem_validade:
        f.texto(0, 0.58, "DANFSe v2.1", fonte=BOLD, tam=9, centro=10.51)
        f.texto(0, 0.93, "Documento Auxiliar da NFS-e", fonte=BOLD, tam=9, centro=10.51)
        f.texto(0, 1.28, "NFS-e SEM VALIDADE JURÍDICA", fonte=BOLD, tam=9, centro=10.51, cor=VERMELHO)
    else:
        f.texto(0, 0.73, "DANFSe v2.1", fonte=BOLD, tam=9, centro=10.51)
        f.texto(0, 1.10, "Documento Auxiliar da NFS-e", fonte=BOLD, tam=9, centro=10.51)
    if d.municipio_emitente:
        f.texto(15.72, 0.66, f.cabe(f"Município: {d.municipio_emitente}", NORMAL, 8, 4.9), tam=8)
    f.texto(15.72, 0.92, f"Ambiente Gerador: {d.amb_ger or '-'}", tam=6)
    f.texto(15.72, 1.15, f"Tipo de Ambiente: {d.tp_amb or '-'}", tam=6)

    # ── Dados da NFS-e (rótulos 7 pt, caixa alta — NT 2.4.2)
    def id_campo(x, topo, rotulo, valor, larg=5.09, shade=False):
        if shade:
            f.sombra(x, topo, larg, 0.69)
        f.texto(x + 0.12, topo + 0.22, rotulo, fonte=BOLD, tam=7)
        f.texto(x + 0.12, topo + 0.50, f.cabe(valor or "-", NORMAL, 7, larg - 0.2))

    id_campo(0.30, 1.58, "CHAVE DE ACESSO DA NFS-e", d.chave, 15.3)
    id_campo(0.30, 2.29, "NÚMERO DA NFS-e", d.nfse_numero)
    id_campo(5.41, 2.29, "COMPETÊNCIA DA NFS-e", d.competencia)
    id_campo(10.51, 2.29, "DATA E HORA DA EMISSÃO DA NFS-e", d.dh_nfse)
    id_campo(0.30, 3.01, "NÚMERO DA DPS", d.dps_numero)
    id_campo(5.41, 3.01, "SÉRIE DA DPS", d.dps_serie)
    id_campo(10.51, 3.01, "DATA E HORA DA EMISSÃO DA DPS", d.dh_dps)
    id_campo(0.30, 3.70, "EMITENTE DA NFS-e", d.emitente, shade=True)
    id_campo(5.41, 3.72, "SITUAÇÃO DA NFS-e", d.situacao)
    id_campo(10.51, 3.72, "FINALIDADE", d.finalidade)

    if d.chave:   # QR Code (NT 2.4.3): 1,52 cm em X 17,48 / Y 1,67 + legenda em 3 linhas
        qr = QrCodeWidget(QR_URL + d.chave, barLevel="M", barBorder=0)
        x0, y0, x1, y1 = qr.getBounds()
        lado = 1.52 * CM
        desenho = Drawing(lado, lado, transform=[lado / (x1 - x0), 0, 0, lado / (y1 - y0), 0, 0])
        desenho.add(qr)
        renderPDF.draw(desenho, c, 17.48 * CM, f.y(1.67 + 1.52))
        for i, linha in enumerate((
            "A autenticidade desta NFS-e pode ser verificada",
            "pela leitura deste código QR ou pela consulta da",
            "chave de acesso no portal nacional da NFS-e",
        )):
            f.texto(15.72, 3.44 + 0.24 * i, linha, tam=6)

    # ── blocos de pessoas
    def bloco_pessoa(topo: float, titulo: str, p: dict, *, im: bool) -> float:
        f.linha(topo)
        f.titulo(topo, titulo)
        f.campo(5.41, topo, 5.09, "CNPJ / CPF / NIF", p["doc"])
        if im:
            f.campo(10.51, topo, 5.09, "Indicador Municipal (Inscrição)", p["im"])
        f.campo(15.62, topo, 5.09, "Telefone", p["fone"])
        t2 = topo + ROW
        f.campo(0.30, t2, 10.19, "Nome / Nome Empresarial", _cortar(p["nome"], 77))
        f.campo(10.51, t2, 5.09, "Município / Sigla UF", p["municipio"])
        f.campo(15.62, t2, 5.09, "Código IBGE / CEP", p["ibge_cep"])
        t3 = topo + 2 * ROW
        f.campo(0.30, t3, 10.19, "Endereço", _cortar(p["linha"], 77))
        f.campo(10.51, t3, 10.19, "E-mail", p["email"])
        return topo + 3 * ROW

    def bloco_ausente(topo: float, texto: str) -> float:
        f.linha(topo)
        f.texto(0, topo + 0.245, texto, tam=7, centro=10.5)
        return topo + 0.34      # NT: altura mínima de 0,32 cm; com 0,30 o texto encostava na linha de baixo

    y = 4.43
    y_ini = y
    f.linha(y)
    f.titulo(y, "PRESTADOR / FORNECEDOR")
    if d.prestador_do_cadastro:   # prévia: nome/endereço/contato vieram do cadastro, não da SEFIN
        f.texto(0.42, y + 0.40, "(conforme cadastro — a SEFIN", fonte=BOLD, tam=4.5)
        f.texto(0.42, y + 0.53, "preenche na autorização)", fonte=BOLD, tam=4.5)
    p = d.prestador
    f.campo(5.41, y, 5.09, "CNPJ / CPF / NIF", p["doc"])
    f.campo(10.51, y, 5.09, "Indicador Municipal (Inscrição)", p["im"])
    f.campo(15.62, y, 5.09, "Telefone", p["fone"])
    f.campo(0.30, y + ROW, 10.19, "Nome / Nome Empresarial", _cortar(p["nome"], 77))
    f.campo(10.51, y + ROW, 5.09, "Município / Sigla UF", p["municipio"])
    f.campo(15.62, y + ROW, 5.09, "Código IBGE / CEP", p["ibge_cep"])
    f.campo(0.30, y + 2 * ROW, 10.19, "Endereço", _cortar(p["linha"], 77))
    f.campo(10.51, y + 2 * ROW, 10.19, "E-mail", p["email"])
    f.campo(0.30, y + 3 * ROW, 5.09, "Simples Nacional na Data de Competência", d.simples)
    f.campo(5.41, y + 3 * ROW, 10.19, "Regime de Apuração Tributária pelo SN", d.reg_ap_sn)
    f.campo(15.62, y + 3 * ROW, 5.09, "Reg. Apur. Tributária pelo SN para IBS/CBS", d.reg_ap_ibscbs_sn)
    y = y_ini + 4 * ROW

    if d.tomador:
        y = bloco_pessoa(y, "TOMADOR / ADQUIRENTE", d.tomador, im=True)
    else:
        y = bloco_ausente(y, "TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")

    if d.destinatario:
        y = bloco_pessoa(y, "DESTINATÁRIO DA OPERAÇÃO", d.destinatario, im=False)
    elif d.dest_proprio_tomador:
        y = bloco_ausente(y, "O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO")
    else:
        y = bloco_ausente(y, "DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")

    if d.intermediario:
        y = bloco_pessoa(y, "INTERMEDIÁRIO DA OPERAÇÃO", d.intermediario, im=True)
    else:
        y = bloco_ausente(y, "INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e")

    # ── serviço prestado
    f.linha(y)
    f.titulo(y, "SERVIÇO PRESTADO")
    f.campo(5.41, y, 5.09, "Código de Tributação Nacional/Municipal", d.cod_trib)
    f.campo(10.51, y, 5.09, "Código da NBS", d.nbs)
    f.campo(15.62, y, 5.09, "Local da Prestação / Sigla UF / País", d.local_prest)
    y += ROW
    f.texto(0.42, y + 0.25, f.cabe(d.desc_trib or "-", NORMAL, 7, 20.2))   # sem rótulo (NT)
    base = y + 0.25 + 0.40
    if d.atv_sn:   # linha própria, só quando o XML traz o campo (nota 6)
        f.texto(0.42, base, "Código da Atividade do Simples Nacional", fonte=BOLD, tam=6)
        f.texto(0.42, base + 0.27, f.cabe(d.atv_sn, NORMAL, 7, 20.15))
        base += 0.66
    f.texto(0.42, base, "Descrição do Serviço", fonte=BOLD, tam=6)
    linhas = simpleSplit(_cp1252(d.desc_servico or "-"), NORMAL, 7, 20.15 * CM)
    for i, ln in enumerate(linhas):
        f.texto(0.42, base + 0.27 + 0.30 * i, ln)
    y = base + 0.27 + 0.30 * max(len(linhas) - 1, 0) + 0.20

    # ── tributação municipal (ISSQN)
    if d.sem_issqn:   # nota 4: sem o grupo no XML, só a frase
        y = bloco_ausente(y, "TRIBUTAÇÃO MUNICIPAL (ISSQN) - OPERAÇÃO NÃO SUJEITA AO ISSQN")
    else:
        f.linha(y)
        f.titulo(y, "TRIBUTAÇÃO MUNICIPAL (ISSQN)")
        f.campo(5.41, y, 5.09, "Tipo de Tributação do ISSQN", d.trib_issqn)     # 2ª coluna: PDF do emissor do governo
        f.campo(10.51, y, 10.19, "Município / Sigla UF / País de Incidência do ISSQN", d.mun_incidencia)
        y += ROW
        if any((d.reg_esp, d.imunidade, d.suspensao, d.proc_suspensao)):        # nota 6: só com dado
            f.campo(0.30, y, 5.09, "Regime Especial de Tributação do ISSQN", d.reg_esp)
            f.campo(5.41, y, 5.09, "Tipo de Imunidade do ISSQN", d.imunidade)
            f.campo(10.51, y, 5.09, "Suspensão da Exigibilidade do ISSQN", d.suspensao)
            f.campo(15.62, y, 5.09, "Número Processo Suspensão", d.proc_suspensao)
            y += ROW
        if any((d.beneficio, d.calc_bm, d.ded_red, d.desc_incond)):
            f.campo(0.30, y, 5.09, "Benefício Municipal", d.beneficio)
            f.campo(5.41, y, 5.09, "Cálculo do BM", d.calc_bm)
            f.campo(10.51, y, 5.09, "Total de Ajustes (Deduções/Reduções)", d.ded_red)
            f.campo(15.62, y, 5.09, "Desconto Incondicionado", d.desc_incond)
            y += ROW
        f.campo(0.30, y, 5.09, "BC ISSQN", d.bc_issqn)
        f.campo(5.41, y, 5.09, "Alíquota Aplicada", d.aliq)
        f.campo(10.51, y, 5.09, "Retenção do ISSQN", d.ret_issqn)
        f.campo(15.62, y, 5.09, "ISSQN Apurado", d.issqn)
        y += ROW

    # ── tributação federal (exceto CBS)
    f.linha(y)
    f.titulo(y, "TRIBUTAÇÃO FEDERAL (EXCETO CBS)")
    f.campo(5.41, y, 5.09, "IRRF", d.irrf)
    f.campo(10.51, y, 5.09, "Contribuição Previdenciária - Retida", d.cp_ret)
    f.campo(15.62, y, 5.09, "Contribuições Sociais - Retidas", d.csll_ret)
    y += ROW
    if d.mostrar_federal_pis:
        f.campo(0.30, y, 5.09, "PIS - Débito Apuração Própria", d.pis)
        f.campo(5.41, y, 5.09, "COFINS - Débito Apuração Própria", d.cofins)
        f.campo(10.51, y, 10.19, "Descrição Contrib. Sociais - Retidas", d.desc_contrib)
        y += ROW

    # ── tributação IBS/CBS
    f.linha(y)
    f.titulo(y, "TRIBUTAÇÃO IBS/CBS")
    f.campo(5.41, y, 5.09, "CST / cClassTrib", d.cst_class or "- / -")
    f.campo(10.51, y, 10.19, "Indicador de Operação / Código IBGE Incidência / Município Incidência / Sigla UF",
            d.indicador_op or "- / - / - / -")
    y += ROW
    f.campo(0.30, y, 5.09, "Ajustes da Base de Cálculo", d.ajustes_bc)
    f.campo(5.41, y, 5.09, "Base de Cálculo Após Ajustes", d.bc_ibscbs)
    f.campo(10.51, y, 5.09, "Red. Alíquota IBS / Red. Alíquota CBS", d.red_aliq or "- / - / -")
    f.campo(15.62, y, 5.09, "Alíquota - IBS UF / IBS Mun", d.aliq_ibs or "- / -")
    y += ROW
    f.campo(0.30, y, 5.09, "Alíq. Efetiva Municipal - IBS", d.aliq_efet_mun)
    f.campo(5.41, y, 5.09, "Valor Apurado Municipal - IBS", d.v_ibs_mun)
    f.campo(10.51, y, 5.09, "Alíq. Efetiva Estadual - IBS", d.aliq_efet_uf)
    f.campo(15.62, y, 5.09, "Valor Apurado Estadual - IBS", d.v_ibs_uf)
    y += ROW
    f.campo(0.30, y, 5.09, "Valor Total Apurado - IBS", d.v_ibs)
    f.campo(5.41, y, 5.09, "Alíquota - CBS", d.aliq_cbs)
    f.campo(10.51, y, 5.09, "Alíquota Efetiva - CBS", d.aliq_efet_cbs)
    f.campo(15.62, y, 5.09, "Valor Total Apurado - CBS", d.v_cbs)
    y += ROW

    # ── Simples Nacional (bloco da NT v1.03.01; a nota 5 deixa suprimir para não optante)
    if d.optante_sn:
        f.linha(y)
        f.titulo(y, "SIMPLES NACIONAL")
        f.campo(5.41, y, 5.09, "Receita Bruta no Simples Nacional", d.sn_receita)
        y += ROW
        if any((d.sn_aliq_ibs, d.sn_v_ibs, d.sn_aliq_cbs, d.sn_v_cbs)):          # nota 6: só com dado
            f.campo(0.30, y, 5.09, "Alíq. Total do IBS no Simples Nacional", d.sn_aliq_ibs)
            f.campo(5.41, y, 5.09, "Valor Apurado do IBS no Simples Nacional", d.sn_v_ibs)
            f.campo(10.51, y, 5.09, "Alíq. da CBS no Simples Nacional", d.sn_aliq_cbs)
            f.campo(15.62, y, 5.09, "Valor Apurado da CBS no Simples Nacional", d.sn_v_cbs)
            y += ROW

    # ── valor total da NFS-e
    f.linha(y)
    f.titulo(y, "VALOR TOTAL DA NFS-e")
    f.campo(5.41, y, 5.09, "VALOR DA OPERAÇÃO / SERVIÇO", d.v_serv)
    f.campo(10.51, y, 5.09, "Desconto Incondicionado", d.desc_incond)
    f.campo(15.62, y, 5.09, "Desconto Condicionado", d.desc_cond)
    y += ROW
    f.campo(0.30, y, 5.09, "Total das Retenções (ISSQN / Federais)", d.total_ret)
    f.campo(5.41, y, 5.09, "VALOR LÍQUIDO DA NFS-e", d.v_liq)
    f.campo(10.51, y, 5.09, "Total do IBS/CBS", d.total_ibscbs)
    f.sombra(15.62, y + 0.01, 5.08, ROW - 0.02)
    f.campo(15.62, y, 5.09, "VALOR LÍQUIDO DA NFS-e + IBS/CBS", d.liq_mais_ibscbs)
    y += ROW

    # ── informações complementares (ocupa o espaço até o canhoto — NT 2.3.3)
    f.linha(y)
    f.texto(0.42, y + 0.25, "INFORMAÇÕES COMPLEMENTARES", fonte=BOLD, tam=7)
    texto, totais = d.informacoes
    base = y + 0.66
    corpo = simpleSplit(_cp1252(_cortar(texto, _LIMITE_INF) or ""), NORMAL, 7, 20.15 * CM) if texto else []
    # O canhoto é opcional: some quando o texto precisa do espaço dele. Se nem assim
    # couber, corta o corpo — a linha dos totais é fixa e sai sempre.
    com_canhoto = base + 0.30 * len(corpo) <= 27.90
    cabem = max(int(((27.90 if com_canhoto else 29.25) - base) / 0.30), 0)   # linhas do corpo
    if len(corpo) > cabem:
        corpo = corpo[:cabem]
        if corpo:
            corpo[-1] = f.cabe(corpo[-1] + "...", NORMAL, 7, 20.15)
    for i, ln in enumerate(corpo + [totais]):
        f.texto(0.42, base + 0.30 * i, ln)

    if com_canhoto:   # caixa de 1 pt
        c.setLineWidth(1)
        c.rect(0.30 * CM, f.y(28.10 + 0.67), 20.40 * CM, 0.67 * CM, stroke=1, fill=0)
        for x in (5.41, 10.51):
            c.line(x * CM, f.y(28.10), x * CM, f.y(28.77))
        f.texto(0.46, 28.29, "DATA CIENTIFICAÇÃO", fonte=BOLD, tam=6)
        f.texto(5.56, 28.29, "IDENTIFICAÇÃO E ASSINATURA", fonte=BOLD, tam=6)
        f.texto(10.66, 28.29, "Nº NFS-e / CHAVE NFS-e", fonte=BOLD, tam=6)
        if d.nfse_numero or d.chave:
            f.texto(10.66, 28.56, f.cabe(f"{d.nfse_numero or '-'} / {d.chave or '-'}", NORMAL, 7, 10.0))

    if marca:   # NT 2.5.1 e 2.5.2: diagonal, formato normal, ≥ 50 pt, cinza K35
        # 72 pt a 45°, no centro da página: medido no DANFSe que o emissor do
        # governo gerou para uma nota cancelada (12/2026). A NT só fixa o mínimo.
        tam = 72.0
        c.saveState()
        c.setFillColor(CINZA_MARCA)
        c.setFillAlpha(0.45)    # transparência só para não esconder os dados por baixo
        c.setFont(NORMAL, tam)
        c.translate(PAGE_W / 2, PAGE_H / 2)
        c.rotate(45)
        c.drawCentredString(0, -0.34 * tam, marca)
        c.restoreState()


def gerar_danfse(
    xml: str | bytes, *, cancelada: bool = False, substituida: bool = False, previa: bool = False,
    cadastro_prestador: dict | None = None,
) -> bytes:
    """PDF A4 do DANFSe (modelo Padrão) a partir do XML da NFS-e autorizada ou da DPS.

    `cancelada` / `substituida`: marca d'água "CANCELADA" (NT 2.5.1) ou
    "SUBSTITUÍDA" (NT 2.5.2). Vêm de fora porque o XML da nota não muda quando
    ela é cancelada ou substituída — isso é um evento. Com as duas, vale
    "SUBSTITUÍDA" (a substituição é o motivo do cancelamento).
    `previa`: documento que NÃO é uma NFS-e autorizada (conferência antes de
    transmitir, rascunho, rejeição) — leva "NFS-e SEM VALIDADE JURÍDICA" no
    cabeçalho, como a NT exige para nota de teste (tpAmb=2).
    `cadastro_prestador`: dict com nome / endereco / municipio / uf / ibge / cep /
    fone / email do cadastro, montado por quem chama (o gerador não lê banco).
    Usado SÓ com `previa=True` e raiz DPS, para o que a DPS não leva; o bloco
    ganha o aviso "(conforme cadastro…)". NFS-e autorizada imprime
    exclusivamente o que está no XML.

    Levanta `ValueError` se o XML não for uma NFS-e ou DPS do padrão nacional.
    """
    dados = _Dados(xml, cadastro_prestador if previa else None)
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H), pageCompression=1)
    c.setTitle("DANFSe v2.1")
    c.setCreator("nfse-nacional-kit")
    marca = "SUBSTITUÍDA" if substituida else ("CANCELADA" if cancelada else None)
    _desenhar(dados, c, previa=previa, marca=marca)
    c.showPage()
    c.save()
    return buf.getvalue()
