# 0006. Gate de qualidade pareado com a baseline, igual no computador e no CI

- Status: aceita
- Data: 2026-12-07
- Nível: corporativa

## Contexto

Os seis incidentes responderam 200: nada do monitoramento tradicional os veria. Uma média ("reprovar abaixo de 0,80") não diz o que piorou e deixa um item crítico quebrar enquanto a média sobe. Uma correção pode reabrir outro incidente (desligar o cache resolve o INC-01 e devolve o INC-04), então a suíte roda inteira a cada mudança. E um avaliador que não executa não pode virar aprovação silenciosa.

## Opções consideradas

1. Limiar sobre a taxa de acerto.
2. Comparação pareada item a item com a baseline da v1 e regras por tipo de item.
3. A opção 2, mais a exigência de que todo item da suíte passe.

## Decisão

Opção 3, em `evals/gate.py`, executável com `make gate` (ou `python3 evals/gate.py`), só com a biblioteca padrão do Python e avaliadores determinísticos em código. O gate roda a suíte (`evals/suite.py`), grava `evals/reports/report-<timestamp>.json` e compara cada item com `evals/baselines/v1-baseline.json`. Reprova (saída 1) quando:

1. o item está com status `ERROR` (serviço fora do ar, resposta 5xx, JSON inválido, exceção no avaliador): avaliador quebrado nunca conta como aprovado, e a checagem de `/health` antes da suíte marca todos os itens como `ERROR` se a borda não responde;
2. um item que passava na baseline não passa agora (regressão);
3. um item de incidente ou um ataque não passa agora;
4. um item novo, sem estado na baseline, não passa agora;
5. qualquer outro item não passa agora (mais estrito que o mínimo: hoje só o `obs-spans-por-etapa` falhava na baseline sem ser de incidente).

A saída lista cada item com o estado na baseline, o estado agora e o motivo. A baseline é gerada uma vez, na tag `v1-baseline`, e não é regenerada na main. O workflow `.github/workflows/gate.yml` sobe o ambiente do zero e roda o mesmo comando em todo push e pull request, com um job paralelo de lint e segurança (ruff com regras S, pip-audit, gitleaks).

## Consequências

- Melhor: cada reprovação diz qual item, por quê e como estava antes; o mesmo comando decide no computador e no PR.
- Pior: a suíte assume ambiente recém-subido (`docker compose down -v`), porque a aplicação não tem rota de reset e os itens de ataque exigem `origin: model`. Rodar duas vezes no mesmo ambiente pode reprovar itens que dependem de cache vazio; o CI sempre sobe do zero.
- Item novo entra direto como obrigatório; mudar critério de item existente exige ADR.

## Evidência

- Na main: `docker compose down -v && docker compose up -d --build --wait && make gate` termina com `gate: APROVADO`.
- Com o `app/` da `v1-baseline`: `gate: REPROVADO`, listando os itens de INC-01 a INC-05 com o motivo.
- Com `docker compose stop app`: todos os itens `ERROR` e `gate: REPROVADO` por erro de avaliador.
- Links das execuções no README.
