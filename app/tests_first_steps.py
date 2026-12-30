"""Os primeiros cadastros de uma conta nova, pelas telas, começando do zero."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.testing import login_with_mfa
from banks.models import Bank
from categories.models import Category
from goals.models import MonthlyGoal
from inflows.models import Inflow
from investments.models import InvestmentAsset, InvestmentMovement
from outflows.models import Outflow
from payment.models import CreditCard, Payment
from signatures.models import Signature
from transfers.models import BankTransfer


class FirstStepsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='conta-nova', password='pass123')
        login_with_mfa(self.client, self.user)

    def submit(self, url_name, **data):
        response = self.client.post(reverse(url_name), data)
        errors = response.context['form'].errors if response.context and 'form' in response.context else ''
        self.assertEqual(response.status_code, 302, f'{url_name}: {errors}')

    def test_new_account_can_use_every_create_screen(self):
        today = timezone.localdate()
        mine = {'user': self.user}

        self.submit('bank_create', name='Banco A', account_type='Corrente', agency=1, account=1, initial_balance='1000')
        self.submit('bank_create', name='Banco B', account_type='Corrente', agency=1, account=2, initial_balance='0')
        bank, other = Bank.objects.get(name='Banco A', **mine), Bank.objects.get(name='Banco B', **mine)

        self.submit('category_create', name='Mercado')
        category = Category.objects.get(name='Mercado', **mine)

        self.submit('inflow_create', title='Salário', bank=bank.pk, value='100')
        self.submit('outflow_create', title='Compra', bank=bank.pk, category=category.pk, value='30')
        self.submit('transfer_create', title='Reserva', source_bank=bank.pk, destination_bank=other.pk, value='20')

        self.submit(
            'credit_card_create', name='Cartão', bank=bank.pk, credit_limit='500', closing_day=5, due_day=15, active='on',
        )
        card = CreditCard.objects.get(name='Cartão', **mine)
        self.submit(
            'payment_create', card=card.pk, name='Fone', category=category.pk,
            date_payment=today.isoformat(), value='50', parcelas=1,
        )
        self.submit(
            'signature_create', name='Streaming', value='10', billing_day=5, is_active='on',
            credit_card=card.pk, category=category.pk,
        )
        self.submit('goal_create', category=category.pk, value='300', month=today.month, year=today.year)
        self.submit(
            'investment_create', name='CDB', asset_type='RENDA_FIXA', bank=bank.pk,
            initial_amount='40', initial_date=today.isoformat(), is_active='on',
        )
        asset = InvestmentAsset.objects.get(name='CDB', **mine)
        self.submit(
            'investment_movement_create', asset=asset.pk, operation_type='APORTE', value='5',
            movement_date=today.isoformat(),
        )

        for model in (Inflow, Outflow, BankTransfer, Payment, Signature, MonthlyGoal, InvestmentMovement):
            with self.subTest(model=model.__name__):
                self.assertTrue(model.objects.filter(**mine).exists())
        for name in ('dashboard', 'bank_list', 'outflow_list', 'invoice_list', 'goal_dashboard', 'investment_list'):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
