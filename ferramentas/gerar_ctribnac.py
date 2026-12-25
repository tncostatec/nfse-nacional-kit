"""Gera `nfse_core/dados/ctribnac_nacional.json` a partir do Anexo I oficial da NFS-e.

FONTE OFICIAL: gov.br/nfse -> Documentação técnica -> "ANEXO I - Leiaute DPS NFS-e"
(planilha SEFIN_ADN-DPS_NFSe), aba `MUN.INCID_INFO.SERV...` (o nome muda entre versões):
  coluna A = código de tributação nacional (cTribNac) — a planilha grava como NÚMERO
             (10101 = "010101") ou, em algumas linhas, como texto; normalizamos para 6 dígitos;
  coluna B = descrição do desdobro nacional da lista de serviços da LC 116/2003.
Linhas sem código (cabeçalho, notas) são puladas. NADA é inventado nem completado fora da planilha.

COMO ATUALIZAR quando sair um Anexo I novo:
  1. Baixe o .xlsx novo em gov.br/nfse.
  2. Rode, a partir da raiz do repositório:
       python -X utf8 ferramentas/gerar_ctribnac.py --fonte CAMINHO/anexo-i-vX.YY.xlsx --versao vX.YY
  3. Confira o diff do JSON (códigos removidos e novos) antes do commit.

Requer `openpyxl` (só para esta ferramenta; não é dependência do kit). Com `--verificar`,
não grava: sai com código 1 se o JSON versionado divergir da planilha.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

SAIDA = Path(__file__).resolve().parents[1] / "nfse_core" / "dados" / "ctribnac_nacional.json"
# A aba mudou de nome entre versões: "MUN.INCID_INFO.SERV." (v1.01) e
# "MUN.INCID_INFO.SERV_ISSQN" (v1.02). As colunas A e B são as mesmas.
ABA = "MUN.INCID_INFO.SERV"


def _codigo(valor) -> str | None:
    """Número (10101) ou texto ('130201') -> 6 dígitos; qualquer outra coisa -> None."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        if isinstance(valor, float) and not valor.is_integer():
            return None
        texto = str(int(valor))
    elif isinstance(valor, str):
        texto = valor.strip()
    else:
        return None
    if not texto.isdigit() or len(texto) > 6:
        return None
    return texto.zfill(6)


def ler_codigos(caminho: Path) -> list[dict]:
    from openpyxl import load_workbook

    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        aba = next(n for n in wb.sheetnames if n.strip().startswith(ABA))
    except StopIteration:
        raise SystemExit(f"Aba {ABA!r} não encontrada em {caminho.name} (abas: {wb.sheetnames})")
    codigos: dict[str, str] = {}
    for linha in wb[aba].iter_rows(values_only=True):
        codigo = _codigo(linha[0] if linha else None)
        descricao = re.sub(r"\s+", " ", str(linha[1] or "")).strip() if len(linha) > 1 else ""
        if codigo is None or not descricao:
            continue
        if codigo in codigos and codigos[codigo] != descricao:
            raise SystemExit(f"Código {codigo} duplicado com descrições diferentes na planilha")
        codigos[codigo] = descricao
    return [{"codigo": c, "descricao": codigos[c]} for c in sorted(codigos)]


def montar(fonte: Path, versao: str, gerado_em: str) -> dict:
    itens = ler_codigos(fonte)
    if not itens:
        raise SystemExit("Nenhum código lido — layout da planilha mudou? Confira a aba e as colunas.")
    return {
        "meta": {
            "arquivo_fonte": fonte.name,
            "aba": ABA,
            "versao_anexo_i": versao,
            "gerado_em": gerado_em,
            "total": len(itens),
            "gerado_por": "ferramentas/gerar_ctribnac.py",
        },
        "codigos": itens,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fonte", type=Path, required=True, help="planilha oficial do Anexo I (.xlsx)")
    ap.add_argument("--versao", default="v1.02", help='versão do Anexo I (ex.: "v1.02")')
    ap.add_argument("--saida", type=Path, default=SAIDA)
    ap.add_argument("--verificar", action="store_true", help="não grava: falha se o JSON divergir da planilha")
    args = ap.parse_args()

    if args.verificar:
        atual = json.loads(args.saida.read_text(encoding="utf-8"))
        novo = montar(args.fonte, atual["meta"]["versao_anexo_i"], atual["meta"]["gerado_em"])
        if novo["codigos"] != atual["codigos"]:
            print("DIVERGE: o JSON versionado não bate com a planilha.", file=sys.stderr)
            return 1
        print(f"OK: {len(novo['codigos'])} códigos, JSON igual à planilha.")
        return 0

    dados = montar(args.fonte, args.versao, date.today().isoformat())
    args.saida.write_text(json.dumps(dados, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{dados['meta']['total']} códigos gravados em {args.saida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
