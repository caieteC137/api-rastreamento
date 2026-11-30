# Contexto e rastreabilidade

Foram lidos os 10 arquivos fornecidos: DAS, RFS, JSON Architectetto, três PDFs de templates de DAS/RFS/OpenAPI, dois modelos de artigo DOCX e duas apresentações PPTX. Os modelos acadêmicos orientam a apresentação e a futura documentação do trabalho; não acrescentam regras de negócio à API. Os originais foram preservados.

O DAS e o RFS estabelecem uma API de unidades físicas de produtos de uma única organização. O lote é um atributo; não representa estoque quantitativo. Planejar destino registra uma intenção. Apenas SAIDA e CHEGADA alteram o estado físico. Um produto em transporte não tem localização atual confirmada. A chegada a CLIENTE também é NO_LOCAL, permitindo retorno posterior.

Embora não exista `openapi.yaml` entre os documentos originais, o JSON Architectetto contém o contrato completo em `payload.moduleNotes.service_definition`. Esse contrato foi recuperado para `app/openapi.json` e `openapi.yaml`. Os schemas, paths, operações e permissões foram preservados. Apenas `servers` passou a usar `/api/v1`, para funcionar na mesma origem da UI. O teste de contrato confere paths e components contra o contrato original preservado em `tests/fixtures/openapi-original.json`, extraído do JSON Architectetto. Assim, os testes não dependem dos documentos externos à pasta do projeto.

O pedido atual acrescenta uma UI básica ao MVP descrito como backend nos documentos. A entrega usa HTML/CSS/JavaScript nativos para testar as rotas; não cria um sistema separado de estoque, dashboard ou autenticação própria.

| Requisito | Implementação | Evidência automatizada |
| --- | --- | --- |
| RF-001 | Cadastro de local, código único, Location | Jornada e teste de duplicidade/validação |
| RF-002 | Cadastro de produto e CADASTRO atômicos | Domínio, jornada e rollback no cadastro |
| RF-003 | Lista/detalhe com filtros AND e paginação | Jornada, filtros inválidos/vazios e exclusão de trânsito por local |
| RF-004 | Plano, substituição, remoção, no-op e versão | Domínio e teste de planejamento |
| RF-005 | Saída deriva origem/destino e limpa local atual | Domínio, jornada, transições e corrida |
| RF-006 | Chegada confirma destino e limpa plano | Domínio e jornada J-01 com retorno |
| RF-007 | Produto e último evento no mesmo snapshot | Jornada e transação REPEATABLE READ |
| RF-008 | Histórico/detalhe, pertencimento e filtros temporais | Jornada, intervalo inclusivo e evento de outro produto |
| RF-009 | JWT/JWKS e autorização em todas as rotas de negócio | Assinatura, expiração, algoritmo, audiência, emissor, nbf, perfis e replay |
| RF-010 | Chave por sub/método/path, replay 24h | Reenvio, corpo diferente, corrida, expiração e rollback |
| RF-011 | Autoria, sequência, dados anteriores, histórico imutável | Domínio, rollback e trigger/rotas sem edição/exclusão |
| RF-012 | Lista/detalhe de locais e filtros | Jornada, paginação e filtros de código/tipo |

| Regra | Como foi atendida |
| --- | --- |
| RN-01 | Padrões/limites na validação, códigos únicos no banco; nenhuma edição/exclusão |
| RN-02 | Estado inicial e CHECKs relacionais de NO_LOCAL/EM_TRANSITO |
| RN-03 | Plano apenas NO_LOCAL, destino diferente, null remove, no-op sem evento |
| RN-04/05 | Transições e origem/destino derivados no domínio |
| RN-06 | Fuso obrigatório, UTC, futuro/ordem física validados; planos não entram na comparação física |
| RN-07 | Autor vem do token; campos extras recusados; histórico protegido no banco |
| RN-08/10 | Snapshot por requisição, paginação, filtros exatos AND e ordenação estável |
| RN-09 | Transação única, row lock e versão esperada |
| RN-11 | Permissão assinada verificada por operação, inclusive em replay |
| RN-12 | Fingerprint do JSON com chaves ordenadas, arrays preservados, replay antes da versão |

## Verificação nesta sessão

Executados localmente: 16 testes de domínio/contrato/autenticação/validação, lint e formatação Ruff, compilação de Python, verificação sintática do JavaScript e shell e `docker compose config --quiet`. A UI foi carregada no navegador com transporte simulado: as 11 operações, os campos, a geração da chave, os headers, o JSON e a exibição de erro foram verificados; isso não é um teste E2E do backend. Os testes de JWT e schemas usaram dependências já presentes no cache local, pois o acesso ao PyPI falhou por DNS; isso não substitui instalar e testar o conjunto completo fixado em `pyproject.toml`.

Docker não pôde acessar o daemon neste ambiente. A aplicação completa, migrações e testes de integração com PostgreSQL precisam ser executados pelos comandos do README ou pela CI. A suíte foi fornecida; não há alegação de homologação nem de execução bem-sucedida desses testes nesta sessão.

## Pendências para homologação

- Validar as dependências fixadas e seu conjunto transitivo por instalação, testes e auditoria.
- Executar integração/contrato e smoke em PostgreSQL real; testar o papel restrito de runtime.
- Medir NFR-02/03 com 100 mil produtos, 1 milhão de eventos, 50 req/s por 30 minutos e ao menos 30 sujeitos; medir p95 e erro. Fazer stress/endurance conforme DAS.
- Ensaiar NFR-05/06: disponibilidade, RPO 24 h, RTO 4 h, backup e restauração.
- Definir provedor real de identidade, TLS, responsáveis, retenções e ambiente de produção.
- Implantar infraestrutura de observabilidade/alertas/traces, scanners de imagem, SBOM, DAST e Sonar quando existirem os serviços correspondentes. A CI local cobre testes, lint, SAST e SCA; não declara esses serviços implantados.

Não foram incluídos GPS, mapas, IoT, rotas múltiplas, ETA, ERP específico, login próprio, multiempresa, edição/exclusão de histórico nem correções de eventos, conforme o escopo do RFS.

## Referências técnicas consultadas

- [FastAPI: modelos de query e rejeição de campos extras](https://fastapi.tiangolo.com/tutorial/query-param-models/)
- [SQLAlchemy: isolamento de transações PostgreSQL](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html#transaction-isolation-level)
- [PyJWT: validação e chaves públicas](https://pyjwt.readthedocs.io/en/stable/usage.html)
