## Resumo

<!-- Descreva de forma clara e concisa o que foi alterado e qual problema resolve. -->

## Tipo de mudança

- [ ] `feat` — Nova funcionalidade
- [ ] `fix` — Correção de bug
- [ ] `refactor` — Refatoração sem mudança de comportamento
- [ ] `perf` — Melhoria de desempenho
- [ ] `test` — Adição ou ajuste de testes
- [ ] `docs` — Documentação
- [ ] `ci` / `build` / `chore` — Infraestrutura, CI/CD ou manutenção

## Escopo afetado

- [ ] `apps/backend`
- [ ] `apps/geocoding-api`
- [ ] `apps/ingestion`
- [ ] `apps/ml-worker`
- [ ] `apps/frontend`
- [ ] `packages/ml-core`
- [ ] `packages/geocoding-client`
- [ ] `packages/logging-config`
- [ ] Infraestrutura / CI / Documentação raiz

## Como testar

<!-- Liste os comandos executados e os cenários validados localmente. -->

## Checklist

- [ ] O título do PR e todos os commits da branch seguem Conventional Commits em português (`<tipo>(<escopo>): <resumo>`)
- [ ] `ruff check .` e `ruff format --check .` passam sem erros
- [ ] `ty check` passa sem diagnósticos nos pacotes/apps afetados
- [ ] `pytest` passa com novos testes cobrindo a alteração (quando aplicável)
- [ ] Documentação e docstrings atualizadas (quando aplicável)
