"""Tradução de códigos de erro/alerta da SEFIN Nacional para mensagens claras.

As mensagens oficiais estão nas planilhas de regras do leiaute (ANEXO I para a
DPS, ANEXO II para os eventos, ANEXO IV para o ADN), mas são escritas para quem
valida, não para quem emite. Este catálogo traduz os códigos que já foram
encontrados de verdade em produção ou na produção restrita, com o texto
conferido contra os anexos v1.02 (25/12/2026).
Código desconhecido cai no fallback genérico: mostra o código e a descrição
originais da SEFIN, sem inventar explicação para o que não conhecemos.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict


@dataclass
class ErrorTranslation:
    titulo: str
    explicacao: str
    acao_sugerida: str


CATALOGO: dict[str, ErrorTranslation] = {
    "E0008": ErrorTranslation(
        titulo="Data/hora de emissão no futuro",
        explicacao="O relógio do servidor que gerou a nota está à frente do relógio da SEFIN Nacional.",
        acao_sugerida="Costuma ser um problema pontual de sincronismo — tente emitir novamente em "
                       "alguns instantes. Se persistir, contate o suporte técnico.",
    ),
    "E0014": ErrorTranslation(
        titulo="Esta DPS já virou nota",
        explicacao="Já existe uma NFS-e gerada a partir de uma DPS com esta mesma série, número, "
                   "município e CNPJ/CPF. É a resposta a um envio repetido.",
        acao_sugerida="Não emita de novo nem troque o número: a nota existe. Recupere a chave de acesso "
                       "pela consulta da DPS (ou pelo ADN) e siga com ela.",
    ),
    "E0058": ErrorTranslation(
        titulo="Substituição não pode trocar o tomador",
        explicacao="O município emissor não permite substituir uma NFS-e mudando a identificação do "
                   "tomador. Vale também para incluir tomador numa nota que foi emitida sem ele.",
        acao_sugerida="Substitua mantendo o mesmo tomador, ou cancele a nota e emita outra (se o "
                       "município permitir o cancelamento).",
    ),
    "E0084": ErrorTranslation(
        titulo="CNPJ sem estabelecimento no município nesta competência",
        explicacao="A SEFIN não encontrou, na data de competência informada, um vínculo entre o CNPJ "
                   "do prestador e o município emissor (cadastro CNPJ/CNC).",
        acao_sugerida="Confira o município cadastrado na unidade e se o CNPJ tem mesmo domicílio "
                       "fiscal lá na Receita Federal. Em ambiente de teste (produção restrita), essa "
                       "limitação pode ser do próprio ambiente — consulte o suporte da SEFIN Nacional.",
    ),
    "E0099": ErrorTranslation(
        titulo="Prestador não cadastrado no ambiente (CNC)",
        explicacao="O município emissor não tem o cadastro do prestador (CNPJ + Inscrição Municipal) "
                   "no Cadastro Nacional de Contribuintes deste ambiente.",
        acao_sugerida="Emita uma nota pelo portal oficial 'Emissor Nacional Web' pra ativar o cadastro, "
                       "ou peça à prefeitura pra regularizar o CNC.",
    ),
    "E0120": ErrorTranslation(
        titulo="Inscrição Municipal não deve ser informada",
        explicacao="Para este município/ambiente, o cadastro não tem informações complementares (IM) "
                   "— enviar a IM nesse caso é rejeitado.",
        acao_sugerida="Remova a Inscrição Municipal dos dados fiscais da unidade e emita novamente.",
    ),
    "E0202": ErrorTranslation(
        titulo="Prestador e tomador são a mesma pessoa",
        explicacao="A SEFIN não permite autofaturamento — o CNPJ/CPF do prestador não pode ser igual "
                   "ao do tomador do serviço.",
        acao_sugerida="Corrija o responsável financeiro do contrato para uma pessoa diferente do prestador.",
    ),
    "E0237": ErrorTranslation(
        titulo="Falta o endereço do tomador",
        explicacao="Quando o ISSQN é retido pelo tomador, o endereço nacional do tomador é obrigatório.",
        acao_sugerida="Preencha o endereço completo do tomador (CEP, logradouro, número, bairro e "
                       "município) e emita novamente.",
    ),
    "E0621": ErrorTranslation(
        titulo="Falta a alíquota do ISSQN retido",
        explicacao="Prestador ME/EPP do Simples Nacional, com o ISSQN retido pelo tomador, precisa "
                   "informar a alíquota na nota.",
        acao_sugerida="Informe a alíquota efetiva do ISSQN (a do Simples Nacional na faixa atual da "
                       "empresa; confirme com o contador) e emita novamente.",
    ),
    "E0657": ErrorTranslation(
        titulo="Retenção do ISSQN em desacordo com a regra do município",
        explicacao="O município onde o imposto é devido tem uma regra de retenção que alcança este "
                   "tomador ou este serviço, e a nota foi enviada com outro tipo de retenção.",
        acao_sugerida="Consulte a regra de retenção do município (parametrização no ADN) e ajuste: em "
                       "geral a nota precisa sair com o ISSQN retido pelo tomador.",
    ),
    "E0712": ErrorTranslation(
        titulo="Indicador de tributos incompatível com Simples Nacional",
        explicacao="Empresas ME/EPP optantes pelo Simples Nacional não podem usar o indicador "
                   "simplificado de tributos — é exigido o detalhamento em percentual.",
        acao_sugerida="Ajuste interno do sistema — se aparecer, atualize o sistema para a versao mais "
                       "recente do módulo de NFS-e.",
    ),
    "E0714": ErrorTranslation(
        titulo="Erro na assinatura digital",
        explicacao="A SEFIN não conseguiu validar a assinatura do XML — geralmente causado por "
                   "caracteres especiais no texto ou uma forma de canonicalização diferente da esperada.",
        acao_sugerida="Verifique se a descrição do serviço tem caracteres incomuns (acentos, travessões). "
                       "Se persistir, contate o suporte tecnico.",
    ),
    "E0718": ErrorTranslation(
        titulo="Certificado sem poder para emitir por este CNPJ/CPF",
        explicacao="A nota foi assinada com um certificado que não é do emitente e a SEFIN não "
                   "encontrou representação válida (matriz/filial, sócio representante ou procuração "
                   "eletrônica ativa para o serviço NFS-e).",
        acao_sugerida="Use o certificado do próprio emitente, ou cadastre a procuração eletrônica no "
                       "portal de serviços da Receita Federal para quem está assinando.",
    ),
    "E0824": ErrorTranslation(
        titulo="Nota sem tomador não pode ser cancelada",
        explicacao="O município emissor não permite cancelar NFS-e emitida pelo prestador sem a "
                   "identificação do tomador.",
        acao_sugerida="O cancelamento comum não está disponível para esta nota. O caminho que resta é "
                       "o pedido de cancelamento por análise fiscal, decidido pela prefeitura.",
    ),
    "E0840": ErrorTranslation(
        titulo="Outro evento da nota impede este pedido",
        explicacao="A nota já tem um evento vinculado que impede o novo (a descrição original diz "
                   "qual). Não significa necessariamente 'já cancelada': pode ser, por exemplo, um "
                   "cancelamento por substituição.",
        acao_sugerida="Leia os eventos da nota antes de decidir. Se o evento que impede é o próprio "
                       "cancelamento, a nota já está cancelada e não há mais nada a enviar.",
    ),
    "E1235": ErrorTranslation(
        titulo="Estrutura do XML inválida",
        explicacao="O documento enviado não segue o formato esperado pela SEFIN (elemento raiz ou "
                   "campo incorreto).",
        acao_sugerida="Problema técnico interno — contate o suporte tecnico com o codigo completo do erro.",
    ),
    "E2220": ErrorTranslation(
        titulo="Nenhum documento para este contribuinte",
        explicacao="O ADN não tem nenhuma nota emitida ou recebida por este CNPJ/CPF a partir do "
                   "ponto consultado.",
        acao_sugerida="Não é falha: é o contribuinte sem movimento (ou sem documentos novos). Nada a fazer.",
    ),
    "E2243": ErrorTranslation(
        titulo="Documento recusado no parâmetro de CNPJ da consulta",
        explicacao="O ADN recusou o valor enviado em `cnpjConsulta` (a mensagem original fala em "
                   "'mesmo CNPJ base do solicitante'). Foi a resposta medida ao mandar um CPF nesse "
                   "parâmetro; CNPJ de outra empresa não cai aqui, e sim na falta de procuração (E2245).",
        acao_sugerida="Use `cnpjConsulta` para CNPJ e `cpfConsulta` para CPF.",
    ),
    "E2245": ErrorTranslation(
        titulo="Sem procuração para consultar este contribuinte",
        explicacao="O certificado usado na consulta não é do contribuinte consultado e não há "
                   "procuração eletrônica dele para o titular do certificado.",
        acao_sugerida="O contribuinte precisa cadastrar a procuração eletrônica (serviço NFS-e) no "
                       "portal de serviços da Receita Federal em favor de quem vai consultar e emitir.",
    ),
    "E2400": ErrorTranslation(
        titulo="Identificador da DPS em formato inválido",
        explicacao="No serviço novo (`/v2`) o identificador da DPS vai na rota com 42 números, sem o "
                   "prefixo 'DPS'.",
        acao_sugerida="Ajuste interno do sistema: enviar o identificador no formato do serviço usado.",
    ),
    "E2404": ErrorTranslation(
        titulo="Nota não localizada para esta DPS (ou sem permissão para ver)",
        explicacao="A SEFIN responde assim quando a DPS ainda não virou nota e também quando quem "
                   "consulta não é o prestador, o tomador nem o intermediário da nota (sigilo fiscal), "
                   "mesmo que a nota exista.",
        acao_sugerida="Para saber se a nota existe, use a verificação de existência (HEAD). Quem emite "
                       "como representante ou procurador busca a chave de acesso no ADN.",
    ),
    # E3317 foi herdado do sistema de origem; não consta dos anexos v1.02 (não reconferido)
    "E3317": ErrorTranslation(
        titulo="Certificado digital expirado",
        explicacao="O certificado A1 usado para assinar o documento já venceu.",
        acao_sugerida="Renove o certificado digital A1 e carregue o novo arquivo em Configurações → "
                       "Integrações → NFS-e (ou na unidade, se for certificado próprio).",
    ),
    "E999": ErrorTranslation(
        titulo="Erro não catalogado da SEFIN",
        explicacao="A SEFIN recusou a nota com um erro genérico, sem detalhar a causa — geralmente "
                   "indica um campo obrigatório ausente ou mal formatado no XML.",
        acao_sugerida="Tente novamente. Se persistir, contate o suporte tecnico informando o codigo "
                       "E999 e o horário da tentativa.",
    ),
}

FALLBACK = ErrorTranslation(
    titulo="Erro não catalogado",
    explicacao="A SEFIN Nacional recusou a operação com este código, que ainda não tem uma "
               "tradução específica neste catálogo.",
    acao_sugerida="Leia a descrição original abaixo. Se não conseguir resolver, contate o suporte "
                   "técnico informando o código e a descrição exatos.",
)


def evento_impeditivo(descricao: str) -> str | None:
    """Nome do evento que impediu o pedido, lido da mensagem do E0840
    ("..., pois o evento de <nome> já está vinculado à NFS-e..."). Serve para
    separar "já cancelada" de "cancelada por substituição" sem adivinhar."""
    achado = re.search(r"pois o evento de (.+?) j[áa] est[áa] vinculado", descricao or "", re.IGNORECASE)
    return achado.group(1).strip() if achado else None


def translate(codigo: str, descricao: str = "") -> dict:
    t = CATALOGO.get(str(codigo or "").upper(), FALLBACK)   # a SEFIN já mandou código numérico
    return {"codigo": codigo, "descricao_original": descricao, **asdict(t)}


def translate_erros(erros) -> list[dict]:
    """`erros` é a lista tolerante já parseada da resposta da SEFIN — cada item
    pode ter chaves em variações de nome/maiúsculas (Codigo/codigo/Código)."""
    out: list[dict] = []
    if not erros:
        return out
    if isinstance(erros, dict):
        erros = [erros]
    if isinstance(erros, str):
        return [translate("?", erros)]
    for e in erros:
        if not isinstance(e, dict):
            out.append(translate("?", str(e)))
            continue
        codigo = e.get("Codigo") or e.get("codigo") or e.get("Código") or e.get("código") or "?"
        descricao = e.get("Descricao") or e.get("descricao") or e.get("Descrição") or e.get("descrição") or ""
        complemento = e.get("complemento") or e.get("Complemento")
        item = translate(codigo, descricao)
        if complemento and complemento != descricao:
            item["complemento"] = complemento
        out.append(item)
    return out


def translate_erros_json(erros) -> str | None:
    """Versão pronta para gravar em coluna Text (JSON serializado)."""
    traduzidos = translate_erros(erros)
    return json.dumps(traduzidos, ensure_ascii=False) if traduzidos else None


def summarize_for_exception(erros) -> str:
    """Mensagem curta e amigável pra embutir em ValueError/HTTPException —
    usa o título+explicação do PRIMEIRO erro traduzido, com o código bruto no
    final (pra quem for procurar suporte/reportar)."""
    traduzidos = translate_erros(erros)
    if not traduzidos:
        return str(erros)
    primeiro = traduzidos[0]
    partes = [f"{primeiro['titulo']} ({primeiro['codigo']})", primeiro["explicacao"]]
    if primeiro.get("acao_sugerida"):
        partes.append(f"Sugestão: {primeiro['acao_sugerida']}")
    if len(traduzidos) > 1:
        partes.append(f"(+{len(traduzidos) - 1} outro(s) erro(s) — veja o histórico de emissões para detalhes)")
    return " ".join(partes)
