# Guia de Contribuição — Meu Apê

Este documento define o fluxo de trabalho Git, as regras de revisão, a política de merge, o versionamento e os critérios de qualidade do monorepo **Meu Apê**.

---

## 1. Git Workflow: GitHub Flow

O repositório adota o **GitHub Flow**:

1. A branch **`main`** é a única branch permanente e deve permanecer sempre estável e pronta para deploy em produção.
2. **Push direto na `main` é proibido.** Toda alteração deve ser feita em uma branch curta e integrada via **Pull Request (PR)**.
3. Crie uma branch a partir da `main` atualizada seguindo o padrão `<tipo>/<escopo>-<descricao-curta>`:
   ```bash
   git checkout main
   git pull origin main
   git checkout -b feat/frontend-mapa-interativo
   ```
   Exemplos válidos:
   - `feat/backend-cache-predicao`
   - `fix/ingestion-fallback-fipezap`
   - `ci/ml-worker-retrain-action`
   - `docs/readme-arquitetura`
4. Mantenha branches curtas (idealmente de 1 a 3 dias) e sincronize com `main` usando `rebase` antes de solicitar revisão:
   ```bash
   git fetch origin
   git rebase origin/main
   ```
5. Após a aprovação do PR e dos checks obrigatórios de CI, a integração na `main` ocorre exclusivamente via **Squash and merge**, com deleção automática da branch de origem.

---

## 2. Política de Merge e Título do Pull Request

Como o repositório utiliza **Squash and merge**, o **título do Pull Request** torna-se a mensagem do commit final na `main` e alimenta automaticamente o `CHANGELOG.md` e o versionamento SemVer.

Todo título de PR deve seguir **Conventional Commits** em português (norma culta), com no máximo **72 caracteres** e sem ponto final:

```text
<tipo>(<escopo>): <resumo conciso no presente ou imperativo>
```

### Tipos permitidos

| Tipo | Uso | Impacto no SemVer |
| :--- | :--- | :--- |
| `feat` | Nova funcionalidade visível ao usuário ou serviço | Minor (`0.x.0` / `x.Y.0`) |
| `fix` | Correção de bug ou regressão | Patch (`x.y.Z`) |
| `perf` | Melhoria mensurável de desempenho | Patch (`x.y.Z`) |
| `refactor` | Reestruturação de código sem mudança de comportamento | Sem bump automático |
| `docs` | Alterações exclusivas de documentação | Sem bump automático |
| `test` | Adição ou melhoria de testes automatizados | Sem bump automático |
| `ci` | Workflows e automações de CI/CD | Sem bump automático |
| `build` | Dockerfiles, dependências e configuração de build | Sem bump automático |
| `style` | Formatação e estilo sem alteração semântica | Sem bump automático |
| `chore` | Manutenção geral e tarefas administrativas | Sem bump automático |
| `revert` | Reversão de um commit anterior | Conforme alteração |

Para mudanças incompatíveis (*breaking changes*), adicione `!` após o tipo/escopo (ex.: `feat(backend)!: altera contrato JSON de /api/v1/predict`) e descreva o impacto na seção `BREAKING CHANGE:` do corpo do PR.

### Escopos padronizados do monorepo

- Aplicações: `backend`, `geocoding-api`, `ingestion`, `ml-worker`, `frontend`
- Pacotes: `ml-core`, `geocoding-client`, `logging-config`
- Transversais: `ci`, `docker`, `docs`, `deps`, `lint`, `release`, `workflow`

---

## 3. Verificações Locais Obrigatórias

Antes de abrir ou atualizar um Pull Request, execute as verificações locais na raiz do repositório:

```bash
# Sincroniza o workspace completo
uv sync --frozen --all-packages --all-groups

# Lint e formatação (Ruff)
uv run --frozen ruff check .
uv run --frozen ruff format --check .

# Verificação de tipos (ty) e testes unitários (pytest) em todos os pacotes/apps
ROOT="$PWD"
for dir in packages/logging-config packages/geocoding-client packages/ml-core apps/geocoding-api apps/backend apps/ingestion apps/ml-worker; do
  (cd "$dir" && "$ROOT/.venv/bin/ty" check --python "$ROOT/.venv" . && "$ROOT/.venv/bin/pytest")
done
```

---

## 4. Versionamento e Deploy Contínuo

- **Versionamento único (SemVer):** o monorepo compartilha uma versão única declarada no [pyproject.toml](pyproject.toml) raiz e gerenciada automaticamente pelo **Release Please** (`.github/workflows/release-please.yml`).
- A cada merge na `main`:
  1. Os workflows de **CD** disparam o deploy contínuo dos serviços atualizados em produção.
  2. O **Release Please** cria ou atualiza um *Release PR* acumulando o `CHANGELOG.md` e o incremento de versão conforme os commits semânticos.
  3. Ao aprovar e fazer merge do *Release PR*, o GitHub gera automaticamente a tag `vX.Y.Z` e a respectiva GitHub Release.
- Para promover oficialmente a versão `1.0.0` no lançamento, basta incluir `Release-As: 1.0.0` no rodapé de um commit/PR na `main`.

---

## 5. Configuração Recomendada no GitHub (Mantenedores)

Para aplicar integralmente este fluxo no repositório remoto:

1. **Settings → General → Pull Requests:**
   - Habilitar apenas **Allow squash merging** (com padrão *Pull request title and description* ou *Pull request title*).
   - Desabilitar *Allow merge commits* e *Allow rebase merging*.
   - Habilitar **Automatically delete head branches**.
2. **Settings → Rules → Rulesets (nova regra para `main`):**
   - **Restrict deletions** e **Block force pushes**.
   - **Require a pull request before merging** (mínimo de 1 aprovação, *Dismiss stale pull request approvals when new commits are pushed* e *Require review from Code Owners*).
   - **Require status checks to pass** selecionando:
     - `PR Title (Conventional Commits)`
     - `Lint & Format (Ruff)`
     - `Typecheck & Tests`
3. **Settings → Actions → General → Workflow permissions:**
   - Habilitar **Allow GitHub Actions to create and approve pull requests** (necessário para o `release-please`).
