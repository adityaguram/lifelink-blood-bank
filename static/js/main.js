/* LifeLink – Lightweight UI interactions */

document.addEventListener('DOMContentLoaded', () => {
  // 1. Auto-dismiss flash alerts after 4.5 seconds
  const autoDismissAlerts = document.querySelectorAll('.alert[data-auto-dismiss="true"]');
  autoDismissAlerts.forEach((alertEl) => {
    window.setTimeout(() => {
      if (window.bootstrap && window.bootstrap.Alert) {
        const instance = window.bootstrap.Alert.getOrCreateInstance(alertEl);
        instance.close();
      } else {
        alertEl.remove();
      }
    }, 4500);
  });

  // 2. Confirmation prompt for sensitive actions (Approve / Reject requests)
  const confirmForms = document.querySelectorAll('form[data-confirm]');
  confirmForms.forEach((form) => {
    form.addEventListener('submit', (event) => {
      const message = form.getAttribute('data-confirm') || 'Are you sure you want to continue?';
      if (!window.confirm(message)) {
        event.preventDefault();
      }
    });
  });

  // 3. Optional password visibility toggle on login form
  const pwToggles = document.querySelectorAll('[data-toggle-password]');
  pwToggles.forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetId = btn.getAttribute('data-toggle-password');
      const input = document.getElementById(targetId);
      const icon = btn.querySelector('i');
      if (!input) return;

      const isPassword = input.type === 'password';
      input.type = isPassword ? 'text' : 'password';
      btn.setAttribute('aria-label', isPassword ? 'Hide password' : 'Show password');
      if (icon) {
        icon.classList.toggle('bi-eye', !isPassword);
        icon.classList.toggle('bi-eye-slash', isPassword);
      }
    });
  });

  // 4. Automatically open Add Donor modal when navigated with #add-donor
  if (window.location.hash === '#add-donor') {
    const modalEl = document.getElementById('addDonorModal');
    if (modalEl && window.bootstrap && window.bootstrap.Modal) {
      const modal = window.bootstrap.Modal.getOrCreateInstance(modalEl);
      modal.show();
    }
  }
});
