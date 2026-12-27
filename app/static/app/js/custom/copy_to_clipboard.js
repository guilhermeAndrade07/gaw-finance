// Botões "Copiar": <button data-copy-target="id-do-input" data-copied-text="Copiado!">.
// Externo por causa do CSP do app: script-src 'self' bloqueia scripts inline.
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('[data-copy-target]').forEach(function (button) {
    const label = button.querySelector('span') || button;
    const original = label.textContent;

    button.addEventListener('click', function () {
      const input = document.getElementById(button.dataset.copyTarget);
      if (!input) return;

      const done = function () {
        label.textContent = button.dataset.copiedText || 'Copiado!';
        setTimeout(function () { label.textContent = original; }, 2000);
      };

      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(input.value).then(done, function () {
          input.select();
        });
      } else {
        input.select();
        if (document.execCommand('copy')) done();
      }
    });
  });
});
