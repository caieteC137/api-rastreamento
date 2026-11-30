# API de Rastreamento de Produtos

Implementação do Desafio 1 da equipe ScriptsBoys, baseada no DAS, RFS e contrato OpenAPI recuperado do arquivo `ScriptsBoys_Desafio_1_Architectetto.json`. As 11 operações de negócio seguem `/api/v1`. A interface em `/` é um console básico solicitado para testar essas operações.

Para executar o projeto, clone o repositório e rode os comandos deste README na pasta `api-rastreamento`.

```bash
git clone https://github.com/caieteC137/api-rastreamento.git
cd api-rastreamento
```

## Executar localmente

Pré-requisitos: Python 3.11+ para gerar a configuração, Docker Engine/Desktop funcionando e Docker Compose v2. O primeiro build precisa de acesso à internet.

```bash
python scripts/setup_local.py
docker compose up --build -d
docker compose logs -f api migrate
```

Abra **http://localhost:8080**. A página carrega as operações do mesmo contrato OpenAPI usado pelo backend. Clique em **Obter token local** com o perfil ADMIN e teste as rotas. O botão só aparece em desenvolvimento. Também estão disponíveis Swagger UI em `/docs`, contrato JSON em `/openapi.json` e o contrato YAML versionado em `openapi.yaml`. O console usa apenas arquivos locais; Swagger UI usa o CDN padrão do FastAPI.

O Compose inicia PostgreSQL, aplica a migração com a conta `migrator`, inicia uma identidade RS256/JWKS de teste e a API com a conta restrita `rastreamento_app`. O banco não publica porta. API e identidade publicam somente no loopback. As duas senhas são aleatórias, ficam no `.env` ignorado pelo Git e não são exibidas pelo script. Reexecutar o script preserva o arquivo existente.

```bash
python scripts/smoke.py  # Jornada J-01 via HTTP, com dados fictícios novos
docker compose down     # Para os serviços e preserva os dados
```

O volume `postgres-data` mantém os registros entre reinícios. Não remova esse volume para atualizar o código. Alterar as senhas no `.env` não altera automaticamente as senhas de um banco já inicializado.

## Testar a jornada na interface

1. Obtenha um token ADMIN e cadastre `FAB-01` como FABRICA e `CD-01` como CENTRO_DISTRIBUICAO.
2. Cadastre um produto com código único e o UUID de FAB-01 em `localInicialId`. A resposta começa na versão 1.
3. Defina o UUID de CD-01 em `destinoId`, com `versaoEsperada: 1`. O produto continua na fábrica, agora na versão 2.
4. Registre SAIDA com versão 2 e horário atual com fuso. O produto fica EM_TRANSITO, `localAtualId: null`, versão 3.
5. Registre CHEGADA com versão 3 e horário atual. O produto fica NO_LOCAL em CD-01, versão 4, sem próximo destino.
6. Consulte rastreamento e histórico: CADASTRO, DESTINO_ALTERADO, SAIDA, CHEGADA.

A interface preenche os últimos UUIDs e a versão ao carregar um exemplo. Confira esses valores, em especial ao trocar de produto. **Recarregar exemplo** atualiza o horário da movimentação. Para uma nova escrita, use **Nova chave**; para reenviar a mesma intenção, mantenha corpo e chave. Repetir a mesma chave com corpo alterado retorna 409.

Troque o perfil para OPERADOR ou CONSULTA para verificar as permissões. CONSULTA só lê; OPERADOR também cria produtos, planeja e movimenta; ADMIN também cadastra locais. A API não oferece login nem cadastro de usuários. O serviço `dev/identity.py` emite tokens descartáveis apenas para teste e gera uma chave nova a cada reinício. Nesse caso, obtenha outro token; pode haver até 5 segundos de espera para atualizar o JWKS.

## Rotas

| Método | Caminho após `/api/v1` | Permissão |
| --- | --- | --- |
| POST | `/locais` | `locais:escrever` |
| GET | `/locais` | `rastreamento:ler` |
| GET | `/locais/{localId}` | `rastreamento:ler` |
| POST | `/produtos` | `produtos:escrever` |
| GET | `/produtos` | `rastreamento:ler` |
| GET | `/produtos/{produtoId}` | `rastreamento:ler` |
| PUT | `/produtos/{produtoId}/destino` | `movimentacoes:escrever` |
| POST | `/produtos/{produtoId}/movimentacoes` | `movimentacoes:escrever` |
| GET | `/produtos/{produtoId}/movimentacoes` | `rastreamento:ler` |
| GET | `/produtos/{produtoId}/movimentacoes/{movimentacaoId}` | `rastreamento:ler` |
| GET | `/produtos/{produtoId}/rastreamento` | `rastreamento:ler` |

POST e PUT exigem `Idempotency-Key` UUID. Todas as respostas têm `X-Correlation-Id`; 201 inclui `Location`. Validação estrutural retorna 400, regras de destino/horário retornam 422, conflitos retornam 409, falha de banco/identidade retorna 503. Campos desconhecidos no corpo e na query são rejeitados. Escritas aceitam JSON até 16 KiB. Horários exigem fuso e retornam UTC.

Filtros são exatos e combinados por AND. Paginação começa em 1, padrão de 20 itens, máximo de 100. A coleção em `postman/rastreamento.postman_collection.json` contém as 11 operações; preencha o token, UUIDs e versão nas variáveis. Para testar replay no Postman, substitua `{{$guid}}` por uma chave fixa.

## Organização

```text
app/domain.py       Regras de estado, versão, horários e eventos, sem HTTP ou SQL
app/schemas.py      Validação de entradas e filtros
app/service.py      Casos de uso e transação de escrita
app/repository.py   SQLAlchemy Core, PostgreSQL, locks e consultas consistentes
app/auth.py         Assinatura RS256, JWKS, claims e quota
app/middleware.py   Permissões, limites, correlação, métricas e erros
app/main.py         Rotas e composição da aplicação
app/static/         Console HTML/CSS/JS sem framework
migrations/         Migração Alembic versionada
tests/              Domínio, contrato, segurança e integração
```

Uma transação grava estado, evento e resultado idempotente. O advisory lock transacional reserva a intenção; `SELECT FOR UPDATE` serializa alterações de um produto; `versaoEsperada` impede sobrescritas. Replay autenticado/autorizado ocorre antes da comparação de versão. Respostas ficam por 24 horas; reutilizar uma chave expirada substitui seu registro. A remoção periódica dos registros expirados está no runbook.

Leituras usam REPEATABLE READ, incluindo contagem/itens e produto/último evento. O banco contém CHECKs, FKs e índices; o histórico tem trigger de imutabilidade e o runtime não recebe UPDATE/DELETE de eventos. Nenhuma rota altera ou exclui cadastros ou histórico.

## Testes e verificações

```bash
python -m venv .venv
source .venv/bin/activate
pip install '.[dev]'
python -m unittest tests.test_domain tests.test_contract tests.test_auth tests.test_validation -v
ruff check app dev migrations scripts tests
ruff format --check app dev migrations scripts tests
pytest --cov --cov-report=term-missing
```

Para integração, defina `TEST_DATABASE_URL` para um PostgreSQL de testes, usando `postgresql+psycopg://...`. A credencial precisa criar schemas e funções. Cada teste cria um schema aleatório, aplica a migração e remove apenas esse schema ao terminar. Sem essa variável, os testes de integração são explicitamente pulados. Não aponte para produção.

```bash
export TEST_DATABASE_URL='postgresql+psycopg://usuario:senha@localhost:5432/rastreamento_test'
pytest --cov --cov-report=term-missing
```

A CI executa lint/formatação, testes com PostgreSQL real, cobertura de ramos do domínio com gate de 80%, validação OpenAPI e respostas, Bandit, auditoria de dependências e smoke com Compose/JWT/JWKS reais. A integração verifica concorrência, idempotência, expiração, rollback injetado, filtros, permissões, histórico imutável e mapeamento de indisponibilidade. Consulte `docs/contexto-e-requisitos.md` para rastreabilidade e limitações da validação nesta sessão.

## Configuração fora do Compose

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | PostgreSQL com driver `postgresql+psycopg`; runtime e migrações usam credenciais distintas |
| `JWT_ISSUER` | Emissor esperado, comparado exatamente com `iss` |
| `JWT_AUDIENCE` | Audiência esperada em `aud` |
| `JWKS_URL` | Endpoint de chaves públicas, timeout de 2 s, cache por até 15 min |
| `APP_ENV` | `production` por padrão; `development` permite HTTP local |
| `DEMO_TOKEN_URL` | Opcional e exclusivo de desenvolvimento; URL do emissor local para o console |

A API aceita exclusivamente RS256, exige `exp`, `iss`, `aud`, `sub` e valida `nbf` quando presente. A claim `permissions` contém as permissões; o nome de um papel não concede acesso por si só. Fora de desenvolvimento, emissor e JWKS exigem HTTPS e a URL de tokens demo é recusada. Não há CORS na API; o console compartilha a origem. A identidade demo permite apenas as duas origens locais explicitadas no Compose.

Quota: 120/minuto por sujeito autenticado e 30/minuto por IP sem token válido, janela fixa UTC. **A configuração local usa um processo de API**; o contador em memória precisa ir para um gateway único/compartilhado antes de usar múltiplos processos ou réplicas. Logs JSON não incluem tokens, payloads ou observações; o sujeito é representado por hash. `/metrics` exige leitura; `/health/live` e `/health/ready` informam apenas saúde. Restrinja endpoints de gestão no proxy de produção.

Produção exige identidade real, TLS no proxy, auditoria de dependências/imagens, retenções, backups externos e ensaios de restauração/carga. Os objetivos de disponibilidade, desempenho e recuperação do DAS ainda precisam de medição no ambiente real. Procedimentos locais e pendências estão em `docs/operacao.md`.
