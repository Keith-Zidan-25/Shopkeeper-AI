/* ══════════════════════════════════════════════════════════════════════════════
   ShopKeep AI — Dashboard JavaScript
   Handles API communication and dynamic UI rendering
   ══════════════════════════════════════════════════════════════════════════════ */

const API_BASE = window.location.origin;

// ── State ────────────────────────────────────────────────────────────────────
let currentSessionId = null;
let currentActions = [];

// ── DOM Refs ─────────────────────────────────────────────────────────────────
const queryInput     = document.getElementById('query-input');
const sendBtn        = document.getElementById('send-btn');
const resultsArea    = document.getElementById('results-area');
const healthBadge    = document.getElementById('health-badge');
const healthLabel    = document.getElementById('health-label');

// ── Health Check ─────────────────────────────────────────────────────────────
async function checkHealth() {
  try {
    const res = await fetch(`${API_BASE}/health`);
    if (res.ok) {
      healthBadge.classList.remove('offline');
      healthLabel.textContent = 'Online';
    } else {
      throw new Error();
    }
  } catch {
    healthBadge.classList.add('offline');
    healthLabel.textContent = 'Offline';
  }
}

// ── Send Query ───────────────────────────────────────────────────────────────
async function sendQuery(query) {
  if (!query.trim()) return;

  sendBtn.disabled = true;
  queryInput.disabled = true;
  showLoading('Running agent pipeline…');

  try {
    const res = await fetch(`${API_BASE}/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: query.trim() }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }

    const data = await res.json();
    currentSessionId = data.session_id;
    currentActions = data.actions || [];
    renderQueryResult(data);
  } catch (err) {
    renderError(`Query failed: ${err.message}`);
  } finally {
    sendBtn.disabled = false;
    queryInput.disabled = false;
    queryInput.focus();
  }
}

// ── Run Sentry ───────────────────────────────────────────────────────────────
async function runSentry() {
  showLoading('Running Inventory Sentry…');
  try {
    const res = await fetch(`${API_BASE}/sentry`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderSentryResult(data);
  } catch (err) {
    renderError(`Sentry failed: ${err.message}`);
  }
}

// ── Run Scout ────────────────────────────────────────────────────────────────
async function runScout() {
  showLoading('Running Neighborhood Scout…');
  try {
    const res = await fetch(`${API_BASE}/scout`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderScoutResult(data);
  } catch (err) {
    renderError(`Scout failed: ${err.message}`);
  }
}

// ── Approve / Reject ─────────────────────────────────────────────────────────
async function approveDraft(actionId, approved) {
  const card = document.getElementById(`action-${actionId}`);
  const btns = card.querySelector('.action-buttons');

  btns.innerHTML = '<span style="color: var(--text-muted); font-size: 0.78rem;">Processing…</span>';

  try {
    const res = await fetch(`${API_BASE}/approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: currentSessionId,
        action_id: actionId,
        approved,
      }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }

    const data = await res.json();
    card.classList.add(data.status === 'sent' ? 'approved' : data.status === 'skipped' ? 'rejected' : '');

    const statusClass = data.status;
    const icon = data.status === 'sent' ? '✓' : data.status === 'skipped' ? '—' : '✗';
    btns.innerHTML = `
      <span class="action-status ${statusClass}">
        ${icon} ${data.message}
      </span>
    `;
  } catch (err) {
    btns.innerHTML = `
      <span class="action-status failed">✗ ${err.message}</span>
    `;
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// Renderers
// ══════════════════════════════════════════════════════════════════════════════

function showLoading(message) {
  resultsArea.innerHTML = `
    <div class="loading-card">
      <div class="loading-spinner"></div>
      <div class="loading-text">${escapeHtml(message)}</div>
    </div>
  `;
}

function renderError(message) {
  resultsArea.innerHTML = `
    <div class="card error-card">
      <div class="card-header">
        <span class="card-title"><span class="card-title-icon">⚠️</span> Error</span>
      </div>
      <p class="error-text">${escapeHtml(message)}</p>
    </div>
  `;
}

// ── Query Result ─────────────────────────────────────────────────────────────
function renderQueryResult(data) {
  let html = '';

  // Intents
  if (data.intents && data.intents.length) {
    html += `
      <div class="intent-row" style="animation: fadeInUp 0.3s ease-out both;">
        <span class="intent-label">Intents:</span>
        ${data.intents.map(i => `<span class="intent-badge">${escapeHtml(i)}</span>`).join('')}
      </div>
    `;
  }

  // Summary
  if (data.summary) {
    html += `
      <div class="card" style="animation-delay: 0.05s;">
        <div class="card-header">
          <span class="card-title"><span class="card-title-icon">📊</span> Summary</span>
        </div>
        <p class="summary-text">${escapeHtml(data.summary)}</p>
      </div>
    `;
  }

  // Action Plan
  if (data.action_plan && data.action_plan !== 'No actions generated.') {
    html += `
      <div class="card action-plan-card" style="animation-delay: 0.1s;">
        <div class="card-header">
          <span class="card-title"><span class="card-title-icon">📋</span> Action Plan</span>
        </div>
        <pre class="action-plan-text">${escapeHtml(data.action_plan)}</pre>
      </div>
    `;
  }

  // Action Items
  if (data.actions && data.actions.length) {
    data.actions.forEach((action, i) => {
      const priorityClass = action.priority === 'HIGH' ? 'high' : action.priority === 'MEDIUM' ? 'medium' : 'low';
      html += `
        <div class="card action-card" id="action-${action.id}" style="animation-delay: ${0.15 + i * 0.05}s;">
          <div class="card-header">
            <span class="card-title">
              <span class="card-title-icon">${getTypeIcon(action.type)}</span>
              ${escapeHtml(action.type)}
            </span>
            <span class="card-badge badge--${priorityClass}">${escapeHtml(action.priority)}</span>
          </div>
          <div class="action-meta">
            <span>📦 ${escapeHtml(action.item_name || '—')}</span>
            <span>👤 ${escapeHtml(action.recipient || '—')}</span>
            <span>📡 ${escapeHtml(action.channel || 'whatsapp')}</span>
          </div>
          ${action.draft_message ? `<div class="action-message">${escapeHtml(action.draft_message)}</div>` : ''}
          ${action.requires_approval ? `
            <div class="action-buttons">
              <button class="btn btn--approve" onclick="approveDraft(${action.id}, true)">✓ Approve & Send</button>
              <button class="btn btn--reject" onclick="approveDraft(${action.id}, false)">✗ Skip</button>
            </div>
          ` : ''}
        </div>
      `;
    });
  }

  // Errors
  if (data.errors && data.errors.length) {
    html += `
      <div class="card error-card">
        <div class="card-header">
          <span class="card-title"><span class="card-title-icon">⚠️</span> Warnings</span>
        </div>
        ${data.errors.map(e => `<p class="error-text">${escapeHtml(e)}</p>`).join('')}
      </div>
    `;
  }

  if (!html) {
    html = `
      <div class="card">
        <div class="card-header">
          <span class="card-title"><span class="card-title-icon">✅</span> All Clear</span>
        </div>
        <p class="summary-text">No actions required. Your shop is running smoothly!</p>
      </div>
    `;
  }

  resultsArea.innerHTML = html;
}

// ── Sentry Result ────────────────────────────────────────────────────────────
function renderSentryResult(data) {
  const critCount = (data.expiring_critical || []).length;
  const warnCount = (data.expiring_warning || []).length;
  const lowCount  = (data.low_stock_items || []).length;
  const slowCount = (data.slow_movers || []).length;
  const patCount  = (data.patients_due_refill || []).length;

  let html = `
    <div class="intent-row" style="animation: fadeInUp 0.3s ease-out both;">
      <span class="intent-label">Agent:</span>
      <span class="intent-badge">INVENTORY SENTRY</span>
    </div>

    <div class="card sentry-card" style="animation-delay: 0.05s;">
      <div class="card-header">
        <span class="card-title"><span class="card-title-icon">🔍</span> Inventory Vitals</span>
      </div>

      <div class="stat-grid">
        <div class="stat-item">
          <div class="stat-value">${critCount}</div>
          <div class="stat-label">Critical Expiry</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${warnCount}</div>
          <div class="stat-label">Expiry Warning</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${lowCount}</div>
          <div class="stat-label">Low Stock</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${slowCount}</div>
          <div class="stat-label">Slow Movers</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${patCount}</div>
          <div class="stat-label">Refills Due</div>
        </div>
      </div>

      ${data.summary ? `<p class="summary-text" style="margin-top: 8px;">${escapeHtml(data.summary)}</p>` : ''}
  `;

  // Low stock items
  if (data.low_stock_items && data.low_stock_items.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">📉 Low Stock Items</div>
        <ul class="data-list">
          ${data.low_stock_items.map(i => `
            <li>
              <span class="item-name">${escapeHtml(i.name)}</span>
              <span>${i.current_stock} / ${i.max_stock}</span>
            </li>
          `).join('')}
        </ul>
      </div>
    `;
  }

  // Expiring critical
  if (data.expiring_critical && data.expiring_critical.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">🚨 Expiring (Critical)</div>
        <ul class="data-list">
          ${data.expiring_critical.map(i => `
            <li>
              <span class="item-name">${escapeHtml(i.name)}</span>
              <span class="data-tag data-tag--critical">${i.days_to_expiry}d</span>
            </li>
          `).join('')}
        </ul>
      </div>
    `;
  }

  // Patients due
  if (data.patients_due_refill && data.patients_due_refill.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">💊 Patients Due Refill</div>
        <ul class="data-list">
          ${data.patients_due_refill.map(p => `
            <li>
              <span class="item-name">${escapeHtml(p.name)}</span>
              <span>${escapeHtml(p.medicine_name)} — ${Math.max(0, Math.round(p.days_remaining))}d left</span>
            </li>
          `).join('')}
        </ul>
      </div>
    `;
  }

  html += `</div>`;
  resultsArea.innerHTML = html;
}

// ── Scout Result ─────────────────────────────────────────────────────────────
function renderScoutResult(data) {
  const alertCount   = (data.weather_alerts || []).length;
  const eventCount   = (data.local_events || []).length;
  const forecastCount= (data.demand_forecast || []).length;
  const triggerCount = (data.action_triggers || []).length;

  let html = `
    <div class="intent-row" style="animation: fadeInUp 0.3s ease-out both;">
      <span class="intent-label">Agent:</span>
      <span class="intent-badge" style="background:rgba(167,139,250,0.1);color:var(--accent-purple);border-color:rgba(167,139,250,0.2);">NEIGHBORHOOD SCOUT</span>
    </div>

    <div class="card scout-card" style="animation-delay: 0.05s;">
      <div class="card-header">
        <span class="card-title"><span class="card-title-icon">🌍</span> Market Intelligence</span>
      </div>

      <div class="stat-grid">
        <div class="stat-item">
          <div class="stat-value">${alertCount}</div>
          <div class="stat-label">Weather Alerts</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${eventCount}</div>
          <div class="stat-label">Local Events</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${forecastCount}</div>
          <div class="stat-label">Demand Signals</div>
        </div>
        <div class="stat-item">
          <div class="stat-value">${triggerCount}</div>
          <div class="stat-label">Action Triggers</div>
        </div>
      </div>
  `;

  // Weather alerts
  if (data.weather_alerts && data.weather_alerts.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">⛅ Weather Alerts</div>
        <ul class="data-list">
          ${data.weather_alerts.map(a => `
            <li>
              <span class="item-name">${escapeHtml(a.type)}</span>
              <span>${escapeHtml(a.date)}${a.description ? ' — ' + escapeHtml(a.description) : ''}</span>
            </li>
          `).join('')}
        </ul>
      </div>
    `;
  }

  // Local events
  if (data.local_events && data.local_events.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">🎪 Local Events</div>
        <ul class="data-list">
          ${data.local_events.map(e => `<li><span class="item-name">${escapeHtml(e)}</span></li>`).join('')}
        </ul>
      </div>
    `;
  }

  // Action triggers
  if (data.action_triggers && data.action_triggers.length) {
    html += `
      <div class="data-section">
        <div class="data-section-title">🎯 Action Triggers</div>
        <ul class="data-list">
          ${data.action_triggers.map(t => `
            <li>
              <span class="item-name">${escapeHtml(t.action)}${t.item ? ': ' + escapeHtml(t.item) : ''}</span>
              <span class="data-tag data-tag--${t.priority === 'HIGH' ? 'critical' : 'info'}">${escapeHtml(t.priority)}</span>
            </li>
          `).join('')}
        </ul>
      </div>
    `;
  }

  html += `</div>`;
  resultsArea.innerHTML = html;
}

// ══════════════════════════════════════════════════════════════════════════════
// Utilities
// ══════════════════════════════════════════════════════════════════════════════

function escapeHtml(str) {
  if (typeof str !== 'string') return String(str);
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

function getTypeIcon(type) {
  const map = {
    'RESTOCK_ORDER':   '🚚',
    'FLASH_SALE':      '⚡',
    'WEATHER_PROMO':   '⛅',
    'EVENT_PROMO':     '🎉',
    'REFILL_REMINDER': '💊',
  };
  return map[type] || '📋';
}

function fillQuery(text) {
  queryInput.value = text;
  queryInput.focus();
}

// ── Event Listeners ──────────────────────────────────────────────────────────
sendBtn.addEventListener('click', () => sendQuery(queryInput.value));

queryInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendQuery(queryInput.value);
  }
});

// ── Init ─────────────────────────────────────────────────────────────────────
checkHealth();
setInterval(checkHealth, 15000);
queryInput.focus();
