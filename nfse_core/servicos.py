"""Lista OFICIAL de códigos de tributação nacional (cTribNac) da NFS-e.

Fonte: Anexo I do leiaute da DPS (gov.br/nfse), aba `MUN.INCID_INFO.SERV_ISSQN`, convertida em
`dados/ctribnac_nacional.json` por `ferramentas/gerar_ctribnac.py` (como regenerar: docstring
do script). Este módulo só LÊ o JSON — nunca acrescenta, completa nem "corrige" código: o que
não está na planilha oficial não é cTribNac válido.

Serve para o campo de busca de serviço do sistema hospedeiro e para validar o código antes
de montar a DPS. Estar na lista NÃO diz nada sobre alíquota, retenção ou IBS/CBS: isso é
parametrização do município e classificação de quem emite.
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).parent / "dados" / "ctribnac_nacional.json"
LIMITE_PADRAO = 30


def _normalizar(texto: str) -> str:
    """Minúsculas e sem acento — a busca ignora caixa e acentuação."""
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return sem_acento.lower()


@lru_cache(maxsize=1)
def carregar() -> dict:
    """JSON da lista oficial, lido uma vez por processo: `{meta, codigos: [{codigo, descricao, _busca}]}`."""
    bruto = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    codigos = [{**c, "_busca": _normalizar(c["descricao"])} for c in bruto["codigos"]]
    return {"meta": bruto["meta"], "codigos": codigos, "por_codigo": {c["codigo"]: c for c in codigos}}


def meta() -> dict:
    return dict(carregar()["meta"])


def descricao(codigo: str | None) -> str | None:
    """Descrição oficial do código (aceita com ou sem pontos/zero à esquerda), ou None."""
    item = carregar()["por_codigo"].get(_codigo_6(codigo) or "")
    return item["descricao"] if item else None


def _codigo_6(valor: str | None) -> str | None:
    d = re.sub(r"\D", "", valor or "")
    return d if len(d) == 6 else None


def buscar(busca: str | None, limite: int = LIMITE_PADRAO) -> list[dict]:
    """Busca por código ou por palavras da descrição, limitada a `limite` itens.

    - Só dígitos e pontuação ("0106", "01.06.01", "010601"): códigos que COMEÇAM com esses
      dígitos; com 5 dígitos, aceita também o zero omitido ("10601" = "010601", como a planilha grava).
    - Qualquer letra: cada palavra precisa aparecer na descrição (sem acento, sem caixa).
    - Vazio: os primeiros `limite` da lista, em ordem de código.
    """
    itens = carregar()["codigos"]
    texto = (busca or "").strip()
    if texto and not re.search(r"[^\d.\-\s/]", texto):
        digitos = re.sub(r"\D", "", texto)
        achados = [c for c in itens if c["codigo"].startswith(digitos) or (len(digitos) == 5 and c["codigo"] == digitos.zfill(6))]
    elif texto:
        palavras = _normalizar(texto).split()
        achados = [c for c in itens if all(p in c["_busca"] for p in palavras)]
    else:
        achados = itens
    return [{"codigo": c["codigo"], "descricao": c["descricao"]} for c in achados[: max(1, limite)]]


def validar(valor: str | None) -> str | None:
    """Devolve o cTribNac normalizado (6 dígitos) ou None se vazio; recusa o que não é da lista oficial."""
    d = re.sub(r"\D", "", valor or "")
    if not d:
        return None
    if len(d) != 6:
        raise ValueError("Código de tributação nacional deve ter 6 dígitos (ex.: 010601)")
    if d not in carregar()["por_codigo"]:
        raise ValueError(
            f"Código de tributação nacional {d} não existe na lista oficial da NFS-e "
            f"(Anexo I {meta()['versao_anexo_i']}). Busque pelo código ou pela descrição do serviço."
        )
    return d
