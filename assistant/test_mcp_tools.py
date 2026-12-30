"""Testes das ferramentas de consulta do servidor MCP (etapa 2).

As ferramentas são chamadas pelo próprio servidor MCP (``mcp.call_tool``), com o
token no mesmo contexto que o middleware de autenticação do SDK usaria.
"""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken as MCPAccessToken
from mcp.server.mcpserver.exceptions import ToolError
from oauth2_provider.models import get_access_token_model, get_application_model

from assistant.mcp_server import DjangoOAuthTokenVerifier, mcp
from banks.models import Bank
from categories.models import Category
from goals.models import MonthlyGoal
from inflows.models import Inflow
from investments.models import InvestmentAsset
from outflows.models import Outflow
from payment.models import CreditCard, Invoice, Payment
from signatures.models import Signature

SECRET = 'SEGREDO-B'


def at(day, month, year, hour=12):
    return timezone.make_aware(datetime(year, month, day, hour, 0))


def set_created(obj, when):
    type(obj).objects.filter(pk=obj.pk).update(created_at=when)


def call_tool(user, name, **arguments):
    """Chama uma ferramenta como se a requisição viesse com um token do ``user``."""
    async def _call():
        token = MCPAccessToken(
            token='token-de-teste', client_id='cliente', scopes=['finance:read'],
            resource=settings.MCP_RESOURCE_URL, subject=str(user.pk) if user else None,
        )
        ctx = auth_context_var.set(AuthenticatedUser(token))
        try:
            return await mcp.call_tool(name, arguments)
        finally:
            auth_context_var.reset(ctx)
    result = async_to_sync(_call)()
    assert not result.is_error, result.content
    assert len(result.content) == 1, result.content
    return json.loads(result.content[0].text)


def tool_names():
    """Ferramentas de consulta (as de lançamento são testadas em test_mcp_entries)."""
    return [tool.name for tool in async_to_sync(mcp.list_tools)() if tool.annotations.read_only_hint]


def create_finances(user, prefix, month, year):
    """Cria um conjunto completo de dados financeiros para ``user``."""
    bank = Bank.objects.create(
        user=user, name=f'{prefix} Banco', account_type='Corrente', agency=1, account=2,
        initial_balance=Decimal('1000.00'), balance=Decimal('1000.00'), is_main=True,
    )
    savings = Bank.objects.create(
        user=user, name=f'{prefix} Poupança', account_type='Poupança', agency=1, account=3,
        initial_balance=Decimal('500.00'), balance=Decimal('500.00'),
    )
    # Só as categorias deste cenário: sem as padrão, que todo usuário novo recebe.
    Category.objects.filter(user=user).delete()
    food = Category.objects.create(user=user, name=f'{prefix} Alimentação')
    home = Category.objects.create(user=user, name=f'{prefix} Moradia')

    salary = Inflow.objects.create(user=user, bank=bank, value=Decimal('3000.00'), title=f'{prefix} Salário')
    bonus = Inflow.objects.create(user=user, bank=savings, value=Decimal('200.00'), title=f'{prefix} Bônus')
    market = Outflow.objects.create(user=user, bank=bank, category=food, value=Decimal('300.00'),
                                    title=f'{prefix} Mercado')
    rent = Outflow.objects.create(user=user, bank=bank, category=home, value=Decimal('1200.00'),
                                  title=f'{prefix} Aluguel')
    misc = Outflow.objects.create(user=user, bank=savings, value=Decimal('50.00'), title=f'{prefix} Diversos')
    for obj, day in [(salary, 5), (bonus, 20), (market, 10), (rent, 1), (misc, 15)]:
        set_created(obj, at(day, month, year))

    MonthlyGoal.objects.create(user=user, category=food, value=Decimal('400.00'), month=month, year=year)
    MonthlyGoal.objects.create(user=user, category=home, value=Decimal('1000.00'), month=month, year=year)
    MonthlyGoal.objects.create(user=user, category=None, value=Decimal('500.00'), month=month, year=year)

    card = CreditCard.objects.create(user=user, bank=bank, name=f'{prefix} Cartão',
                                     credit_limit=Decimal('2000.00'), closing_day=25, due_day=5)
    invoice = Invoice.objects.create(user=user, card=card, closing_date=date(year, month, 25),
                                     due_date=date(year, month, 28), status=Invoice.OPEN)
    Payment.objects.create(user=user, card=card, invoice=invoice, name=f'{prefix} Loja',
                           date_payment=date(year, month, 3), value=Decimal('250.00'))
    Payment.objects.create(user=user, card=card, invoice=invoice, name=f'{prefix} Farmácia',
                           date_payment=date(year, month, 4), value=Decimal('100.00'), paid=True)

    Signature.objects.create(user=user, name=f'{prefix} Streaming', value=Decimal('39.90'),
                             billing_day=10, credit_card=card, category=home)
    Signature.objects.create(user=user, name=f'{prefix} Antiga', value=Decimal('20.00'),
                             billing_day=12, is_active=False)

    InvestmentAsset.objects.create(user=user, bank=bank, name=f'{prefix} Tesouro',
                                   asset_type=InvestmentAsset.FIXED_INCOME, current_value=Decimal('5000.00'),
                                   liquidity_type=InvestmentAsset.DAILY_LIQUIDITY)
    InvestmentAsset.objects.create(user=user, bank=bank, name=f'{prefix} Ações',
                                   asset_type=InvestmentAsset.VARIABLE_INCOME, current_value=Decimal('1500.00'))
    InvestmentAsset.objects.create(user=user, bank=bank, name=f'{prefix} Encerrado',
                                   asset_type=InvestmentAsset.CRYPTO, current_value=Decimal('0'),
                                   is_active=False)
    return {'bank': bank, 'savings': savings, 'food': food, 'home': home, 'card': card}


class MCPToolsTestCase(TestCase):
    month, year = 3, 2026

    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username='alice', password='senha-forte-123')
        cls.bob = User.objects.create_user(username='bob', password='senha-forte-123')
        cls.a = create_finances(cls.alice, 'Alice', cls.month, cls.year)
        cls.b = create_finances(cls.bob, SECRET, cls.month, cls.year)

    def call(self, name, user=None, **arguments):
        return call_tool(user or self.alice, name, **arguments)

    def assert_tool_error(self, name, message, user=None, **arguments):
        with self.assertRaisesMessage(ToolError, message):
            self.call(name, user=user, **arguments)

    @property
    def period(self):
        return {'mes': self.month, 'ano': self.year}


class IsolationTests(MCPToolsTestCase):
    """Nenhuma ferramenta pode devolver dados de outro usuário."""

    def full_arguments(self, name):
        return {
            'resumo_financeiro': self.period,
            'listar_entradas': self.period,
            'listar_saidas': self.period,
            'gastos_por_categoria': self.period,
            'progresso_metas': self.period,
            'cartoes_de_credito': {'incluir_inativos': True},
            'assinaturas': {'incluir_inativas': True},
            'investimentos': {'incluir_inativos': True},
        }.get(name, {})

    def test_expected_tools_are_exposed_and_read_only(self):
        tools = [tool for tool in async_to_sync(mcp.list_tools)() if not tool.name.startswith('lancar_')]
        self.assertEqual(
            sorted(tool.name for tool in tools),
            sorted([
                'resumo_financeiro', 'saldo_por_banco', 'listar_entradas', 'listar_saidas',
                'gastos_por_categoria', 'progresso_metas', 'cartoes_de_credito', 'assinaturas',
                'investimentos', 'listar_bancos_e_categorias',
            ]),
        )
        for tool in tools:
            self.assertTrue(tool.annotations.read_only_hint, tool.name)

    def test_no_tool_leaks_other_user_data(self):
        for name in tool_names():
            with self.subTest(tool=name):
                as_alice = json.dumps(self.call(name, **self.full_arguments(name)), ensure_ascii=False)
                as_bob = json.dumps(self.call(name, user=self.bob, **self.full_arguments(name)), ensure_ascii=False)
                self.assertNotIn(SECRET, as_alice)
                self.assertNotIn('Alice', as_bob)
                # sanidade: as mesmas chamadas trazem os dados do próprio usuário
                if name not in {'resumo_financeiro', 'gastos_por_categoria', 'progresso_metas'}:
                    self.assertIn('Alice', as_alice)
                    self.assertIn(SECRET, as_bob)

    def test_same_numbers_for_symmetric_users(self):
        """Os dois usuários têm dados iguais: totais iguais provam que nada é somado entre contas."""
        def normalize(value, name):
            if isinstance(value, dict):
                return {k: normalize(v, name) for k, v in value.items() if k not in {'id', 'categoria_id'}}
            if isinstance(value, list):
                return [normalize(v, name) for v in value]
            if isinstance(value, str):
                return value.replace(name, 'X')
            return value

        for name in tool_names():
            with self.subTest(tool=name):
                as_alice = self.call(name, **self.full_arguments(name))
                as_bob = self.call(name, user=self.bob, **self.full_arguments(name))
                self.assertEqual(normalize(as_alice, 'Alice'), normalize(as_bob, SECRET))

    def test_other_user_bank_id_is_not_found(self):
        for name in ('listar_entradas', 'listar_saidas'):
            with self.subTest(tool=name):
                self.assert_tool_error(name, 'não encontrado', banco_id=self.b['bank'].pk, **self.period)

    def test_other_user_category_id_is_not_found(self):
        self.assert_tool_error('listar_saidas', 'não encontrada', categoria_id=self.b['food'].pk, **self.period)

    def test_unexpected_error_does_not_leak_details(self):
        with self.assertRaises(ToolError) as ctx:
            call_tool(None, 'saldo_por_banco')
        self.assertNotIn('Token', str(ctx.exception))


class SummaryTests(MCPToolsTestCase):
    def test_financial_summary(self):
        data = self.call('resumo_financeiro', **self.period)
        self.assertEqual(data['periodo'], 'Março/2026')
        self.assertEqual(data['entradas_mes'], 3200.0)
        self.assertEqual(data['saidas_mes'], 1550.0)
        self.assertEqual(data['saldo_mes'], 1650.0)
        # 1000 + 500 iniciais + 3200 - 1550
        self.assertEqual(data['saldo_total_bancos'], 3150.0)
        self.assertEqual(data['total_investido'], 6500.0)
        self.assertEqual(data['assinaturas_ativas_por_mes'], 39.9)

    def test_other_month_has_no_movement(self):
        data = self.call('resumo_financeiro', mes=4, ano=self.year)
        self.assertEqual(data['entradas_mes'], 0.0)
        self.assertEqual(data['saidas_mes'], 0.0)
        self.assertEqual(data['saldo_total_bancos'], 3150.0)

    def test_invalid_period(self):
        self.assert_tool_error('resumo_financeiro', 'Mês inválido', mes=13, ano=self.year)
        self.assert_tool_error('resumo_financeiro', 'Ano inválido', mes=1, ano=1999)

    def test_bank_balances(self):
        data = self.call('saldo_por_banco')
        self.assertEqual(data['saldo_total'], 3150.0)
        balances = {bank['nome']: bank['saldo'] for bank in data['bancos']}
        self.assertEqual(balances, {'Alice Banco': 2500.0, 'Alice Poupança': 650.0})
        self.assertTrue(data['bancos'][0]['principal'])

    def test_banks_and_categories(self):
        data = self.call('listar_bancos_e_categorias')
        self.assertEqual({b['id'] for b in data['bancos']}, {self.a['bank'].pk, self.a['savings'].pk})
        self.assertEqual({c['id'] for c in data['categorias']}, {self.a['food'].pk, self.a['home'].pk})


class MovementListTests(MCPToolsTestCase):
    def test_list_inflows_newest_first(self):
        data = self.call('listar_entradas', **self.period)
        self.assertEqual(data['quantidade'], 2)
        self.assertEqual(data['total'], 3200.0)
        self.assertEqual([i['descricao'] for i in data['entradas']], ['Alice Bônus', 'Alice Salário'])
        self.assertTrue(data['entradas'][0]['data'].startswith('2026-03-20T12:00:00'))

    def test_limit_keeps_full_totals(self):
        data = self.call('listar_saidas', limite=1, **self.period)
        self.assertEqual(data['quantidade'], 3)
        self.assertEqual(data['total'], 1550.0)
        self.assertEqual(data['mostrando'], 1)
        self.assertEqual(data['saidas'][0]['descricao'], 'Alice Diversos')

    def test_limit_is_capped(self):
        data = self.call('listar_saidas', limite=10_000, **self.period)
        self.assertEqual(data['mostrando'], 3)
        self.assert_tool_error('listar_saidas', 'pelo menos 1', limite=0)

    def test_filters(self):
        by_bank = self.call('listar_saidas', banco_id=self.a['savings'].pk, **self.period)
        self.assertEqual([o['descricao'] for o in by_bank['saidas']], ['Alice Diversos'])
        self.assertEqual(by_bank['saidas'][0]['categoria'], 'Sem categoria')

        by_category = self.call('listar_saidas', categoria_id=self.a['home'].pk, **self.period)
        self.assertEqual(by_category['total'], 1200.0)

        uncategorized = self.call('listar_saidas', sem_categoria=True, **self.period)
        self.assertEqual(uncategorized['quantidade'], 1)

        search = self.call('listar_entradas', busca='salário', **self.period)
        self.assertEqual(search['quantidade'], 1)

    def test_date_range(self):
        data = self.call('listar_saidas', data_inicio='2026-03-02', data_fim='2026-03-10')
        self.assertEqual([o['descricao'] for o in data['saidas']], ['Alice Mercado'])
        self.assertEqual(data['periodo'], '2026-03-02 a 2026-03-10')

    def test_date_range_uses_local_day(self):
        # 23h30 em São Paulo do dia 31/03 ainda é março (já é 01/04 em UTC)
        late = Inflow.objects.create(user=self.alice, bank=self.a['bank'], value=Decimal('10.00'), title='Tarde')
        set_created(late, at(31, 3, 2026, hour=23) + timedelta(minutes=30))
        data = self.call('listar_entradas', data_inicio='2026-03-31', data_fim='2026-03-31')
        self.assertEqual([i['descricao'] for i in data['entradas']], ['Tarde'])

    def test_invalid_filters(self):
        self.assert_tool_error('listar_saidas', 'AAAA-MM-DD', data_inicio='31/03/2026')
        self.assert_tool_error('listar_saidas', 'não os dois', data_inicio='2026-03-01', mes=3, ano=2026)
        self.assert_tool_error('listar_saidas', 'depois de', data_inicio='2026-03-10', data_fim='2026-03-01')
        self.assert_tool_error('listar_saidas', 'não os dois', categoria_id=self.a['food'].pk, sem_categoria=True)
        self.assert_tool_error('listar_entradas', 'não encontrado', banco_id=999999)


class CategoryAndGoalTests(MCPToolsTestCase):
    def test_expenses_by_category_includes_uncategorized(self):
        data = self.call('gastos_por_categoria', **self.period)
        self.assertEqual(data['total_saidas'], 1550.0)
        self.assertEqual(
            [(c['categoria'], c['total']) for c in data['categorias']],
            [('Alice Moradia', 1200.0), ('Alice Alimentação', 300.0), ('Sem categoria', 50.0)],
        )
        self.assertEqual(data['categorias'][0]['percentual'], 77.4)
        self.assertIsNone(data['categorias'][2]['categoria_id'])

    def test_goals_progress(self):
        data = self.call('progresso_metas', **self.period)
        goals = {g['categoria']: g for g in data['metas']}
        self.assertEqual(goals['Alice Moradia']['status'], 'estourada')
        self.assertEqual(goals['Alice Moradia']['restante'], -200.0)
        self.assertEqual(goals['Alice Alimentação']['status'], 'atencao')
        self.assertEqual(goals['Alice Alimentação']['percentual'], 75.0)
        self.assertEqual(goals['Sem categoria']['gasto'], 50.0)
        self.assertEqual(goals['Sem categoria']['status'], 'ok')
        self.assertEqual(data['metas'][0]['categoria'], 'Alice Moradia')


class CardsSignaturesInvestmentsTests(MCPToolsTestCase):
    def test_credit_cards(self):
        card = self.call('cartoes_de_credito')['cartoes'][0]
        self.assertEqual(card['limite'], 2000.0)
        self.assertEqual(card['utilizado'], 250.0)
        self.assertEqual(card['disponivel'], 1750.0)
        invoice = card['faturas_em_aberto'][0]
        self.assertEqual(invoice['total'], 350.0)
        self.assertEqual(invoice['a_pagar'], 250.0)
        self.assertEqual(invoice['status'], 'Aberta')

    def test_paid_invoices_and_inactive_cards_hidden_by_default(self):
        Invoice.objects.filter(card=self.a['card']).update(status=Invoice.PAID)
        self.assertEqual(self.call('cartoes_de_credito')['cartoes'][0]['faturas_em_aberto'], [])
        CreditCard.objects.filter(pk=self.a['card'].pk).update(active=False)
        self.assertEqual(self.call('cartoes_de_credito')['cartoes'], [])
        self.assertEqual(len(self.call('cartoes_de_credito', incluir_inativos=True)['cartoes']), 1)

    def test_signatures(self):
        data = self.call('assinaturas')
        self.assertEqual(data['total_mensal_ativas'], 39.9)
        self.assertEqual([s['nome'] for s in data['assinaturas']], ['Alice Streaming'])
        self.assertEqual(data['assinaturas'][0]['cartao'], 'Alice Cartão')
        everything = self.call('assinaturas', incluir_inativas=True)
        self.assertEqual(len(everything['assinaturas']), 2)
        self.assertEqual(everything['total_mensal_ativas'], 39.9)

    def test_investments(self):
        data = self.call('investimentos')
        self.assertEqual(data['total'], 6500.0)
        self.assertEqual(data['por_tipo'], [
            {'tipo': 'Renda Fixa', 'total': 5000.0},
            {'tipo': 'Renda Variável', 'total': 1500.0},
        ])
        treasury = next(i for i in data['investimentos'] if i['nome'] == 'Alice Tesouro')
        self.assertEqual(treasury['liquidez'], 'Liquidez diaria')
        self.assertEqual(len(self.call('investimentos', incluir_inativos=True)['investimentos']), 3)


class TokenVerifierTests(TestCase):
    """O usuário das ferramentas vem só do token validado no banco."""

    def setUp(self):
        self.user = User.objects.create_user(username='dono', password='senha-forte-123')
        self.app = get_application_model().objects.create(
            name='Claude', client_type='public', authorization_grant_type='authorization-code',
            redirect_uris='https://claude.ai/api/mcp/auth_callback',
        )

    def make_token(self, raw, resource=None, expires=None):
        return get_access_token_model().objects.create(
            user=self.user, application=self.app, token=raw, scope='finance:read',
            expires=expires or timezone.now() + timedelta(hours=1),
            resource=[settings.MCP_RESOURCE_URL if resource is None else resource],
        )

    def verify(self, raw):
        return DjangoOAuthTokenVerifier()._verify(raw)

    def test_valid_token_maps_to_its_user(self):
        self.make_token('valido')
        token = self.verify('valido')
        self.assertEqual(token.subject, str(self.user.pk))
        self.assertEqual(token.scopes, ['finance:read'])

    def test_rejected_tokens(self):
        self.make_token('outro-recurso', resource='https://outro.exemplo/mcp')
        self.make_token('expirado', expires=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(self.verify('inexistente'))
        self.assertIsNone(self.verify('outro-recurso'))
        self.assertIsNone(self.verify('expirado'))

    def test_inactive_user_is_rejected(self):
        self.make_token('valido')
        self.user.is_active = False
        self.user.save()
        self.assertIsNone(self.verify('valido'))
