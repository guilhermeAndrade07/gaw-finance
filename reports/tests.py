from django.contrib.auth.models import User
from django.test import TestCase, Client

from accounts.testing import login_with_mfa


class ReportViewTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user(username='testuser', password='testpass123')
        self.client = Client()
        login_with_mfa(self.client, self.user)

    def test_custom_report_requires_auth(self):
        c = Client()
        resp = c.get('/reports/custom/')
        self.assertEqual(resp.status_code, 302)

    def test_custom_report_pdf_default_sections(self):
        resp = self.client.get('/reports/custom/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_custom_report_pdf_selected_sections(self):
        resp = self.client.get('/reports/custom/?sections=summary&sections=inflows')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_custom_report_pdf_all_sections(self):
        resp = self.client.get(
            '/reports/custom/'
            '?sections=summary&sections=inflows&sections=outflows'
            '&sections=by_category&sections=investments'
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_custom_report_pdf_with_credit_card_section(self):
        resp = self.client.get('/reports/custom/?sections=summary&sections=credit_card')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_investments_report_requires_auth(self):
        c = Client()
        resp = c.get('/reports/investments/')
        self.assertEqual(resp.status_code, 302)

    def test_investments_report_pdf(self):
        from .models import GeneratedReport

        resp = self.client.get('/reports/investments/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertIn('relatorio_investimentos', resp['Content-Disposition'])
        self.assertTrue(
            GeneratedReport.objects.filter(user=User.objects.get(username='testuser'), report_type='investments').exists()
        )

    def test_investments_report_pdf_with_assets(self):
        from decimal import Decimal
        from banks.models import Bank
        from investments.models import InvestmentAsset

        user = User.objects.get(username='testuser')
        bank = Bank.objects.create(
            user=user,
            name='Banco Principal',
            account_type='Corrente',
            agency=1,
            account=1,
        )
        InvestmentAsset.objects.create(
            user=user,
            bank=bank,
            name='Tesouro Selic',
            asset_type='RENDA_FIXA',
            institution='B3',
            current_value=Decimal('10000.00'),
        )

        resp = self.client.get('/reports/investments/')
        self.assertEqual(resp.status_code, 200)
        pdf_content = resp.content
        self.assertTrue(len(pdf_content) > 0)
        # PDF minimo gera bytes de conteudo apos o cabecalho
        self.assertTrue(b'PDF' in pdf_content[:8])


class GoalsReportSectionTests(TestCase):
    def setUp(self):
        from datetime import datetime

        from django.utils import timezone
        from decimal import Decimal

        from banks.models import Bank
        from categories.models import Category
        from goals.models import MonthlyGoal
        from outflows.models import Outflow

        self.Decimal = Decimal
        self.user = User.objects.create_user(username='goals-report', password='pass123')
        self.other_user = User.objects.create_user(username='goals-report-other', password='pass123')
        self.food = Category.objects.create(user=self.user, name='Alimentacao')
        self.transport = Category.objects.create(user=self.user, name='Transporte')
        bank = Bank.objects.create(
            user=self.user, name='Banco Metas', account_type='Corrente', agency=1, account=1,
            initial_balance=Decimal('5000.00'), balance=Decimal('5000.00'),
        )

        MonthlyGoal.objects.create(user=self.user, category=self.food, value=Decimal('100.00'), month=8, year=2026)
        MonthlyGoal.objects.create(user=self.user, category=self.transport, value=Decimal('200.00'), month=8, year=2026)
        MonthlyGoal.objects.create(user=self.user, category=None, value=Decimal('50.00'), month=8, year=2026)
        MonthlyGoal.objects.create(user=self.user, category=self.food, value=Decimal('300.00'), month=9, year=2026)

        other_category = Category.objects.create(user=self.other_user, name='Outro')
        MonthlyGoal.objects.create(user=self.other_user, category=other_category, value=Decimal('10.00'), month=8, year=2026)

        def outflow(value, category, month):
            created = Outflow.objects.create(
                user=self.user, title='Gasto', bank=bank, category=category, value=Decimal(value),
            )
            Outflow.objects.filter(pk=created.pk).update(
                created_at=timezone.make_aware(datetime(2026, month, 10, 12, 0)),
            )

        outflow('120.00', self.food, 8)        # 120% -> estourada
        outflow('150.00', self.transport, 8)   # 75%  -> atencao
        outflow('10.00', None, 8)              # 20%  -> dentro
        outflow('999.00', self.food, 9)        # outro mes

    def test_rows_for_selected_month(self):
        from .services import get_goal_report_rows

        rows = get_goal_report_rows(self.user, 8, 2026)
        by_category = {row['category']: row for row in rows}

        self.assertEqual(len(rows), 3)
        self.assertEqual(by_category['Alimentacao']['spent'], self.Decimal('120.00'))
        self.assertEqual(by_category['Alimentacao']['remaining'], self.Decimal('-20.00'))
        self.assertEqual(by_category['Alimentacao']['status'], 'exceeded')
        self.assertEqual(by_category['Transporte']['status'], 'warning')
        self.assertEqual(by_category['Transporte']['percentage'], self.Decimal('75.0'))
        self.assertEqual(by_category['Sem categoria']['status'], 'ok')
        self.assertEqual(by_category['Alimentacao']['period'], 'Ago/2026')

    def test_rows_for_all_periods_are_user_scoped(self):
        from .services import get_goal_report_rows

        rows = get_goal_report_rows(self.user)

        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[-1]['period'], 'Set/2026')
        self.assertEqual(rows[-1]['spent'], self.Decimal('999.00'))

    def test_custom_report_with_goals_section(self):
        login_with_mfa(self.client, self.user)

        resp = self.client.get('/reports/custom/?sections=goals&month=8&year=2026')

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_custom_report_goals_section_without_goals(self):
        login_with_mfa(self.client, self.other_user)

        resp = self.client.get('/reports/custom/?sections=goals&month=1&year=2025')

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_report_page_offers_goals_section(self):
        login_with_mfa(self.client, self.user)

        resp = self.client.get('/reports/')

        self.assertContains(resp, 'value="goals"')
