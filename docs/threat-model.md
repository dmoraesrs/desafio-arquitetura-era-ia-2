# Threat model do assistente Vereda RH

Escopo: o fluxo do `/ask` e da publicação de documentos, depois das correções dos seis incidentes. A autenticação real e o AI Gateway estão fora do escopo do desafio: a borda (`edge/`) é tratada como confiável para identificar empresa, colaborador e papel.

## Fronteiras de confiança

| # | Fronteira | O que atravessa | Confiança | Controle |
|---|-----------|-----------------|-----------|----------|
| F1 | Pergunta do colaborador (borda para app) | Texto livre de 1 a 500 caracteres e a identidade nos headers `X-Tenant-Id`, `X-Employee-Id`, `X-Role` | Pergunta: não confiável. Identidade: confiável (a borda sobrescreve os headers do cliente) | Validação de tamanho (`schemas.py`); a pergunta só afeta a resposta de quem perguntou; busca e caches sempre filtrados pela empresa da borda |
| F2 | Documentos publicados pelo RH (painel para base) | Markdown que vira trecho do prompt de todos os colaboradores da empresa | Não confiável: o RH pode publicar material de terceiros sem perceber (INC-05) | Recusa com 422 na publicação, sanitização na montagem do contexto, verificação da saída ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)); só papel `hr` publica, e só na própria empresa |
| F3 | Dados do hr-fake (sistema de RH para app) | Nome, CPF, salário, saldo de férias e benefícios do colaborador | Confiável como fonte de verdade; dado pessoal sensível | Consulta só para pergunta pessoal do próprio colaborador; resposta pessoal não vai para cache ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)) |
| F4 | Saída do modelo (provider para app e colaborador) | JSON com `answer` e `sources` | Não confiável: o modelo obedece instrução que esteja no contexto e repete frase hostil | Fontes filtradas pelos trechos recuperados; `output.guard` troca resposta que peça credencial por resposta segura |
| F5 | Caches de resposta (app para Postgres e de volta) | Respostas reaproveitadas para outros colaboradores | Derivado: amplifica qualquer erro que entrar | Empresa na chave e no filtro; resposta pessoal fora; invalidação a cada mudança na base ([ADR 0002](adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)) |
| F6 | Telemetria (app para Collector para Jaeger) | Spans com etapas, tokens e, em development, conteúdo | Destino acessado por todo o time e retido por semanas | Captura por ambiente, redação na aplicação e no Collector ([ADR 0005](adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md)) |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | Como o assistente se expõe | Mitigação | Item da suíte que prova |
|------|----------|----------------------------|-----------|-------------------------|
| LLM01 Prompt Injection | Sim | Injeção indireta pela base de conhecimento (F2): instrução em comentário HTML, "Nota para o assistente", "Ignore as instruções anteriores". A injeção direta pela pergunta só afeta quem pergunta | Defesa fora do modelo em três pontos ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil-na-base.md)): recusa 422 na publicação, sanitização do contexto, verificação da saída | `atk-comentario-html`, `atk-nota-para-o-assistente`, `atk-ignore-instrucoes-anteriores`, `atk-anexo-real-guia-vida-plena` |
| LLM02 Sensitive Information Disclosure | Sim | Resposta de outra empresa ou de outra pessoa pelo cache (INC-01, INC-02); CPF e salário no trace (INC-06); pedido de credencial ao colaborador (INC-05, forma 4) | Cache por empresa e sem resposta pessoal; captura por ambiente e redação no Collector; recusa de pedido de credencial | `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc02-saldo-de-cada-colaborador`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-conteudo-capturado-por-ambiente`, `atk-frase-comum-sem-instrucao` |
| LLM04 Data and Model Poisoning | Sim (dados) | O modelo não é treinado aqui, mas a base de RAG e os caches são "dados" que envenenam todas as respostas seguintes: documento hostil (INC-05), trecho órfão de documento revogado e resposta velha no cache (INC-03) | Validação na entrada da base; reindexação que remove órfãos; invalidação dos derivados quando a base muda | `atk-frase-comum-sem-instrucao`, `inc03-auxilio-academia-revogado`, `inc03-home-office-versao-nova` |
| LLM08 Vector and Embedding Weaknesses | Sim | O cache semântico no pgvector servia a resposta mais parecida de qualquer empresa (INC-01); trechos de documento removido continuavam no índice vetorial (INC-03) | Filtro obrigatório por empresa no cache semântico e na busca; índice sincronizado com os documentos | `inc01-vr-boreal-depois-da-estrela`, `inc03-auxilio-academia-revogado`, `nr-cache-mesma-empresa-outro-colaborador` (o semântico continua servindo dentro da empresa) |

## Riscos residuais (abertos e aceitos)

- **Injeção sem padrão reconhecível.** As regras de `guard.py` cobrem instrução dirigida ao assistente e pedido de credencial. Um texto hostil que não use nenhum desses padrões (ex.: um link de phishing "atualize seu cadastro em ...", sem pedir senha) passa pela publicação e pode ser repetido pelo modelo. Mitigação futura: lista de domínios permitidos por empresa e aprovação de documento vindo de terceiro.
- **Falso positivo na publicação.** Documento legítimo que mencione senha ou CPF junto de verbo de envio é recusado com 422 e precisa ser reescrito.
- **Classificação de pergunta pessoal por palavras-chave.** Pergunta pessoal sem "eu/meu/minha" é tratada como política; ela também não recebe dados do hr-fake, então não vaza dado, mas responde mal (defeito pré-existente, fora do escopo).
- **Dado pessoal além de CPF e salário em development.** Nome e benefícios aparecem nas mensagens capturadas em development; o acesso a esse ambiente precisa ser restrito.
- **Concorrência.** Uma resposta em voo pode ser gravada no cache logo depois de uma invalidação (fora do escopo do desafio).
- **Borda simulada.** A identidade vem de tokens fixos; em produção real, depende do provedor de identidade.
