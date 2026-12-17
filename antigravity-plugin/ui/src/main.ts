import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface MustFix {
  location: string;
  issue: string;
  evidence: string;
  suggested_fix: string;
}

interface ReviewSummary {
  review_id: string;
  created_at?: string;
  review_type?: string;
  provider?: string;
  verdict?: string;
  summary?: string;
  must_fix_count?: number;
  check_state?: string;
  elapsed_ms?: number;
  cost_usd?: number;
  goal?: string;
}

interface ReviewReceipt {
  review_id: string;
  created_at?: string;
  review_type?: string;
  provider?: string;
  model?: string;
  effort?: string;
  elapsed_ms?: number;
  goal?: string;
  project_root?: string;
  prompt_bytes?: number;
  evidence_files?: Record<string, { sha256: string; bytes: number }>;
  check_report?: {
    state: string;
    checks?: Array<{ name: string; state: string; detail?: string; tests_passed?: number }>;
  };
  review?: {
    verdict: 'pass' | 'revise';
    summary: string;
    must_fix: MustFix[];
    optional_improvements: string[];
    unverified: string[];
  };
  provider_meta?: {
    total_cost_usd?: number;
    duration_ms?: number;
  };
}

interface DashboardState {
  doctor?: {
    providers?: Record<string, { available?: boolean; version?: string; error?: string }>;
  };
  reviews_dir?: string;
  count: number;
  reviews: ReviewSummary[];
  selected_review?: ReviewReceipt | null;
}

const app = new App({ name: 'CCC Wave Dashboard', version: '0.2.0' }, {});
let state: DashboardState | null = null;
let loading = false;
let statusMessage = '';

function esc(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function canMessage(): boolean {
  const caps = app.getHostCapabilities() as Record<string, unknown> | undefined;
  return Boolean(caps && caps.message);
}

function render(): void {
  const root = document.getElementById('root');
  if (!root) return;

  if (!state) {
    root.innerHTML = `<div class="empty">Loading CCC Wave dashboard...</div>`;
    return;
  }

  const providers = state.doctor?.providers ?? {};
  const providerPills = Object.entries(providers)
    .map(([name, info]) => {
      const cls = info.available ? `ok ${name}` : 'missing';
      const label = info.available ? `${name}: ${info.version || 'ready'}` : `${name}: unavailable`;
      return `<span class="pill ${cls}">${esc(label)}</span>`;
    })
    .join('');

  const listHtml = state.reviews.length
    ? state.reviews
        .map((r) => {
          const active = state?.selected_review?.review_id === r.review_id ? 'active' : '';
          const v = r.verdict || 'unknown';
          const ms = typeof r.elapsed_ms === 'number' ? `${(r.elapsed_ms / 1000).toFixed(1)}s` : '';
          return `
            <button class="review-item ${active}" data-review-id="${esc(r.review_id)}">
              <div class="item-top">
                <span class="pill ${esc(v)}">${esc(v.toUpperCase())}</span>
                <span class="pill ${esc(r.provider || '')}">${esc(r.provider || '?')} · ${esc(r.review_type || '')}</span>
              </div>
              <div class="goal-text">${esc(r.goal || r.review_id)}</div>
              <div class="meta">must_fix: ${r.must_fix_count ?? 0}${ms ? ` · ${ms}` : ''}${r.check_state ? ` · checks: ${esc(r.check_state)}` : ''}</div>
            </button>
          `;
        })
        .join('')
    : `<div class="empty">No cross-vendor review receipts yet.<br/>Ask Antigravity to run <span class="mono">wave_cross_review</span>.</div>`;

  const sel = state.selected_review;
  const allowMsg = canMessage();
  let detailHtml = `<div class="empty">Select a review receipt to inspect details.</div>`;

  if (sel && sel.review) {
    const rev = sel.review;
    const checks = sel.check_report;
    const checkHtml = checks
      ? `<div class="section">
          <h2>Isolated Checks</h2>
          ${(checks.checks ?? [])
            .map(
              (c) => `
                <div class="check-row">
                  <span class="mono">${esc(c.name)}</span>
                  <span class="pill ${esc(c.state)}">${esc(c.state)}${c.tests_passed ? ` (${c.tests_passed} passed)` : ''}</span>
                </div>
              `
            )
            .join('')}
        </div>`
      : '';

    const mustFixHtml = rev.must_fix.length
      ? rev.must_fix
          .map(
            (item, idx) => `
              <div class="finding">
                <div class="finding-head">
                  <span class="mono">${esc(item.location)}</span>
                  ${
                    allowMsg
                      ? `<button class="btn primary" data-fix-idx="${idx}">Ask Antigravity to Fix</button>`
                      : ''
                  }
                </div>
                <div><strong>${esc(item.issue)}</strong></div>
                <div class="meta">Evidence: ${esc(item.evidence)}</div>
                <div class="meta">Suggested fix: ${esc(item.suggested_fix)}</div>
              </div>
            `
          )
          .join('')
      : `<div class="meta">No must_fix findings.</div>`;

    const optionalHtml = rev.optional_improvements.length
      ? `<div class="section"><h2>Optional Improvements</h2><ul>${rev.optional_improvements
          .map((x) => `<li>${esc(x)}</li>`)
          .join('')}</ul></div>`
      : '';

    const unverifiedHtml = rev.unverified.length
      ? `<div class="section"><h2>Unverified Limits</h2><ul>${rev.unverified
          .map((x) => `<li>${esc(x)}</li>`)
          .join('')}</ul></div>`
      : '';

    const cost = sel.provider_meta?.total_cost_usd;
    const costLabel = typeof cost === 'number' ? ` · $${cost.toFixed(4)}` : '';

    detailHtml = `
      <div class="item-top">
        <div class="goal-text">${esc(sel.goal || sel.review_id)}</div>
        <span class="pill ${esc(rev.verdict)}">${esc(rev.verdict.toUpperCase())}</span>
      </div>
      <div class="meta mono">${esc(sel.review_id)}${sel.elapsed_ms ? ` · ${(sel.elapsed_ms / 1000).toFixed(1)}s` : ''}${costLabel}</div>

      <div class="flow-bar">
        <span class="pill">Antigravity (Host)</span>
        <span class="arrow">→</span>
        ${checks ? `<span class="pill ${esc(checks.state)}">Isolated Checks: ${esc(checks.state)}</span><span class="arrow">→</span>` : ''}
        <span class="pill ${esc(sel.provider || '')}">${esc((sel.provider || 'reviewer').toUpperCase())} (${esc(sel.review_type || 'review')})</span>
        <span class="arrow">→</span>
        <span class="pill ${esc(rev.verdict)}">${esc(rev.verdict.toUpperCase())}</span>
      </div>

      <div>${esc(rev.summary)}</div>
      ${checkHtml}

      <div class="section">
        <h2>Must Fix (${rev.must_fix.length})</h2>
        ${mustFixHtml}
      </div>
      ${optionalHtml}
      ${unverifiedHtml}
    `;
  }

  root.innerHTML = `
    <div class="header">
      <div class="title-row">
        <h1 class="title">CCC Wave · Cross-Review Flow</h1>
        <span class="pill">${state.count} receipts</span>
      </div>
      <button class="btn" id="refresh-btn" ${loading ? 'disabled' : ''}>${loading ? 'Refreshing...' : 'Refresh'}</button>
    </div>
    <div class="providers">${providerPills}</div>
    ${statusMessage ? `<div class="meta" style="margin-bottom:8px;">${esc(statusMessage)}</div>` : ''}
    <div class="layout">
      <div class="panel">
        <h2>Review History</h2>
        <div class="review-list">${listHtml}</div>
      </div>
      <div class="panel">
        <h2>Inspection Detail</h2>
        ${detailHtml}
      </div>
    </div>
  `;

  document.getElementById('refresh-btn')?.addEventListener('click', () => {
    void loadDashboard(state?.selected_review?.review_id);
  });

  root.querySelectorAll<HTMLButtonElement>('[data-review-id]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.dataset.reviewId;
      if (id) void loadDashboard(id);
    });
  });

  root.querySelectorAll<HTMLButtonElement>('[data-fix-idx]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.fixIdx);
      const finding = state?.selected_review?.review?.must_fix?.[idx];
      if (!finding || !state?.selected_review) return;
      const msg =
        `Address this must_fix finding from CCC Wave cross-review (${state.selected_review.review_id}):\n` +
        `- Location: ${finding.location}\n` +
        `- Issue: ${finding.issue}\n` +
        `- Evidence: ${finding.evidence}\n` +
        `- Suggested fix: ${finding.suggested_fix}`;
      void app.sendMessage({
        role: 'user',
        content: [{ type: 'text', text: msg }],
      });
      statusMessage = `Sent fix request for ${finding.location} to conversation.`;
      render();
    });
  });
}

async function loadDashboard(selectedReviewId?: string): Promise<void> {
  loading = true;
  statusMessage = '';
  render();
  try {
    const args: Record<string, unknown> = { limit: 20 };
    if (selectedReviewId) args.selected_review_id = selectedReviewId;
    const result = await app.callServerTool({
      name: 'wave_app_get_dashboard_state',
      arguments: args,
    });
    if (result.structuredContent) {
      state = result.structuredContent as unknown as DashboardState;
    }
  } catch (err) {
    statusMessage = `Refresh failed: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    loading = false;
    render();
  }
}

app.ontoolinput = () => {
  loading = true;
  render();
};

app.ontoolresult = (result) => {
  loading = false;
  if (result.structuredContent) {
    state = result.structuredContent as unknown as DashboardState;
  }
  render();
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init(): Promise<void> {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  if (!state) {
    await loadDashboard();
  }
}

void init();
