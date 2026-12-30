from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from accounts.testing import login_with_mfa
from auditing import actions
from auditing.models import AuditEvent
from banks.models import Bank
from categories.models import Category
from outflows.models import Outflow
from payment.models import CreditCard, Invoice, Payment


class InvoiceOutflowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ana', 'ana@exemplo.com', 'pass123')
        self.other = User.objects.create_user('bia', 'bia@exemplo.com', 'pass123')
        self.bank = self.create_bank(self.user, 'Nubank', '1000.00')
        Bank.objects.filter(pk=self.bank.pk).update(is_main=True)
        self.bank.refresh_from_db()
        self.second_bank = self.create_bank(self.user, 'Inter', '200.00')
        self.card = CreditCard.objects.create(
            user=self.user, bank=self.bank, name='Roxinho',
            credit_limit=Decimal('5000.00'), closing_day=20, due_day=28,
        )
        self.first = self.create_payment('Mercado', '250.55')
        self.second = self.create_payment('Farmácia', '49.45')
        self.invoice = Invoice.objects.get()
        login_with_mfa(self.client, self.user)

    def create_bank(self, user, name, balance):
        return Bank.objects.create(
            user=user, name=name, account_type='Corrente', agency=1, account=1,
            initial_balance=Decimal(balance), balance=Decimal(balance),
        )

    def create_payment(self, name, value):
        return Payment.objects.create(
            user=self.user, card=self.card, name=name, date_payment=date(2026, 8, 5), value=Decimal(value),
        )

    def pay(self, **data):
        data = {'register_outflow': '1', 'bank': self.bank.pk, 'value': '300.00', **data}
        return self.client.post(reverse('invoice_pay', args=[self.invoice.pk]), data)

    def unpay(self):
        return self.client.post(reverse('invoice_unpay', args=[self.invoice.pk]))

    def assert_state(self, *, status_paid, balance, outflows):
        self.invoice.refresh_from_db()
        self.bank.refresh_from_db()
        self.assertEqual(self.invoice.status == Invoice.PAID, status_paid)
        self.assertEqual(self.invoice.payments.filter(paid=status_paid).count(), 2)
        self.assertEqual(self.bank.balance, Decimal(balance))
        self.assertEqual(self.bank.current_balance, Decimal(balance))
        self.assertEqual(Outflow.objects.count(), outflows)

    def test_paying_registers_linked_outflow(self):
        self.assertEqual(self.pay().status_code, 200)

        self.assert_state(status_paid=True, balance='700.00', outflows=1)
        outflow = self.invoice.outflow
        self.assertEqual(outflow.value, Decimal('300.00'))
        self.assertEqual(outflow.title, 'Fatura Roxinho 08/2026')
        self.assertEqual(outflow.category.name, 'Cartão de Crédito')
        self.assertEqual(outflow.user, self.user)
        event = AuditEvent.objects.get(action=actions.OUTFLOW_CREATE)
        self.assertEqual(event.metadata['invoice_id'], self.invoice.pk)
        self.assertContains(self.client.get(reverse('invoice_list')), 'Saída de R$ 300,00 registrada em Nubank')

    def test_paying_twice_registers_only_one_outflow(self):
        self.pay()
        self.assertTrue(self.pay().json()['already_paid'])
        self.assert_state(status_paid=True, balance='700.00', outflows=1)

    def test_another_bank_can_be_chosen(self):
        Bank.objects.filter(pk=self.second_bank.pk).update(initial_balance=Decimal('900.00'))
        self.pay(bank=self.second_bank.pk)
        self.assertEqual(Outflow.objects.get().bank, self.second_bank)
        self.assert_state(status_paid=True, balance='1000.00', outflows=1)

    def test_insufficient_balance_changes_nothing(self):
        response = self.pay(bank=self.second_bank.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Saldo insuficiente', response.json()['error'])
        self.assert_state(status_paid=False, balance='1000.00', outflows=0)

    def test_changed_value_is_refused(self):
        response = self.pay(value='250.55')
        self.assertEqual(response.status_code, 400)
        self.assertIn('mudou', response.json()['error'])
        self.assert_state(status_paid=False, balance='1000.00', outflows=0)

    def test_invalid_data_and_foreign_bank_are_refused(self):
        foreign = self.create_bank(self.other, 'Banco da Bia', '9000.00')
        for data in ({'bank': foreign.pk}, {'bank': ''}, {'bank': 'x'}, {'value': ''}, {'value': 'abc'}):
            with self.subTest(data=data):
                self.assertEqual(self.pay(**data).status_code, 400)
        self.assert_state(status_paid=False, balance='1000.00', outflows=0)

    def test_foreign_invoice_is_not_found(self):
        login_with_mfa(self.client, self.other)
        self.assertEqual(self.pay().status_code, 404)
        self.assertEqual(self.unpay().status_code, 404)
        self.assert_state(status_paid=False, balance='1000.00', outflows=0)

    def test_paying_without_outflow_keeps_balance(self):
        self.pay(register_outflow='')
        self.assert_state(status_paid=True, balance='1000.00', outflows=0)

    def test_only_the_remaining_value_is_debited(self):
        self.client.post(reverse('payment_mark_paid', args=[self.first.pk]))
        response = self.pay(value='49.45')
        self.assertEqual(response.status_code, 200, response.content.decode('unicode_escape'))
        self.assert_state(status_paid=True, balance='950.55', outflows=1)

    def test_undo_removes_outflow_and_allows_paying_again(self):
        self.pay()
        self.assertEqual(self.unpay().status_code, 200)
        self.assert_state(status_paid=False, balance='1000.00', outflows=0)
        self.assertIsNone(self.invoice.outflow)
        self.assertTrue(self.unpay().json()['already_unpaid'])

        self.pay()
        self.assert_state(status_paid=True, balance='700.00', outflows=1)

    def test_single_purchase_cannot_be_reopened_after_outflow(self):
        self.pay()
        response = self.client.post(reverse('payment_mark_unpaid', args=[self.first.pk]))
        self.assertEqual(response.status_code, 400)
        self.assertIn('Desfazer pagamento', response.json()['error'])
        self.assert_state(status_paid=True, balance='700.00', outflows=1)

    def test_deleting_outflow_keeps_invoice(self):
        self.pay()
        Outflow.objects.get().delete()
        self.assert_state(status_paid=True, balance='1000.00', outflows=0)
        self.assertIsNone(self.invoice.outflow)

    def test_existing_category_is_reused_and_long_title_fits(self):
        category = Category.objects.create(user=self.user, name='cartão de crédito')
        CreditCard.objects.filter(pk=self.card.pk).update(name='C' * 150)
        self.pay()
        outflow = Outflow.objects.get()
        self.assertEqual(outflow.category, category)
        self.assertEqual(len(outflow.title), 100)
        self.assertTrue(outflow.title.endswith(' 08/2026'))

    def test_pages_offer_pay_and_undo_with_exact_values(self):
        detail = reverse('invoice_detail', args=[self.invoice.pk])
        for url in (reverse('invoice_list'), detail):
            response = self.client.get(url)
            self.assertContains(response, 'data-remaining="300.00"')
            self.assertContains(response, 'data-bs-target="#invoice-pay-modal"')
            self.assertContains(response, 'Nubank (saldo R$ 1.000,00)')
        self.pay()
        for url in (reverse('invoice_list') + '?show_hidden=1', detail):
            self.assertContains(self.client.get(url), 'data-bs-target="#invoice-unpay-modal"')
        self.assertContains(self.client.get(detail), reverse('outflow_detail', args=[Outflow.objects.get().pk]))
