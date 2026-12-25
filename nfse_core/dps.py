"""Construtor do XML da DPS — Declaração de Prestação de Serviços (padrão nacional).

Leiautes suportados, escolhidos por documento em `DpsData.versao`:

  1.02  ANEXO I v1.02 (10/12/2026) — o padrão do kit. Só é aceito pelo endpoint
        novo (`/v2`, ver `client.py`).
  1.01  ANEXO I v1.01 (09/02/2026) — endpoint antigo (`/SefinNacional`).
  1.00  leiaute original — endpoint antigo.

Os esquemas oficiais 1.01 e 1.02 estão em `nfse_core/schemas/` e a DPS pode ser
conferida contra eles antes do envio (`xsd.py`).

O que muda do 1.01 para o 1.02 (medido contra os XSD, não contra resumo):
  - `finNFSe` e `indDest` saem do grupo IBSCBS e passam a ser campos
    OBRIGATÓRIOS do `infDPS`, mesmo em nota sem IBS/CBS;
  - em `cServ`, `xDescServ` passa a ser o ÚLTIMO campo (antes vinha antes de `cNBS`);
  - no grupo IBSCBS, `CST` e `cClassTrib` ficam direto em `valores/trib`
    (no 1.01 ficavam em `valores/trib/gIBSCBS`).
E do 1.00 para o 1.01: em `tribMun`, `pAliq` passa para DEPOIS de `tpRetISSQN`.

Regra do Id da DPS (45 caracteres): "DPS" + cLocEmi(7) + tpInscricao(1: 1=CPF 2=CNPJ)
+ inscrição federal com zeros à esquerda(14) + série(5) + número(15).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from lxml import etree

NFSE_NS = "http://www.sped.fazenda.gov.br/nfse"
DPS_VERSAO = "1.02"
VERSOES_SUPORTADAS = ("1.02", "1.01", "1.00")
MOTIVOS_SUBSTITUICAO = ("01", "02", "03", "04", "05", "99")


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _doc(value: str | None) -> str:
    """CPF ou CNPJ como TEXTO, sem pontuação. O CNPJ pode ter letras (CNPJ
    alfanumérico, `[0-9A-Z]{14}` nos XSD 1.01 e 1.02): nunca tratar como número."""
    return re.sub(r"[^0-9A-Za-z]", "", value or "").upper()


def _inscricao(value: str | None) -> tuple[str, str]:
    """Devolve (tag, valor) da inscrição federal: ("CPF", 11 dígitos) ou
    ("CNPJ", 14 caracteres). CNPJ só de dígitos com menos de 14 ganha os zeros à
    esquerda que planilhas costumam comer. Devolve ("", "") se não for nenhum."""
    doc = _doc(value)
    if len(doc) == 11 and doc.isdigit():
        return "CPF", doc
    if doc.isdigit() and 12 <= len(doc) < 14:
        doc = doc.zfill(14)
    if len(doc) == 14:
        return "CNPJ", doc
    return "", ""


# Pontuação tipográfica → ASCII. E0714 na SEFIN é disparado por "caracteres
# inválidos" em campos texto (caso real: travessão na discriminação do serviço).
_TYPOGRAPHIC = str.maketrans({
    "–": "-", "—": "-", "‘": "'", "’": "'",
    "“": '"', "”": '"', " ": " ", "…": "...",
})


def _sanitize_text(value: str) -> str:
    """Texto seguro para a SEFIN: transliterado para ASCII.

    O validador rejeita com E0714 ("erro na assinatura") quando campos texto
    têm caracteres não-ASCII — o digest é recalculado lá com decodificação
    divergente. Prática consolidada no ecossistema DF-e: emitir sem acento.
    """
    value = (value or "").translate(_TYPOGRAPHIC)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^\S ]+", " ", value).strip()


def _duas_casas(nome: str, valor) -> None:
    """Recusa valor com mais de duas casas decimais. Arredondar aqui faria a
    nota sair com centavo diferente do que o sistema de origem gravou."""
    numero = valor if isinstance(valor, Decimal) else Decimal(str(valor))
    if numero != numero.quantize(Decimal("0.01")):
        raise ValueError(f"{nome} com mais de duas casas decimais ({valor}): arredonde antes de montar a DPS")


def _fone_valido(value: str | None) -> str | None:
    """Telefone para a DPS: só dígitos, 6 a 20 (TSTelefone). Fora disso não envia:
    o campo é opcional e valor inválido derrubaria a DPS no XSD."""
    d = _digits(value)
    return d if 6 <= len(d) <= 20 else None


def _email_valido(value: str | None) -> str | None:
    """E-mail para a DPS (TSEmail, 1 a 80). Não passa por `_sanitize_text`
    (transliterar mudaria o endereço): se não for ASCII, tiver espaço, não tiver
    "@" ou passar de 80, não envia — também é opcional."""
    v = (value or "").strip()
    if not v or len(v) > 80 or "@" not in v or not v.isascii() or re.search(r"\s", v):
        return None
    return v


@dataclass
class Endereco:
    """Endereço nacional (grupo `end/endNac`). Endereço no exterior não é montado."""
    c_mun: str                     # código IBGE (7) do município
    cep: str
    x_lgr: str
    nro: str
    x_bairro: str
    x_cpl: str | None = None


@dataclass
class Substituicao:
    """Grupo `subst`: esta DPS substitui uma NFS-e já autorizada. A SEFIN cancela a
    antiga sozinha (evento 105102). O município pode proibir substituição que
    troque o tomador (E0058)."""
    ch_substda: str                # chave de acesso (50) da NFS-e substituída
    c_motivo: str = "99"           # 01 a 05, ou 99 = outros (tabela do ANEXO I)
    x_motivo: str | None = None    # obrigatório no motivo 99; 15 a 255 caracteres


@dataclass
class IbsCbs:
    """Classificação de IBS/CBS informada pelo emitente. Os VALORES de IBS e CBS
    são calculados pela SEFIN e voltam na NFS-e; a DPS leva só a classificação.
    O kit não decide tributo: quem informa CST e cClassTrib é quem emite."""
    cst: str                       # código de situação tributária (exatamente 3 dígitos)
    c_class_trib: str              # código de classificação tributária (exatamente 6 dígitos)
    c_ind_op: str | None = None    # indicador da operação (6 dígitos) — obrigatório no 1.01


@dataclass
class DpsData:
    # Ambiente/controle
    tp_amb: int                    # 1=produção, 2=homologação (produção restrita)
    dh_emi: datetime               # com timezone
    serie: str
    numero: int
    competencia: date              # dCompet — competência do serviço
    ver_aplic: str = "NFSeKit/0.2"
    versao: str = DPS_VERSAO       # leiaute deste documento: "1.02", "1.01" ou "1.00"
    fin_nfse: str = "0"            # 0 = NFS-e regular (único valor do leiaute 1.02)

    # Prestador (quem emite). Aceita CNPJ (inclusive alfanumérico) ou CPF.
    prest_cnpj: str = ""
    prest_im: str | None = None
    prest_fone: str | None = None  # opcional: só vai quando válido (6 a 20 dígitos)
    prest_email: str | None = None  # opcional: só vai quando válido (ASCII, até 80)
    c_loc_emi: str = ""            # código IBGE (7) do município emissor
    op_simp_nac: int = 2           # 1=não optante, 2=optante MEI, 3=optante ME/EPP
    reg_ap_trib_sn: int | None = None  # regime de apuração SN — obrigatório quando opSimpNac=3
    reg_esp_trib: int = 0          # 0=nenhum | 1=cooperativa | 2=estimativa | 3=microempresa
                                   # municipal | 4=notário | 5=autônomo | 6=soc. profissionais | 9=outros

    # Tomador. Nota sem tomador exige `sem_tomador=True` de propósito: há município
    # que NÃO deixa cancelar nem substituir nota sem tomador (Ananindeua/PA, E0824 e
    # E0058, medido em 25/12/2026). Esquecer o documento nunca vira nota anônima.
    toma_cpf_cnpj: str = ""
    toma_nome: str = ""
    toma_email: str | None = None
    toma_fone: str | None = None
    toma_end: Endereco | None = None
    sem_tomador: bool = False
    ind_dest: str = "0"            # 0 = destinatário é o próprio tomador; 1 = outro (não montado)

    # Substituição de NFS-e
    subst: Substituicao | None = None

    # Serviço
    c_trib_nac: str = ""           # código de tributação nacional (LC 116: item + desdobro), obrigatório
    c_trib_mun: str | None = None  # código de tributação municipal, quando o município exige
    c_nbs: str | None = None       # Nomenclatura Brasileira de Serviços (9 dígitos)
    x_desc_serv: str = ""
    c_loc_prestacao: str = ""      # IBGE do local da prestação (padrão: o do emissor)

    # Valores
    v_serv: Decimal = Decimal("0")
    p_aliq: Decimal | None = None  # alíquota do ISSQN em % (omitir quando o município fixa)
    trib_issqn: int = 1            # 1=tributável | 2=imunidade | 3=exportação | 4=não incidência
    # 1 = não retido | 2 = retido pelo tomador. Quem manda é o município de
    # incidência: quando ele exige a retenção, "1" é recusado (E0657). As regras
    # ficam no ADN (/parametrizacao/{cMun}/{data}/retencoes), mas a rota sozinha
    # não prevê a recusa: em 25/12/2026 havia regra vigente para o serviço e notas
    # para tomador PJ saíram com "1". Trate a E0657 quando vier.
    # O tipo 3 (retido pelo intermediário) exige o grupo `interm`, que o kit não monta.
    tp_ret_issqn: int = 1
    informar_trib_fed: bool = True  # grupo tribFed com PIS/Cofins CST 00; o emissor do governo omite

    # IBS/CBS — presente = DPS leva o grupo IBSCBS (leiautes 1.01 e 1.02)
    ibscbs: IbsCbs | None = None

    @property
    def tp_inscricao(self) -> str:
        """Tipo de inscrição do TOMADOR (1=CPF, 2=CNPJ). Mantido por compatibilidade."""
        return "1" if _inscricao(self.toma_cpf_cnpj)[0] == "CPF" else "2"

    @property
    def dps_id(self) -> str:
        tag, doc = _inscricao(self.prest_cnpj)
        return (
            "DPS"
            + _digits(self.c_loc_emi).zfill(7)
            + ("1" if tag == "CPF" else "2")
            + doc.zfill(14)
            + _digits(str(self.serie)).zfill(5)
            + str(self.numero).zfill(15)
        )


def _el(parent: etree._Element, tag: str, text: str | None = None) -> etree._Element:
    node = etree.SubElement(parent, f"{{{NFSE_NS}}}{tag}")
    if text is not None:
        node.text = text
    return node


def _endereco(parent: etree._Element, end: Endereco) -> None:
    c_mun, cep = _digits(end.c_mun), _digits(end.cep)
    if len(c_mun) != 7 or len(cep) != 8:
        raise ValueError("Endereço: código IBGE do município (7) ou CEP (8) inválido")
    g = _el(parent, "end")
    nac = _el(g, "endNac")
    _el(nac, "cMun", c_mun)
    _el(nac, "CEP", cep)
    _el(g, "xLgr", _sanitize_text(end.x_lgr)[:255])
    _el(g, "nro", _sanitize_text(end.nro)[:60] or "S/N")
    if end.x_cpl:
        _el(g, "xCpl", _sanitize_text(end.x_cpl)[:156])
    _el(g, "xBairro", _sanitize_text(end.x_bairro)[:60])


def _validar(data: DpsData) -> tuple[tuple[str, str], tuple[str, str]]:
    if data.versao not in VERSOES_SUPORTADAS:
        raise ValueError(f"Leiaute da DPS não suportado: {data.versao!r} (use um de {VERSOES_SUPORTADAS})")
    prest = _inscricao(data.prest_cnpj)
    if not prest[0]:
        raise ValueError("CNPJ/CPF do prestador ausente ou inválido")
    if len(_digits(data.c_loc_emi)) != 7:
        raise ValueError("Código IBGE do município emissor inválido (esperado 7 dígitos)")
    toma = _inscricao(data.toma_cpf_cnpj)
    if data.sem_tomador:
        if _doc(data.toma_cpf_cnpj):
            raise ValueError("sem_tomador=True com documento de tomador informado: escolha um dos dois")
    elif not toma[0]:
        raise ValueError(
            "CPF/CNPJ do tomador ausente ou inválido. Para emitir de propósito sem tomador, "
            "use sem_tomador=True (há município que não deixa cancelar nem substituir essa nota)."
        )
    if not re.fullmatch(r"\d{1,5}", str(data.serie).strip()):
        raise ValueError("Série da DPS inválida: só dígitos, de 1 a 5")
    if len(_digits(data.c_trib_nac)) not in (5, 6):
        raise ValueError("Código de tributação nacional (cTribNac) ausente ou inválido: 6 dígitos")
    if not _sanitize_text(data.x_desc_serv):
        raise ValueError("Descrição do serviço (xDescServ) ausente")
    if data.v_serv <= 0:
        raise ValueError("Valor do serviço deve ser positivo")
    _duas_casas("Valor do serviço", data.v_serv)
    if data.p_aliq is not None:
        _duas_casas("Alíquota do ISSQN", data.p_aliq)
    if data.tp_ret_issqn not in (1, 2):
        raise ValueError("tpRetISSQN inválido: use 1 (não retido) ou 2 (retido pelo tomador)")
    if data.tp_ret_issqn == 2 and data.sem_tomador:
        raise ValueError("ISSQN retido pelo tomador exige um tomador na nota")
    if data.c_nbs is not None and len(_digits(data.c_nbs)) != 9:
        raise ValueError("cNBS inválido (esperado 9 dígitos)")
    if data.subst is not None:
        if len(_doc(data.subst.ch_substda)) != 50:
            raise ValueError("Substituição: chave da NFS-e substituída inválida (esperado 50 caracteres)")
        if data.subst.c_motivo not in MOTIVOS_SUBSTITUICAO:
            raise ValueError(f"Substituição: cMotivo inválido (use um de {MOTIVOS_SUBSTITUICAO})")
        motivo = _sanitize_text(data.subst.x_motivo or "")
        if data.subst.c_motivo == "99" and len(motivo) < 15:
            raise ValueError("Substituição: o motivo 99 exige xMotivo com pelo menos 15 caracteres")
        if motivo and not 15 <= len(motivo) <= 255:
            raise ValueError("Substituição: xMotivo deve ter de 15 a 255 caracteres")
    if data.ibscbs is not None:
        if data.versao == "1.00":
            raise ValueError("O leiaute 1.00 não tem o grupo IBSCBS: use 1.01 ou 1.02")
        if data.versao == "1.01" and not data.ibscbs.c_ind_op:
            raise ValueError("No leiaute 1.01 o grupo IBSCBS exige cIndOp")
        # Sem completar com zeros: "" viraria CST 000, que é tributação integral
        for nome, valor, tamanho in (("CST", data.ibscbs.cst, 3),
                                     ("cClassTrib", data.ibscbs.c_class_trib, 6),
                                     ("cIndOp", data.ibscbs.c_ind_op, 6)):
            if valor is None and nome == "cIndOp":
                continue
            if not re.fullmatch(rf"\d{{{tamanho}}}", str(valor or "").strip()):
                raise ValueError(f"IBSCBS: {nome} deve ter exatamente {tamanho} dígitos")
    if data.versao == "1.02" and data.ind_dest != "0":
        raise ValueError("indDest=1 (destinatário diferente do tomador) não é montado por este kit")
    return prest, toma


def build_dps_xml(data: DpsData) -> bytes:
    """Monta o XML da DPS (sem assinatura). Retorna bytes UTF-8."""
    (prest_tag, prest_doc), (toma_tag, toma_doc) = _validar(data)
    v102 = data.versao == "1.02"

    root = etree.Element(f"{{{NFSE_NS}}}DPS", versao=data.versao, nsmap={None: NFSE_NS})
    inf = etree.SubElement(root, f"{{{NFSE_NS}}}infDPS")
    inf.set("Id", data.dps_id)

    _el(inf, "tpAmb", str(data.tp_amb))
    _el(inf, "dhEmi", data.dh_emi.isoformat(timespec="seconds"))
    _el(inf, "verAplic", data.ver_aplic[:20])
    # Manual §6.1.1.d: sem zeros não significativos (o zfill fica só no Id)
    _el(inf, "serie", str(int(_digits(str(data.serie)))))
    _el(inf, "nDPS", str(data.numero))
    _el(inf, "dCompet", data.competencia.isoformat())
    _el(inf, "tpEmit", "1")                                    # 1 = emitida pelo prestador
    if v102:
        _el(inf, "finNFSe", data.fin_nfse)
    _el(inf, "cLocEmi", _digits(data.c_loc_emi))

    if data.subst is not None:
        s = _el(inf, "subst")
        _el(s, "chSubstda", _doc(data.subst.ch_substda))
        _el(s, "cMotivo", data.subst.c_motivo)
        if data.subst.x_motivo:
            _el(s, "xMotivo", _sanitize_text(data.subst.x_motivo)[:255])

    # Ordem do XSD em prest: CNPJ/CPF, CAEPF, IM, xNome, end, fone, email, regTrib
    prest = _el(inf, "prest")
    _el(prest, prest_tag, prest_doc)
    # A inscrição municipal é texto (TSInscMun, 1 a 15): há município com letra
    if im := re.sub(r"[^0-9A-Za-z]", "", data.prest_im or ""):
        _el(prest, "IM", im)
    if fone := _fone_valido(data.prest_fone):
        _el(prest, "fone", fone)
    if email := _email_valido(data.prest_email):
        _el(prest, "email", email)
    reg = _el(prest, "regTrib")
    _el(reg, "opSimpNac", str(data.op_simp_nac))
    if data.reg_ap_trib_sn is not None:
        _el(reg, "regApTribSN", str(data.reg_ap_trib_sn))
    _el(reg, "regEspTrib", str(data.reg_esp_trib))

    if not data.sem_tomador:
        # Ordem do XSD em toma: CNPJ/CPF, CAEPF, IM, xNome, end, fone, email
        toma = _el(inf, "toma")
        _el(toma, toma_tag, toma_doc)
        _el(toma, "xNome", _sanitize_text(data.toma_nome)[:300])
        if data.toma_end is not None:
            _endereco(toma, data.toma_end)
        if fone := _fone_valido(data.toma_fone):
            _el(toma, "fone", fone)
        if email := _email_valido(data.toma_email):
            _el(toma, "email", email)
    if v102:
        _el(inf, "indDest", data.ind_dest)

    serv = _el(inf, "serv")
    loc = _el(serv, "locPrest")
    _el(loc, "cLocPrestacao", _digits(data.c_loc_prestacao or data.c_loc_emi))
    cserv = _el(serv, "cServ")
    _el(cserv, "cTribNac", _digits(data.c_trib_nac).zfill(6))
    if data.c_trib_mun:
        _el(cserv, "cTribMun", _digits(data.c_trib_mun))
    desc = _sanitize_text(data.x_desc_serv)[:2000]
    if v102:
        # 1.02: cTribNac, cTribMun, cNBS, cIntContrib, xDescServ
        if data.c_nbs:
            _el(cserv, "cNBS", _digits(data.c_nbs))
        _el(cserv, "xDescServ", desc)
    else:
        # 1.00 e 1.01: cTribNac, cTribMun, xDescServ, cNBS, cIntContrib
        _el(cserv, "xDescServ", desc)
        if data.c_nbs:
            _el(cserv, "cNBS", _digits(data.c_nbs))

    valores = _el(inf, "valores")
    vsp = _el(valores, "vServPrest")
    _el(vsp, "vServ", f"{data.v_serv:.2f}")
    trib = _el(valores, "trib")
    trib_mun = _el(trib, "tribMun")
    _el(trib_mun, "tribISSQN", str(data.trib_issqn))
    aliq = f"{data.p_aliq:.2f}" if data.p_aliq is not None else None
    if data.versao == "1.00":
        # 1.00: ..., pAliq, tpRetISSQN
        if aliq:
            _el(trib_mun, "pAliq", aliq)
        _el(trib_mun, "tpRetISSQN", str(data.tp_ret_issqn))
    else:
        # 1.01 e 1.02: ..., tpRetISSQN, pAliq
        _el(trib_mun, "tpRetISSQN", str(data.tp_ret_issqn))
        if aliq:
            _el(trib_mun, "pAliq", aliq)
    if data.informar_trib_fed:
        pis_cofins = _el(_el(trib, "tribFed"), "piscofins")
        _el(pis_cofins, "CST", "00")                           # 00 = nenhum
    tot = _el(trib, "totTrib")
    if data.op_simp_nac == 3:
        # E0712: ME/EPP não pode usar indTotTrib — exige o detalhamento em
        # percentual (zerado, na ausência de cálculo de carga tributária).
        p_tot = _el(tot, "pTotTrib")
        _el(p_tot, "pTotTribFed", "0.00")
        _el(p_tot, "pTotTribEst", "0.00")
        _el(p_tot, "pTotTribMun", "0.00")
    else:
        _el(tot, "indTotTrib", "0")                            # 0 = não informa total de tributos

    if data.ibscbs is not None:
        # Grupo IBSCBS: último filho de infDPS. Só a classificação — os valores de
        # IBS e CBS são calculados pela SEFIN.
        ib = data.ibscbs
        g = _el(inf, "IBSCBS")
        cst, cclass = ib.cst.strip(), ib.c_class_trib.strip()
        if v102:
            if ib.c_ind_op:
                _el(g, "cIndOp", ib.c_ind_op.strip())
            t = _el(_el(g, "valores"), "trib")
            _el(t, "CST", cst)
            _el(t, "cClassTrib", cclass)
        else:
            _el(g, "finNFSe", data.fin_nfse)
            _el(g, "cIndOp", ib.c_ind_op.strip())
            _el(g, "indDest", data.ind_dest)
            gi = _el(_el(_el(g, "valores"), "trib"), "gIBSCBS")
            _el(gi, "CST", cst)
            _el(gi, "cClassTrib", cclass)

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8")
