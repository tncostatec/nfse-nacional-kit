# Armadilhas do NFS-e Nacional

Este é o documento mais valioso do kit. Cada item abaixo custou horas ou dias
contra o ambiente real, e **nenhum deles está claro na documentação oficial**.

Se você só for ler uma coisa, leia as três primeiras.

---

## 1. C14N 2.0, não 1.0 — a causa mais comum do `E0714`

`E0714` diz "erro na assinatura". Sua assinatura pode estar matematicamente
perfeita e ainda assim tomar `E0714`, porque a SEFIN recalcula o digest sobre
uma forma canônica diferente da que você usou.

```python
# ERRADO — lxml método "c14n" (C14N 1.0): digest DIVERGE do da SEFIN
etree.tostring(element, method="c14n")

# CERTO — C14N 2.0, com re-serialização standalone antes
etree.canonicalize(etree.tostring(element).decode()).encode()
```

A re-serialização (`tostring` antes do `canonicalize`) é parte da receita, não
enfeite: ela reproduz o contexto de namespace que o validador usa.

Medido em 15/07/2026 contra `SefinNacional_1.6.0`, produção restrita.

**Por que não usar a lib `signxml`:** ela calcula o `DigestValue` sobre uma forma
canônica diferente da serialização final. Aqui o digest é computado por
construção sobre a MESMA árvore que é enviada. Já tentamos; não use.

## 2. Acento em campo de texto também vira `E0714`

Um travessão (`—`) na descrição do serviço derrubou uma emissão real. O
validador decodifica campos texto de forma divergente e o digest não bate.

A prática consolidada no ecossistema DF-e é **emitir sem acento**. O
`_sanitize_text()` do `dps.py` já faz isso: transliteração para ASCII, incluindo
pontuação tipográfica (aspas curvas, travessão, reticências, espaço fino).

Se você montar algum campo texto por fora, passe pelo `_sanitize_text` também.

## 3. A URL **não** leva `/API`

```
CERTO:  https://sefin.nfse.gov.br/v2               (leiaute 1.02 — ver item 13)
CERTO:  https://sefin.nfse.gov.br/SefinNacional    (leiautes 1.00 e 1.01)
ERRADO: https://sefin.nfse.gov.br/API/SefinNacional
```

A página de documentação mostra o caminho com `/API/`. Esse caminho roteia para
um gateway com **validador divergente**, que devolve `E0714` para assinatura
correta. O caminho sem `/API` é o que os integradores homologados usam.

---

## 4. `Signature` sem prefixo de namespace (`E1228`)

```xml
<!-- CERTO -->
<Signature xmlns="http://www.w3.org/2000/09/xmldsig#">

<!-- ERRADO -->
<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
```

E só o **certificado folha** no `KeyInfo` — não mande a cadeia inteira.

## 5. SHA-1, e não é escolha sua

RSA-SHA1 é exigência do padrão DF-e. Não "modernize" para SHA-256: a SEFIN
rejeita.

## 6. Cancelamento: a raiz é `pedRegEvento`, não `evento` (`E1235`)

A API espera o **pedido de registro** como raiz do XML submetido, e assina-se o
`infPedReg` (não o `infEvento`). O `evento` completo — com `nSeqEvento`,
`ambGer`, `nDFSe`, `dhProc` — é o artefato que o Sistema Nacional **constrói ao
redor** do seu pedido e devolve.

É simétrico ao par DPS → NFS-e: você submete a DPS, o sistema gera a NFS-e.

Isso não está em manual nem swagger oficial. Foi deduzido do `E1235`.

## 7. Os nomes das chaves JSON mudam entre request e response

No cancelamento:

| Direção  | Chave                             |
|----------|-----------------------------------|
| Request  | `pedidoRegistroEventoXmlGZipB64`  |
| Response | `eventoXmlGZipB64`                |

Confirmado em SDKs de referência, não documentado. E os nomes variam entre
versões do manual em geral — **leia a resposta de forma tolerante**, aceitando
variações de nome e de caixa (`Codigo`/`codigo`/`Código`). O `error_catalog.py`
já faz isso.

## 8. `E0712` — ME/EPP não pode usar `indTotTrib`

Se `opSimpNac=3` (optante ME/EPP), o campo `indTotTrib` é rejeitado. Tem que
mandar o detalhamento em percentual:

```xml
<pTotTrib>
  <pTotTribFed>0.00</pTotTribFed>
  <pTotTribEst>0.00</pTotTribEst>
  <pTotTribMun>0.00</pTotTribMun>
</pTotTrib>
```

O `dps.py` já ramifica por `op_simp_nac`.

## 9. Zeros à esquerda só no `Id`

`serie` e `nDPS` vão **sem** zeros não significativos (manual §6.1.1.d). O
`zfill` aparece só na montagem do `Id` da DPS (45 caracteres):

```
"DPS" + cLocEmi(7) + tpInscricao(1) + inscrição(14) + série(5) + número(15)
```

## 10. A API do DANFSe (PDF oficial) foi desligada

Até agosto de 2026 o PDF oficial vinha de uma API do ADN, que caía com
frequência. Em 03/08/2026 ela foi suspensa (NT 008 do CGNFS-e): **quem gera o
DANFSe é o sistema emissor**, obrigatoriamente no modelo da nota técnica, só
com informações que constam do XML da NFS-e. A chamada a essa API saiu do kit
na versão 0.2, e no lugar entrou o gerador `nfse_danfse` (modelo Padrão da
NT 008 v1.03.01, o "DANFSe v2.1").

O que importa guardar é o XML autorizado. O PDF é representação e pode ser
regerado a qualquer momento a partir dele.

Quatro coisas que pegam quem gera o PDF:

- **Cancelada ou substituída não está no XML da nota** — é evento. A marca
  d'água entra por parâmetro: o estado da nota tem de estar no seu sistema.
- **Comparar com um PDF antigo do portal engana.** O emissor do governo gerava o
  "DANFSe v2.0"; o v2.1 difere dele de propósito. O mais visível: em nota sem
  IBS/CBS, "Valor líquido da NFS-e + IBS/CBS" passa a repetir o valor líquido (o
  v2.0 imprimia "R$ 0,00"); há um bloco "Simples Nacional" novo e os rótulos de
  ajuste da base de cálculo mudaram. O gerador foi conferido campo a campo
  contra dois v2.0 reais e o resto sai igual. A lista completa das diferenças
  está no cabeçalho de `nfse_danfse/danfse.py`.
- A NT 008 v1.03.01 cita campos que o XSD 1.02 ainda não tem (`regApIBSCBSSN`,
  `cAtvSN`, `vReceitaBrutaSN`, grupo `gTribSN`). O gerador imprime quando
  vierem no XML; sem descrição oficial das opções, sai o código.
- O **DANFSe Especial** (seção 3 da NT, novos fatos geradores do IBS/CBS) não
  está implementado.

## 11. Certificado A3 não funciona

A1 (arquivo `.pfx`) é obrigatório. A3 (token/smartcard) não serve: a assinatura
precisa da chave privada acessível em memória, e o A3 não a exporta.

## 12. Numeração: contador transacional, não `max() + 1`

Número duplicado é rejeitado. Ler `max(numero)` e somar 1 **fora de uma
transação** produz duplicata sob concorrência — duas emissões simultâneas leem o
mesmo valor.

Se a DPS foi enviada e você não sabe se virou nota, **não reenvie às cegas** e
não gaste outro número: `HEAD /dps/{id}` (`SefinClient.existe_dps`) diz se ela já
virou nota. Reenviar a mesma DPS devolve `E0014`. Para a chave de acesso, ver o
item 16.

## 13. Dois serviços de produção, e o leiaute 1.02 só entra no novo

Desde dezembro de 2026 há dois serviços em paralelo. O antigo (`/SefinNacional`,
aplicativo 1.6.0) aceita DPS 1.00 e 1.01; o novo (`/v2`, aplicativo 1.8.0) só
aceita 1.02. O novo enxerga as notas emitidas pelo antigo. O que muda:

- `finNFSe` e `indDest` viram campos **obrigatórios** do `infDPS`, mesmo sem IBS/CBS;
- em `cServ`, `xDescServ` passa a ser o **último** campo;
- no grupo IBSCBS, `CST` e `cClassTrib` ficam direto em `valores/trib`;
- na rota `/dps/{id}` o identificador vai com **42 números, sem o prefixo "DPS"**
  (com o prefixo: `E2400`);
- o erro pode voltar como objeto (`erro`) em vez de lista (`erros`).

A produção restrita só tem `/SefinNacional`, e ele já se comporta como o serviço
novo (aplicativo 1.8.0, identificador com 42 números). Não existe `/v2` lá.

Medido em 25/12/2026: ciclo emitir → substituir → cancelar no 1.02, nos dois ambientes.

## 14. A chave de acesso tem letras

No aplicativo 1.8.0 a chave de 50 posições veio com letras nas quatro posições
antes do dígito final (ex.: `...2612000503LJO5`). O CNPJ também pode ter letras
(CNPJ alfanumérico). **Chave e CNPJ são texto**: nunca converta para número nem
filtre com "só dígitos".

## 15. Nota sem tomador pode ficar impossível de cancelar

A SEFIN aceita DPS sem o grupo `toma`. Mas o município pode proibir cancelar essa
nota (`E0824`) e substituí-la incluindo o tomador (`E0058`) — "conforme
parametrização do município emissor". Em Ananindeua/PA uma nota de teste ficou
ativa por isso (25/12/2026). Por isso o kit só monta DPS sem tomador com
`sem_tomador=True`: esquecer o documento nunca vira nota anônima.

## 16. `GET /dps/{id}` mente para quem não é parte da nota

`GET /dps/{id}` devolve a chave de acesso só quando o certificado da conexão é
do prestador, do tomador ou do intermediário. Para qualquer outro — inclusive o
sócio que assina com e-CPF e o procurador — a resposta é `404 E2404` ("não foi
gerada uma NFS-e"), **mesmo com a nota existindo**. É sigilo fiscal, descrito no
manual da API, mas a recusa tem cara de "não existe".

- "A nota existe?" → `HEAD /dps/{id}`, que atende qualquer certificado válido.
- "Qual é a chave?" → quem representa busca no ADN (`AdnClient.distribuicao`).

## 17. `E0840` não quer dizer "já cancelada"

`E0840` no cancelamento significa que **algum** evento já vinculado à nota impede
o pedido. A mensagem diz qual: "...pois o evento de *Cancelamento de NFS-e por
Substituição* já está vinculado...". Tratar todo `E0840` como "já cancelada"
erra no caso da nota substituída. `evento_impeditivo()` lê o nome do evento.

## 18. Evento recém-registrado demora a aparecer nas consultas

Registrado o cancelamento (HTTP 201, com o XML do evento na resposta), a consulta
`GET /nfse/{chave}/eventos/{tipo}/{seq}` respondeu **404 durante cerca de um
minuto** em produção, e o ADN também recebe a nota e o evento com esse atraso.
A prova do registro é a resposta do `POST`: guarde o XML do evento dela. Um 404
logo em seguida não é "o evento não existe".

## 19. Retenção do ISSQN é decidida pelo município, não por você

Se o tomador ou o serviço estiver alcançado por uma regra de retenção do
município de incidência, DPS com "não retido" é recusada (`E0657`). Parte da
regra é pública:
`GET https://adn.nfse.gov.br/parametrizacao/{cMun}/{AAAA-MM-DD}/retencoes`
(`AdnClient.retencoes`) — tipos de retenção, serviços e filtros como `aplicarCPF`.

**Essa rota não basta para prever a recusa.** No mesmo município, com o serviço
na lista da regra: na produção restrita (`aplicarCPF: true`) a nota para pessoa
física foi recusada; em produção (`aplicarCPF: false`) passou, e 15 notas reais
para pessoa jurídica de outro município também saíram "não retido" e foram
autorizadas. Quem é alcançado depende também de quem é o tomador, e isso a rota
não mostra. Use-a para avisar o emitente; a palavra final é a da SEFIN.

Com retenção pelo tomador vêm mais duas exigências: endereço nacional do tomador
(`E0237`) e, para ME/EPP do Simples, a alíquota (`E0621`).

## 20. O número da nota é `nNFSe`, não `nDFSe`

O XML da NFS-e traz os dois. `nNFSe` é o número da nota (o que o cliente vê);
`nDFSe` é um sequencial nacional de documentos, bem maior. Até a 0.1 o kit lia o
campo errado.

## 21. A produção restrita não é espelho da produção

O cadastro e a parametrização do mesmo município são diferentes nos dois
ambientes. Exemplos medidos em 25/12/2026, mesmo prestador e mesmo serviço:
na restrita a inscrição municipal não podia ser informada (`E0120`, o CNC de lá
não tinha o complemento) e a regra de retenção alcançava tomador pessoa física;
em produção, não. Erro de regra de negócio na restrita não prova que a nota
falharia em produção — e o contrário também vale.

## 22. Os XSD oficiais 1.01 têm âncoras que a libxml2 não entende

Vários `xs:pattern` do pacote 1.01 vêm com `^...$`. Em XSD o padrão já casa o
valor inteiro, e a libxml2 trata `^` e `$` como caracteres literais: uma série
"50" válida é recusada. `xsd.py` retira as âncoras em memória (os arquivos
oficiais ficam intactos). O pacote 1.02 já veio sem elas.

## 23. `E0855` (IBS/CBS obrigatório) ainda não barra todo mundo

A planilha de regras diz que o grupo IBS/CBS é obrigatório para competência a
partir de 01/10/2026. Em 25/12/2026, em produção, uma nota de ME/EPP do Simples
Nacional **sem** o grupo foi autorizada no leiaute 1.02. Não trate a ausência do
grupo como erro local; e não invente classificação tributária para "passar" —
quem define CST e cClassTrib é o contribuinte com o contador.

## 24. A nota que substitui outra sai com `cStat` 101, que o XSD não lista

Na NFS-e substituta a SEFIN grava `<cStat>101</cStat>` (medido em 25/12/2026,
produção e produção restrita). O XSD oficial (1.01 e 1.02) e o Anexo I só
enumeram 100, 102, 103 e 107 — então **a nota substituta autorizada não passa
na validação do XSD** (`validar_xml` acusa a enumeração). Não trate isso como
nota inválida: o documento fiscal é o que a SEFIN devolveu. Valide no XSD o que
você ENVIA (DPS, pedido de evento); o que volta, guarde como veio.

No DANFSe o código 101 sai como "NFS-e de Substituição Gerada", por analogia
com o leiaute da NFS-e Via (NT 006) — o leiaute da NFS-e comum não descreve a
opção. O emissor do governo também não tem descrição para ela: no DANFSe v2.0
de uma nota substituta real (12/2026) o campo "Situação da NFS-e" traz só o
número "101". Quem comparar os dois PDF vai ver essa diferença; ela é de
propósito.

---

## Catálogo de erros conhecidos

`error_catalog.py` traduz estes códigos para título + explicação + ação
sugerida. As mensagens oficiais estão nas planilhas de regras (ANEXO I para a
DPS, ANEXO II para eventos); o catálogo cobre os que já apareceram de verdade,
com o texto conferido contra os anexos v1.02.

| Código | O que é                                                              |
|--------|----------------------------------------------------------------------|
| E0008  | Data/hora de emissão no futuro (relógio do servidor adiantado)        |
| E0014  | Esta DPS já virou nota (resposta a envio repetido)                    |
| E0058  | Substituição não pode trocar o tomador (regra do município)           |
| E0084  | CNPJ sem estabelecimento no município nesta competência               |
| E0099  | Prestador não cadastrado no município (CNC)                           |
| E0120  | Inscrição municipal não deve ser informada (CNC sem o complemento)    |
| E0202  | Prestador e tomador são a mesma pessoa                                |
| E0237  | Falta o endereço do tomador (ISSQN retido pelo tomador)               |
| E0621  | Falta a alíquota (ME/EPP do Simples com ISSQN retido)                 |
| E0657  | Retenção em desacordo com a regra do município (ver item 19)          |
| E0712  | `indTotTrib` indevido para ME/EPP (ver item 8)                        |
| E0714  | Erro na assinatura (ver itens 1, 2 e 3 — quase sempre é um deles)     |
| E0718  | Certificado sem poder para emitir por este CNPJ/CPF                   |
| E0824  | Nota sem tomador não pode ser cancelada (ver item 15)                 |
| E0840  | Outro evento da nota impede o pedido (ver item 17)                    |
| E1235  | Estrutura do pedido de evento incorreta (ver item 6)                  |
| E2220  | ADN: nenhum documento para o contribuinte (não é falha)               |
| E2243  | ADN: documento recusado no parâmetro `cnpjConsulta`                   |
| E2245  | ADN: sem procuração para consultar este contribuinte                  |
| E2400  | Identificador da DPS em formato inválido (ver item 13)                |
| E2404  | Nota não localizada para a DPS, ou sem permissão para ver (item 16)   |
| E999   | Erro interno da SEFIN — tente de novo                                 |

Código desconhecido cai num fallback que mostra o código e a descrição originais,
sem inventar explicação.

---

## Ordem sugerida para o primeiro sucesso

1. `python exemplos/00_teste_local.py` — valida o ambiente, sem rede.
2. Confirme que **seu município aderiu** ao Nacional.
3. Credencie-se na **produção restrita**.
4. `python exemplos/01_emitir_nota.py` com `NFSE_AMBIENTE=homologacao`.
5. Só depois de uma emissão limpa em homologação, mude para `producao`.

Se travar no `E0714`, releia os itens 1, 2 e 3 nesta ordem. É quase sempre um
deles.
