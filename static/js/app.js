(function () {
  function getCookie(name) {
    const match = document.cookie.match(new RegExp('(^|;\\s*)' + name + '=([^;]*)'));
    return match ? decodeURIComponent(match[2]) : '';
  }

  async function apiRequest(url, options = {}) {
    const headers = Object.assign(
      { 'X-CSRFToken': getCookie('csrftoken') },
      options.headers || {}
    );
    if (options.body && !(options.body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
    }
    const resp = await fetch(url, Object.assign({ credentials: 'same-origin' }, options, { headers }));
    let data = null;
    if (resp.status !== 204) {
      try {
        data = await resp.json();
      } catch (_) {
        data = null;
      }
    }
    if (!resp.ok) {
      const detail =
        (data && (data.detail || JSON.stringify(data))) || 'Request failed (' + resp.status + ')';
      throw new Error(detail);
    }
    return data;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatPaise(paise) {
    const n = Number(paise || 0);
    const rupees = Math.floor(Math.abs(n) / 100);
    const rem = Math.abs(n) % 100;
    const sign = n < 0 ? '-' : '';
    return rem === 0 ? sign + '₹' + rupees : sign + '₹' + rupees + '.' + String(rem).padStart(2, '0');
  }

  function createPendingActionCard(action, onUpdate) {
    const card = el('div', 'confirm-card');
    card.dataset.actionId = String(action.id);
    const info = el('div');
    info.appendChild(el('strong', '', action.action_type.replace('_', ' ').toUpperCase() + ': '));
    info.appendChild(document.createTextNode(action.summary));
    card.appendChild(info);

    const actions = el('div');
    actions.style.display = 'flex';
    actions.style.gap = '8px';

    if (action.status === 'pending') {
      const okBtn = el('button', 'btn ok sm', 'Confirm');
      const cancelBtn = el('button', 'btn secondary sm', 'Cancel');
      okBtn.type = 'button';
      cancelBtn.type = 'button';

      okBtn.addEventListener('click', async () => {
        okBtn.disabled = true;
        cancelBtn.disabled = true;
        try {
          const updated = await apiRequest('/api/assistant/actions/' + action.id + '/confirm/', {
            method: 'POST',
          });
          card.classList.add('done');
          actions.innerHTML = '';
          actions.appendChild(el('span', 'badge ok', 'Confirmed'));
          if (updated.result && updated.result.printable_url) {
            const link = el('a', 'btn secondary sm', 'Print Receipt');
            link.href = updated.result.printable_url;
            actions.appendChild(link);
          }
          if (onUpdate) onUpdate(updated);
        } catch (err) {
          okBtn.disabled = false;
          cancelBtn.disabled = false;
          actions.appendChild(el('span', 'badge overdue', err.message));
        }
      });

      cancelBtn.addEventListener('click', async () => {
        okBtn.disabled = true;
        cancelBtn.disabled = true;
        try {
          await apiRequest('/api/assistant/actions/' + action.id + '/cancel/', { method: 'POST' });
          card.classList.add('cancelled');
          actions.innerHTML = '';
          actions.appendChild(el('span', 'badge warn', 'Cancelled'));
        } catch (err) {
          okBtn.disabled = false;
          cancelBtn.disabled = false;
        }
      });

      actions.appendChild(okBtn);
      actions.appendChild(cancelBtn);
    }
    card.appendChild(actions);
    return card;
  }

  function startSpeech(onResult, onStateChange) {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      if (onStateChange) onStateChange('Voice input is not supported in this browser; please type below.');
      return null;
    }
    const rec = new Recognition();
    rec.lang = 'hi-IN';
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onstart = () => onStateChange && onStateChange('Listening… speak in Hindi or English', true);
    rec.onerror = (e) => onStateChange && onStateChange('Voice error: ' + e.error, false);
    rec.onend = () => onStateChange && onStateChange('Tap microphone or type a command', false);
    rec.onresult = (event) => {
      const transcript = event.results[0] && event.results[0][0] ? event.results[0][0].transcript : '';
      if (transcript && onResult) onResult(transcript);
    };
    rec.start();
    return rec;
  }

  window.KiranaApp = {
    apiRequest,
    el,
    formatPaise,
    createPendingActionCard,
    startSpeech,
  };

  // Global floating mic drawer on non-home pages.
  const fab = document.getElementById('fab-mic');
  const backdrop = document.getElementById('voice-drawer-backdrop');
  if (fab && backdrop) {
    const closeBtn = document.getElementById('voice-drawer-close');
    const form = document.getElementById('drawer-form');
    const input = document.getElementById('drawer-input');
    const micBtn = document.getElementById('drawer-mic-btn');
    const output = document.getElementById('drawer-output');

    fab.addEventListener('click', () => {
      backdrop.classList.remove('hidden');
      input.focus();
    });
    closeBtn.addEventListener('click', () => backdrop.classList.add('hidden'));
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) backdrop.classList.add('hidden');
    });

    async function sendDrawer(text) {
      if (!text.trim()) return;
      output.innerHTML = '';
      output.appendChild(el('div', 'notice info', 'Thinking…'));
      try {
        const res = await apiRequest('/api/assistant/message/', {
          method: 'POST',
          body: JSON.stringify({ text }),
        });
        output.innerHTML = '';
        output.appendChild(el('div', 'msg assistant', res.reply));
        if (res.pending_action) {
          output.appendChild(createPendingActionCard(res.pending_action));
        }
      } catch (err) {
        output.innerHTML = '';
        output.appendChild(el('div', 'notice error', err.message));
      }
    }

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const val = input.value;
      input.value = '';
      sendDrawer(val);
    });

    micBtn.addEventListener('click', () => {
      startSpeech(
        (transcript) => {
          input.value = transcript;
          sendDrawer(transcript);
        },
        (status) => {
          output.innerHTML = '';
          output.appendChild(el('div', 'notice info', status));
        }
      );
    });
  }
})();
