"""Leitura tolerante das respostas da SEFIN Nacional.

Os nomes das chaves do JSON **variam entre versões do manual** e entre
endpoints — `chaveAcesso` / `chave_acesso` / `idNfse`, `nfseXmlGZipB64` /
`nfseXmlGzipB64` / `xmlGZipB64`, `erros` / `Erros` / `erro` / `alertas`.
Ler direto por uma chave fixa funciona hoje e quebra na próxima atualização
do ambiente.

Este módulo concentra essa tolerância num lugar só, para o seu código lidar
com um objeto estável (`RespostaEmissao`) em vez de com o dicionário cru.
"""
from __future__ import annotations

import gzip
import base64
import json
import re
from dataclasses import dataclass, field

from nfse_core.error_catalog import translate_erros


def _primeiro(dados: dict, *chaves: str):
    """Primeiro valor não-vazio entre as chaves candidatas, sem diferenciar
    maiúsculas de minúsculas (o ADN já responde `ChaveAcesso`, `Erros`)."""
    por_minuscula = {str(k).lower(): v for k, v in dados.items()}
    for chave in chaves:
        valor = por_minuscula.get(chave.lower())
        if valor:
            return valor
    return None


def _chave_limpa(valor) -> str | None:
    """Chave de acesso como texto de 50 posições. Tira o prefixo `NFS` do Id."""
    texto = re.sub(r"[^0-9A-Za-z]", "", str(valor or "")).upper()
    if len(texto) == 53 and texto.startswith("NFS"):
        texto = texto[3:]
    return texto or None


def chave_da_nfse(xml_nfse: bytes) -> str | None:
    """Chave de acesso lida do próprio documento: `infNFSe Id="NFS" + chave`."""
    achado = re.search(rb'<infNFSe\b[^>]*\bId="NFS([0-9A-Za-z]{50})"', xml_nfse)
    return achado.group(1).decode() if achado else None


def _descompactar(b64_gzip: str) -> bytes:
    return gzip.decompress(base64.b64decode(b64_gzip))


def numero_da_nfse(xml_nfse: bytes) -> str | None:
    """Número da nota: o `<nNFSe>` do XML autorizado.

    O JSON da SEFIN não traz o número. E NÃO é o `<nDFSe>`: esse é o sequencial
    nacional do documento (na NFS-e nº 22 real de 25/12/2026 o `nDFSe` era
    3068996). Também não se extrai da chave por posição: a chave é texto e pode
    ter letras (CNPJ alfanumérico).
    """
    achado = re.search(rb"<nNFSe>(\d+)</nNFSe>", xml_nfse)
    return achado.group(1).decode() if achado else None


@dataclass
class RespostaEmissao:
    """O resultado de uma emissão, já interpretado. Três desfechos:

    - `autorizada`: há chave de acesso e o status HTTP é de sucesso;
    - `incerta`: a SEFIN respondeu 2xx mas a chave não foi reconhecida. NÃO é
      rejeição: trate como o `SefinError` (deixe "a conferir" e pergunte com
      `existe_dps()` antes de gastar outro número);
    - nenhuma das duas: rejeitada, com o motivo em `erros`.
    """
    autorizada: bool
    http_status: int
    incerta: bool = False
    chave_acesso: str | None = None
    numero_nfse: str | None = None       # <nNFSe> do XML autorizado (o número da nota)
    xml_nfse: bytes | None = None        # o DOCUMENTO FISCAL — guarde este
    erros: list[dict] = field(default_factory=list)   # já traduzidos
    bruta: dict = field(default_factory=dict)         # a resposta original, intacta

    @property
    def resumo_erros(self) -> str:
        """Uma linha para log ou mensagem de erro."""
        if not self.erros:
            return ""
        return " | ".join(f"[{e['codigo']}] {e['titulo']}" for e in self.erros)

    def erros_json(self) -> str | None:
        """Pronto para gravar numa coluna de texto."""
        return json.dumps(self.erros, ensure_ascii=False) if self.erros else None


def ler_resposta_emissao(resposta: dict) -> RespostaEmissao:
    """Interpreta o retorno de `SefinClient.emitir_dps`."""
    http_status = int(resposta.get("_http_status") or 0)
    chave = _chave_limpa(_primeiro(resposta, "chaveAcesso", "chaveAcessoNfse", "chave_acesso", "idNfse"))
    xml_b64 = _primeiro(resposta, "nfseXmlGZipB64", "nfseXmlGzipB64", "xmlGZipB64")
    erros_crus = _primeiro(resposta, "erros", "erro", "alertas") or []

    xml_nfse = None
    numero = _primeiro(resposta, "nNFSe", "numero")
    if xml_b64:
        try:
            xml_nfse = _descompactar(xml_b64)
            if not numero:
                numero = numero_da_nfse(xml_nfse)
        except Exception:
            xml_nfse = None   # resposta corrompida não deve derrubar a leitura

    # Chave ausente ou fora do tamanho no JSON: a do documento é a que vale
    if xml_nfse and (not chave or len(chave) != 50):
        chave = chave_da_nfse(xml_nfse) or chave

    autorizada = bool(chave) and http_status < 400
    return RespostaEmissao(
        autorizada=autorizada,
        http_status=http_status,
        incerta=200 <= http_status < 300 and not chave,
        chave_acesso=chave,
        numero_nfse=str(numero)[:20] if numero else None,
        xml_nfse=xml_nfse,
        erros=translate_erros(erros_crus),
        bruta=resposta,
    )


@dataclass
class RespostaEvento:
    """Resultado de um cancelamento (ou outro evento).

    `registrado` exige a prova: status de sucesso E o XML do evento na resposta.
    `incerta` = 2xx sem o XML do evento: não marque a nota como cancelada nem
    como recusada; leia os eventos dela (repetir o pedido de um evento já
    registrado devolve E0840).
    """
    registrado: bool
    http_status: int
    incerta: bool = False
    xml_evento: bytes | None = None
    erros: list[dict] = field(default_factory=list)
    bruta: dict = field(default_factory=dict)

    @property
    def resumo_erros(self) -> str:
        return " | ".join(f"[{e['codigo']}] {e['titulo']}" for e in self.erros)


def ler_resposta_evento(resposta: dict) -> RespostaEvento:
    """Interpreta o retorno de `SefinClient.registrar_evento`.

    ⚠️ A chave do XML na RESPOSTA (`eventoXmlGZipB64`) é diferente da chave do
    REQUEST (`pedidoRegistroEventoXmlGZipB64`) — ver docs/ARMADILHAS.md item 7.
    """
    http_status = int(resposta.get("_http_status") or 0)
    # Alerta não decide nada: vai para a lista só quando não há erro
    erros_crus = _primeiro(resposta, "erros", "erro") or _primeiro(resposta, "alertas") or []
    xml_b64 = _primeiro(resposta, "eventoXmlGZipB64", "eventoXmlGzipB64", "xmlGZipB64")

    xml_evento = None
    if xml_b64:
        try:
            xml_evento = _descompactar(xml_b64)
        except Exception:
            xml_evento = None

    sucesso = 200 <= http_status < 300
    return RespostaEvento(
        registrado=sucesso and xml_evento is not None,
        http_status=http_status,
        incerta=sucesso and xml_evento is None,
        xml_evento=xml_evento,
        erros=translate_erros(erros_crus),
        bruta=resposta,
    )


def erros_de_falha(excecao) -> list[dict]:
    """Extrai a lista de erros do corpo bruto de um `SefinError`.

    Erro de infraestrutura/gateway às vezes traz JSON com a causa real no corpo,
    mesmo tendo estourado como falha de transporte. Sem isto, a mensagem que
    chega ao operador é só "falha de rede".
    """
    corpo = getattr(excecao, "body", None)
    if not corpo:
        return []
    try:
        dados = json.loads(corpo)
    except (ValueError, TypeError):
        return []
    if not isinstance(dados, dict):
        return []
    return translate_erros(_primeiro(dados, "erros", "erro") or [])
