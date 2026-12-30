# Administração

Guia para quem administra o GAW Finance: contas de usuário, rotina da VPS e o que fazer quando algo dá errado.
Para publicar versões e instalar, veja [Deploy](deploy.md).

## Tipos de conta

| Tipo | O que acessa |
|---|---|
| Comum | Só as próprias finanças |
| Administrador | O mesmo, mais a tela **Usuários** e o **Painel administrativo**, com os dados de **todas** as contas |

O MFA é obrigatório para os dois. Dê o tipo administrador só a quem pode ver as finanças de todos.

## Convidar uma pessoa

No menu do perfil, **Usuários**, botão **Novo convite**:

1. Informe o e-mail, a validade do link e se a conta será de administrador (desligado por padrão).
2. Copie o link na hora e envie à pessoa. O sistema não manda e-mail e não mostra o link de novo.

O link funciona uma vez. Um novo convite para o mesmo e-mail cancela o anterior, e convites pendentes podem ser
cancelados na própria tela. Quem abrir um link de administrador vira administrador: envie por um canal privado.

## Resetar o MFA

Para quem ficou sem o celular e sem os códigos de recuperação: em **Usuários**, botão **Resetar MFA**. A pessoa sai de
todos os aparelhos e configura o MFA de novo no próximo login.

- Antes, confirme por telefone ou pessoalmente que o pedido é da própria pessoa. Até a nova configuração, só a
  senha protege a conta.
- As IAs já autorizadas continuam conectadas. Se o aparelho foi roubado, oriente a pessoa a desconectá-las em
  **Assistente de IA**.

Ninguém reseta o próprio MFA pela tela. Se o **único administrador** perder o acesso, use o terminal da VPS, trocando
o e-mail:

```bash
cd /srv/gaw_finance
bash scripts/manage.sh shell -c "
from django.contrib.auth.models import User
from accounts.models import MFASetup, RecoveryCode
from accounts.user_admin import end_user_sessions
u = User.objects.get(email='pessoa@exemplo.com')
RecoveryCode.objects.filter(user=u).delete()
MFASetup.objects.filter(user=u).delete()
end_user_sessions(u)
print('MFA resetado:', u.username)
"
```

## Senha esquecida e contas desativadas

- **Senha esquecida:** no Painel administrativo, abra o usuário e defina uma senha provisória. A pessoa troca depois em
  **Minha Conta**. Pelo terminal: `bash scripts/manage.sh changepassword <usuario>`.
- **Tirar o acesso de alguém:** no Painel administrativo, desmarque **Ativo** no usuário. Os dados ficam guardados e as IAs
  conectadas param de funcionar. Não exclua o usuário: a exclusão apaga também as finanças dele.

## Auditoria

O Painel administrativo guarda por 365 dias os eventos importantes: login, MFA, convites, lançamentos, conexões de IA
e quem fez cada um. Lançamentos feitos por IA trazem o nome dela.

## Rotina da VPS

Tudo a partir de `/srv/gaw_finance`:

| Para | Comando |
|---|---|
| Ver se está tudo no ar | `bash scripts/compose.sh ps` |
| Ver mensagens do sistema | `bash scripts/compose.sh logs --tail 200 app` |
| Reiniciar um serviço | `bash scripts/compose.sh restart app` |
| Fazer um backup | `bash scripts/backup.sh` |
| Conferir um backup | `bash scripts/restore.sh backups/<data>` |
| Conferir os saldos dos bancos | `bash scripts/manage.sh reconcile_balances` |

O `reconcile_balances` só mostra diferenças; com `--apply`, ele as corrige.

!!! danger "Nunca use `down -v`"
    O `-v` apaga os volumes, inclusive o banco de dados.

A VPS atende também outro sistema, pelo mesmo nginx. Rode sempre `nginx -t` antes de recarregar.

### Tarefas automáticas

| Tarefa | Frequência |
|---|---|
| Fechar faturas vencidas do ciclo | A cada hora |
| Gerar cobranças das assinaturas | A cada hora (cada assinatura, uma vez por mês) |
| Apagar auditoria com mais de 365 dias | Todo dia |
| Renovar o certificado HTTPS | Automática, pelo certbot |

## Backup

!!! warning "Situação atual"
    O backup acontece a cada deploy ou quando alguém roda o script. **Não há agendamento diário nem cópia fora da
    VPS**: se o servidor for perdido, os backups vão junto.

Cada backup fica em `backups/<data>/`, com o banco, os arquivos do sistema e uma lista de conferência. Os de mais de 30 dias
são apagados. As senhas em `secrets/` **não** entram no backup: guarde uma cópia em local seguro, fora da VPS.

Para restaurar, `bash scripts/restore.sh backups/<data> --apply` recupera os dados em um banco **temporário**, sem tocar no
que está em uso. Confira o resultado antes de promover esse banco, que é um passo manual.

## Quando algo dá errado

| Sintoma | Primeiro passo |
|---|---|
| Site fora do ar | `compose.sh ps`; se um serviço não estiver `healthy`, veja os logs dele |
| Erro 502 | O app não responde ao nginx: veja os logs do `app` |
| Erro 500 em uma tela | `compose.sh logs --tail 200 app` logo depois do erro |
| Assinaturas ou faturas não atualizam | Logs do `celery_worker` e do `celery_beat` |
| A IA não conecta | Logs do `mcp` e do `app`; confira `https://<dominio>/.well-known/oauth-protected-resource/mcp` |
| A IA recebe erro 429 | Passou de 60 pedidos por minuto; espere um minuto |
| Problema depois de um deploy | Publique a versão anterior: `bash scripts/deploy.sh --image-tag <sha-anterior>` |
