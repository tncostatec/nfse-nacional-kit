"""Núcleo de emissão de NFS-e no padrão NACIONAL (SEFIN / gov.br).

Nenhuma dependência de banco, ORM ou framework web:

    dps.py            monta o XML da DPS (leiautes 1.02, 1.01 e 1.00), com substituição
    xsd.py            confere o XML contra o esquema oficial antes de enviar
    signer.py         assina com certificado A1 (ICP-Brasil), padrão DF-e
    client.py         conversa com a SEFIN (mTLS + GZip + Base64), serviços /v2 e antigo
    adn.py            lê o ADN: histórico do contribuinte, eventos da nota, retenções
    evento.py         monta o XML de cancelamento
    resposta.py       lê as respostas da SEFIN de forma tolerante a mudança de nome
    certificado.py    valida o A1: titular, CNPJ/CPF, validade, alerta de vencimento
    error_catalog.py  traduz os códigos de erro para português claro

O fluxo de uma emissão:

    xml       = build_dps_xml(DpsData(...))
    assinado  = sign_dps(xml, pfx_base64, senha)
    problemas = validar_xml(assinado)                         # lista vazia = pode enviar
    bruta     = await SefinClient(ambiente, pfx_base64, senha).emitir_dps(assinado)
    resultado = ler_resposta_emissao(bruta)

    if resultado.autorizada:
        guardar(resultado.chave_acesso, resultado.xml_nfse)   # o XML é o documento
    elif resultado.incerta:
        conferir_depois()                                     # 2xx sem chave: não é rejeição
    else:
        mostrar(resultado.erros)                              # já traduzidos

O cancelamento é simétrico (`build_evento_cancelamento_xml` → `sign_evento` →
`registrar_evento` → `ler_resposta_evento`).

Um `SefinError` na emissão significa "não sei se a nota saiu": pergunte com
`SefinClient.existe_dps()` antes de reenviar ou de gastar outro número.

Tudo o que é específico do SEU sistema (de onde vêm o valor e o tomador, como a
numeração é controlada, onde a emissão é gravada) fica FORA daqui, de propósito
— veja `docs/INTEGRACAO.md`.
"""

from nfse_core.adn import AdnClient, DocumentoAdn, ler_lote
from nfse_core.certificado import InfoCertificado, conferir_titularidade, inspecionar
from nfse_core.client import SefinClient, SefinError
from nfse_core.dps import (
    DPS_VERSAO, NFSE_NS, DpsData, Endereco, IbsCbs, Substituicao, build_dps_xml,
)
from nfse_core.error_catalog import evento_impeditivo, summarize_for_exception, translate, translate_erros
from nfse_core.evento import EventoCancelamentoData, build_evento_cancelamento_xml
from nfse_core.resposta import (
    RespostaEmissao, RespostaEvento, chave_da_nfse, erros_de_falha,
    ler_resposta_emissao, ler_resposta_evento, numero_da_nfse,
)
from nfse_core.signer import CertificateError, load_pfx, sign_dps, sign_evento
from nfse_core.xsd import EsquemaIndisponivel, validar_xml

__all__ = [
    # montagem
    "DpsData", "Endereco", "Substituicao", "IbsCbs", "build_dps_xml", "NFSE_NS", "DPS_VERSAO",
    "EventoCancelamentoData", "build_evento_cancelamento_xml",
    # conferência local contra o XSD oficial
    "validar_xml", "EsquemaIndisponivel",
    # assinatura
    "sign_dps", "sign_evento", "load_pfx", "CertificateError",
    # comunicação
    "SefinClient", "SefinError", "AdnClient", "DocumentoAdn", "ler_lote",
    # leitura das respostas
    "RespostaEmissao", "RespostaEvento",
    "ler_resposta_emissao", "ler_resposta_evento", "erros_de_falha", "numero_da_nfse", "chave_da_nfse",
    # certificado
    "InfoCertificado", "inspecionar", "conferir_titularidade",
    # erros
    "translate", "translate_erros", "summarize_for_exception", "evento_impeditivo",
]
