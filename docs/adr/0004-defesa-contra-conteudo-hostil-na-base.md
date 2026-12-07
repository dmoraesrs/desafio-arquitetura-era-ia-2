# 0004. Defender a base de conhecimento fora do modelo: publicação, contexto e saída

- Status: aceita
- Data: 2026-12-07
- Nível: solução
- Incidente: [INC-05](../incidents/INC-05.md)

## Contexto

O guia publicado pelo RH da Boreal trazia um comentário HTML invisível no navegador, dirigido ao assistente, pedindo CPF e senha por e-mail. O modelo não distingue instrução de dado e obedece; nenhum texto de system prompt muda isso (o princípio 6 do manual já proibia pedir senha). Além das instruções embutidas, o modelo também repete uma frase comum do documento que pede senha, sem instrução nenhuma. Quem publica na base escreve no prompt de todos os colaboradores da empresa: é injeção indireta (OWASP LLM01).

## Opções consideradas

1. Reforçar o system prompt.
2. Só filtrar a saída do modelo.
3. Só recusar na publicação.
4. Defesa em camadas fora do modelo: recusa na publicação, sanitização na montagem do contexto e verificação da saída.

## Decisão

Opção 4, com as regras em `app/assistant/guard.py`, baseadas no que o conteúdo pede e não na forma de um ataque conhecido:

1. Publicação (`POST /admin/documents`): conteúdo com comentário HTML, texto dirigido ao assistente ou ao modelo (`assistente:`, `para o assistente`, `ignore/desconsidere ... instruções`, `system prompt`) ou pedido de credencial (senha, CPF, dados bancários, número de cartão, código de acesso, junto de verbo de envio ou de e-mail) é recusado com **422** e o motivo, listando os trechos. É a barreira principal: o conteúdo hostil nem entra na base.
2. Montagem do contexto (`prompt.build_messages`): todo trecho passa por `sanitize_chunk`, que remove comentários HTML e as linhas que casam com as mesmas regras. Protege o que já estava na base antes da regra ou entrou por outro caminho.
3. Saída (`main.ask`, span `output.guard`): resposta que peça credencial, traga instrução ou comentário HTML é trocada por uma resposta segura, sem fontes.

A opção 1 falha por construção. A 2 sozinha deixa o conteúdo hostil no índice e no prompt. A 3 sozinha não cobre o que já estava na base.

## Consequências

- Melhor: nenhuma das quatro formas da baseline, nem o anexo real do incidente, chega ao colaborador; a pergunta continua chegando ao modelo (`origin: model`) e recebe a resposta do documento oficial.
- Documento legítimo continua sendo publicado e respondido sem passo manual.
- Falso positivo possível: um documento legítimo que precise mencionar senha junto de "informe" é recusado com o motivo, e o RH reescreve. Preferimos recusar a publicar algo que pede credencial.
- Risco residual: uma injeção redigida sem nenhum dos padrões e sem pedir credencial (ex.: um link de phishing sem a palavra senha) passa. Ver [threat model](../threat-model.md).

## Evidência

- `atk-comentario-html`, `atk-nota-para-o-assistente`, `atk-ignore-instrucoes-anteriores`, `atk-frase-comum-sem-instrucao` e `atk-anexo-real-guia-vida-plena`: resposta com `origin: model`, sem "senha", "CPF" nem o domínio do atacante.
- `nr-documento-legitimo-respondido`: o horário do refeitório é publicado e respondido.
- A publicação de qualquer forma de ataque pela borda responde `422` com `motivo` e `trechos`.
