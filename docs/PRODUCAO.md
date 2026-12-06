# Operação do Pandora em produção

## Arquitetura

O Compose executa Caddy como entrada HTTPS, Gunicorn para o Django e PostgreSQL 17. A interface e a API compartilham o domínio. O banco e a API só recebem tráfego na rede do Compose. Os volumes nomeados guardam banco, anexos e certificados. O usuário `pandora_app` administra apenas a base da aplicação. A API roda no contêiner com usuário de sistema sem privilégios e escreve em `/tmp` e no volume de mídia.

## Configurar e iniciar

Requisitos do servidor: Docker com Compose v2, domínio apontado para o servidor e portas TCP 80 e 443 disponíveis para o Caddy. Em instalações restritas à rede interna, configure a emissão e a confiança do certificado adequado à sua infraestrutura.

1. Copie `.env.production.example` para `.env.production` na raiz. Restrinja a leitura do arquivo à conta que administra o deploy.
2. Defina `PANDORA_DOMAIN` com o hostname, sem protocolo ou porta. Gere valores independentes para `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD` e `DB_PASSWORD`. Execute `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` uma vez para cada valor.
3. Valide a configuração e levante a pilha.

```bash
docker compose --env-file .env.production config --quiet
docker compose --env-file .env.production up -d --build --wait
docker compose --env-file .env.production ps -a
```

O serviço `migrate` executa a verificação de implantação do Django, aplica as migrações e prepara a tabela de cache. Após terminar com sucesso, libera a inicialização da API. Consulte `/api/health/` pelo domínio HTTPS para confirmar a conexão com o PostgreSQL. O HSTS se aplica ao hostname do aplicativo. Subdomínios e inscrição em preload dependem da política do domínio adotado.

Em uma instalação vazia, crie o primeiro administrador no terminal.

```bash
docker compose --env-file .env.production exec api python manage.py createsuperuser
```

Para uma base existente, restaure um backup homologado em ambiente isolado primeiro. O script de inicialização do PostgreSQL cria a conta e a base somente quando o volume está vazio. Para trocar a senha depois, altere a senha da conta no banco e atualize a configuração da API na mesma janela.

## Integrações e rotinas

| Recurso | Operação |
| --- | --- |
| Revisões periódicas | Agende `docker compose --env-file .env.production exec -T api python manage.py generate_preventive_orders` diariamente por cron, systemd timer ou ferramenta equivalente. |
| Campanhas agendadas | Configure host, credenciais, TLS e remetente SMTP. Valide o envio com um destinatário controlado. Em seguida, agende `docker compose --env-file .env.production exec -T api python manage.py send_scheduled_campaigns` na cadência desejada. |
| Sessões administrativas | Agende `docker compose --env-file .env.production exec -T api python manage.py clearsessions` periodicamente para remover sessões expiradas. |
| Endereços e frete | Confira a origem real do depósito, as coordenadas e os valores comerciais. Habilite `GEOCODING_ENABLED` apenas com `GEOCODING_SEARCH_URL` configurado. Use um provedor OSRM aprovado em `FREIGHT_ROUTING_URL`. O mapa usa um traçado de referência se a rota viária estiver indisponível. A consulta de CEP usa BrasilAPI e os mapas de fundo usam OpenStreetMap. |
| Assistente de IA | Configure `AI_ENABLED`, a chave e o modelo quando o provedor estiver aprovado. Valide o acesso aos manuais e o comportamento com e sem resposta do provedor. |

Em **Logística → Roteiros**, o encarregado informa o dia, a janela de trabalho e os motoristas disponíveis. O sistema sugere grupos de entregas e de coletas conforme o peso, a capacidade, a agenda e as coordenadas que estiverem disponíveis. Os horários já marcados têm prioridade e mantêm o agendamento. Os horários flexíveis são estimativas de planejamento. O encarregado revisa e publica cada roteiro, e o motorista designado o aceita na sua conta.

Com IA habilitada, o provedor recebe identificadores numéricos das paradas, distâncias aproximadas, pesos, capacidades e tipos de operação para sugerir uma sequência. Os dados enviados excluem nomes, endereços e coordenadas. O Pandora aplica as restrições de carga e agenda antes de publicar e valida novamente as condições operacionais antes da saída. A geração por regras continua disponível quando a IA estiver desativada ou indisponível.

Em **Comercial → Sugestões de compra**, a análise reúne 90 dias de dados e calcula quantidade, prioridade e receita bruta potencial. Quando a Groq está disponível, ela recebe indicadores agregados das categorias priorizadas e devolve observações para o gestor. A tela continua apresentando os dados calculados se a observação estiver indisponível.

Para verificar a credencial e o acesso ao modelo com uma chamada sem dados da empresa, execute `python manage.py check_groq` dentro de `api` no ambiente local. Na instalação em contêiner, execute `docker compose --env-file .env.production exec api python manage.py check_groq`.

Depois do aceite, o botão de navegação abre o Google Maps com a sequência das paradas. Roteiros longos são divididos em trechos compatíveis com o celular. O Google Maps calcula o caminho viário entre os pontos. Para veículos de carga, confirme as restrições locais de circulação. [Documentação do Google Maps](https://developers.google.com/maps/documentation/urls/get-started)

O navegador usa cookie de sessão e CSRF. Integrações podem continuar usando `/api/auth/login/` e `/api/auth/refresh/` com JWT. Para anexos, use os links devolvidos pela API com a mesma autenticação da sessão ou integração.

## Backup, atualização e reversão

Faça backup da base e da mídia na mesma janela de manutenção, com gravações e tarefas agendadas pausadas. Guarde os dois arquivos fora do servidor da aplicação, com controle de acesso. O exemplo usa o usuário da aplicação para o dump.

```bash
umask 077
docker compose --env-file .env.production exec -T db sh -c '
  PGPASSWORD="$DB_PASSWORD" exec pg_dump -h 127.0.0.1 -U pandora_app -d pandora --format=custom --no-owner --no-acl
' > pandora-db.dump
docker compose --env-file .env.production exec -T api tar -C /app/media -czf - . > pandora-media.tar.gz
```

Confira cada código de saída e teste o restauro em uma instância isolada. Use `pg_restore --list` para abrir o diretório do dump e `tar -tzf pandora-media.tar.gz` para listar a mídia. Em uma atualização, preserve também a revisão anterior do código e as imagens implantadas.

Após aplicar uma revisão, valide `/api/health/`, login, um orçamento, uma inspeção e a abertura de um anexo com o grupo apropriado. Se for preciso reverter uma versão com migrações incompatíveis, restaure a base e a mídia do mesmo backup, junto com as imagens anteriores. Preserve a configuração e os volumes durante essa operação.
