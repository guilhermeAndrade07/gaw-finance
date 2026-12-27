"""Testes das ferramentas de lançamento do servidor MCP (etapa 3)."""
import json
import uuid
from datetime import timedelta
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
from oauth2_provider.models import get_access_token_model, get_application_model, get_refresh_token_model

from assistant.mcp_server import mcp
from assistant.models import AssistantConnection, connection_deadline
from auditing import actions
from auditing.models import AuditEvent
from banks.models import Bank
from categories.models import Category
from inflows.models import Inflow
from inflows.services import register_inflow
from outflows.models import Outflow

READ = 'finance:read'
WRITE = 'finance:write'


class EntryToolsTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='alice', password='senha-forte-123')
        self.other = User.objects.create_user(username='bob', password='senha-forte-123')
        self.bank = Bank.objects.create(
            user=self.user, name='Nubank', account_type='Corrente', agency=1, account=1,
            initial_balance=Decimal('1000.00'), balance=Decimal('1000.00'), is_main=True,
        )
        self.savings = Bank.objects.create(
            user=self.user, name='Poupança', account_type='Poupança', agency=1, account=2,
            initial_balance=Decimal('50.00'), balance=Decimal('50.00'),
        )
        self.food = Category.objects.create(user=self.user, name='Alimentação')
        self.other_bank = Bank.objects.create(
            user=self.other, name='Banco do Bob', account_type='Corrente', agency=1, account=3,
            initial_balance=Decimal('1000.00'), balance=Decimal('1000.00'),
        )
        self.other_category = Category.objects.create(user=self.other, name='Categoria do Bob')
        self.app = get_application_model().objects.create(
            name='Claude', client_type='public', authorization_grant_type='authorization-code',
            redirect_uris='https://claude.ai/api/mcp/auth_callback',
        )
        self.raw_token, self.connection = self.issue_token(f'{READ} {WRITE}')

    def issue_token(self, scope, user=None):
        """Cria no banco um par access/refresh token e a conexão, como no fluxo OAuth."""
        user = user or self.user
        raw = f'token-{uuid.uuid4().hex}'
        access = get_access_token_model().objects.create(
            user=user, application=self.app, token=raw, scope=scope,
            expires=timezone.now() + timedelta(hours=1), resource=[settings.MCP_RESOURCE_URL],
        )
        family = uuid.uuid4()
        get_refresh_token_model().objects.create(
            user=user, application=self.app, token=f'refresh-{raw}', access_token=access, token_family=family,
        )
        connection = AssistantConnection.objects.create(
            user=user, application=self.app, token_family=family, scope=scope,
            expires_at=connection_deadline(),
        )
        return raw, connection

    def call(self, name, raw_token=None, scopes=None, user=None, **arguments):
        user = user or self.user
        token = MCPAccessToken(
            token=raw_token or self.raw_token, client_id=self.app.client_id,
            scopes=scopes or [READ, WRITE], resource=settings.MCP_RESOURCE_URL, subject=str(user.pk),
        )

        async def _call():
            ctx = auth_context_var.set(AuthenticatedUser(token))
            try:
                return await mcp.call_tool(name, arguments)
            finally:
                auth_context_var.reset(ctx)

        result = async_to_sync(_call)()
        assert not result.is_error, result.content
        return json.loads(result.content[0].text)

    def assert_tool_error(self, name, message, **arguments):
        with self.assertRaisesMessage(ToolError, message):
            self.call(name, **arguments)

    def balance(self, bank):
        bank.refresh_from_db()
        return bank.balance


class WriteScopeTests(EntryToolsTestCase):
    def test_read_only_connection_cannot_write(self):
        raw, _ = self.issue_token(READ)
        for name in ('lancar_entrada', 'lancar_saida'):
            with self.subTest(tool=name):
                self.assert_tool_error(name, 'só para consultar', raw_token=raw, scopes=[READ],
                                       banco_id=self.bank.pk, valor=10)
        self.assertFalse(Inflow.objects.exists())
        self.assertFalse(Outflow.objects.exists())

    def test_write_connection_can_still_read(self):
        self.assertEqual(self.call('saldo_por_banco')['saldo_total'], 1050.0)

    def test_write_tools_are_not_read_only(self):
        tools = {tool.name: tool for tool in async_to_sync(mcp.list_tools)()}
        for name in ('lancar_entrada', 'lancar_saida'):
            self.assertFalse(tools[name].annotations.read_only_hint)
            self.assertFalse(tools[name].annotations.destructive_hint)
            self.assertIn('banco_id', tools[name].input_schema['required'])

    def test_bank_is_required(self):
        self.assert_tool_error('lancar_entrada', 'banco_id', valor=10)
        self.assertFalse(Inflow.objects.exists())


class InflowTests(EntryToolsTestCase):
    def test_creates_inflow_updates_balance_and_reports_bank(self):
        data = self.call('lancar_entrada', banco_id=self.savings.pk, valor=150.9, descricao=' Freela ')
        self.assertTrue(data['lancado'])
        self.assertEqual(data['lancamento']['banco'], 'Poupança')
        self.assertIn('Poupança', data['mensagem'])
        self.assertEqual(data['lancamento']['valor'], 150.9)
        self.assertEqual(data['lancamento']['descricao'], 'Freela')
        self.assertEqual(data['saldo_atual_banco'], 200.9)

        inflow = Inflow.objects.get()
        self.assertEqual((inflow.user, inflow.bank, inflow.value, inflow.title),
                         (self.user, self.savings, Decimal('150.90'), 'Freela'))
        self.assertEqual(self.balance(self.savings), Decimal('200.90'))

    def test_audit_identifies_the_assistant(self):
        data = self.call('lancar_entrada', banco_id=self.bank.pk, valor=10)
        event = AuditEvent.objects.get(action=actions.INFLOW_CREATE)
        self.assertEqual(event.resource_id, str(data['lancamento']['id']))
        self.assertEqual(event.description, 'Entrada registrada pelo assistente de IA (Claude).')
        self.assertEqual(event.metadata['source'], 'assistant')
        self.assertEqual(event.metadata['assistant_client'], 'Claude')
        self.assertEqual(event.metadata['assistant_client_id'], self.app.client_id)
        self.assertEqual(event.metadata['assistant_connection_id'], self.connection.pk)
        self.assertEqual(event.metadata['value'], '10.00')

    def test_refreshed_token_still_identifies_connection(self):
        old_refresh = get_refresh_token_model().objects.get(token=f'refresh-{self.raw_token}')
        raw = 'token-renovado'
        get_access_token_model().objects.create(
            user=self.user, application=self.app, token=raw, scope=f'{READ} {WRITE}',
            expires=timezone.now() + timedelta(hours=1), resource=[settings.MCP_RESOURCE_URL],
            source_refresh_token=old_refresh,
        )
        self.call('lancar_entrada', raw_token=raw, banco_id=self.bank.pk, valor=10)
        event = AuditEvent.objects.get(action=actions.INFLOW_CREATE)
        self.assertEqual(event.metadata['assistant_connection_id'], self.connection.pk)

    def test_screen_audit_is_unchanged(self):
        register_inflow(user=self.user, bank=self.bank, value=Decimal('5'), title='Tela')
        event = AuditEvent.objects.get(action=actions.INFLOW_CREATE)
        self.assertEqual(event.description, 'Entrada registrada.')
        self.assertNotIn('source', event.metadata)

    def test_invalid_values(self):
        cases = [
            (0, 'maior que zero'),
            (-5, 'maior que zero'),
            (10.555, '2 casas decimais'),
        ]
        for value, message in cases:
            with self.subTest(value=value):
                self.assert_tool_error('lancar_entrada', message, banco_id=self.bank.pk, valor=value)
        self.assert_tool_error('lancar_entrada', '100 caracteres', banco_id=self.bank.pk, valor=1,
                               descricao='x' * 101)
        self.assertFalse(Inflow.objects.exists())

    def test_too_large_value_is_refused_with_message(self):
        self.assert_tool_error('lancar_entrada', 'dígitos', banco_id=self.bank.pk, valor=1e20)
        self.assertFalse(Inflow.objects.exists())

    def test_other_user_bank_is_not_found(self):
        self.assert_tool_error('lancar_entrada', 'não encontrado', banco_id=self.other_bank.pk, valor=10)
        self.assertFalse(Inflow.objects.exists())
        self.assertEqual(self.balance(self.other_bank), Decimal('1000.00'))


class OutflowTests(EntryToolsTestCase):
    def test_creates_outflow_with_category(self):
        data = self.call('lancar_saida', banco_id=self.bank.pk, valor=89.9, descricao='Mercado',
                         categoria_id=self.food.pk)
        self.assertTrue(data['lancado'])
        self.assertEqual(data['lancamento']['categoria'], 'Alimentação')
        self.assertEqual(data['lancamento']['banco'], 'Nubank')
        self.assertEqual(data['saldo_atual_banco'], 910.1)
        outflow = Outflow.objects.get()
        self.assertEqual((outflow.user, outflow.category, outflow.value), (self.user, self.food, Decimal('89.90')))
        self.assertEqual(self.balance(self.bank), Decimal('910.10'))
        event = AuditEvent.objects.get(action=actions.OUTFLOW_CREATE)
        self.assertEqual(event.description, 'Saída registrada pelo assistente de IA (Claude).')
        self.assertEqual(event.metadata['category_id'], self.food.pk)
        self.assertEqual(event.metadata['assistant_connection_id'], self.connection.pk)

    def test_without_category(self):
        data = self.call('lancar_saida', banco_id=self.bank.pk, valor=10)
        self.assertEqual(data['lancamento']['categoria'], 'Sem categoria')
        self.assertIsNone(Outflow.objects.get().category)

    def test_insufficient_balance(self):
        self.assert_tool_error('lancar_saida', 'Saldo insuficiente', banco_id=self.savings.pk, valor=50.01)
        self.assertFalse(Outflow.objects.exists())
        self.assertEqual(self.balance(self.savings), Decimal('50.00'))

    def test_other_user_bank_and_category_are_not_found(self):
        self.assert_tool_error('lancar_saida', 'não encontrado', banco_id=self.other_bank.pk, valor=10)
        self.assert_tool_error('lancar_saida', 'não encontrada', banco_id=self.bank.pk, valor=10,
                               categoria_id=self.other_category.pk)
        self.assertFalse(Outflow.objects.exists())

    def test_entries_belong_only_to_token_user(self):
        raw, _ = self.issue_token(f'{READ} {WRITE}', user=self.other)
        self.call('lancar_saida', raw_token=raw, user=self.other, banco_id=self.other_bank.pk, valor=10)
        self.assertEqual(Outflow.objects.get().user, self.other)
        self.assertEqual(self.call('listar_saidas')['quantidade'], 0)


class DuplicateTests(EntryToolsTestCase):
    def test_same_inflow_asks_for_confirmation(self):
        first = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100, descricao='Pix do João')
        second = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100, descricao='pix do joão')
        self.assertFalse(second['lancado'])
        self.assertTrue(second['confirmacao_necessaria'])
        self.assertIn('Já foi lançada uma entrada igual a esta há menos de 1 minuto', second['mensagem'])
        self.assertIn('confirmar_duplicado=true', second['mensagem'])
        self.assertEqual(second['lancamento_existente']['id'], first['lancamento']['id'])
        self.assertEqual(second['lancamento_existente']['banco'], 'Nubank')
        self.assertEqual(Inflow.objects.count(), 1)
        self.assertEqual(self.balance(self.bank), Decimal('1100.00'))

        third = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100, descricao='Pix do João',
                          confirmar_duplicado=True)
        self.assertTrue(third['lancado'])
        self.assertEqual(Inflow.objects.count(), 2)
        self.assertEqual(self.balance(self.bank), Decimal('1200.00'))

    def test_same_outflow_asks_for_confirmation(self):
        self.call('lancar_saida', banco_id=self.bank.pk, valor=30, categoria_id=self.food.pk)
        again = self.call('lancar_saida', banco_id=self.bank.pk, valor=30, categoria_id=self.food.pk)
        self.assertTrue(again['confirmacao_necessaria'])
        self.assertIn('uma saída igual', again['mensagem'])
        self.assertEqual(Outflow.objects.count(), 1)

    def test_different_entries_are_not_duplicates(self):
        self.call('lancar_saida', banco_id=self.bank.pk, valor=30, descricao='Café', categoria_id=self.food.pk)
        variations = [
            {'banco_id': self.savings.pk, 'valor': 30, 'descricao': 'Café', 'categoria_id': self.food.pk},
            {'banco_id': self.bank.pk, 'valor': 31, 'descricao': 'Café', 'categoria_id': self.food.pk},
            {'banco_id': self.bank.pk, 'valor': 30, 'descricao': 'Padaria', 'categoria_id': self.food.pk},
            {'banco_id': self.bank.pk, 'valor': 30, 'descricao': 'Café'},
        ]
        for arguments in variations:
            with self.subTest(**arguments):
                self.assertTrue(self.call('lancar_saida', **arguments)['lancado'])
        # entrada e saída iguais não se confundem
        self.assertTrue(self.call('lancar_entrada', banco_id=self.bank.pk, valor=30, descricao='Café')['lancado'])

    def test_old_entry_is_not_a_duplicate(self):
        first = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100)
        Inflow.objects.filter(pk=first['lancamento']['id']).update(
            created_at=timezone.now() - timedelta(minutes=11),
        )
        self.assertTrue(self.call('lancar_entrada', banco_id=self.bank.pk, valor=100)['lancado'])

    def test_message_reports_minutes(self):
        first = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100)
        Inflow.objects.filter(pk=first['lancamento']['id']).update(
            created_at=timezone.now() - timedelta(minutes=4, seconds=10),
        )
        again = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100)
        self.assertIn('há 4 minutos', again['mensagem'])

    def test_entry_made_on_screen_is_also_detected(self):
        register_inflow(user=self.user, bank=self.bank, value=Decimal('100'), title='Salário')
        again = self.call('lancar_entrada', banco_id=self.bank.pk, valor=100, descricao='Salário')
        self.assertTrue(again['confirmacao_necessaria'])

    def test_other_user_entry_is_not_a_duplicate(self):
        register_inflow(user=self.other, bank=self.other_bank, value=Decimal('100'), title='Salário')
        self.assertTrue(self.call('lancar_entrada', banco_id=self.bank.pk, valor=100, descricao='Salário')['lancado'])
