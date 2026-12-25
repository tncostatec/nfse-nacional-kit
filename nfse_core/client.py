"""Cliente REST da SEFIN Nacional (Sistema Nacional NFS-e).

Autenticação: mTLS com certificado ICP-Brasil (A1). Pode ser o do próprio
prestador, o do representante legal ou o de um procurador com autorização
ativa: a SEFIN confere a representação (regra E0718).
Payload: XML assinado → GZip → Base64 → JSON.

Há DOIS serviços de produção em paralelo (dezembro de 2026):

  api="v2"  https://sefin.nfse.gov.br/v2             só DPS no leiaute 1.02
  api="v1"  https://sefin.nfse.gov.br/SefinNacional  DPS 1.00 e 1.01

O padrão do kit é o "v2". O "v1" não tem data oficial de desligamento.
Diferenças medidas em 25/12/2026:
  - no v2 o identificador da DPS vai na rota com 42 NÚMEROS, sem o prefixo
    "DPS" (com o prefixo: 400 E2400); no v1 vai com o prefixo;
  - no v2 o erro volta como objeto (`erro: {codigo, descricao}`), não como
    lista. `resposta.py` lê os dois formatos;
  - o v2 enxerga as notas emitidas pelo v1.
Na produção restrita (homologação) só existe o caminho `/SefinNacional`, e ele
já se comporta como o serviço novo (identificador com 42 números).
"""
from __future__ import annotations

import base64
import gzip
import re
import secrets
import ssl
import tempfile
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization

from nfse_core.signer import load_pfx

BASE_URLS = {
    # SEM o prefixo /API: é o caminho dos integradores em produção (o /API/ da
    # página de docs roteia para um gateway com validador DIVERGENTE — E0714
    # em assinatura correta foi reproduzido lá)
    ("producao", "v2"): "https://sefin.nfse.gov.br/v2",
    ("producao", "v1"): "https://sefin.nfse.gov.br/SefinNacional",
    ("homologacao", "v2"): "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
    ("homologacao", "v1"): "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
}
# Leiautes de DPS que cada serviço de PRODUÇÃO aceita
_VERSOES_DA_API = {"v2": ("1.02",), "v1": ("1.00", "1.01")}


class SefinError(RuntimeError):
    """Falha de transporte, erro 5xx ou resposta ilegível.

    Significa que NÃO SE SABE se a SEFIN processou o pedido. Depois de um
    `SefinError` numa emissão, nunca reenvie às cegas nem gaste outro número:
    pergunte primeiro com `existe_dps()`.
    """

    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def contexto_mtls(pfx_base64: str, cert_password: str | None) -> ssl.SSLContext:
    """Contexto TLS com o certificado do cliente carregado.

    A biblioteca `ssl` só carrega certificado de ARQUIVO. Para a chave privada
    não ficar em claro no disco, ela é gravada cifrada com uma senha aleatória
    que só existe em memória, e os dois arquivos são apagados assim que o
    contexto os carrega — antes de qualquer requisição.
    """
    key, cert, chain = load_pfx(pfx_base64, cert_password)
    segredo = secrets.token_urlsafe(32).encode()
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(segredo),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM) + b"".join(
        c.public_bytes(serialization.Encoding.PEM) for c in chain
    )
    ctx = httpx.create_ssl_context()
    with tempfile.TemporaryDirectory(prefix="nfse-") as pasta:
        cert_arq, key_arq = Path(pasta) / "c.pem", Path(pasta) / "k.pem"
        cert_arq.write_bytes(cert_pem)
        key_arq.write_bytes(key_pem)
        ctx.load_cert_chain(str(cert_arq), str(key_arq), password=segredo)
    return ctx


class SefinClient:
    """Uma instância por operação (ou use `async with`). Feche com `close()`."""

    def __init__(self, environment: str, pfx_base64: str, cert_password: str | None, api: str = "v2"):
        if (environment, api) not in BASE_URLS:
            raise ValueError(f"Ambiente/serviço NFS-e inválido: {environment!r}/{api!r}")
        self.environment = environment
        self.api = api
        self.base_url = BASE_URLS[(environment, api)]
        # Identificador da DPS na rota com 42 números (serviço novo) ou com o prefixo "DPS"
        self._id_sem_prefixo = api == "v2" or environment == "homologacao"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            verify=contexto_mtls(pfx_base64, cert_password),
            timeout=60.0,
            headers={"Content-Type": "application/json"},
        )

    async def __aenter__(self) -> "SefinClient":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _pack(xml_bytes: bytes) -> str:
        return base64.b64encode(gzip.compress(xml_bytes)).decode()

    @staticmethod
    def unpack(b64_gzip: str) -> bytes:
        return gzip.decompress(base64.b64decode(b64_gzip))

    def _rota_dps(self, dps_id: str) -> str:
        numeros = dps_id.removeprefix("DPS")
        return "/dps/" + (numeros if self._id_sem_prefixo else "DPS" + numeros)

    def _conferir_versao(self, xml: bytes) -> None:
        """Em produção, DPS no leiaute errado para o serviço é recusada aqui,
        com mensagem clara, em vez de gastar uma ida à SEFIN."""
        if self.environment != "producao":
            return
        achado = re.search(rb'<DPS\b[^>]*\bversao="([^"]+)"', xml[:600])
        versao = achado.group(1).decode() if achado else ""
        if versao not in _VERSOES_DA_API[self.api]:
            raise ValueError(
                f"DPS no leiaute {versao or '?'} não é aceita pelo serviço {self.api!r} "
                f"(aceita {_VERSOES_DA_API[self.api]}). Use SefinClient(..., api=...) compatível."
            )

    async def emitir_dps(self, dps_xml_assinado: bytes) -> dict:
        """POST /nfse — emissão síncrona. Retorna o JSON da SEFIN.

        Sucesso traz a chave de acesso e o XML da NFS-e (GZip+B64); rejeição
        traz o(s) erro(s) de validação. Leia com `ler_resposta_emissao`.
        Reenviar a MESMA DPS já autorizada devolve 400 E0014.
        """
        self._conferir_versao(dps_xml_assinado)
        resp = await self._request("POST", "/nfse", json={"dpsXmlGZipB64": self._pack(dps_xml_assinado)})
        return self._handle(resp)

    async def consultar_nfse(self, chave_acesso: str) -> dict:
        resp = await self._request("GET", f"/nfse/{chave_acesso}")
        return self._handle(resp)

    async def registrar_evento(self, chave_acesso: str, evento_xml_assinado: bytes) -> dict:
        """POST /nfse/{chave}/eventos — registra um evento (ex.: cancelamento).
        A chave do JSON no pedido é "pedidoRegistroEventoXmlGZipB64"; a resposta
        usa "eventoXmlGZipB64" (nomes diferentes!)."""
        resp = await self._request(
            "POST", f"/nfse/{chave_acesso}/eventos",
            json={"pedidoRegistroEventoXmlGZipB64": self._pack(evento_xml_assinado)},
        )
        return self._handle(resp)

    async def consultar_evento(self, chave_acesso: str, tipo_evento: str, sequencial: int = 1) -> dict:
        """GET /nfse/{chave}/eventos/{tipo}/{sequencial}. Sem tipo e sequencial a
        rota responde 405. Evento gerado pela própria SEFIN (ex.: 105102, da
        substituição) pode demorar a aparecer aqui; no ADN ele aparece antes."""
        resp = await self._request("GET", f"/nfse/{chave_acesso}/eventos/{tipo_evento}/{sequencial}")
        return self._handle(resp)

    async def existe_dps(self, dps_id: str) -> bool:
        """HEAD /dps/{id} — a DPS já virou NFS-e? Atende qualquer certificado
        válido. É a pergunta a fazer depois de um `SefinError` na emissão."""
        resp = await self._request("HEAD", self._rota_dps(dps_id))
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
        raise SefinError(f"Resposta inesperada do HEAD /dps (HTTP {resp.status_code})", resp.status_code)

    async def consultar_dps(self, dps_id: str) -> dict:
        """GET /dps/{id} — devolve a chave de acesso da NFS-e gerada pela DPS.

        ⚠️ Por sigilo fiscal a chave só é informada quando o certificado da
        conexão é do prestador, do tomador ou do intermediário da nota. Para
        qualquer outro (inclusive representante legal e procurador) a resposta
        é 404 E2404 "não foi gerada", MESMO COM A NOTA EXISTINDO (medido em
        25/12/2026). Não use o 404 daqui como prova de que a nota não existe:
        para isso há `existe_dps()`. Quem representa busca a chave no ADN.
        """
        resp = await self._request("GET", self._rota_dps(dps_id))
        return self._handle(resp)

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Traduz falha de transporte (timeout, TLS, DNS) em SefinError."""
        try:
            return await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise SefinError(f"falha de rede com a SEFIN ({type(exc).__name__}): {exc}")

    @staticmethod
    def _handle(resp: httpx.Response) -> dict:
        try:
            payload = resp.json()
        except ValueError:
            # JSON inválido e também corpo que não é UTF-8 (página de erro do
            # gateway em ISO-8859-1): os dois precisam virar SefinError.
            payload = None
        if resp.status_code >= 500:
            raise SefinError(
                f"SEFIN indisponível (HTTP {resp.status_code})", resp.status_code, resp.text[:2000]
            )
        if not isinstance(payload, dict):
            raise SefinError(
                f"Resposta não-JSON da SEFIN (HTTP {resp.status_code})", resp.status_code, resp.text[:2000]
            )
        payload["_http_status"] = resp.status_code
        return payload
