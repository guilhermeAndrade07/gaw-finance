from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
)

from django.utils import timezone
from django.utils.formats import date_format
from django.db.models import Sum
from xml.sax.saxutils import escape

from inflows.models import Inflow
from outflows.models import Outflow
from investments.models import InvestmentAsset
from categories.models import Category
from payment.models import CreditCard, Payment
from goals.models import MONTHS_PT_BR, MonthlyGoal
from app.metrics import get_goal_spent
from reportlab.lib.enums import TA_LEFT

STYLE_TITLE = ParagraphStyle(
    'CustomTitle',
    parent=getSampleStyleSheet()['Title'],
    fontSize=18,
    spaceAfter=20,
)

STYLE_SUBTITLE = ParagraphStyle(
    'CustomSubtitle',
    parent=getSampleStyleSheet()['Normal'],
    fontSize=10,
    textColor=colors.grey,
    spaceAfter=16,
)

STYLE_SECTION = ParagraphStyle(
    'SectionTitle',
    parent=getSampleStyleSheet()['Heading2'],
    fontSize=14,
    spaceBefore=16,
    spaceAfter=10,
)

STYLE_CELL = ParagraphStyle(
    'CellText',
    parent=getSampleStyleSheet()['Normal'],
    fontSize=9,
    leading=11,
    alignment=TA_LEFT,
)

TABLE_STYLE = TableStyle([
    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2e8b57')),
    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
    ('FONTSIZE', (0, 0), (-1, -1), 9),
    ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f0f4f8')]),
    ('TOPPADDING', (0, 0), (-1, -1), 6),
    ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
])

VALID_SECTIONS = ['summary', 'inflows', 'outflows', 'by_category', 'goals', 'investments', 'credit_card']


def _fmt(value):
    return f'R$ {Decimal(value):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _fmt_signed(value):
    value = Decimal(value)
    return f'-{_fmt(-value)}' if value < 0 else _fmt(value)


def _truncate(text, max_len=35):
    if text and len(text) > max_len:
        return text[:max_len - 3] + '...'
    return text or ''


def _cell(text):
    return Paragraph(escape(str(text)), STYLE_CELL)


def _build_doc(buffer, title):
    return SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=2 * cm,
        bottomMargin=1.5 * cm,
        title=title,
    )


def _header(story, title, username):
    story.append(Paragraph('GAW Finance', STYLE_TITLE))
    story.append(Paragraph(escape(title), STYLE_SECTION))
    story.append(Paragraph(escape(f'Usuario: {username} | Gerado em: {date_format(timezone.localtime(timezone.now()), "d/m/Y H:i")}'), STYLE_SUBTITLE))
    story.append(Spacer(1, 0.5 * cm))


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(1.5 * cm, 1 * cm, f'GAW Finance - Pagina {doc.page}')
    canvas.drawRightString(A4[0] - 1.5 * cm, 1 * cm, date_format(timezone.localtime(timezone.now()), 'd/m/Y H:i'))
    canvas.restoreState()


def _period_filter(qs, month, year):
    if month and year:
        return qs.filter(created_at__month=month, created_at__year=year), f'{month:02d}/{year}'
    return qs, 'Todo o período'


def _build_summary_block(story, user, month, year):
    inflows_qs, _ = _period_filter(Inflow.objects.filter(user=user), month, year)
    outflows_qs, _ = _period_filter(Outflow.objects.filter(user=user), month, year)

    total_inflows = sum(i.value for i in inflows_qs)
    total_outflows = sum(o.value for o in outflows_qs)
    balance = total_inflows - total_outflows

    summary_data = [
        ['Métrica', 'Valor'],
        ['Total de Entradas', _fmt(total_inflows)],
        ['Total de Saídas', _fmt(total_outflows)],
        ['Saldo do Período', _fmt(balance)],
    ]
    story.append(Paragraph('Resumo', STYLE_SECTION))
    summary_table = Table(summary_data, colWidths=[8 * cm, 8 * cm])
    summary_table.setStyle(TABLE_STYLE)
    story.append(summary_table)
    story.append(Spacer(1, 0.8 * cm))


def _build_inflows_block(story, user, month, year):
    inflows_qs, _ = _period_filter(Inflow.objects.filter(user=user), month, year)

    story.append(Paragraph('Entradas', STYLE_SECTION))
    inflow_data = [['Data', 'Banco', 'Valor']]
    for inflow in inflows_qs:
        inflow_data.append([
            date_format(inflow.created_at, 'd/m/Y'),
            str(inflow.bank),
            _fmt(inflow.value),
        ])
    if len(inflow_data) == 1:
        inflow_data.append(['-', 'Nenhuma entrada', '-'])
    inflow_table = Table(inflow_data, colWidths=[4 * cm, 8 * cm, 4 * cm])
    inflow_table.setStyle(TABLE_STYLE)
    story.append(inflow_table)
    story.append(Spacer(1, 0.8 * cm))


def _build_outflows_block(story, user, month, year):
    outflows_qs, _ = _period_filter(Outflow.objects.filter(user=user), month, year)

    story.append(Paragraph('Saídas', STYLE_SECTION))
    outflow_data = [['Data', 'Banco', 'Categoria', 'Valor']]
    for outflow in outflows_qs:
        outflow_data.append([
            date_format(outflow.created_at, 'd/m/Y'),
            str(outflow.bank),
            str(outflow.category) if outflow.category else '-',
            _fmt(outflow.value),
        ])
    if len(outflow_data) == 1:
        outflow_data.append(['-', 'Nenhuma saída', '-', '-'])
    outflow_table = Table(outflow_data, colWidths=[3.5 * cm, 5 * cm, 5 * cm, 3.5 * cm])
    outflow_table.setStyle(TABLE_STYLE)
    story.append(outflow_table)
    story.append(Spacer(1, 0.8 * cm))


def _build_by_category_block(story, user, month, year):
    outflows_qs, _ = _period_filter(Outflow.objects.filter(user=user), month, year)

    story.append(Paragraph('Despesas por Categoria', STYLE_SECTION))
    categories = Category.objects.filter(user=user)
    cat_data = [['Categoria', 'Número de Saídas', 'Total']]
    total_all = Decimal(0)

    for cat in categories:
        cat_outflows = outflows_qs.filter(category=cat)
        total = sum(o.value for o in cat_outflows)
        count = cat_outflows.count()
        if count > 0:
            cat_data.append([cat.name, str(count), _fmt(total)])
            total_all += total

    uncategorized = outflows_qs.filter(category__isnull=True)
    if uncategorized.exists():
        total_unc = sum(o.value for o in uncategorized)
        cat_data.append(['Sem categoria', str(uncategorized.count()), _fmt(total_unc)])
        total_all += total_unc

    if len(cat_data) == 1:
        cat_data.append(['Nenhuma despesa encontrada', '-', '-'])

    cat_data.append(['TOTAL', '', _fmt(total_all)])
    cat_table = Table(cat_data, colWidths=[8 * cm, 4 * cm, 5 * cm])
    cat_table.setStyle(TABLE_STYLE)
    cat_table.setStyle(TableStyle([
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#d4edda')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
    ]))
    story.append(cat_table)
    story.append(Spacer(1, 0.8 * cm))


def _build_investments_block(story, user):
    assets = InvestmentAsset.objects.filter(user=user).select_related('bank')

    total_current = sum(a.current_value for a in assets)
    total_active = assets.filter(is_active=True).count()

    summary_data = [
        ['Métrica', 'Valor'],
        ['Total Investido', _fmt(total_current)],
        ['Ativos Ativos', str(total_active)],
        ['Total de Ativos', str(assets.count())],
    ]
    story.append(Paragraph('Investimentos - Resumo', STYLE_SECTION))
    summary_table = Table(summary_data, colWidths=[8 * cm, 8 * cm])
    summary_table.setStyle(TABLE_STYLE)
    story.append(summary_table)
    story.append(Spacer(1, 0.8 * cm))

    story.append(Paragraph('Carteira de Investimentos', STYLE_SECTION))
    asset_data = [
        [
            Paragraph('Ativo', STYLE_CELL),
            Paragraph('Tipo', STYLE_CELL),
            Paragraph('Instituição', STYLE_CELL),
            Paragraph('Valor Atual', STYLE_CELL),
            Paragraph('Status', STYLE_CELL),
        ]
    ]

    for asset in assets:
        asset_data.append([
            _cell(_truncate(asset.name)),
            _cell(asset.get_asset_type_display()),
            _cell(asset.institution or '-'),
            _cell(_fmt(asset.current_value)),
            _cell('Ativo' if asset.is_active else 'Inativo'),
        ])

    if len(asset_data) == 1:
        asset_data.append([
            _cell('Nenhum investimento encontrado'),
            _cell('-'), _cell('-'), _cell('-'), _cell('-'),
        ])

    asset_table = Table(asset_data, colWidths=[5 * cm, 2.8 * cm, 3.7 * cm, 2.5 * cm, 2 * cm])
    asset_table.setStyle(TABLE_STYLE)
    story.append(asset_table)


def _build_credit_card_block(story, user, month, year):
    cards = CreditCard.objects.filter(user=user).select_related('bank')

    story.append(Paragraph('Cartões de Crédito - Resumo', STYLE_SECTION))
    card_data = [
        [
            _cell('Cartão'),
            _cell('Banco'),
            _cell('Limite'),
            _cell('Utilizado'),
            _cell('Disponível'),
            _cell('Status'),
        ]
    ]

    total_limit = Decimal('0')
    total_used = Decimal('0')

    for card in cards:
        unpaid = Payment.objects.filter(card=card, paid=False).aggregate(
            total=Sum('value')
        )['total'] or Decimal('0')
        available = card.credit_limit - unpaid
        total_limit += card.credit_limit
        total_used += unpaid

        card_data.append([
            _cell(_truncate(card.name)),
            _cell(card.bank.name),
            _cell(_fmt(card.credit_limit)),
            _cell(_fmt(unpaid)),
            _cell(_fmt(available)),
            _cell('Ativo' if card.active else 'Inativo'),
        ])

    if len(card_data) == 1:
        card_data.append([
            _cell('Nenhum cartão encontrado'),
            _cell('-'), _cell('-'), _cell('-'), _cell('-'), _cell('-'),
        ])
    else:
        card_data.append([
            _cell('TOTAL'),
            _cell(''),
            _cell(_fmt(total_limit)),
            _cell(_fmt(total_used)),
            _cell(_fmt(total_limit - total_used)),
            _cell(''),
        ])

    card_table = Table(card_data, colWidths=[4 * cm, 3 * cm, 3 * cm, 3 * cm, 3 * cm, 2 * cm])
    card_table.setStyle(TABLE_STYLE)
    card_table.setStyle(TableStyle([
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#d4edda')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
    ]))
    story.append(card_table)
    story.append(Spacer(1, 0.8 * cm))

    payments_qs, _ = _period_filter(Payment.objects.filter(user=user).select_related('card'), month, year)

    story.append(Paragraph('Compras no Cartão - Período', STYLE_SECTION))
    payment_data = [
        [
            _cell('Data'),
            _cell('Compra'),
            _cell('Cartão'),
            _cell('Parcelas'),
            _cell('Valor'),
        ]
    ]

    period_total = Decimal('0')
    for payment in payments_qs:
        period_total += payment.value
        payment_data.append([
            _cell(date_format(payment.date_payment, 'd/m/Y')),
            _cell(_truncate(payment.name)),
            _cell(_truncate(str(payment.card) if payment.card else '-')),
            _cell(payment.parcelas_display),
            _cell(_fmt(payment.value)),
        ])

    if len(payment_data) == 1:
        payment_data.append([
            _cell('Nenhuma compra encontrada'),
            _cell('-'), _cell('-'), _cell('-'), _cell('-'),
        ])
    else:
        payment_data.append([
            _cell('TOTAL'),
            _cell(''), _cell(''), _cell(''),
            _cell(_fmt(period_total)),
        ])

    payment_table = Table(payment_data, colWidths=[2.5 * cm, 6.5 * cm, 3.5 * cm, 2 * cm, 2.5 * cm])
    payment_table.setStyle(TABLE_STYLE)
    payment_table.setStyle(TableStyle([
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#d4edda')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
    ]))
    story.append(payment_table)
    story.append(Spacer(1, 0.8 * cm))


GOAL_WARNING_RATIO = Decimal('0.70')

GOAL_STATUS_LABELS = {
    'ok': 'Dentro da meta',
    'warning': 'Atenção',
    'exceeded': 'Estourada',
}

GOAL_STATUS_COLORS = {
    'ok': '#1e7e34',
    'warning': '#b8860b',
    'exceeded': '#c82333',
}


def get_goal_report_rows(user, month=None, year=None):
    """Metas do periodo com gasto, restante, percentual e status (mesmas faixas do dashboard)."""
    goals = MonthlyGoal.objects.filter(user=user).select_related('category')
    if month and year:
        goals = goals.filter(month=month, year=year)
    goals = goals.order_by('year', 'month', 'category__name')

    rows = []
    for goal in goals:
        spent = get_goal_spent(user, goal)
        ratio = spent / goal.value if goal.value > 0 else Decimal('0')
        if ratio > 1:
            status = 'exceeded'
        elif ratio >= GOAL_WARNING_RATIO:
            status = 'warning'
        else:
            status = 'ok'
        rows.append({
            'period': f'{MONTHS_PT_BR.get(goal.month, str(goal.month))[:3]}/{goal.year}',
            'category': goal.category_display,
            'goal': goal.value,
            'spent': spent,
            'remaining': goal.value - spent,
            'percentage': (ratio * 100).quantize(Decimal('0.1')),
            'status': status,
        })
    return rows


def _build_goals_block(story, user, month, year):
    rows = get_goal_report_rows(user, month, year)

    story.append(Paragraph('Metas de Gastos', STYLE_SECTION))

    if rows:
        counts = {key: sum(1 for r in rows if r['status'] == key) for key in GOAL_STATUS_LABELS}
        story.append(Paragraph(
            escape(
                f'{len(rows)} meta(s): {counts["ok"]} dentro da meta, '
                f'{counts["warning"]} em atenção e {counts["exceeded"]} estourada(s).'
            ),
            STYLE_SUBTITLE,
        ))

    goal_data = [[
        _cell('Mês'), _cell('Categoria'), _cell('Meta'), _cell('Gasto'),
        _cell('Restante'), _cell('%'), _cell('Status'),
    ]]
    status_styles = []

    total_goal = Decimal('0')
    total_spent = Decimal('0')
    for index, row in enumerate(rows, start=1):
        total_goal += row['goal']
        total_spent += row['spent']
        goal_data.append([
            _cell(row['period']),
            _cell(_truncate(row['category'], 25)),
            _cell(_fmt(row['goal'])),
            _cell(_fmt(row['spent'])),
            _cell(_fmt_signed(row['remaining'])),
            _cell(f'{row["percentage"]}%'.replace('.', ',')),
            Paragraph(
                f'<font color="{GOAL_STATUS_COLORS[row["status"]]}">'
                f'<b>{escape(GOAL_STATUS_LABELS[row["status"]])}</b></font>',
                STYLE_CELL,
            ),
        ])

    if not rows:
        goal_data.append([
            _cell('Nenhuma meta cadastrada no período'),
            _cell('-'), _cell('-'), _cell('-'), _cell('-'), _cell('-'), _cell('-'),
        ])
    else:
        goal_data.append([
            _cell('TOTAL'), _cell(''),
            _cell(_fmt(total_goal)),
            _cell(_fmt(total_spent)),
            _cell(_fmt_signed(total_goal - total_spent)),
            _cell(''), _cell(''),
        ])
        status_styles = [
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#d4edda')),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ]

    goal_table = Table(
        goal_data,
        colWidths=[2.2 * cm, 3.8 * cm, 2.4 * cm, 2.4 * cm, 2.4 * cm, 1.6 * cm, 3.2 * cm],
    )
    goal_table.setStyle(TABLE_STYLE)
    if status_styles:
        goal_table.setStyle(TableStyle(status_styles))
    story.append(goal_table)
    story.append(Spacer(1, 0.8 * cm))


SECTION_BUILDERS = {
    'summary': _build_summary_block,
    'inflows': _build_inflows_block,
    'outflows': _build_outflows_block,
    'by_category': _build_by_category_block,
    'goals': _build_goals_block,
    'investments': _build_investments_block,
    'credit_card': _build_credit_card_block,
}


def generate_custom_report(user, sections=None, month=None, year=None):
    if not sections:
        sections = VALID_SECTIONS
    sections = [s for s in sections if s in VALID_SECTIONS]
    if not sections:
        sections = VALID_SECTIONS

    buffer = BytesIO()
    doc = _build_doc(buffer, 'Relatório Personalizado')
    story = []

    _header(story, 'Relatório Personalizado', user.username)

    _, period_label = _period_filter(
        Outflow.objects.none(), month, year
    )
    story.append(Paragraph(escape(f'Período: {period_label}'), STYLE_SECTION))

    for i, section in enumerate(sections):
        if i > 0:
            story.append(Spacer(1, 0.4 * cm))
        builder = SECTION_BUILDERS[section]
        if section == 'investments':
            builder(story, user)
        else:
            builder(story, user, month, year)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    buffer.seek(0)
    return buffer


def generate_investments_report(user):
    """Gera o relatorio dedicado de investimentos (carteira completa)."""
    buffer = BytesIO()
    doc = _build_doc(buffer, 'Relatório de Investimentos')
    story = []

    _header(story, 'Relatório de Investimentos', user.username)
    _build_investments_block(story, user)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    buffer.seek(0)
    return buffer
