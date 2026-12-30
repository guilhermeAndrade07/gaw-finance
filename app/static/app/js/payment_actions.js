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

                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(data.error || 'Não foi possível atualizar a compra. Tente novamente.');

                const paid = typeof data.paid === 'boolean' ? data.paid : isChecked;
                target.checked = paid;
                row.classList.toggle('is-paid', paid);

                updateInvoice(data.invoice);
                updateCredit(data.credit);
                updateSummaryTotal();
            } catch (error) {
                target.checked = !isChecked;
                window.alert(error.message);
            } finally {
                target.disabled = false;
            }
        });
    });

    // Janelas de pagar e de desfazer o pagamento: preenchidas com os dados da fatura clicada.
    const setupInvoiceModal = (modal, action, fill) => {
        if (!modal) return;
        const form = modal.querySelector('form');
        const errorBox = modal.querySelector('.js-modal-error');
        const submit = form.querySelector('[type="submit"]');

        modal.addEventListener('show.bs.modal', (event) => {
            const invoice = event.relatedTarget.closest('.js-invoice');
            form.dataset.invoiceId = invoice.dataset.invoiceId;
            errorBox.classList.add('d-none');
            modal.querySelector('.js-modal-invoice').textContent = invoice.dataset.label;
            fill(invoice.dataset, form);
        });

        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            submit.disabled = true;
            try {
                const response = await fetch(`/invoices/${form.dataset.invoiceId}/${action}/`, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': csrfToken,
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                    body: new FormData(form),
                });
                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(data.error || 'Não foi possível concluir. Tente novamente.');
                window.location.reload();
            } catch (error) {
                errorBox.textContent = error.message;
                errorBox.classList.remove('d-none');
                submit.disabled = false;
            }
        });
    };

    const payModal = document.getElementById('invoice-pay-modal');
    if (payModal) {
        const registerSwitch = payModal.querySelector('[name="register_outflow"]');
        const syncBankFields = () => {
            payModal.querySelector('.js-with-outflow').classList.toggle('d-none', !registerSwitch.checked);
            payModal.querySelector('.js-without-outflow').classList.toggle('d-none', registerSwitch.checked);
        };
        registerSwitch.addEventListener('change', syncBankFields);

        setupInvoiceModal(payModal, 'pay', (data, form) => {
            form.elements.value.value = data.remaining;
            form.elements.bank.value = data.bankId;
            registerSwitch.checked = true;
            syncBankFields();
            payModal.querySelectorAll('.js-modal-value').forEach((element) => {
                element.textContent = `R$ ${formatBRL(toNumber(data.remaining))}`;
            });
        });
    }

    const unpayModal = document.getElementById('invoice-unpay-modal');
    setupInvoiceModal(unpayModal, 'unpay', (data) => {
        unpayModal.querySelector('.js-has-outflow').classList.toggle('d-none', !data.hasOutflow);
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
