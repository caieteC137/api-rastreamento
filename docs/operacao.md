# Operação local e preparação para homologação

## RB-01 — Banco indisponível

Verifique `docker compose ps` e `docker compose logs db api`. A readiness e as operações dependentes do banco devem retornar 503. Não registre sucesso sem commit. Restabeleça a conexão e execute `python scripts/smoke.py`. Para recuperar uma intenção cujo resultado se perdeu, reenvie a mesma chave e corpo; não crie outra movimentação apenas porque houve timeout.

## RB-02 — Latência e locks

Consulte logs correlacionados e as métricas autenticadas em `/metrics`. A API usa pool de até 10 conexões, timeout de conexão/pool de 2 s, statement timeout de 2 s, lock timeout de 1 s e idle-in-transaction timeout de 3 s. O último limita transações abandonadas; **não é um limite total de duração de transação**. Analise `pg_stat_activity`, `pg_locks` e planos antes de criar índices ou aumentar réplicas. Duas escritas na mesma versão não podem ambas confirmar.

## RB-03 — Identidade e chaves

Tokens válidos exigem emissor/audiência esperados e permissão da operação. Para uma nova chave, publique o JWKS antes de emitir tokens com o novo kid; mantenha a anterior durante o tempo de vida dos tokens e cache. Timeout JWKS de 2 s, cache de até 15 min e intervalo mínimo de 5 s para refresh forçado. Sem chave confiável válida, a API retorna 503; assinatura/claim inválida retorna 401. O emissor demo troca a chave ao reiniciar; obtenha um token novo.

## RB-04 — Backup e restauração

Exemplo de backup local, sem imprimir credenciais:

```bash
mkdir -p backups
docker compose exec -T db pg_dump -U migrator -d rastreamento -Fc > backups/rastreamento.dump
```

Verifique o código de saída e o arquivo antes de considerar o backup válido. Em produção, criptografe e armazene fora do host. A política proposta no DAS é diária, 30 dias de retenção; os logs têm proposta de 90 dias. Essas tarefas e retenções não são agendadas automaticamente por este projeto.

Restaure primeiro em um banco isolado. Use `pg_restore --exit-on-error --no-owner` com as credenciais de migração e confirme as permissões de runtime. Valide quantidade de locais/produtos/eventos, FKs, sequência, invariantes de estado e replay das chaves ainda válidas. Meça perda de dados e duração. Só depois planeje a troca de conexão e liberação gradual. Nunca ensaie restauração sobrescrevendo o banco em uso.

## RB-05 — Release e rollback

Faça backup, rode testes, aplique migrações com a conta de migração e suba a versão da API. O Compose aguarda o término bem-sucedido da migração antes de iniciar a API. Retorne à imagem anterior somente se ela for compatível com o schema atual. A migração inicial recusa downgrade destrutivo. Não remova volumes como parte de rollback.

## Idempotência expirada

Replays só valem 24 h desde a confirmação. A aplicação substitui a entrada expirada quando a mesma chave é reutilizada. Para evitar crescimento indefinido, agende a limpeza abaixo usando uma conta de manutenção com DELETE somente nessa tabela:

```sql
DELETE FROM idempotencia WHERE "expiraEm" <= now();
```

Em grandes volumes, execute em lotes. Não apague movimentações. A limpeza deve respeitar transações em andamento; a reutilização da chave é protegida por lock transacional.

## Limites da entrega local

O Compose destina-se a desenvolvimento. O emissor demo permite obter qualquer perfil sem login e é publicado somente em loopback; remova-o da implantação real. A quota funciona por processo; múltiplas réplicas/workers exigem gateway/contador compartilhado. Não há fila offline, HA, sincronização com ERP, correção de fatos físicos nem failover automático. As metas de carga, disponibilidade, backup e recuperação dependem de homologação e medição, conforme o DAS.
