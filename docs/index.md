# GAW Finance

Sistema de gestão financeira pessoal, no ar em `https://finance.gawsystems.com.br`.

## Por onde começar

| Você quer | Leia |
|---|---|
| Usar o sistema | [Manual de uso](manual.md) |
| Convidar pessoas, resetar MFA, cuidar da VPS | [Administração](administracao.md) |
| Publicar uma versão ou instalar do zero | [Deploy](deploy.md) e [Liberação](liberacao.md) |
| Entender ou alterar o código | [Desenvolvimento](desenvolvimento.md), [Arquitetura](arquitetura.md) e [Apps](apps.md) |
| Entender a conexão com IAs | [Assistente de IA](assistente-ia.md) |

## O que o sistema faz

- **Bancos, entradas, saídas e transferências**, com saldo calculado
- **Cartão de crédito**, com parcelas, faturas e limite
- **Assinaturas** cobradas todo mês no cartão
- **Metas** de gasto por categoria
- **Investimentos**, com aportes e resgates
- **Relatórios** em PDF
- **Assistente de IA**: consultas e lançamentos conversando com o Claude e outras IAs
- **Usuários** por convite, com MFA obrigatório e auditoria

## Tecnologias

| Componente | Tecnologia |
|---|---|
| Backend | Python 3.13, Django 6.0 |
| Banco de dados | PostgreSQL 16 (Docker e produção), SQLite (sem Docker) |
| Cache e resultados | Redis 7 |
| Fila e tarefas | RabbitMQ 4, Celery |
| Assistente de IA | SDK oficial do MCP, django-oauth-toolkit (OAuth 2.1) |
| Arquivos estáticos | WhiteNoise |
| PDF | ReportLab e pypdf |
| Produção | Docker Compose atrás do nginx, imagem publicada pelo GitHub Actions |
