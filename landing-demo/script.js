(function () {
  'use strict';

  /* ===== Автоматический год в футере ===== */
  var yearEl = document.getElementById('year');
  if (yearEl) {
    yearEl.textContent = new Date().getFullYear();
  }

  /* ===== Плавный скролл по якорям ===== */
  document.querySelectorAll('a[href^="#"]').forEach(function (anchor) {
    anchor.addEventListener('click', function (e) {
      var targetId = this.getAttribute('href').slice(1);
      if (!targetId) return;
      var target = document.getElementById(targetId);
      if (target) {
        e.preventDefault();
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
      var nav = document.getElementById('mainNav');
      var toggle = document.getElementById('navToggle');
      if (nav && toggle) {
        nav.classList.remove('open');
        toggle.setAttribute('aria-expanded', 'false');
      }
    });
  });

  /* ===== Мобильное меню (бургер) ===== */
  var toggle = document.getElementById('navToggle');
  var nav = document.getElementById('mainNav');
  if (toggle && nav) {
    toggle.addEventListener('click', function () {
      var open = nav.classList.toggle('open');
      toggle.setAttribute('aria-expanded', String(open));
    });
  }

  /* ===== IntersectionObserver — появление секций ===== */
  var reveals = document.querySelectorAll('.reveal');
  if (reveals.length && 'IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    reveals.forEach(function (el) { observer.observe(el); });
  }

  /* ===== Валидация формы (без отправки) ===== */
  var form = document.getElementById('orderForm');
  if (!form) return;

  var fields = {
    name: document.getElementById('name'),
    phone: document.getElementById('phone'),
    message: document.getElementById('message'),
    agree: document.getElementById('agree')
  };
  var errors = {
    name: document.getElementById('errName'),
    phone: document.getElementById('errPhone'),
    message: document.getElementById('errMessage'),
    agree: document.getElementById('errAgree')
  };
  var msg = document.getElementById('formMsg');
  var btn = document.getElementById('submitBtn');

  function showError(fieldId, text) {
    var el = errors[fieldId];
    if (el) el.textContent = text;
  }

  function clearError(fieldId) {
    var el = errors[fieldId];
    if (el) el.textContent = '';
  }

  function validatePhone(value) {
    var digits = value.replace(/\D/g, '');
    return digits.length >= 10;
  }

  function validateAll() {
    var ok = true;

    if (!fields.name.value.trim()) {
      showError('name', 'Укажите имя');
      ok = false;
    } else {
      clearError('name');
    }

    if (!validatePhone(fields.phone.value)) {
      showError('phone', 'Укажите корректный телефон');
      ok = false;
    } else {
      clearError('phone');
    }

    if (!fields.agree.checked) {
      showError('agree', 'Нужно согласие на обработку данных');
      ok = false;
    } else {
      clearError('agree');
    }

    return ok;
  }

  fields.name.addEventListener('input', function () { clearError('name'); });
  fields.phone.addEventListener('input', function () { clearError('phone'); });
  fields.agree.addEventListener('change', function () { clearError('agree'); });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    msg.textContent = '';
    msg.style.color = '';

    if (!validateAll()) {
      msg.textContent = 'Исправьте ошибки в полях выше';
      msg.style.color = 'var(--color-error)';
      return;
    }

    btn.disabled = true;
    var originalText = btn.textContent;
    btn.textContent = 'Отправка...';

    setTimeout(function () {
      msg.textContent = 'Спасибо, заявка принята (демо)';
      msg.style.color = 'var(--color-accent)';
      form.reset();
      btn.disabled = false;
      btn.textContent = originalText;
    }, 700);
  });
})();
