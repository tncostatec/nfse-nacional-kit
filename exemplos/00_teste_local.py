"""Prova que o kit funciona ANTES de você ter certificado ou credencial.

    python exemplos/00_teste_local.py

Gera um certificado autoassinado na memória, monta uma DPS, assina e confere a
assinatura. Depois confere a DPS e o pedido de cancelamento contra o esquema
oficial (XSD) nos leiautes suportados e exercita as recusas locais. Não envia
nada para a SEFIN e não precisa de internet — serve para validar que o ambiente
Python está correto (lxml, cryptography) e para você ver o XML que sai daqui.

O que este teste NÃO pega: divergência do validador da SEFIN (regra de negócio,
canonicalização). Isso só aparece emitindo na produção restrita.

O certificado gerado aqui NÃO serve para emitir de verdade: a SEFIN só aceita
certificado ICP-Brasil (e-CNPJ/e-CPF A1) emitido por uma AC credenciada.
"""
import base64
import hashlib
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding, rsa  # noqa: E402
from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402
from lxml import etree  # noqa: E402

import gzip  # noqa: E402

import httpx  # noqa: E402

from nfse_core import (  # noqa: E402
    DpsData, Endereco, EsquemaIndisponivel, EventoCancelamentoData, IbsCbs, SefinClient, SefinError,
    Substituicao, build_dps_xml, build_evento_cancelamento_xml, erros_de_falha, evento_impeditivo,
    inspecionar, ler_lote, ler_resposta_emissao, ler_resposta_evento, sign_dps, sign_evento,
    translate, validar_xml,
)
from nfse_core import servicos  # noqa: E402
from nfse_core.signer import DS_NS, _c14n  # noqa: E402
from nfse_core.dps import NFSE_NS  # noqa: E402

BRT = timezone(timedelta(hours=-3))
SENHA = "teste123"


def certificado_de_teste() -> str:
    """PFX autoassinado em base64 — só para exercitar a assinatura localmente."""
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
        x509.NameAttribute(NameOID.COMMON_NAME, "TESTE LOCAL NFSE KIT:00000000000191"),
    ])
    agora = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome).issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=30))
        .sign(chave, hashes.SHA256())
    )
    pfx = pkcs12.serialize_key_and_certificates(
        b"teste", chave, cert, None,
        serialization.BestAvailableEncryption(SENHA.encode()),
    )
    return base64.b64encode(pfx).decode()


def main() -> None:
    print("1. Gerando certificado de teste...")
    pfx_b64 = certificado_de_teste()

    print("2. Montando a DPS...")
    dados = DpsData(
        tp_amb=2,
        dh_emi=datetime.now(BRT),
        serie="1",
        numero=1,
        competencia=date.today().replace(day=1),
        prest_cnpj="00000000000191",
        prest_im="123456",
        c_loc_emi="1501402",          # Belém/PA
        op_simp_nac=3,
        toma_cpf_cnpj="11144477735",
        toma_nome="Maria da Silva",
        toma_email="maria@exemplo.com.br",
        c_trib_nac="080101",
        x_desc_serv="Mensalidade escolar — turma 5º ano — competência 08/2026",
        v_serv=Decimal("850.00"),
    )
    xml = build_dps_xml(dados)
    print(f"   Id da DPS: {dados.dps_id}  ({len(dados.dps_id)} chars, esperado 45)")
    assert len(dados.dps_id) == 45, "Id da DPS fora do tamanho do leiaute"

    print("3. Assinando...")
    assinado = sign_dps(xml, pfx_b64, SENHA)

    print("4. Conferindo a assinatura (o que a SEFIN faz do lado dela)...")
    root = etree.fromstring(assinado.split(b"?>", 1)[1])
    inf = root.find(f"{{{NFSE_NS}}}infDPS")
    sig = root.find(f"{{{DS_NS}}}Signature")
    assert sig is not None, "Signature não foi anexada"

    digest_declarado = sig.find(f".//{{{DS_NS}}}DigestValue").text
    digest_recalculado = base64.b64encode(hashlib.sha1(_c14n(inf)).digest()).decode()
    assert digest_declarado == digest_recalculado, "DigestValue divergente (seria E0714 na SEFIN)"
    print("   [ok] DigestValue confere")

    _key, cert, _chain = pkcs12.load_key_and_certificates(
        base64.b64decode(pfx_b64), SENHA.encode()
    )
    signed_info = sig.find(f"{{{DS_NS}}}SignedInfo")
    cert.public_key().verify(
        base64.b64decode(sig.find(f"{{{DS_NS}}}SignatureValue").text),
        _c14n(signed_info), padding.PKCS1v15(), hashes.SHA1(),
    )
    print("   [ok] SignatureValue confere")

    print("5. Conferindo contra o esquema oficial (XSD), leiaute 1.02...")
    assert validar_xml(assinado) == [], validar_xml(assinado)
    print("   [ok] DPS do passo 2 é válida no XSD 1.02")

    # Chave fictícia, só no formato: município (7) + ambiente (1) + tipo de inscrição (1)
    # + inscrição (14) + número da NFS-e (13) + ano e mês (4) + código (9) + dígito (1).
    chave = "15014022200000000000191000000000001226120000000019"
    base = dict(
        tp_amb=2, dh_emi=datetime.now(BRT), serie="1", competencia=date.today(),
        prest_cnpj="00000000000191", c_loc_emi="1501402", op_simp_nac=3, reg_ap_trib_sn=1,
        c_trib_nac="010601", x_desc_serv="Servico de teste", v_serv=Decimal("10.00"),
    )
    tomador = dict(toma_cpf_cnpj="11144477735", toma_nome="Maria da Silva")
    endereco = Endereco(c_mun="1501402", cep="66000000", x_lgr="Rua de Teste", nro="10", x_bairro="Centro")
    variacoes = {
        "1.02 com NBS e endereço do tomador": dict(tomador, c_nbs="115022000", toma_end=endereco),
        "1.02 substituindo outra nota": dict(tomador, subst=Substituicao(chave, "99", "Correcao da descricao do servico")),
        "1.02 com ISSQN retido pelo tomador": dict(tomador, tp_ret_issqn=2, p_aliq=Decimal("2.00"), toma_end=endereco),
        "1.02 com IBS/CBS": dict(tomador, ibscbs=IbsCbs(cst="000", c_class_trib="000001")),
        "1.02 sem tomador (de propósito)": dict(sem_tomador=True),
        "1.02 tomador com CNPJ alfanumérico": dict(toma_cpf_cnpj="12ABC34501DE35", toma_nome="Empresa Nova Ltda"),
        "1.01 simples": dict(tomador, versao="1.01"),
        "1.01 com IBS/CBS e substituição": dict(
            tomador, versao="1.01", ibscbs=IbsCbs("000", "000001", c_ind_op="100301"),
            subst=Substituicao(chave, "01"),
        ),
    }
    for numero, (nome, extra) in enumerate(variacoes.items(), start=2):
        doc = sign_dps(build_dps_xml(DpsData(**{**base, "numero": numero, **extra})), pfx_b64, SENHA)
        problemas = validar_xml(doc)
        assert problemas == [], f"{nome}: {problemas}"
        print(f"   [ok] {nome}")

    print("6. Conferindo as recusas locais (erro antes de gastar uma ida à SEFIN)...")
    recusas = {
        "nota sem tomador por esquecimento": dict(),
        "substituição com motivo 99 sem texto": dict(tomador, subst=Substituicao(chave, "99")),
        "IBS/CBS no leiaute 1.00": dict(tomador, versao="1.00", ibscbs=IbsCbs("000", "000001")),
        "retenção pelo tomador sem tomador": dict(sem_tomador=True, tp_ret_issqn=2),
        "leiaute inexistente": dict(tomador, versao="2.00"),
        "valor com três casas (não arredonda em silêncio)": dict(tomador, v_serv=Decimal("10.125")),
        "alíquota com três casas": dict(tomador, p_aliq=Decimal("2.005")),
        "código de serviço ausente": dict(tomador, c_trib_nac=""),
        "descrição do serviço vazia": dict(tomador, x_desc_serv="  "),
        "série com letra": dict(tomador, serie="A1"),
        "IBS/CBS com CST vazio (viraria 000)": dict(tomador, ibscbs=IbsCbs(cst="", c_class_trib="000001")),
        "IBS/CBS com cClassTrib curto": dict(tomador, ibscbs=IbsCbs(cst="000", c_class_trib="1")),
    }
    for nome, extra in recusas.items():
        try:
            build_dps_xml(DpsData(**{**base, "numero": 99, **extra}))
        except ValueError:
            print(f"   [ok] recusou: {nome}")
        else:
            raise AssertionError(f"deveria ter recusado: {nome}")

    print("7. Pedido de cancelamento (evento 101101)...")
    pedido = sign_evento(build_evento_cancelamento_xml(EventoCancelamentoData(
        chave_nfse=chave, tp_amb=2, dh_evento=datetime.now(BRT), autor_cpf_cnpj="00000000000191",
        c_motivo="1", x_motivo="Erro na emissao da nota",
    )), pfx_b64, SENHA)
    assert validar_xml(pedido) == [], validar_xml(pedido)
    print("   [ok] pedido assinado é válido no XSD 1.02")
    try:
        build_evento_cancelamento_xml(EventoCancelamentoData(
            chave_nfse=chave, tp_amb=2, dh_evento=datetime.now(BRT), autor_cpf_cnpj="00000000000191"))
    except ValueError:
        print("   [ok] recusou: cancelamento sem motivo")
    else:
        raise AssertionError("deveria ter recusado o cancelamento sem motivo")

    print("8. Certificado, catálogo de erros e lista de serviços...")
    info = inspecionar(pfx_b64, SENHA)
    assert info.cnpj == "00000000000191" and not info.expirado, info
    assert translate("E0014")["titulo"] != translate("E9999")["titulo"]
    assert evento_impeditivo(
        "... pois o evento de Cancelamento de NFS-e por Substituição já está vinculado à NFS-e ..."
    ) == "Cancelamento de NFS-e por Substituição"
    assert servicos.validar("01.06.01") == "010601" and servicos.descricao("010601")
    print("   [ok] titular lido do certificado, erro traduzido, serviço reconhecido")

    print("9. Leitura das respostas: o que é certo, o que é recusa e o que é incerto...")
    empacotar = lambda xml: base64.b64encode(gzip.compress(xml)).decode()  # noqa: E731
    nfse = f'<NFSe versao="1.02"><infNFSe Id="NFS{chave}"><nNFSe>12</nNFSe></infNFSe></NFSe>'.encode()

    r = ler_resposta_emissao({"chaveAcesso": chave, "nfseXmlGZipB64": empacotar(nfse), "_http_status": 201})
    assert r.autorizada and not r.incerta and r.chave_acesso == chave and r.numero_nfse == "12", r
    r = ler_resposta_emissao({"ChaveAcesso": chave, "_http_status": 201})          # inicial maiúscula
    assert r.autorizada and r.chave_acesso == chave, r
    r = ler_resposta_emissao({"nfseXmlGZipB64": empacotar(nfse), "_http_status": 201})   # chave só no XML
    assert r.autorizada and r.chave_acesso == chave, r
    r = ler_resposta_emissao({"_http_status": 201})                                # sucesso sem chave
    assert r.incerta and not r.autorizada, r
    r = ler_resposta_emissao({"erros": [{"Codigo": "E0014", "Descricao": "x"}], "_http_status": 400})
    assert not r.autorizada and not r.incerta and r.erros[0]["codigo"] == "E0014", r
    r = ler_resposta_emissao({"erros": [{"codigo": 14, "descricao": "x"}], "_http_status": 400})   # código numérico
    assert not r.autorizada and r.erros, r
    print("   [ok] emissão: autorizada, rejeitada e incerta (2xx sem chave) não se confundem")

    evento = b'<evento versao="1.02"><infEvento/></evento>'
    e = ler_resposta_evento({"eventoXmlGZipB64": empacotar(evento), "alertas": [{"codigo": "A1"}], "_http_status": 201})
    assert e.registrado and not e.incerta and e.xml_evento == evento, e
    e = ler_resposta_evento({"_http_status": 201})                                 # sucesso sem a prova
    assert e.incerta and not e.registrado, e
    e = ler_resposta_evento({"erro": {"codigo": "E0840", "descricao": "x"}, "_http_status": 400})
    assert not e.registrado and not e.incerta and e.erros[0]["codigo"] == "E0840", e
    print("   [ok] evento: só é 'registrado' com o XML do evento na resposta")

    try:
        SefinClient._handle(httpx.Response(502, content="<html>Serviço indisponível</html>".encode("latin-1")))
    except SefinError as exc:
        assert exc.status_code == 502 and erros_de_falha(exc) == []
        print("   [ok] página de erro do gateway fora do UTF-8 vira SefinError (estado incerto)")
    else:
        raise AssertionError("resposta ilegível deveria virar SefinError")

    assert ler_lote({"StatusProcessamento": "NENHUM_DOCUMENTO_LOCALIZADO",
                     "Erros": [{"Codigo": "E2220"}], "_http_status": 404}) == []
    try:
        ler_lote({"StatusProcessamento": "REJEICAO", "Erros": [{"Codigo": "E2245", "Descricao": "x"}],
                  "_http_status": 400})
    except SefinError as exc:
        assert erros_de_falha(exc)[0]["codigo"] == "E2245"
        print("   [ok] ADN: 'sem documentos' é lista vazia; recusa (E2245) é erro, não lista vazia")
    else:
        raise AssertionError("recusa do ADN não pode virar 'sem documentos'")

    dps_100 = build_dps_xml(DpsData(**{**base, **tomador, "numero": 98, "versao": "1.00"}))
    try:
        validar_xml(dps_100)
    except EsquemaIndisponivel:
        print("   [ok] leiaute sem XSD empacotado (1.00) avisa 'não conferido', não 'inválido'")
    else:
        raise AssertionError("1.00 não tem XSD empacotado: deveria avisar")

    destino = Path(__file__).resolve().parent.parent / "dps_exemplo_assinada.xml"
    destino.write_bytes(assinado)
    print(f"\n[OK] Tudo certo. XML de exemplo salvo em {destino.name}")
    print("   (assinado com certificado de teste - não serve para emitir de verdade)")


if __name__ == "__main__":
    main()
