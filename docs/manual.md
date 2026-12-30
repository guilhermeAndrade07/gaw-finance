# Manual de uso

Guia para quem usa o GAW Finance no dia a dia: `https://finance.gawsystems.com.br`.
Cada pessoa vê somente as próprias finanças.

## Primeiro acesso

O acesso é por convite. Quem administra o sistema envia um link, que funciona uma única vez e tem prazo.

1. Abra o link e escolha seu nome e sua senha.
2. Configure o MFA: leia o QR code com um aplicativo autenticador (Google Authenticator, Microsoft
   Authenticator, Authy ou outro) e digite o código de 6 números.
3. **Guarde os 8 códigos de recuperação.** Eles aparecem só nessa hora, e cada um substitui o código do
   aplicativo uma vez, caso você fique sem o celular.

A conta já vem com as categorias Transporte, Mercado, Saúde, Educação, Lazer e Assinatura.

Depois disso, o login pede e-mail, senha e o código do aplicativo. O acesso vale por 48 horas em cada aparelho.

!!! tip "Comece por aqui"
    1. Em **Bancos**, cadastre suas contas com o saldo atual. O primeiro banco vira o principal.
    2. Em **Categorias**, ajuste a lista ao seu jeito.
    3. Em **Cartão de Crédito**, cadastre seus cartões, com o dia de fechamento e o de vencimento.
    4. Em **Assinaturas**, cadastre o que é cobrado todo mês no cartão.

## Entradas, saídas e transferências

| O que fazer | Onde | Efeito |
|---|---|---|
| Registrar dinheiro recebido | Entradas | Soma no saldo do banco |
| Registrar um gasto | Saídas | Desconta do saldo do banco |
| Passar dinheiro entre bancos seus | Saídas, botão **Transferência** | Desconta de um e soma no outro, sem contar como gasto |

- O lançamento fica com a data e a hora em que foi registrado.
- O sistema recusa uma saída maior que o saldo do banco.
- As telas não têm editar nem excluir para esses lançamentos. Confira o valor e o banco antes de salvar.

## Cartão de crédito

- Uma compra parcelada (até 60 vezes) é dividida, e cada parcela entra na fatura do mês certo.
- Compra feita no dia do fechamento ou depois dele vai para a fatura seguinte.
- O limite disponível desconta tudo o que ainda não foi pago, inclusive as parcelas futuras.
- Sem o dia de fechamento e o de vencimento, o cartão não gera faturas.

### Pagar a fatura

Ao clicar em pagar, uma janela mostra o valor e o banco do cartão. Com **Descontar do banco** ligado, o sistema registra
uma saída nesse banco, com a data de hoje e a categoria Cartão de Crédito.

- Pagou por outro banco? Troque na janela.
- Já registrou essa saída? Desligue **Descontar do banco** para não contar duas vezes.
- Se o banco não tiver saldo, nada é alterado.
- Errou? Em **Mostrar Pagas**, use **Desfazer pagamento**: a saída é excluída e o valor volta ao banco.

Marcar as compras como pagas **uma a uma**, na lista da fatura, não gera saída no banco.

## Assinaturas

Escolha o cartão, o valor e o dia da cobrança. Quando o dia chega, a compra aparece sozinha na fatura, uma vez
por mês. Se o mês não tem aquele dia (31, por exemplo), vale o último dia do mês.

Assinatura sem cartão fica só como registro e não gera cobrança. Ao cancelar, as cobranças param e as antigas continuam.

## Metas

Em **Gerenciar Metas**, defina quanto quer gastar no mês em cada categoria. Em **Metas**, acompanhe o progresso.

- As metas contam as **saídas**. Compras no cartão não entram.
- A meta sem categoria conta somente as saídas sem categoria; ela não é uma meta do total do mês.

## Investimentos

Cadastre o ativo e registre aportes e resgates. Ao registrar, escolha se o movimento também entra no fluxo de caixa:
o aporte vira uma saída, na categoria Investimento, e o resgate vira uma entrada, no banco do ativo.

## Relatórios

Gere um PDF do mês escolhendo o que incluir: resumo, entradas, saídas, gastos por categoria, metas, investimentos
e cartão. Há também um relatório só de investimentos.

## Assistente de IA

Você pode conversar com uma IA, como o Claude, sobre as suas finanças e pedir lançamentos.

1. Em **Assistente de IA**, copie o link de conexão.
2. Na IA, adicione um conector personalizado e cole o link.
3. O GAW Finance abre: entre, confirme o MFA e clique em **Autorizar**. Ali você também pode liberar só consultas.

Exemplos: "Quanto gastei com Mercado este mês?", "Como estão minhas metas?",
"Lança uma saída de R$ 45 no Nubank, categoria Mercado."

- A IA consulta e lança entradas e saídas. Ela não edita nem exclui nada.
- Ela precisa saber o banco; se você não disser, vai perguntar.
- Se houver um lançamento igual nos últimos 10 minutos, ela avisa antes de repetir.
- A conexão vale 90 dias. Para cortar o acesso antes, use **Desconectar** em **Minhas conexões**.
- O que a IA consulta passa pelo serviço dela, com as regras de privacidade daquela empresa.

## Sua conta

No menu do perfil, em **Minha Conta**, você muda nome e e-mail e troca a senha.

| Problema | O que fazer |
|---|---|
| Fiquei sem o celular | Entre com um código de recuperação no lugar do código do aplicativo |
| Sem celular e sem códigos | Peça a um administrador para **resetar o MFA** |
| Esqueci a senha | Peça a um administrador; não há recuperação por e-mail |
| "Muitas tentativas" | Espere e tente de novo: 5 minutos no login e no MFA, 1 hora no convite |
| Convite inválido | O link já foi usado, venceu ou foi cancelado. Peça outro |
| A IA parou de responder | Veja em **Minhas conexões** se a conexão expirou e conecte de novo |
