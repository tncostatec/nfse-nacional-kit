"""Inspeção do certificado A1 — validade, titular e CNPJ/CPF.

Serve para o momento do upload (recusar arquivo errado antes de gravar) e para
o alerta de vencimento. Certificado A1 dura 1 ano e a emissão para de funcionar
no dia seguinte ao vencimento, sem aviso nenhum da SEFIN — o aviso tem que sair
do seu sistema.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from cryptography import x509
from cryptography.x509.oid import NameOID

from nfse_core.signer import CertificateError, load_pfx

# Identificação do titular nos certificados ICP-Brasil (DOC-ICP-04): fica no
# subjectAltName, como otherName, e não no nome (CN). O CN "RAZAO:CNPJ" é só
# costume das autoridades certificadoras.
_OID_CNPJ = "2.16.76.1.3.3"            # e-CNPJ: CNPJ do titular (14 posições)
_OID_DADOS_PF = "2.16.76.1.3.1"        # e-CPF: nascimento (8) + CPF (11) + ...


def _digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", valor or "")


def _doc(valor: str | None) -> str:
    """CPF/CNPJ como texto, sem pontuação (o CNPJ pode ter letras)."""
    return re.sub(r"[^0-9A-Za-z]", "", valor or "").upper()


def _texto_der(der: bytes) -> str:
    """Conteúdo de um valor ASN.1 simples (OCTET STRING, PrintableString,
    UTF8String...): pula a marca e o tamanho e devolve o texto."""
    if len(der) < 2:
        return ""
    tamanho, inicio = der[1], 2
    if tamanho & 0x80:
        n = tamanho & 0x7F
        tamanho, inicio = int.from_bytes(der[2:2 + n], "big"), 2 + n
    return der[inicio:inicio + tamanho].decode("latin-1", "replace")


def _outros_nomes(cert: x509.Certificate) -> dict[str, str]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return {}
    return {o.type_id.dotted_string: _texto_der(o.value) for o in san.get_values_for_type(x509.OtherName)}


@dataclass
class InfoCertificado:
    titular: str | None            # Common Name do certificado
    cnpj: str | None               # e-CNPJ: CNPJ do titular (campo ICP-Brasil; o CN é só reserva)
    cpf: str | None                # e-CPF: CPF do titular (campo ICP-Brasil)
    valido_de: datetime
    valido_ate: datetime
    expirado: bool
    dias_para_expirar: int

    @property
    def alerta(self) -> str | None:
        """Mensagem pronta para a tela, ou None se está tudo bem."""
        if self.expirado:
            return (
                f"Certificado VENCIDO em {self.valido_ate:%d/%m/%Y}. "
                "A emissão de notas está parada até enviar um novo."
            )
        if self.dias_para_expirar <= 30:
            return (
                f"Certificado vence em {self.dias_para_expirar} dia(s) "
                f"({self.valido_ate:%d/%m/%Y}). Providencie a renovação."
            )
        return None


def inspecionar(pfx_base64: str, senha: str | None) -> InfoCertificado:
    """Abre o PFX e devolve o que interessa. Levanta `CertificateError` se o
    arquivo não for um PFX válido ou a senha estiver errada — use isso para
    recusar o upload ANTES de gravar qualquer coisa no banco."""
    _chave, cert, _cadeia = load_pfx(pfx_base64, senha)

    atributos = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    titular = str(atributos[0].value) if atributos else None

    outros = _outros_nomes(cert)
    cnpj = _doc(outros.get(_OID_CNPJ)) or None
    if cnpj and len(cnpj) != 14:
        cnpj = None
    dados_pf = outros.get(_OID_DADOS_PF, "")
    cpf = dados_pf[8:19] if not cnpj and len(dados_pf) >= 19 and dados_pf[8:19].isdigit() else None
    if not cnpj and not cpf and titular and ":" in titular:
        # Reserva para certificado sem o campo ICP-Brasil: o costume "NOME:DOCUMENTO" no CN
        candidato = _doc(titular.rpartition(":")[2])
        if len(candidato) == 14:
            cnpj = candidato
        elif len(candidato) == 11 and candidato.isdigit():
            cpf = candidato

    valido_de = cert.not_valid_before_utc
    valido_ate = cert.not_valid_after_utc
    agora = datetime.now(timezone.utc)

    return InfoCertificado(
        titular=titular,
        cnpj=cnpj,
        cpf=cpf,
        valido_de=valido_de,
        valido_ate=valido_ate,
        expirado=valido_ate < agora,
        dias_para_expirar=(valido_ate - agora).days,
    )


def conferir_titularidade(info: InfoCertificado, cnpj_esperado: str) -> str | None:
    """Avisa quando o certificado é de outro CNPJ/CPF. Devolve a mensagem ou None.

    Não é bloqueio: há casos legítimos (matriz assinando por filial, sócio com
    e-CPF, procurador). Sem representação válida a SEFIN rejeita com E0718, e
    é melhor descobrir no cadastro do que na primeira nota.
    """
    do_certificado = info.cnpj or info.cpf
    esperado = _doc(cnpj_esperado)
    if not do_certificado or not esperado or do_certificado == esperado:
        return None
    return (
        f"O certificado é do {'CNPJ' if info.cnpj else 'CPF'} {do_certificado}, diferente do prestador "
        f"configurado ({esperado}). A SEFIN só aceita se houver representação (matriz e filial, "
        "sócio representante ou procuração eletrônica). Confirme se é isso mesmo."
    )
