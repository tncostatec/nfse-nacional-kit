"""Cliente do ADN — Ambiente de Dados Nacional (distribuição de documentos e
parametrização dos municípios). Só leitura: nada aqui cria nota nem evento.

Mesma autenticação da SEFIN (mTLS com certificado ICP-Brasil). Serve para:

  - buscar TUDO o que existe de um contribuinte: notas emitidas por qualquer
    sistema, notas recebidas e eventos, em ordem de NSU (`distribuicao`);
  - ler os eventos de uma nota (`eventos_da_nfse`) — é aqui que se descobre
    se ela foi cancelada ou substituída;
  - ler a regra de retenção do ISSQN do município (`retencoes`).

Medido em produção em 25/12/2026:
  - o documento chega ao ADN cerca de 1 minuto depois de a SEFIN processar;
  - quem consulta um CNPJ/CPF que não é o do certificado precisa de
    representação ou procuração (sem ela: 400 E2245);
  - contribuinte sem documento a partir do NSU pedido: 404 E2220 — não é falha.
"""
from __future__ import annotations

import base64
import gzip
import json
import re
from dataclasses import dataclass
from datetime import date

import httpx

from nfse_core.client import SefinError, contexto_mtls

ADN_URLS = {
    "producao": "https://adn.nfse.gov.br",
    "homologacao": "https://adn.producaorestrita.nfse.gov.br",
}


@dataclass
class DocumentoAdn:
    nsu: int
    chave_acesso: str
    tipo_documento: str            # "NFSE" ou "EVENTO"
    tipo_evento: str | None        # ex.: "CANCELAMENTO", "CANCELAMENTO_POR_SUBSTITUICAO"
    gerado_em: str | None          # data/hora em que o ADN recebeu o documento
    xml: bytes


def _campo(item: dict, *nomes: str):
    """Leitura tolerante: os nomes de campo do ADN vêm com inicial maiúscula,
    mas a prática da SEFIN é mudar isso entre versões."""
    por_minuscula = {k.lower(): v for k, v in item.items()}
    for nome in nomes:
        if nome.lower() in por_minuscula:
            return por_minuscula[nome.lower()]
    return None


def ler_lote(payload: dict) -> list[DocumentoAdn]:
    """Converte a resposta de `distribuicao` ou `eventos_da_nfse` em documentos,
    em ordem de NSU.

    Lista vazia quer dizer "não há documentos" (E2220). Qualquer outra recusa do
    ADN (sem procuração, limite de consultas, parâmetro errado) levanta
    `SefinError`: tratá-la como lista vazia faria uma nota cancelada parecer ativa.
    """
    lote = _campo(payload, "LoteDFe") or []
    status = int(payload.get("_http_status") or 0)
    if not lote and status >= 400:
        codigos = sorted({
            str(_campo(e, "Codigo") or "").upper()
            for e in (_campo(payload, "Erros") or []) if isinstance(e, dict)
        } - {""})
        if "E2220" not in codigos:
            corpo = {k: v for k, v in payload.items() if k != "_http_status"}
            raise SefinError(
                f"ADN recusou a consulta (HTTP {status}): {', '.join(codigos) or 'sem código de erro'}",
                status, json.dumps(corpo, ensure_ascii=False)[:2000],
            )
    docs: list[DocumentoAdn] = []
    for item in lote:
        bruto = _campo(item, "ArquivoXml") or ""
        docs.append(DocumentoAdn(
            nsu=int(_campo(item, "NSU") or 0),
            chave_acesso=str(_campo(item, "ChaveAcesso") or ""),
            tipo_documento=str(_campo(item, "TipoDocumento") or ""),
            tipo_evento=_campo(item, "TipoEvento"),
            gerado_em=_campo(item, "DataHoraGeracao"),
            xml=gzip.decompress(base64.b64decode(bruto)) if bruto else b"",
        ))
    return sorted(docs, key=lambda d: d.nsu)


class AdnClient:
    """Uma instância por operação (ou use `async with`). Feche com `close()`."""

    def __init__(self, environment: str, pfx_base64: str, cert_password: str | None):
        if environment not in ADN_URLS:
            raise ValueError(f"Ambiente NFS-e inválido: {environment!r}")
        self.environment = environment
        self._client = httpx.AsyncClient(
            base_url=ADN_URLS[environment],
            verify=contexto_mtls(pfx_base64, cert_password),
            timeout=60.0,
        )

    async def __aenter__(self) -> "AdnClient":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def distribuicao(self, nsu: int = 0, *, cnpj: str | None = None, cpf: str | None = None,
                           lote: bool = True) -> dict:
        """GET /contribuintes/DFe/{NSU} — documentos do contribuinte a partir do
        NSU (o próprio NSU não vem; 0 traz o histórico inteiro, em páginas).

        Informe `cnpj` OU `cpf` do contribuinte consultado: sem nenhum dos dois o
        ADN responde 400 sem mensagem, e CPF no parâmetro de CNPJ dá E2243.
        Leia com `ler_lote`; guarde o maior NSU para a próxima chamada.
        """
        if bool(cnpj) == bool(cpf):
            raise ValueError("Informe o CNPJ ou o CPF do contribuinte consultado (um dos dois)")
        doc = re.sub(r"[^0-9A-Za-z]", "", cnpj or cpf or "").upper()
        params = {"cnpjConsulta" if cnpj else "cpfConsulta": doc, "lote": "true" if lote else "false"}
        return await self._get(f"/contribuintes/DFe/{int(nsu)}", params=params)

    async def eventos_da_nfse(self, chave_acesso: str) -> dict:
        """GET /contribuintes/NFSe/{chave}/Eventos — a nota e os eventos dela."""
        return await self._get(f"/contribuintes/NFSe/{chave_acesso}/Eventos")

    async def retencoes(self, c_mun: str, competencia: date) -> dict:
        """GET /parametrizacao/{cMun}/{AAAA-MM-DD}/retencoes — regras de retenção
        do ISSQN do município na competência. É o que decide o `tpRetISSQN` da
        DPS: se o serviço (e o tipo de tomador) estiver numa regra vigente,
        "não retido" é recusado com E0657. Sem a data na rota: 400."""
        municipio = re.sub(r"\D", "", c_mun)
        return await self._get(f"/parametrizacao/{municipio}/{competencia.isoformat()}/retencoes")

    async def _get(self, caminho: str, **kwargs) -> dict:
        try:
            resp = await self._client.get(caminho, **kwargs)
        except httpx.HTTPError as exc:
            raise SefinError(f"falha de rede com o ADN ({type(exc).__name__}): {exc}")
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        if resp.status_code >= 500:
            raise SefinError(f"ADN indisponível (HTTP {resp.status_code})", resp.status_code, resp.text[:2000])
        if not isinstance(payload, dict):
            raise SefinError(f"Resposta não-JSON do ADN (HTTP {resp.status_code})", resp.status_code, resp.text[:2000])
        payload["_http_status"] = resp.status_code
        return payload
