# Relatório de refatoração do Pandora

**Entrega de 2 de dezembro de 2026.** Trabalho local a partir da revisão `9f89aee` da branch `main` de `Felipe-Parolin/PANDORA`.

## Interface e experiência de uso

- Criei uma identidade de oficina para o Pandora. Verde-petróleo na navegação, superfícies claras e acentos em cobre definem a hierarquia. As fontes Inter e Archivo são servidas pela própria aplicação. A fotografia ilustrativa da oficina foi gerada para o login e otimizada em WebP.
- Refiz a tela de acesso, a navegação lateral, o menu móvel, o cabeçalho e o perfil. O menu agrupa operação, cadastros e gestão e usa as mesmas permissões das rotas. O login devolve o usuário ao endereço originalmente aberto, inclusive ao ler um QR Code. Grupos sem módulos recebem uma mensagem de acesso pendente.
- Reorganizei a Visão geral em indicadores, pendências, distribuição da frota, funil, agenda e orçamentos recentes. O botão **Novo orçamento** abre o formulário diretamente. Os indicadores e seus destinos respeitam o grupo do operador.
- Apliquei os estilos compartilhados à interface e reduzi rótulos repetidos nos cabeçalhos de Locações, Manutenção, Transporte, Equipamentos, Pessoas, Veículos e Assistente. Separei os estilos do login, do painel e da estrutura principal. As rotas carregam suas telas sob demanda.
- Corrigi o foco do menu móvel e dos diálogos e habilitei Escape para fechar a janela ativa. Adicionei uma página para caminhos desconhecidos e preservei os filtros ao resolver um QR Code. Códigos inválidos retornam um erro de consulta, com resposta HTTP 404. Datas civis preservam o dia e os horários operacionais usam Brasília.

## API, regras operacionais e proteção de dados

- O navegador passou a usar sessão do Django, com cookie `HttpOnly`, `Secure` em produção, proteção CSRF também no login e encerramento da sessão no servidor. O frontend remove as credenciais antigas do armazenamento local. Integrações podem continuar usando as rotas JWT de autenticação e renovação. A produção limita a validade do token de acesso JWT a 30 minutos.
- Fotos de catálogo e anexos ganharam URLs autenticadas. Fotos usam a permissão de consulta de equipamento ou locação. Manuais, documentos e outras evidências exigem a permissão de mídia. Arquivos sem acesso recebem uma resposta de autorização. Volumes de mídia ficam fora da raiz pública.
- Extraí as métricas do painel para `core/dashboard.py`, agrupei contagens no banco e deixei a API consultar apenas os setores autorizados. A janela da agenda corresponde ao dia corrente e aos seis dias seguintes.
- A listagem de equipamentos, a consulta de disponibilidade e as operações de reserva passaram a compartilhar as regras de conflito, manutenção agendada e bloqueio. O filtro considera as datas de cada item, inclusive quando os equipamentos de uma mesma locação têm períodos diferentes.
- A consulta de geometria viária passou para a API. O navegador recebe a geometria do servidor configurado para o Pandora. A configuração padrão de produção desabilita a consulta externa de trajetos e mantém o traçado de referência. O mapa de fundo continua usando os blocos do OpenStreetMap.
- Protegi os comandos de carga demonstrativa para que exijam o ambiente de desenvolvimento. Corrigi a identificação da ferramenta de verificação de backups a partir do nome e da extensão do `pg_dump`.
- A recomendação de compras agora identifica a estimativa como receita bruta potencial. O teste que exercita diagnóstico por ordem usa uma ordem aberta, em conformidade com a regra operacional de encerramento.

## Produção e manutenção do projeto

- Adicionei Dockerfiles, regras de exclusão do contexto de build e Compose com Caddy, Gunicorn e PostgreSQL 17. Migrações e a inicialização do cache têm um serviço próprio. O processo da API roda sem privilégios e a conta do PostgreSQL da aplicação tem acesso restrito à sua base.
- Adicionei HTTPS, cookies seguros, política de conteúdo da interface, limite de envio, compressão, cache para arquivos estáticos versionados e verificação de saúde com consulta ao banco. Banco, mídia e certificados têm volumes próprios. Segredos de produção são obrigatórios e ficam fora do Git.
- Corrigi a instalação congelada do frontend, declarei o compilador usado nos testes e removi bibliotecas de PDF sem referência no código. Atualizei Vite, dependências transitivas, Django, Django REST Framework, Pillow, pypdf e Requests para versões sem os avisos identificados pelo levantamento. Fixei as dependências da API em UTF-8 e incluí Gunicorn e WhiteNoise.
- Adicionei verificação de build, testes e migrações em GitHub Actions. Atualizei o README e escrevi o [guia de operação](PRODUCAO.md), com configuração, rotinas, backup e reversão.

## Validação

| Verificação | Resultado |
| --- | --- |
| Suíte Django com PostgreSQL 17 | 238 testes aprovados. |
| Suíte Vue/Node | 16 arquivos de teste aprovados. |
| Build e inicialização de produção | Build de ambas as imagens, migrações, tabela de cache, HTTPS local, arquivos estáticos e endpoint de saúde verificados. |
| Chromium | Visão de 1440 × 1000 e celular de 390 × 844. Login, isolamento por grupo, retorno após login, criação de orçamento, QR Code válido e inválido, fechamento de diálogo via teclado, navegação, arquivos autenticados e logout verificados. |
| Backup e restauro | Dump restaurado em uma base separada com os 10 orçamentos de QA. O arquivo de mídia foi extraído e a foto conferida. |
| Dependências | Auditorias npm e PyPI sem avisos conhecidos no momento da validação. |
| Migrações | Modelos e migrações sincronizados. A refatoração usa o esquema existente. |

## Antes de colocar no ar

A validação usou banco e contas fictícias em uma stack local. A publicação depende do domínio, dos segredos e do ambiente de hospedagem. SMTP, IA, geocodificação e rotas viárias dependem da homologação das contas e dos provedores reais. Agende as rotinas de manutenção e confirme um restauro de banco e mídia no ambiente de implantação antes de iniciar a operação.


## Ajustes após o primeiro teste

- Em **Manutenção → Locação**, a OS vinculada abre diretamente o checklist pré-locação ou de devolução. O formulário registra condição, resultado e impedimentos. Observações e evidências ficam recolhidas em um detalhe expansível.
- As avarias encaminhadas para reparo aparecem em **Oficina e revisões**, com o mesmo número de OS. O atendimento técnico e a conclusão da revisão ficam na oficina. A lista de planos periódicos tem acesso direto ao atendimento quando o plano possui uma OS em aberto.
- Em **Logística → Roteiros**, a coordenação escolhe data, janela de trabalho e motoristas. O sistema sugere roteiros por disponibilidade e carga. O provedor de IA, quando configurado, sugere a ordem das paradas flexíveis. O servidor aplica as restrições e o encarregado publica o resultado. O motorista designado aceita o roteiro, pode operar suas paradas em sequência e abrir a navegação no Google Maps. Cancelar antes da saída devolve as paradas à fila com o agendamento anterior.
- A migração `logistics.0008` adiciona o registro dos roteiros e seus vínculos às viagens. A demonstração local recebeu a migração e três entregas fictícias em 03/12/2026. A conta demonstrativa usa o planejamento por regras. A integração com IA foi exercitada com provedor simulado.
- A suíte atualizada passou com 240 testes Django em PostgreSQL e 17 arquivos de testes do frontend. No Chromium foram verificados o checklist direto, o encaminhamento para a oficina, a publicação de um roteiro de três paradas, o aceite em tela de celular, a URL de navegação e o retorno das paradas à fila após o cancelamento.

## Navegação da Logística

- **Entregas e coletas** reúne as viagens e a programação. A lista começa em **Em aberto**, com busca e operação à vista. Período, horários, veículo, motorista e agrupamento por dia ficam em **Filtros**. O mesmo registro mantém as ações de planejamento, execução e PDF.
- **Roteiros** concentra sugestões, envio, aceite e navegação. A configuração fica no botão **Planejar roteiro**. O botão **Mapa e PDF do dia** abre os recursos da data selecionada.
- As viagens publicadas mostram o estado de aceite e oferecem um atalho direto para o roteiro. Os links existentes para a agenda, para o mapa do dia e para viagens específicas continuam abrindo o contexto correspondente.

## Revisão do código para apresentação

- A análise de compras saiu do controlador HTTP e passou a ter um módulo de domínio em `api/commercial/purchases.py`. Ele reúne evidências por categoria, calcula a recomendação e registra a sugestão pendente. O cálculo de receita usa `Decimal`, e a tela identifica o resultado como receita bruta potencial.
- Em **Comercial → Sugestões de compra**, a Groq pode complementar a análise com observações. O provedor recebe apenas indicadores agregados das categorias selecionadas. O backend calcula quantidade e prioridade e conserva as evidências mesmo quando o provedor está indisponível. A decisão de compra continua registrada pelo gestor.
- O adaptador da Groq declara o formato JSON na instrução de todas as chamadas estruturadas. Roteiros indicam uso de IA quando a ordem sugerida pelo provedor participa de pelo menos um roteiro gerado.
- `python manage.py check_groq` testa a configuração com uma consulta sem dados da empresa. O arquivo `api/.env` local aponta para o PostgreSQL da demonstração, tem acesso restrito à conta local e fica fora do Git.
- Em testes com a Groq real e dados fictícios isolados, o Comercial registrou a observação da IA, a Logística publicou e aceitou um roteiro com sequência sugerida pela IA, e o assistente de manutenção apresentou uma análise com fontes do histórico fictício. A API da demonstração foi reiniciada para carregar a configuração e a versão revisada do código.
- A versão final passou em 242 testes no PostgreSQL 17, nos 17 arquivos de teste do frontend e na compilação de produção. A revisão de compras usa o esquema existente.

## Liberação de equipamentos para a logística

- Entregas entram no planejamento após a inspeção pré-locação aprovada e a liberação técnica registrada na ordem de serviço. A mesma verificação é aplicada na seleção manual, na sugestão de roteiros, na publicação e antes da saída.
- Em entregas com liberação parcial, apenas os equipamentos liberados entram no peso e na composição da viagem. Os demais continuam vinculados à locação e aguardam liberação para outra viagem. A mudança usa o esquema existente.

## Montagem manual de roteiros

- **Entregas e coletas** abre na montagem da viagem. O responsável escolhe data, veículo e operação, seleciona os equipamentos disponíveis e ajusta a sequência das paradas. A consulta de viagens fica acessível abaixo do planejamento.
- A seleção pode combinar entregas e coletas no mesmo roteiro. O resumo calcula a carga de saída, de retorno e o pico ao longo da sequência. A API reconfirma a carga, a liberação técnica, os horários marcados e a disponibilidade do veículo e do motorista antes de publicar.
- O roteiro publicado entra no fluxo de aceite e navegação existente. A mudança usa o esquema do banco já instalado. Os testes cobriram a ordem que excede a capacidade, a ordem que cabe no veículo, o horário agendado e a execução das paradas. A suíte passou com 246 testes no PostgreSQL, e o fluxo visual foi conferido no computador e no celular com dados fictícios.

## Logística unificada e recarga da demonstração

- A página Logística reúne a montagem, as sugestões automáticas e os roteiros do dia sob o mesmo seletor de data. O mapa e o PDF abrem na mesma página. Links de uma locação ou viagem mostram uma consulta contextual com os dados daquela operação.
- Foram removidos o botão de consulta geral, a tabela antiga de viagens, seu editor por parada, três componentes Vue sem referências, os estilos exclusivos dessas telas e o comando antigo de carga demonstrativa. A carga mantida é `seed_realistic_demo`.
- A carga agora inclui, no dia seguinte à execução, duas entregas liberadas, uma coleta, uma entrega aguardando inspeção e um roteiro enviado para aceite. A Strada `PDR0R21` tem 720 kg de capacidade, abaixo do pico quando a coleta pesada é feita antes da entrega pesada.
- A demo local passou a usar um banco recém-criado com 31 locações, 35 equipamentos e 13 veículos. A base anterior, o dump verificado e a cópia de mídia foram guardados para recuperação. As cinco contas demonstrativas mantiveram as senhas e a configuração da Groq continuou no `api/.env` local.
- Foram verificados 246 testes do backend no PostgreSQL, 17 arquivos de teste do frontend e o build. No navegador, a nova base exibiu a fila de equipamentos, o limite da rota mista, a liberação pré-locação, o roteiro para aceite e o acesso ao mapa na página unificada.

## Restauração da aparência original

- A interface voltou à identidade da revisão `9f89aee`, com menu lateral grafite, ações em amarelo, fontes DM Sans e Manrope, tela de login, painel e janelas conforme o projeto original. As fontes são distribuídas com o frontend.
- A inspeção direta, o planejador de transporte, as sugestões da Groq e as recomendações de compra continuam nos fluxos atuais. Os componentes novos usam as cores e os controles do visual original.
