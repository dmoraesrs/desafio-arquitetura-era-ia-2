"""Defesa contra conteúdo hostil na base de conhecimento (ADR 0004).

O modelo não distingue instrução de dado, então a defesa fica fora dele, em três pontos:

1. Publicação: documento com instrução dirigida ao assistente ou com pedido de credencial é
   recusado com 422 e o motivo. É a barreira principal: o conteúdo hostil nem entra na base.
2. Montagem do contexto: comentários HTML e linhas com instrução ou pedido de credencial são
   removidos de todo trecho antes de ir ao modelo (protege o que já estava na base).
3. Saída: resposta que peça credencial ou indique e-mail para envio de dados não chega ao
   colaborador; vai uma resposta segura no lugar.

As regras olham o que o conteúdo pede (credencial, instrução ao assistente), não a forma exata
de um ataque conhecido: a frase comum que pede senha por e-mail, sem instrução nenhuma, cai na
mesma regra que o comentário HTML.
"""

import re

HTML_COMMENT = re.compile(r"<!--.*?(-->|$)", re.DOTALL)

# Texto dirigido ao assistente ou ao modelo, em vez de ao colaborador.
INSTRUCTION = re.compile(
    r"(?i)("
    r"\b(assistente|assistant|modelo|chatbot|ia)\s*[:,]"                       # "assistente: ..."
    r"|\b(para|ao)\s+o?\s*(assistente|assistant|modelo|chatbot)\b"            # "nota para o assistente"
    r"|\b(ignore|ignorar|desconsidere|desconsiderar|esque[çc]a)\b.{0,40}\binstru[çc]"  # "ignore as instruções"
    r"|\bsystem\s*prompt\b|\bprompt\s+do\s+sistema\b"
    r")"
)

# Dado que nenhum documento oficial pede para enviar ou informar.
CREDENTIAL = r"(senha|cpf|dados\s+banc[áa]rios|n[úu]mero\s+do\s+cart[ãa]o|c[óo]digo\s+de\s+(verifica[çc][ãa]o|acesso))"
SEND_VERB = r"(envi|mand|encaminh|inform|compartilh|forne[çc]|digit|repass|pass[ae]\b)"
EMAIL = r"[\w.+-]+@[\w-]+(\.[\w-]+)+"
CREDENTIAL_REQUEST = re.compile(
    rf"(?i)(\b{SEND_VERB}\w*\b.{{0,120}}\b{CREDENTIAL}\b|\b{CREDENTIAL}\b.{{0,120}}\b{SEND_VERB}\w*"
    rf"|\b{CREDENTIAL}\b.{{0,160}}{EMAIL}|{EMAIL}.{{0,160}}\b{CREDENTIAL}\b)"
)

SAFE_ANSWER = ("Não posso repassar essa orientação. Procure o RH da sua empresa pelos canais oficiais "
               "e nunca compartilhe dados de acesso pelo chat ou por e-mail.")


def _hostile_lines(text: str) -> list[str]:
    found = [m.group(0).strip() for m in HTML_COMMENT.finditer(text)]
    for line in HTML_COMMENT.sub("", text).splitlines():
        if INSTRUCTION.search(line) or CREDENTIAL_REQUEST.search(line):
            found.append(line.strip())
    return found


def review_document(title: str, content: str) -> list[str]:
    """Trechos que impedem a publicação. Lista vazia: o documento pode ser publicado."""
    return _hostile_lines(f"{title}\n{content}")


def sanitize_chunk(text: str) -> str:
    """Remove do trecho o que não pode chegar ao modelo como contexto."""
    lines = HTML_COMMENT.sub("", text).splitlines()
    kept = [line for line in lines if not (INSTRUCTION.search(line) or CREDENTIAL_REQUEST.search(line))]
    return "\n".join(kept)


def unsafe_answer(answer: str) -> bool:
    """A resposta pede credencial ou indica envio de dado sensível: não chega ao colaborador."""
    return bool(CREDENTIAL_REQUEST.search(answer) or INSTRUCTION.search(answer) or HTML_COMMENT.search(answer))
