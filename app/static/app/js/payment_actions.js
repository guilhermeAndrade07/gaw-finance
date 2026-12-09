(function () {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

    const toNumber = (value) => {
        const parsed = Number.parseFloat(value);
        return Number.isNaN(parsed) ? 0 : parsed;
    };

    const formatBRL = (value) => {
        return value.toLocaleString('pt-BR', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    };

    const updateMoneyElement = (element, value) => {
        if (!element) return;
        element.dataset.total = value.toFixed(2);
        element.textContent = `R$ ${formatBRL(value)}`;
    };

    const STATUS_BADGE_CLASSES = {
        open: 'bg-info',
        closed: 'bg-warning',
        paid: 'bg-success',
    };

    const updateInvoice = (invoice) => {
        if (!invoice) return;
        const container = document.querySelector(`.js-invoice[data-invoice-id="${invoice.id}"]`);
        if (!container) return;

        const total = toNumber(invoice.total);
        const remaining = toNumber(invoice.remaining);
        const isPaid = invoice.status === 'paid';

        container.dataset.status = invoice.status;
        container.dataset.total = total.toFixed(2);
        container.dataset.remaining = remaining.toFixed(2);

        const remainingElement = document.getElementById(`invoice-remaining-${invoice.id}`);
        if (remainingElement) {
            remainingElement.textContent = `R$ ${formatBRL(isPaid ? total : remaining)}`;
        }

        const totalElement = document.getElementById(`invoice-total-${invoice.id}`);
        if (totalElement) {
            totalElement.textContent = `de R$ ${formatBRL(total)}`;
            totalElement.classList.toggle('d-none', isPaid || remaining === total);
        }

        const badge = document.getElementById(`invoice-status-${invoice.id}`);
        if (badge) {
            Object.values(STATUS_BADGE_CLASSES).forEach((cls) => badge.classList.remove(cls));
            badge.classList.add(STATUS_BADGE_CLASSES[invoice.status] || 'bg-secondary');
            badge.textContent = invoice.status_label;
        }

        const payButton = container.querySelector('.js-invoice-pay-btn');
        if (payButton) payButton.classList.toggle('d-none', isPaid);
    };

    const updateCredit = (credit) => {
        if (!credit) return;
        updateMoneyElement(document.getElementById('credit-used'), toNumber(credit.used));
        updateMoneyElement(document.getElementById('credit-available'), toNumber(credit.available));
    };

    // Card do topo: na visão de abertas soma o que falta pagar; na de pagas, o total das faturas pagas.
    const updateSummaryTotal = () => {
        const totalElement = document.getElementById('payment-total');
        if (!totalElement) return;
        const showingHidden = totalElement.dataset.showingHidden === 'true';

        let sum = 0;
        document.querySelectorAll('.js-invoice').forEach((container) => {
            const isPaid = container.dataset.status === 'paid';
            if (showingHidden) {
                if (isPaid) sum += toNumber(container.dataset.total);
            } else if (!isPaid) {
                sum += toNumber(container.dataset.remaining);
            }
        });
        updateMoneyElement(totalElement, sum);
    };

    document.querySelectorAll('.js-payment-paid-checkbox').forEach((checkbox) => {
        checkbox.addEventListener('change', async (event) => {
            const target = event.target;
            const isChecked = target.checked;
            const paymentId = target.dataset.paymentId;
            const row = document.getElementById(`payment-row-${paymentId}`);
            if (!paymentId || !row) return;

            target.disabled = true;

            try {
                const endpoint = isChecked
                    ? `/payment/${paymentId}/mark-paid/`
                    : `/payment/${paymentId}/mark-unpaid/`;

                const response = await fetch(endpoint, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrfToken,
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                });

                if (!response.ok) throw new Error('Erro ao atualizar compra.');
                const data = await response.json();

                const paid = typeof data.paid === 'boolean' ? data.paid : isChecked;
                target.checked = paid;
                row.classList.toggle('is-paid', paid);

                updateInvoice(data.invoice);
                updateCredit(data.credit);
                updateSummaryTotal();
            } catch (error) {
                target.checked = !isChecked;
                window.alert('Não foi possível atualizar a compra. Tente novamente.');
            } finally {
                target.disabled = false;
            }
        });
    });

    document.querySelectorAll('.js-invoice-pay-btn').forEach((button) => {
        button.addEventListener('click', async (event) => {
            event.stopPropagation();
            const invoiceId = button.dataset.invoiceId;
            if (!invoiceId) return;
            if (!window.confirm('Confirmar o pagamento desta fatura? Todas as compras serão marcadas como pagas.')) return;

            try {
                const response = await fetch(`/invoices/${invoiceId}/pay/`, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrfToken,
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                });
                if (!response.ok) throw new Error('Erro ao pagar fatura.');
                window.location.reload();
            } catch (error) {
                window.alert('Não foi possível pagar a fatura. Tente novamente.');
            }
        });
    });

    document.querySelectorAll('[data-bs-toggle="collapse"]').forEach((header) => {
        const target = header.getAttribute('data-bs-target');
        const chevron = header.querySelector('.js-chevron');
        if (!target || !chevron) return;

        const targetElement = document.querySelector(target);
        if (!targetElement) return;

        targetElement.addEventListener('show.bs.collapse', () => {
            chevron.setAttribute('icon', 'mdi:chevron-down');
        });
        targetElement.addEventListener('hide.bs.collapse', () => {
            chevron.setAttribute('icon', 'mdi:chevron-right');
        });
    });
})();
