"""Validação local contra os esquemas oficiais (XSD) antes do envio.

Os arquivos em `nfse_core/schemas/<versão>/` são os oficiais, byte a byte
(NFSe-ESQUEMAS_XSD v1.01 e v1.02, gov.br/nfse). Nada neles foi editado.

Armadilha do 1.01: vários padrões vêm com âncoras, por exemplo
`^0{0,4}\\d{1,5}$` em `TSSerieDPS`. Em XSD o padrão já é ancorado e `^`/`$` são
caracteres comuns: a libxml2 segue a norma e recusa `<serie>50</serie>`, que a
SEFIN aceita (medido em produção em 25/12/2026). Por isso, ao carregar, as
âncoras são retiradas EM MEMÓRIA dos padrões que começam com `^` e terminam com
`$`. O 1.02 já veio sem âncoras.

Passar aqui não garante aceitação: regra de negócio (E0xxx) e a conferência da
assinatura só existem do lado da SEFIN. Serve para barrar erro de estrutura
sem gastar número de DPS.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from lxml import etree

_XS = "{http://www.w3.org/2001/XMLSchema}"
_PASTA = Path(__file__).resolve().parent / "schemas"
VERSOES_COM_XSD = ("1.02", "1.01")
_RAIZES = {"DPS": "DPS", "pedRegEvento": "pedRegEvento", "NFSe": "NFSe", "evento": "evento"}


class EsquemaIndisponivel(ValueError):
    """Não há XSD empacotado para este documento (leiaute 1.00, raiz desconhecida).
    É diferente de "XML inválido": quem emite no 1.00 de propósito captura esta
    exceção e segue sem a conferência local."""


class _SemAncoras(etree.Resolver):
    """Entrega os arquivos incluídos (`xs:include`/`xs:import`) já sem as âncoras."""

    def __init__(self, pasta: Path):
        super().__init__()
        self._pasta = pasta

    def resolve(self, system_url, public_id, context):
        nome = Path(str(system_url)).name
        arquivo = self._pasta / nome
        if not arquivo.is_file():
            return None
        return self.resolve_string(_sem_ancoras(arquivo.read_bytes()), context, base_url=str(arquivo))


def _sem_ancoras(xsd: bytes) -> bytes:
    arvore = etree.fromstring(xsd)
    for padrao in arvore.iter(f"{_XS}pattern"):
        valor = padrao.get("value") or ""
        if valor.startswith("^") and valor.endswith("$") and not valor.endswith("\\$"):
            padrao.set("value", valor[1:-1])
    return etree.tostring(arvore, xml_declaration=True, encoding="UTF-8")


@lru_cache(maxsize=8)
def _esquema(versao: str, raiz: str) -> etree.XMLSchema:
    if versao not in VERSOES_COM_XSD:
        raise EsquemaIndisponivel(f"Não há XSD empacotado para o leiaute {versao!r} (há para {VERSOES_COM_XSD})")
    if raiz not in _RAIZES:
        raise EsquemaIndisponivel(f"Documento sem XSD conhecido: {raiz!r}")
    pasta = _PASTA / versao
    principal = pasta / f"{_RAIZES[raiz]}_v{versao}.xsd"
    parser = etree.XMLParser()
    parser.resolvers.add(_SemAncoras(pasta))
    doc = etree.fromstring(_sem_ancoras(principal.read_bytes()), parser, base_url=str(principal))
    return etree.XMLSchema(doc)


def validar_xml(xml: bytes) -> list[str]:
    """Confere um XML (DPS, pedRegEvento, NFSe ou evento) contra o XSD da versão
    que ele mesmo declara no atributo `versao`. Devolve a lista de erros; lista
    vazia = estrutura válida. Levanta `EsquemaIndisponivel` quando não há XSD
    para o documento (leiaute 1.00): não conferido não é o mesmo que válido."""
    try:
        doc = etree.fromstring(xml)
    except etree.XMLSyntaxError as exc:
        return [f"XML mal formado: {exc}"]
    raiz = etree.QName(doc).localname
    versao = doc.get("versao") or ""
    esquema = _esquema(versao, raiz)
    if esquema.validate(doc):
        return []
    return [f"linha {e.line}: {e.message}" for e in esquema.error_log]
