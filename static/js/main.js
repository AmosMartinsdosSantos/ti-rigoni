/**
 * Central TI Rigoni - Main Application Script
 * Contém: sidebar, tema, notificações, pesquisa global,
 * confirmação modal, toasts, atalhos de teclado, loading states
 */

(function() {
  'use strict';

  // ===== SIDEBAR TOGGLE =====
  var sidebarToggle = document.getElementById('sidebarToggle');
  var wrapper = document.getElementById('wrapper');
  if (sidebarToggle && wrapper) {
    sidebarToggle.addEventListener('click', function(e) {
      e.preventDefault();
      wrapper.classList.toggle('toggled');
    });
  }

  // ===== PESQUISA GLOBAL =====
  var searchInput = document.querySelector('#globalSearch');
  if (searchInput) {
    var rows = document.querySelectorAll('[data-searchable-row]');
    searchInput.addEventListener('input', function() {
      var term = this.value.toLowerCase().trim();
      rows.forEach(function(row) {
        var text = row.textContent.toLowerCase();
        row.style.display = text.includes(term) ? '' : 'none';
      });
    });
  }

  // Ctrl+K / Cmd+K focus
  document.addEventListener('keydown', function(e) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
      e.preventDefault();
      if (searchInput) searchInput.focus();
    }
  });

  // ===== TEMA CLARO/ESCURO =====
  var themeToggle = document.getElementById('themeToggle');
  var html = document.documentElement;
  var savedTheme = localStorage.getItem('ti-theme') || 'light';

  function setTheme(theme) {
    html.setAttribute('data-theme', theme);
    localStorage.setItem('ti-theme', theme);
    var icon = themeToggle ? themeToggle.querySelector('i') : null;
    if (icon) {
      icon.className = theme === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
    }
    // Update meta theme-color
    var meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) {
      meta = document.createElement('meta');
      meta.setAttribute('name', 'theme-color');
      document.head.appendChild(meta);
    }
    meta.setAttribute('content', theme === 'dark' ? '#0f172a' : '#ffffff');
  }

  if (themeToggle) {
    setTheme(savedTheme);
    themeToggle.addEventListener('click', function() {
      var current = html.getAttribute('data-theme');
      setTheme(current === 'dark' ? 'light' : 'dark');
    });
  }

  // ===== ACTIVE LINK HIGHLIGHT =====
  var currentPath = window.location.pathname;
  document.querySelectorAll('.sidebar-nav-link').forEach(function(link) {
    if (link.getAttribute('href') === currentPath) {
      link.classList.add('active');
    }
  });

  // ===== NOTIFICAÇÕES =====
  function escapeHtml(text) {
    if (!text) return '';
    var div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function loadNotifications() {
    var badgeDot = document.getElementById('notifBadgeDot');
    var badgeCount = document.getElementById('notifBadgeCount');
    var notifList = document.getElementById('notifList');
    if (!badgeDot || !notifList) return;

    fetch('/api/notifications')
      .then(function(res) { return res.json(); })
      .then(function(data) {
        var count = data.unread_count || 0;
        if (count > 0) {
          badgeDot.style.display = 'none';
          badgeCount.style.display = 'inline-flex';
          badgeCount.textContent = count > 99 ? '99+' : count;
        } else {
          badgeDot.style.display = 'none';
          badgeCount.style.display = 'none';
        }

        if (data.notifications && data.notifications.length > 0) {
          var html = '';
          data.notifications.forEach(function(n) {
            var bgStyle = n.is_unread ? 'background: var(--color-primary-subtle);' : '';
            var dotColor = 'var(--color-primary)';
            if (n.action === 'status_change') dotColor = 'var(--color-warning)';
            else if (n.action === 'comment') dotColor = 'var(--color-info)';
            else if (n.action === 'attachment') dotColor = 'var(--color-success)';

            html += '<a href="' + n.url + '" class="dropdown-item py-3 px-3 rounded-0" style="' + bgStyle + 'border-bottom: 1px solid var(--color-border-light);">';
            html += '  <div style="display:flex; gap:10px; align-items:flex-start;">';
            html += '    <span style="width:8px; height:8px; border-radius:50%; background:' + dotColor + '; flex-shrink:0; margin-top:5px;"></span>';
            html += '    <div style="flex:1; min-width:0;">';
            html += '      <div style="font-size:0.8rem; font-weight:500; color:var(--color-text); white-space:normal; word-break:break-word;">';
            html +=          escapeHtml(n.description || '');
            html += '      </div>';
            html += '      <div style="font-size:0.7rem; color:var(--color-text-muted); margin-top:2px;">';
            html += '        <i class="fas fa-user-circle me-1"></i>' + escapeHtml(n.user_name) + ' · #' + n.ticket_id + ' · ' + n.created_at;
            html += '      </div>';
            html += '    </div>';
            html += '  </div>';
            html += '</a>';
          });
          notifList.innerHTML = html;
        } else {
          notifList.innerHTML = '<div class="text-center py-4" style="color: var(--color-text-muted);">' +
            '<i class="fas fa-bell-slash fa-lg mb-2" style="opacity:0.4;"></i>' +
            '<p style="font-size:0.85rem; margin:0;">Nenhuma notificação</p>' +
          '</div>';
        }
      })
      .catch(function() {
        notifList.innerHTML = '<div class="text-center py-4" style="color: var(--color-text-muted);">' +
          '<i class="fas fa-exclamation-triangle"></i>' +
          '<p style="font-size:0.85rem; margin:0;">Erro ao carregar</p>' +
        '</div>';
      });
  }

  // Marcar todas como lidas
  var markAllBtn = document.getElementById('markAllRead');
  if (markAllBtn) {
    markAllBtn.addEventListener('click', function() {
      fetch('/api/notifications/read', { method: 'POST' })
        .then(function() { loadNotifications(); });
    });
  }

  // Carregar ao abrir dropdown
  var notifButton = document.getElementById('notifButton');
  if (notifButton) {
    notifButton.addEventListener('show.bs.dropdown', function() {
      loadNotifications();
    });
  }

  // Carregar notificações a cada 60 segundos
  loadNotifications();
  setInterval(loadNotifications, 60000);

  // ===== TOAST NOTIFICATIONS =====
  window.showToast = function(message, type, duration) {
    type = type || 'success';
    duration = duration || 4000;

    var container = document.getElementById('toastContainer');
    if (!container) {
      container = document.createElement('div');
      container.id = 'toastContainer';
      container.className = 'toast-container';
      document.body.appendChild(container);
    }

    var icons = {
      success: 'fa-check-circle',
      danger: 'fa-exclamation-circle',
      warning: 'fa-exclamation-triangle',
      info: 'fa-info-circle'
    };

    var colors = {
      success: 'var(--color-success)',
      danger: 'var(--color-danger)',
      warning: 'var(--color-warning)',
      info: 'var(--color-info)'
    };

    var toast = document.createElement('div');
    toast.className = 'toast-modern toast-' + type;
    toast.innerHTML =
      '<div class="toast-modern-icon" style="color:' + (colors[type] || colors.info) + '">' +
        '<i class="fas ' + (icons[type] || icons.info) + '"></i>' +
      '</div>' +
      '<div class="toast-modern-body">' +
        '<div class="toast-modern-message">' + escapeHtml(message) + '</div>' +
      '</div>' +
      '<button class="toast-modern-close" onclick="this.parentElement.remove()">' +
        '<i class="fas fa-times"></i>' +
      '</button>';

    container.appendChild(toast);

    // Auto-remove após duration
    setTimeout(function() {
      toast.classList.add('toast-modern-exit');
      setTimeout(function() { toast.remove(); }, 300);
    }, duration);
  };

  // ===== LOADING STATES =====
  // Auto-detect forms for loading state
  document.addEventListener('submit', function(e) {
    var form = e.target;
    var submitBtn = form.querySelector('[type="submit"]');
    if (submitBtn && !submitBtn.hasAttribute('data-no-loading')) {
      submitBtn.disabled = true;
      var originalHtml = submitBtn.innerHTML;
      submitBtn.setAttribute('data-original-html', originalHtml);
      submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status"></span> Aguarde...';
    }
  });

  // Restore buttons after form submission (handles cases where page doesn't reload)
  document.addEventListener('form-error', function() {
    document.querySelectorAll('[data-original-html]').forEach(function(btn) {
      btn.disabled = false;
      btn.innerHTML = btn.getAttribute('data-original-html');
      btn.removeAttribute('data-original-html');
    });
  });

  // ===== SKELETON LOADING =====
  // Automatically add skeleton effect to tables while data loads
  document.querySelectorAll('[data-skeleton]').forEach(function(table) {
    var rows = table.querySelector('tbody');
    if (rows && rows.children.length === 0 || rows && rows.querySelector('.empty-state')) {
      // Table is already loaded with data or empty state, remove skeleton
      return;
    }
    // If table has only skeleton rows (detected by content), show them
    var skeletonRows = table.querySelectorAll('[data-skeleton-row]');
    if (skeletonRows.length > 0) {
      // Add skeleton animation class
      skeletonRows.forEach(function(row) {
        row.querySelectorAll('.skeleton-cell').forEach(function(cell) {
          cell.classList.add('skeleton-pulse');
        });
      });
    }
  });

  // ===== ATALHOS DE TECLADO =====
  document.addEventListener('keydown', function(e) {
    // Não ativar se estiver digitando em inputs ou textareas
    var tag = e.target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

    // N - Novo chamado (se estiver na página de chamados)
    if (e.key === 'n' || e.key === 'N') {
      var ticketPage = document.querySelector('[data-shortcut-new]');
      if (ticketPage) {
        e.preventDefault();
        var titleField = document.getElementById('title');
        if (titleField) {
          titleField.focus();
          titleField.scrollIntoView({ behavior: 'smooth' });
        }
      }
    }

    // S - Focar na pesquisa global
    if (e.key === 's' || e.key === 'S') {
      e.preventDefault();
      if (searchInput) searchInput.focus();
    }

    // Esc - Fechar modais (já implementado no confirm modal)
    // / - Focar na pesquisa
    if (e.key === '/') {
      e.preventDefault();
      if (searchInput) searchInput.focus();
    }
  });

  // ===== RESPONSIVE TABLE TOGGLE =====
  // Adds a "card mode" toggle for tables on small screens
  function initResponsiveTables() {
    var tables = document.querySelectorAll('.table-modern');
    tables.forEach(function(table) {
      // Check if we're on mobile
      if (window.innerWidth < 768) {
        table.querySelectorAll('thead th').forEach(function(th, index) {
          // Add data-label attribute to each td based on th text
          var headerText = th.textContent.trim();
          table.querySelectorAll('tbody tr').forEach(function(row) {
            var cell = row.querySelectorAll('td')[index];
            if (cell) {
              cell.setAttribute('data-label', headerText);
            }
          });
        });
      }
    });
  }

  initResponsiveTables();
  window.addEventListener('resize', function() {
    // Re-run on resize if needed (debounced)
    clearTimeout(window._tableResizeTimeout);
    window._tableResizeTimeout = setTimeout(initResponsiveTables, 200);
  });

  // ===== DRAG & DROP UPLOAD =====
  var dropZones = document.querySelectorAll('[data-dropzone]');
  dropZones.forEach(function(zone) {
    var fileInput = zone.querySelector('input[type="file"]');
    if (!fileInput) return;

    var dropOverlay = document.createElement('div');
    dropOverlay.className = 'dropzone-overlay';
    dropOverlay.innerHTML = '<i class="fas fa-cloud-upload-alt"></i><p>Solte os arquivos aqui</p>';
    zone.appendChild(dropOverlay);
    zone.style.position = 'relative';

    ['dragenter', 'dragover'].forEach(function(event) {
      zone.addEventListener(event, function(e) {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.add('dropzone-active');
      });
    });

    ['dragleave', 'drop'].forEach(function(event) {
      zone.addEventListener(event, function(e) {
        e.preventDefault();
        e.stopPropagation();
        zone.classList.remove('dropzone-active');
      });
    });

    zone.addEventListener('drop', function(e) {
      var files = e.dataTransfer.files;
      if (files.length > 0 && fileInput) {
        fileInput.files = files;
        // Trigger change event
        var changeEvent = new Event('change', { bubbles: true });
        fileInput.dispatchEvent(changeEvent);
        // Show file name
        var feedback = zone.querySelector('.dropzone-feedback');
        if (!feedback) {
          feedback = document.createElement('div');
          feedback.className = 'dropzone-feedback';
          zone.appendChild(feedback);
        }
        feedback.innerHTML = '<i class="fas fa-file me-1"></i>' + files[0].name;
      }
    });
  });

})();