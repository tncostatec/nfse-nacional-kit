"""DANFSe (PDF da NFS-e) no modelo da NT 008 do CGNFS-e.

Pacote separado do núcleo porque depende do `reportlab`:

    pip install nfse-nacional-kit[danfse]

    from nfse_danfse import gerar_danfse
    pdf = gerar_danfse(xml_da_nfse)                      # bytes do PDF
    pdf = gerar_danfse(xml_da_nfse, cancelada=True)      # marca d'água
"""
from .danfse import gerar_danfse

__all__ = ["gerar_danfse"]
