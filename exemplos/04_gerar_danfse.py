"""Gera o DANFSe (PDF) a partir do XML de uma NFS-e.

    pip install "nfse-nacional-kit[danfse]"          # ou: pip install reportlab
    python exemplos/04_gerar_danfse.py nota.xml                 # grava nota.pdf
    python exemplos/04_gerar_danfse.py nota.xml --cancelada     # marca d'água
    python exemplos/04_gerar_danfse.py nota.xml --substituida
    python exemplos/04_gerar_danfse.py                # sem XML: nota fictícia

Sem argumento, monta uma NFS-e FICTÍCIA (substituta, optante do Simples),
confere o que o gerador leu dela e grava `danfse_exemplo.pdf` para você abrir.
Não usa rede nem certificado.

O DANFSe só imprime o que está no XML (NT 008 do CGNFS-e): guarde o XML
autorizado, o PDF é regerado a qualquer momento. O cancelamento e a
substituição não mudam o XML da nota — por isso a marca d'água é um parâmetro.
"""
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nfse_core import DpsData, Endereco, Substituicao, build_dps_xml  # noqa: E402

try:
    from nfse_danfse import gerar_danfse  # noqa: E402
    from nfse_danfse.danfse import _Dados  # noqa: E402
except ModuleNotFoundError as exc:   # reportlab é opcional no kit
    sys.exit(f"Falta a dependência do DANFSe ({exc.name}). Instale com: pip install reportlab")

BRT = timezone(timedelta(hours=-3))
CHAVE = "15014022200000000000191000000000001326120000000015"        # fictícia
SUBSTITUIDA = "15014022200000000000191000000000001226120000000019"  # fictícia


def nfse_ficticia() -> bytes:
    """NFS-e como a SEFIN devolve: o grupo `infNFSe` em volta da DPS enviada.
    Todos os dados são inventados (CNPJ 00.000.000/0001-91, CPF de exemplo)."""
    dps = build_dps_xml(DpsData(
        tp_amb=1,
        dh_emi=datetime(2026, 12, 10, 9, 30, tzinfo=BRT),
        serie="1",
        numero=13,
        competencia=date(2026, 12, 1),
        prest_cnpj="00000000000191",
        prest_im="123456",
        c_loc_emi="1501402",          # Belém/PA
        op_simp_nac=3,
        reg_ap_trib_sn=1,
        toma_cpf_cnpj="11144477735",
        toma_nome="Maria da Silva",
        toma_email="maria@exemplo.com.br",
        toma_end=Endereco(c_mun="1501402", cep="66000000", x_lgr="Rua das Flores", nro="100", x_bairro="Centro"),
        subst=Substituicao(ch_substda=SUBSTITUIDA, c_motivo="99", x_motivo="Correcao da descricao do servico"),
        c_trib_nac="080101",
        x_desc_serv="Mensalidade escolar - turma 5o ano - competencia 12/2026",
        v_serv=Decimal("850.00"),
    ))
    dps = dps.split(b"?>", 1)[1] if dps.lstrip().startswith(b"<?xml") else dps
    ns = "http://www.sped.fazenda.gov.br/nfse"
    return (
        f'<NFSe versao="1.02" xmlns="{ns}"><infNFSe Id="NFS{CHAVE}">'
        "<xLocEmi>Belém</xLocEmi><xLocPrestacao>Belém</xLocPrestacao><nNFSe>13</nNFSe>"
        "<cLocIncid>1501402</cLocIncid><xLocIncid>Belém</xLocIncid>"
        "<xTribNac>Ensino regular pré-escolar, fundamental e médio.</xTribNac>"
        "<verAplic>EXEMPLO_1.0</verAplic><ambGer>2</ambGer><tpEmis>1</tpEmis><procEmi>1</procEmi>"
        "<cStat>101</cStat><dhProc>2026-12-10T09:31:05-03:00</dhProc><nDFSe>13</nDFSe>"
        "<emit><CNPJ>00000000000191</CNPJ><IM>123456</IM><xNome>ESCOLA EXEMPLO LTDA</xNome>"
        "<enderNac><xLgr>Avenida Principal</xLgr><nro>1000</nro><xBairro>Centro</xBairro>"
        "<cMun>1501402</cMun><UF>PA</UF><CEP>66000000</CEP></enderNac>"
        "<fone>9130000000</fone><email>contato@exemplo.com.br</email></emit>"
        "<valores><vLiq>850.00</vLiq></valores>"
    ).encode() + dps + b"</infNFSe></NFSe>"


def autoteste() -> None:
    xml = nfse_ficticia()

    print("1. Lendo a NFS-e fictícia...")
    d = _Dados(xml)
    assert d.chave == CHAVE, "chave de acesso não foi lida do Id da NFS-e"
    assert d.situacao == "NFS-e de Substituição Gerada", d.situacao
    assert d.finalidade == "NFS-e regular", d.finalidade          # leiaute 1.02: finNFSe em infDPS
    assert d.dest_proprio_tomador, "indDest=0 do leiaute 1.02 não foi lido"
    assert d.tomador and d.tomador["municipio"] == "Belém / PA", d.tomador
    assert d.liq_mais_ibscbs == "R$ 850,00", d.liq_mais_ibscbs    # sem IBSCBS: reflete o vLiq
    texto, totais = d.informacoes
    assert texto == f"NFS-e Subst.: {SUBSTITUIDA}", texto
    assert totais.startswith("Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012"), totais
    print("   [ok] chave, situação, finalidade, destinatário, valor líquido e nota substituída")

    print("2. Gerando os PDF...")
    for nome, opcoes in (("normal", {}), ("cancelada", {"cancelada": True}), ("substituída", {"substituida": True})):
        pdf = gerar_danfse(xml, **opcoes)
        assert pdf.startswith(b"%PDF") and len(pdf) > 20_000, f"PDF {nome} não foi gerado"
    pdf = gerar_danfse(xml)
    print("   [ok] normal, com marca d'água CANCELADA e com SUBSTITUÍDA")

    print("3. Prévia a partir da DPS (antes de transmitir)...")
    dps = xml[xml.index(b"<DPS"):xml.index(b"</DPS>") + len(b"</DPS>")]
    previa = gerar_danfse(dps, previa=True, cadastro_prestador={"nome": "ESCOLA EXEMPLO LTDA", "cep": "66000000"})
    assert previa.startswith(b"%PDF")
    print("   [ok] DPS vira prévia 'SEM VALIDADE JURÍDICA'")

    print("4. Recusa o que não é NFS-e...")
    for ruim in (b"<outro/>", b"isto nao e xml"):
        try:
            gerar_danfse(ruim)
        except ValueError:
            continue
        raise AssertionError("XML que não é NFS-e deveria ser recusado")
    print("   [ok] ValueError para XML de outro documento ou malformado")

    print("5. Casos que já deram defeito...")
    # CSLL retida fica em tribFed, fora de piscofins; com tpRetPisCofins=1 a NT manda somar as três
    federal = (
        b"<tribFed><piscofins><CST>01</CST><vPis>1.65</vPis><vCofins>7.60</vCofins>"
        b"<tpRetPisCofins>1</tpRetPisCofins></piscofins><vRetCSLL>10.00</vRetCSLL></tribFed>"
    )
    com_retencao = re.sub(rb"<tribFed>.*?</tribFed>", federal, xml, flags=re.S)
    assert com_retencao != xml
    d = _Dados(com_retencao)
    assert (d.csll_ret, d.pis, d.cofins) == ("R$ 19,25", "R$ 0,00", "R$ 0,00"), (d.csll_ret, d.pis, d.cofins)
    # emitente que não é o prestador (tpEmit=2): o bloco do prestador não leva os dados do `emit`
    de_fora = re.sub(
        rb"<prest>.*?<regTrib>", b"<prest><NIF>X1</NIF><xNome>FORNECEDOR DE FORA</xNome><regTrib>",
        xml.replace(b"<tpEmit>1</tpEmit>", b"<tpEmit>2</tpEmit>"), flags=re.S,
    )
    d = _Dados(de_fora)
    assert (d.prestador["doc"], d.prestador["nome"], d.prestador["fone"]) == ("X1", "FORNECEDOR DE FORA", None), d.prestador
    # valor com comentário no meio não pode ser lido pela metade, e DOCTYPE é recusado
    com_comentario = xml.replace(b"<vServ>850.00</vServ>", b"<vServ>8<!---->50.00</vServ>")
    assert com_comentario != xml and _Dados(com_comentario).v_serv == "R$ 850,00"
    try:
        gerar_danfse(b"<!DOCTYPE NFSe [<!ENTITY a '9'>]>" + xml)
    except ValueError:
        pass
    else:
        raise AssertionError("XML com DOCTYPE deveria ser recusado")
    # número fora do leiaute (expoente gigante) não derruba nem trava a geração
    assert gerar_danfse(xml.replace(b"<vServ>850.00</vServ>", b"<vServ>1E+1000000</vServ>")).startswith(b"%PDF")
    print("   [ok] CSLL retida, emitente diferente do prestador, comentário no valor, DOCTYPE, número fora do leiaute")

    saida = Path("danfse_exemplo.pdf")
    saida.write_bytes(pdf)
    print(f"\nPronto. Abra {saida} para ver o DANFSe da nota fictícia.")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        autoteste()
        return
    origem = Path(args[0])
    pdf = gerar_danfse(
        origem.read_bytes(),
        cancelada="--cancelada" in sys.argv,
        substituida="--substituida" in sys.argv,
    )
    saida = origem.with_suffix(".pdf")
    saida.write_bytes(pdf)
    print(f"DANFSe gravado em {saida} ({len(pdf)} bytes)")


if __name__ == "__main__":
    main()
