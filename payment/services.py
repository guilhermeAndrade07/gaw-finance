import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from auditing import actions
from auditing.services import record_audit_event
from categories.models import Category
from outflows.services import delete_outflow, register_outflow
from .models import Invoice, Payment

INVOICE_CATEGORY_NAME = 'Cartão de Crédito'


def _add_months(base_date, months):
    month_index = base_date.month - 1 + months
    year = base_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(base_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _clamp_day(year, month, day):
    last_day = calendar.monthrange(year, month)[1]
    return min(day, last_day)


def get_or_create_invoice_for_payment(card, purchase_date):
    if card.closing_day is None or card.due_day is None:
        return None

    year = purchase_date.year
    month = purchase_date.month

    effective_closing_day = _clamp_day(year, month, card.closing_day)

    if purchase_date.day < effective_closing_day:
        closing_date = date(year, month, effective_closing_day)
    else:
        next_month = _add_months(date(year, month, 1), 1)
        closing_date = date(
            next_month.year,
            next_month.month,
            _clamp_day(next_month.year, next_month.month, card.closing_day),
        )

    if card.due_day > card.closing_day:
        due_date = date(
            closing_date.year,
            closing_date.month,
            _clamp_day(closing_date.year, closing_date.month, card.due_day),
        )
    else:
        next_month_after_close = _add_months(date(closing_date.year, closing_date.month, 1), 1)
        due_date = date(
            next_month_after_close.year,
            next_month_after_close.month,
            _clamp_day(
                next_month_after_close.year,
                next_month_after_close.month,
                card.due_day,
            ),
        )

    invoice, _ = Invoice.objects.get_or_create(
        card=card,
        closing_date=closing_date,
        defaults={'due_date': due_date, 'user': card.user},
    )
    return invoice


def assign_invoice_to_payment(payment):
    if payment.card_id is None or payment.date_payment is None:
        return

    card = payment.card
    if card.closing_day is None or card.due_day is None:
        return

    invoice = get_or_create_invoice_for_payment(card, payment.date_payment)
    if invoice is None:
        return

    if payment.invoice_id != invoice.id:
        payment.invoice = invoice
        payment.save(update_fields=['invoice'])


def _validate_payment_owner(user, card, category):
    if card.user_id != user.id:
        raise ValidationError('O cartao informado não pertence ao usuario autenticado.')
    if category is not None and category.user_id != user.id:
        raise ValidationError('A categoria informada não pertence ao usuario autenticado.')


def get_card_credit_summary(user, card):
    """Limite, valor utilizado (compras não pagas) e disponível do cartão."""
    credit_used = Payment.objects.filter(
        user=user,
        card=card,
        paid=False,
    ).aggregate(total=Sum('value'))['total'] or Decimal('0.00')
    return {
        'limit': card.credit_limit,
        'used': credit_used,
        'available': max(card.credit_limit - credit_used, Decimal('0.00')),
    }


def _validate_credit_limit(user, card, value):
    credit_available = get_card_credit_summary(user, card)['available']

    if value > credit_available:
        raise ValidationError(
            f'Limite insuficiente! Limite disponível: R$ {credit_available}'
        )


def _installment_values(total_value, parcelas):
    if total_value is None or parcelas < 1:
        raise ValidationError('Os dados da compra sao invalidos.')

    installment_value = (Decimal(total_value) / Decimal(parcelas)).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP,
    )
    accumulated = Decimal('0.00')
    values = []

    for index in range(parcelas):
        if index == parcelas - 1:
            values.append((Decimal(total_value) - accumulated).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP,
            ))
        else:
            values.append(installment_value)
            accumulated += installment_value

    return values


@transaction.atomic
def register_payment(
    *,
    user,
    card,
    name,
    date_payment,
    value,
    parcelas=1,
    description=None,
    category=None,
    paid=False,
):
    _validate_payment_owner(user, card, category)

    if value is None or value <= Decimal('0.00'):
        raise ValidationError('O valor da compra deve ser maior que zero.')
    if parcelas < 1 or parcelas > 60:
        raise ValidationError('O numero de parcelas deve estar entre 1 e 60.')

    _validate_credit_limit(user, card, value)

    if parcelas == 1:
        payment = Payment.objects.create(
            user=user,
            card=card,
            name=name,
            description=description,
            category=category,
            date_payment=date_payment,
            value=value,
            parcelas=parcelas,
            paid=paid,
        )
        record_audit_event(
            action=actions.PAYMENT_CREATE,
            user=user,
            resource_type='Payment',
            resource_id=payment.pk,
            description='Compra registrada.',
            metadata={'value': str(value), 'parcelas': parcelas, 'card_id': card.pk},
        )
        return payment

    payments_to_create = []
    installment_values = _installment_values(value, parcelas)

    for index, current_value in enumerate(installment_values):
        current_date = _add_months(date_payment, index) if date_payment else None
        payments_to_create.append(
            Payment(
                user=user,
                card=card,
                name=f'{name} ({index + 1}/{parcelas})',
                description=description,
                category=category,
                date_payment=current_date,
                value=current_value,
                parcelas=parcelas,
                paid=paid,
            )
        )

    Payment.objects.bulk_create(payments_to_create)

    if card.closing_day is not None and card.due_day is not None:
        for payment in payments_to_create:
            if payment.pk:
                assign_invoice_to_payment(payment)

    record_audit_event(
        action=actions.PAYMENT_CREATE,
        user=user,
        resource_type='Payment',
        resource_id=payments_to_create[0].pk if payments_to_create else '',
        description='Compra parcelada registrada.',
        metadata={'value': str(value), 'parcelas': parcelas, 'card_id': card.pk},
    )
    return payments_to_create[0]


def _refresh_invoice_status(invoice):
    payments = invoice.payments.all()
    if not payments:
        return

    unpaid_count = payments.filter(paid=False).count()
    today = timezone.localdate()

    if unpaid_count == 0:
        invoice.status = Invoice.PAID
    elif invoice.status == Invoice.PAID:
        invoice.status = Invoice.CLOSED if invoice.closing_date < today else Invoice.OPEN
    else:
        return

    invoice.save(update_fields=['status', 'updated_at'])


@transaction.atomic
def mark_payment_paid(*, user, payment_id):
    invoice_id = Payment.objects.filter(pk=payment_id, user=user).values_list(
        'invoice_id', flat=True,
    ).first()
    if invoice_id is None and not Payment.objects.filter(pk=payment_id, user=user).exists():
        raise ValidationError('A compra não pertence ao usuario autenticado.')

    with transaction.atomic():
        if invoice_id is not None:
            Invoice.objects.select_for_update().get(pk=invoice_id)

        payment = Payment.objects.select_for_update().get(pk=payment_id, user=user)
        changed = not payment.paid
        if not changed:
            return payment

        payment.paid = True
        payment.save(update_fields=['paid', 'update_at'])

        if payment.invoice_id:
            invoice = Invoice.objects.get(pk=payment.invoice_id)
            _refresh_invoice_status(invoice)

        payment._status_changed = changed
        if changed:
            record_audit_event(
                action=actions.PAYMENT_MARK_PAID,
                user=user,
                resource_type='Payment',
                resource_id=payment.pk,
                description='Compra marcada como paga.',
                metadata={'invoice_id': payment.invoice_id},
            )
        return payment


@transaction.atomic
def mark_payment_unpaid(*, user, payment_id):
    invoice_id = Payment.objects.filter(pk=payment_id, user=user).values_list(
        'invoice_id', flat=True,
    ).first()
    if invoice_id is None and not Payment.objects.filter(pk=payment_id, user=user).exists():
        raise ValidationError('A compra não pertence ao usuario autenticado.')

    with transaction.atomic():
        if invoice_id is not None:
            Invoice.objects.select_for_update().get(pk=invoice_id)

        payment = Payment.objects.select_for_update().get(pk=payment_id, user=user)
        changed = payment.paid
        if not changed:
            return payment

        # Reabrir só uma compra deixaria a saída da fatura inteira no banco.
        if payment.invoice_id and payment.invoice.outflow_id:
            raise ValidationError(
                'Esta fatura foi paga com saída no banco. Use "Desfazer pagamento" na fatura.'
            )

        payment.paid = False
        payment.save(update_fields=['paid', 'update_at'])

        if payment.invoice_id:
            invoice = Invoice.objects.get(pk=payment.invoice_id)
            _refresh_invoice_status(invoice)

        payment._status_changed = changed
        if changed:
            record_audit_event(
                action=actions.PAYMENT_MARK_UNPAID,
                user=user,
                resource_type='Payment',
                resource_id=payment.pk,
                description='Compra desmarcada como paga.',
                metadata={'invoice_id': payment.invoice_id},
            )
        return payment


def _invoice_category(user):
    category = Category.objects.filter(user=user, name__iexact=INVOICE_CATEGORY_NAME).first()
    return category or Category.objects.create(
        user=user,
        name=INVOICE_CATEGORY_NAME,
        description='Pagamentos de faturas de cartão',
    )


@transaction.atomic
def mark_invoice_paid(invoice, *, bank=None, expected_value=None):
    """Marca a fatura como paga e, se um banco for informado, registra a saída nele.

    A saída vale o que falta pagar. ``expected_value`` é o valor que a pessoa confirmou
    na tela: se a fatura mudou desde então, nada é feito. Sem saldo, idem.
    """
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    changed = invoice.status != Invoice.PAID
    if not changed:
        invoice._status_changed = False
        return invoice

    value = invoice.remaining.quantize(Decimal('0.01'))
    if expected_value is not None and value != expected_value:
        raise ValidationError('O valor da fatura mudou. Atualize a página e confira antes de pagar.')

    if bank is not None and value > Decimal('0.00'):
        suffix = f' {invoice.closing_date:%m/%Y}'
        invoice.outflow = register_outflow(
            user=invoice.card.user,
            bank=bank,
            value=value,
            title=f'Fatura {invoice.card.name}'[:100 - len(suffix)] + suffix,
            category=_invoice_category(invoice.card.user),
            audit_description='Saída registrada pelo pagamento de fatura.',
            audit_metadata={'invoice_id': invoice.pk},
        )

    invoice.status = Invoice.PAID
    invoice.save(update_fields=['status', 'outflow', 'updated_at'])
    invoice.payments.update(paid=True)
    invoice._status_changed = True
    record_audit_event(
        action=actions.INVOICE_MARK_PAID,
        user=invoice.user,
        resource_type='Invoice',
        resource_id=invoice.pk,
        description='Fatura marcada como paga.',
        metadata={'card_id': invoice.card_id, 'outflow_id': invoice.outflow_id},
    )
    return invoice


@transaction.atomic
def mark_invoice_unpaid(invoice):
    """Reabre a fatura e exclui a saída gerada no pagamento, devolvendo o valor ao banco."""
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    changed = invoice.status == Invoice.PAID
    if not changed:
        invoice._status_changed = False
        return invoice

    outflow = invoice.outflow
    today = timezone.localdate()
    invoice.status = Invoice.OPEN if invoice.closing_date >= today else Invoice.CLOSED
    invoice.outflow = None
    invoice.save(update_fields=['status', 'outflow', 'updated_at'])
    if outflow is not None:
        delete_outflow(user=invoice.card.user, outflow=outflow)
    invoice.payments.update(paid=False)
    invoice._status_changed = True
    record_audit_event(
        action=actions.INVOICE_MARK_UNPAID,
        user=invoice.user,
        resource_type='Invoice',
        resource_id=invoice.pk,
        description='Fatura desmarcada como paga.',
        metadata={'card_id': invoice.card_id},
    )
    return invoice


@transaction.atomic
def close_past_invoices():
    today = timezone.localdate()
    Invoice.objects.filter(
        status=Invoice.OPEN,
        closing_date__lt=today,
    ).update(status=Invoice.CLOSED)


@transaction.atomic
def backfill_invoices():
    payments = Payment.objects.filter(
        invoice__isnull=True,
        card__isnull=False,
        date_payment__isnull=False,
        card__closing_day__isnull=False,
        card__due_day__isnull=False,
    ).select_related('card')

    for payment in payments:
        assign_invoice_to_payment(payment)
