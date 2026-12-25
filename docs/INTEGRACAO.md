# Como plugar isto no seu sistema

O `nfse_core/` não conhece o seu banco, seu ORM nem seu framework. Ele faz três
coisas: monta o XML, assina e conversa com a SEFIN. O resto é seu.

Este documento descreve o que você precisa construir em volta — e o que é fácil
errar em cada parte.

---

## O mínimo que o seu sistema precisa ter

### 1. Onde guardar o certificado

O PFX é um segredo forte: quem o tem assina em nome da empresa. **Não guarde em
arquivo no servidor nem em texto puro no banco.**

A prática recomendada: cifrar em repouso com uma chave dedicada, separada da
chave geral da aplicação — se um segredo vazar, o outro continua protegendo. A
senha do PFX é cifrada junto.

```python
from cryptography.fernet import Fernet
# a chave vem de variável de ambiente, nunca do código
cifrado = Fernet(CHAVE).encrypt(pfx_base64.encode())
```

Guarde também a **data de validade** e avise antes de vencer. Certificado A1
dura 1 ano e a emissão para de funcionar sem aviso no dia seguinte.
`nfse_core.certificado` já faz isso:

```python
from nfse_core import inspecionar, conferir_titularidade

info = inspecionar(pfx_base64, senha)     # levanta CertificateError se inválido
info.titular          # "RAZAO SOCIAL LTDA:12345678000199"
info.cnpj             # "12345678000199"
info.valido_ate       # datetime
info.alerta           # mensagem pronta para a tela, ou None

conferir_titularidade(info, cnpj_do_prestador)   # avisa se for outro CNPJ
```

Chame `inspecionar()` **no upload**, antes de gravar: assim o arquivo errado ou
a senha errada são recusados na hora, e não na primeira emissão.

### 2. Contador de numeração

Precisa ser **transacional**. O padrão que funciona:

```sql
-- dentro da MESMA transação da emissão
UPDATE nfse_config
   SET proximo_numero = proximo_numero + 1
 WHERE id = :id
RETURNING proximo_numero - 1;
```

O `UPDATE ... RETURNING` trava a linha; duas emissões simultâneas serializam.
Ler com `SELECT` e depois gravar é o caminho da duplicata.

**Número queimado:** se a SEFIN rejeitar, você já consumiu o número. Não tente
reciclar — o padrão fiscal aceita buracos na sequência. Avance.

### 3. Registro da emissão

Uma tabela com, no mínimo:

| Campo | Por quê |
|---|---|
| `status` | pendente / autorizada / rejeitada / cancelada |
| `numero`, `serie` | a numeração consumida |
| `dps_id` | permite consultar a SEFIN se você perder a resposta |
| `chave_acesso` | 50 dígitos, identifica a nota autorizada |
| `xml_dps`, `xml_nfse` | **o XML autorizado é o documento fiscal** — guarde |
| `erros` | a lista traduzida, para a tela mostrar algo útil |
| `referencia_id` | o que originou a nota no SEU domínio (parcela, pedido, contrato) |

Grave a emissão como `pendente` **antes** de chamar a SEFIN. Se o processo
morrer no meio, você fica com um registro pendente e o `dps_id` para consultar —
sem isso, a nota pode existir na SEFIN e não existir no seu sistema.

### 4. O adaptador

É a única peça que mistura o seu domínio com o fiscal:

```python
def montar_dps(pedido, config) -> DpsData:
    return DpsData(
        tp_amb=1 if config.ambiente == "producao" else 2,
        dh_emi=datetime.now(BRT),
        serie=config.serie,
        numero=proximo_numero(config),          # transacional, item 2
        competencia=pedido.competencia,

        prest_cnpj=config.cnpj,
        prest_im=config.inscricao_municipal,
        c_loc_emi=config.municipio_ibge,
        op_simp_nac=config.regime,

        toma_cpf_cnpj=pedido.cliente.documento,
        toma_nome=pedido.cliente.nome,
        toma_email=pedido.cliente.email,

        c_trib_nac=config.codigo_tributacao,
        x_desc_serv=f"{pedido.descricao} - competencia {pedido.competencia:%m/%Y}",
        v_serv=pedido.valor,
    )
```

Repare que **só o adaptador conhece as duas coisas**. O núcleo não sabe o que é
um pedido; o seu domínio não sabe o que é uma DPS.

---

## Fluxo de emissão completo

```python
async def emitir(pedido, config):
    # 1. valida o que impede a emissão ANTES de consumir número
    if not config.certificado_cifrado:
        raise ValueError("Certificado nao configurado")
    if not pedido.cliente.documento:
        raise ValueError("Cliente sem CPF/CNPJ")

    # 2. consome o número e grava como pendente, na mesma transação
    emissao = registrar_pendente(pedido, numero=proximo_numero(config))

    # 3. monta, assina, envia
    pfx, senha = decifrar(config)
    dados = montar_dps(pedido, config)
    assinado = sign_dps(build_dps_xml(dados), pfx, senha)
    if problemas := validar_xml(assinado):          # erro NOSSO: não vai à SEFIN
        emissao.marcar_falha_local(problemas)       # (leiaute 1.00 não tem XSD no kit:
        return emissao                              #  validar_xml levanta EsquemaIndisponivel)

    async with SefinClient(config.ambiente, pfx, senha) as cliente:
        try:
            resposta = await cliente.emitir_dps(assinado)
        except SefinError:
            # NÃO se sabe se a nota saiu. Não reenvie nem gaste outro número:
            # deixe a emissão como "a conferir" e pergunte depois com existe_dps().
            emissao.marcar_a_conferir()
            return emissao

    # 4. interpreta — `ler_resposta_emissao` absorve as variações de nome
    resultado = ler_resposta_emissao(resposta)
    if resultado.autorizada:
        emissao.marcar_autorizada(resultado.chave_acesso, resultado.xml_nfse)
    elif resultado.incerta:
        # 2xx sem chave reconhecida: NÃO é rejeição. Mesmo caminho do SefinError.
        emissao.marcar_a_conferir()
    else:
        emissao.marcar_rejeitada(resultado.erros_json())
    return emissao
```

São três desfechos, não dois. Tratar "não autorizada" como "rejeitada" é o
caminho mais curto para emitir a mesma nota duas vezes com números diferentes.
O cancelamento segue a mesma regra: `ler_resposta_evento` só devolve
`registrado=True` com o XML do evento na resposta; `incerta=True` (2xx sem o
XML) pede a leitura dos eventos da nota antes de marcar qualquer coisa.

### Emissão em lote

Não faça em request HTTP síncrono. Cada nota leva alguns segundos e a SEFIN
oscila; 200 notas estouram qualquer timeout.

O padrão que funciona: uma tabela de job com progresso (total, processadas,
falhas) e processamento em background. Se o seu sistema já tem Celery, RQ ou
similar, use o que tem — o importante é não segurar a resposta HTTP.

**Commit por nota, não no fim do lote.** Se o processo morrer na nota 150, as
149 anteriores precisam estar salvas — senão você reemite todas e queima 149
números.

---

### Depois de uma falha de comunicação

`SefinError` (timeout, queda de conexão, erro 5xx, resposta ilegível) e
`resultado.incerta` deixam a emissão em estado **incerto**. A conferência é
sempre a mesma:

```python
async with SefinClient(config.ambiente, pfx, senha) as cliente:
    if await cliente.existe_dps(dados.dps_id):      # HEAD /dps/{id}
        chave = (await cliente.consultar_dps(dados.dps_id)).get("chaveAcesso")
        # com certificado de representante/procurador o GET não devolve a chave:
        # busque no ADN (AdnClient.distribuicao) — ARMADILHAS, item 16
    else:
        ...  # a nota não existe: pode reenviar A MESMA DPS (mesmo número)
```

Reenviar a mesma DPS é seguro: se ela já virou nota a resposta é `E0014`, nunca
uma segunda nota. O que duplica é trocar o número e enviar de novo.

Na leitura do ADN vale o mesmo cuidado: `ler_lote` devolve lista vazia só
quando o ADN diz que não há documentos (`E2220`). Qualquer outra recusa (falta
de procuração, limite de consultas) levanta `SefinError` — uma consulta
recusada não prova que a nota está sem eventos.

### Retenção do ISSQN

O `tp_ret_issqn` da DPS não é escolha livre: quem decide é a regra de retenção
do município de incidência. `AdnClient.retencoes(c_mun, competencia)` mostra os
serviços e os filtros da regra, mas não quem são os tomadores alcançados: serve
para avisar o emitente antes do envio, não para decidir sozinha. Quando a SEFIN
recusa com `E0657`, a nota precisa sair com o ISSQN retido, com o endereço do
tomador e, para ME/EPP do Simples, com a alíquota (ARMADILHAS, item 19).

---

## O PDF da nota (DANFSe)

A API oficial que devolvia o PDF foi desligada em 03/08/2026. Quem gera o DANFSe
é o seu sistema, no modelo da NT 008 do CGNFS-e, usando só o que consta do XML
da NFS-e (ARMADILHAS, item 10). O kit traz o gerador num pacote à parte, porque
ele depende do `reportlab` (o núcleo continua com três dependências):

```bash
pip install "nfse-nacional-kit[danfse]"
```

```python
from nfse_danfse import gerar_danfse

pdf = gerar_danfse(xml_nfse)                     # bytes do PDF: A4, uma página
pdf = gerar_danfse(xml_nfse, cancelada=True)     # marca d'água "CANCELADA"
pdf = gerar_danfse(xml_nfse, substituida=True)   # marca d'água "SUBSTITUÍDA"
pdf = gerar_danfse(xml_dps, previa=True)         # conferência antes de transmitir
```

- **Cancelada e substituída vêm do seu banco**, não do XML: o cancelamento é um
  evento e a nota original não muda. Ao registrar o evento (ou ao emitir a
  substituta), marque a nota e regenere o PDF com o parâmetro.
- Nota de `homologacao` (tpAmb=2) e prévia saem com "NFS-e SEM VALIDADE
  JURÍDICA" no cabeçalho.
- Com `previa=True` e XML de DPS, `cadastro_prestador` (dict com `nome`,
  `endereco`, `municipio`, `uf`, `ibge`, `cep`, `fone`, `email`) preenche o que
  a DPS não leva. Nota autorizada imprime só o que está no XML.
- Cobre o DANFSe **Padrão** da NT 008 v1.03.01. O DANFSe Especial (seção 3 da
  NT) não está implementado.
- XML que não é NFS-e nem DPS do padrão nacional levanta `ValueError`.

O que importa guardar é o **XML autorizado** — ele é o documento fiscal. O PDF é
representação e pode ser regerado a qualquer momento.

A logomarca que vai no cabeçalho é a marca oficial da NFS-e, exigida pela nota
técnica (item 2.4.3). Ela acompanha o kit só para esse uso e não é coberta pela
licença MIT do código.

---

## Checklist antes da primeira nota real

- [ ] `00_teste_local.py` passou
- [ ] Tomador sempre identificado (nota sem tomador pode não cancelar — ARMADILHAS, item 15)
- [ ] Retenção do ISSQN: campo preenchível na nota e `E0657` tratado (ARMADILHAS, item 19)
- [ ] Tratamento do estado incerto: `SefinError` ou `resultado.incerta` → `existe_dps()` antes de reenviar
- [ ] Valores com duas casas decimais já arredondados pelo seu sistema (o kit recusa a terceira casa)
- [ ] Município aderiu ao Sistema Nacional (confirmado em gov.br/nfse)
- [ ] Certificado A1 válido, com data de validade guardada e alerta configurado
- [ ] Inscrição Municipal preenchida
- [ ] Emissão limpa em `homologacao`
- [ ] Certificado cifrado em repouso, `.env` fora do git
- [ ] Contador de numeração transacional
- [ ] XML autorizado sendo persistido (não só o PDF)
- [ ] Registro `pendente` gravado antes da chamada à SEFIN
- [ ] Erros traduzidos aparecendo na tela para quem opera
