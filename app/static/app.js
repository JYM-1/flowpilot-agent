(() => {
  'use strict';

  const PRESET_USERS = { operator: 'alice', approver: 'bob', admin: 'root', viewer: 'eve' };
  const ROLES = Object.keys(PRESET_USERS);
  const APPROVER_ROLES = ['approver', 'admin'];

  const STATUS_META = {
    planning: { label: '规划中', tone: 'is-run' },
    awaiting_plan_approval: { label: '待计划审批', tone: 'is-wait' },
    executing: { label: '执行中', tone: 'is-run' },
    awaiting_approval: { label: '待人工审批', tone: 'is-wait' },
    completed: { label: '已完成', tone: 'is-ok' },
    failed: { label: '失败', tone: 'is-bad' },
    rejected: { label: '已驳回', tone: 'is-bad' },
  };

  const STEP_META = {
    pending: { label: '待执行', tone: '' },
    running: { label: '执行中', tone: 'is-run' },
    succeeded: { label: '成功', tone: 'is-ok' },
    failed: { label: '失败', tone: 'is-bad' },
    rejected: { label: '已驳回', tone: 'is-bad' },
    skipped: { label: '已跳过', tone: '' },
  };

  const RISK_META = {
    low: { label: '低风险', className: 'risk--low' },
    medium: { label: '中风险', className: 'risk--medium' },
    high: { label: '高风险', className: 'risk--high' },
  };

  const EVENT_LABELS = {
    'run.created': '创建运行',
    'run.started': '开始执行',
    'run.recovered': '恢复运行',
    'run.completed': '运行完成',
    'run.failed': '运行失败',
    'run.rejected': '运行驳回',
    'plan.created': '生成计划',
    'plan.failed': '计划失败',
    'plan.approval_requested': '请求计划审批',
    'plan.approved': '计划通过',
    'plan.rejected': '计划驳回',
    'step.succeeded': '步骤成功',
    'step.failed': '步骤失败',
    'step.rejected': '步骤驳回',
    'approval.requested': '请求人工审批',
    'approval.granted': '审批通过',
    'approval.rejected': '审批驳回',
    'permission.denied': '权限拒绝',
    'tool.started': '工具调用开始',
    'tool.succeeded': '工具调用成功',
    'tool.failed': '工具调用失败',
    'tool.retry': '工具重试',
    'tool.timeout': '工具超时',
    'tool.fallback': '切换备用工具',
    'tool.idempotent_replay': '幂等重放',
    'review.passed': '审核通过',
    'review.failed': '审核失败',
    'model.routed': '模型路由',
    'model.fallback': '模型降级',
  };

  const FAULT_OPTIONS = {
    crm_timeout_once: { 'crm.lookup_customer': 'timeout_once' },
    order_timeout_once: { 'order.query_order': 'timeout_once' },
    order_error_always: { 'order.query_order': 'error_always' },
    crm_error_always: { 'crm.lookup_customer': 'error_always' },
    refund_error_always: { 'billing.issue_refund': 'error_always' },
    notify_error_once: { 'notification.send_email': 'error_once' },
  };

  const SCENARIOS = {
    refund: {
      goal: '查询客户 C001 的订单 O1001 并退款，然后通知客户',
      plan: false,
      fault: '',
      role: 'operator',
    },
    plan: {
      goal: '查询客户 C002 的订单 O1002 并创建工单',
      plan: true,
      fault: '',
      role: 'operator',
    },
    retry: {
      goal: '查询订单 O1001',
      plan: false,
      fault: 'order_timeout_once',
      role: 'operator',
    },
    fallback: {
      goal: '查询订单 O1001',
      plan: false,
      fault: 'order_error_always',
      role: 'operator',
    },
    denied: {
      goal: '查询客户 C002 的订单 O1002 并退款，然后通知客户',
      plan: false,
      fault: '',
      role: 'viewer',
    },
  };

  const HINTS = {
    operator: 'operator 可发起流程与执行常规工具；高风险操作会暂停等待审批。',
    approver: 'approver 可审批计划与高风险工具；审批结果写入审计链。',
    admin: 'admin 拥有全部权限，并可审批计划与高风险工具。',
    viewer: 'viewer 仅可读取客户、订单与库存；尝试退款会被拒绝并记录审计。',
  };

  const CHECKPOINT_LABELS = { memory: '内存', sqlite: 'SQLite', postgres: 'PostgreSQL' };

  const state = {
    userId: 'alice',
    role: 'operator',
    runs: [],
    tools: [],
    selectedRunId: null,
    detail: null,
    audit: null,
    tab: 'plan',
    detailSig: '',
    auditSig: '',
    autoSelected: false,
    gateApprovalId: null,
  };

  const els = {
    userId: document.getElementById('userId'),
    role: document.getElementById('role'),
    identityHint: document.getElementById('identityHint'),
    healthDot: document.getElementById('healthDot'),
    healthText: document.getElementById('healthText'),
    modelText: document.getElementById('modelText'),
    runtimeInfo: document.getElementById('runtimeInfo'),
    countActive: document.getElementById('countActive'),
    countWaiting: document.getElementById('countWaiting'),
    countCompleted: document.getElementById('countCompleted'),
    runForm: document.getElementById('runForm'),
    goal: document.getElementById('goal'),
    goalCount: document.getElementById('goalCount'),
    requirePlanApproval: document.getElementById('requirePlanApproval'),
    faultScenario: document.getElementById('faultScenario'),
    createBtn: document.getElementById('createBtn'),
    toolList: document.getElementById('toolList'),
    runRows: document.getElementById('runRows'),
    queueMeta: document.getElementById('queueMeta'),
    refreshBtn: document.getElementById('refreshBtn'),
    emptyState: document.getElementById('emptyState'),
    detailPanel: document.getElementById('detailPanel'),
    detailId: document.getElementById('detailId'),
    detailGoal: document.getElementById('detailGoal'),
    detailStatus: document.getElementById('detailStatus'),
    detailMeta: document.getElementById('detailMeta'),
    approvalGate: document.getElementById('approvalGate'),
    gateKicker: document.getElementById('gateKicker'),
    gateTitle: document.getElementById('gateTitle'),
    gateBody: document.getElementById('gateBody'),
    gateArgs: document.getElementById('gateArgs'),
    approvalNote: document.getElementById('approvalNote'),
    gateHint: document.getElementById('gateHint'),
    resultBanner: document.getElementById('resultBanner'),
    planRationale: document.getElementById('planRationale'),
    stepSpine: document.getElementById('stepSpine'),
    resultNote: document.getElementById('resultNote'),
    chainBanner: document.getElementById('chainBanner'),
    auditRows: document.getElementById('auditRows'),
    tabPlan: document.getElementById('tabPlan'),
    tabAudit: document.getElementById('tabAudit'),
    planPanel: document.getElementById('planPanel'),
    auditPanel: document.getElementById('auditPanel'),
    toast: document.getElementById('toast'),
  };

  const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
  const pretty = (value) => esc(JSON.stringify(value ?? {}, null, 2));

  function truncate(value, max) {
    const text = String(value);
    return text.length > max ? `${text.slice(0, max - 1)}…` : text;
  }

  function fmtTime(value) {
    if (!value) return '—';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
  }

  function setText(element, value) {
    const text = String(value ?? '');
    if (element.textContent !== text) element.textContent = text;
  }

  function statusMeta(status) {
    return STATUS_META[status] || { label: status || '未知', tone: '' };
  }

  function statusChip(status) {
    const meta = statusMeta(status);
    return `<span class="status-chip ${meta.tone}"><i class="status-dot"></i>${esc(meta.label)}</span>`;
  }

  function stepChip(status) {
    const meta = STEP_META[status] || { label: status || '未知', tone: '' };
    return `<span class="status-chip ${meta.tone}"><i class="status-dot"></i>${esc(meta.label)}</span>`;
  }

  function eventMeta(type) {
    let tone = '';
    if (/(failed|rejected|denied)/.test(type)) tone = 'is-bad';
    else if (/(requested|retry|timeout|fallback)/.test(type)) tone = 'is-wait';
    else if (/(succeeded|completed|passed|approved|granted|replay)/.test(type)) tone = 'is-ok';
    return { label: EVENT_LABELS[type] || type, tone };
  }

  function payloadHint(payload) {
    if (!payload || typeof payload !== 'object') return '—';
    const keys = [
      'tool',
      'step_id',
      'error',
      'note',
      'summary',
      'provider',
      'model',
      'purpose',
      'fallback',
      'attempts',
      'attempt',
      'mode',
    ];
    const parts = [];
    for (const key of keys) {
      const value = payload[key];
      if (value === undefined || value === null || typeof value === 'object') continue;
      parts.push(`${key}=${truncate(value, 56)}`);
    }
    return parts.slice(0, 2).join(' · ') || '查看详情';
  }

  function identityHeaders() {
    return {
      'X-User-Id': state.userId || 'demo-user',
      'X-Role': state.role || 'operator',
    };
  }

  async function api(path, options = {}) {
    const { method = 'GET', body, headers = {} } = options;
    const requestHeaders = { ...identityHeaders(), ...headers };
    if (body !== undefined) requestHeaders['Content-Type'] = 'application/json';
    const response = await fetch(path, {
      method,
      headers: requestHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      let message = `请求失败（${response.status}）`;
      try {
        const data = await response.json();
        if (data && data.detail) {
          message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
        }
      } catch {
        /* non-JSON error body */
      }
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    if (response.status === 204) return null;
    return response.json();
  }

  let toastTimer = null;
  function toast(message, tone = '') {
    els.toast.textContent = message;
    els.toast.className = `toast is-visible${tone ? ` is-${tone}` : ''}`;
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      els.toast.className = 'toast';
    }, 4200);
  }

  function persistIdentity() {
    try {
      localStorage.setItem(
        'flowpilot.identity',
        JSON.stringify({ userId: state.userId, role: state.role })
      );
    } catch {
      /* storage can be unavailable in private browsing */
    }
  }

  function updateIdentityHint() {
    els.identityHint.textContent = HINTS[state.role] || '';
  }

  function setIdentity(role) {
    const nextRole = ROLES.includes(role) ? role : 'operator';
    state.role = nextRole;
    state.userId = PRESET_USERS[nextRole];
    els.role.value = nextRole;
    els.userId.value = state.userId;
    persistIdentity();
    updateIdentityHint();
    if (state.detail) renderDetail();
  }

  function initIdentity() {
    let saved = {};
    try {
      saved = JSON.parse(localStorage.getItem('flowpilot.identity') || '{}') || {};
    } catch {
      saved = {};
    }
    const role = ROLES.includes(saved.role) ? saved.role : 'operator';
    const userId =
      typeof saved.userId === 'string' && saved.userId.trim()
        ? saved.userId.trim()
        : PRESET_USERS[role];
    state.role = role;
    state.userId = userId;
    els.role.value = role;
    els.userId.value = userId;
    updateIdentityHint();
  }

  function updateGoalCount() {
    els.goalCount.textContent = `${els.goal.value.length} / 2000`;
  }

  function applyScenario(name) {
    const scenario = SCENARIOS[name];
    if (!scenario) return;
    els.goal.value = scenario.goal;
    els.requirePlanApproval.checked = Boolean(scenario.plan);
    els.faultScenario.value = scenario.fault || '';
    updateGoalCount();
    setIdentity(scenario.role);
    els.goal.focus();
    toast('已填入演示场景，可直接创建。', 'ok');
  }

  async function loadHealth() {
    try {
      const health = await api('/api/v1/healthz');
      const healthy = health.status === 'ok';
      els.healthDot.className = `dot ${healthy ? 'dot--ok' : 'dot--bad'}`;
      setText(els.healthText, healthy ? '服务正常' : '服务降级');
      const checkpoint = CHECKPOINT_LABELS[health.checkpoint] || health.checkpoint;
      const redis =
        health.redis === 'connected'
          ? '已连接'
          : health.redis === 'disabled'
            ? '未启用'
            : '不可用';
      const llm = health.llm || {};
      const modelLabel = [llm.provider, llm.model].filter(Boolean).join(' · ') || '—';
      setText(els.modelText, modelLabel);
      els.modelText.title =
        llm.configured === false ? '模型凭据未配置，失败时会回退到 mock' : '';
      setText(els.runtimeInfo, `checkpoint ${checkpoint} · redis ${redis}`);
    } catch (error) {
      els.healthDot.className = 'dot dot--bad';
      setText(els.healthText, '服务不可达');
      setText(els.runtimeInfo, error.message);
    }
  }

  function renderTools(tools) {
    if (!tools.length) {
      els.toolList.innerHTML = '<li class="muted">没有可用工具。</li>';
      return;
    }
    els.toolList.innerHTML = tools
      .map((tool) => {
        const risk = RISK_META[tool.risk] || { label: tool.risk, className: '' };
        const approval = tool.requires_approval ? ' · 需人工审批' : '';
        return `<li>
          <div class="tool-top">
            <code class="tool-name">${esc(tool.name)}</code>
            <span class="risk ${risk.className}">${esc(risk.label)}</span>
          </div>
          <p class="tool-desc">${esc(tool.description)}</p>
          <p class="tool-meta">${esc(tool.scopes.join(' · '))} · ${tool.timeout_seconds}s · ${tool.max_attempts} 次尝试${approval}</p>
        </li>`;
      })
      .join('');
  }

  async function loadTools() {
    try {
      state.tools = await api('/api/v1/tools');
      renderTools(state.tools);
    } catch (error) {
      els.toolList.innerHTML = `<li class="muted">工具加载失败：${esc(error.message)}</li>`;
    }
  }

  function renderCounts() {
    const active = state.runs.filter((run) => ['planning', 'executing'].includes(run.status)).length;
    const waiting = state.runs.filter((run) => run.status.startsWith('awaiting')).length;
    const completed = state.runs.filter((run) => run.status === 'completed').length;
    setText(els.countActive, active);
    setText(els.countWaiting, waiting);
    setText(els.countCompleted, completed);
  }

  function renderRuns() {
    if (!state.runs.length) {
      els.runRows.innerHTML =
        '<tr><td colspan="4" class="table-empty">还没有运行。从左侧发起一条流程，或点击“快速填入”。</td></tr>';
      els.queueMeta.textContent = '等待第一条运行';
      return;
    }
    els.runRows.innerHTML = state.runs
      .map((run) => {
        const meta = statusMeta(run.status);
        const selected = run.id === state.selectedRunId ? ' is-selected' : '';
        return `<tr class="run-row${selected}" data-run-id="${esc(run.id)}" tabindex="0" role="button" aria-label="查看运行：${esc(run.goal)}">
          <td><span class="status-chip ${meta.tone}"><i class="status-dot"></i>${esc(meta.label)}</span></td>
          <td class="goal-cell">${esc(run.goal)}<span class="run-id">${esc(run.id)}</span></td>
          <td><span class="requester">${esc(run.requester)}</span><span class="role-tag">${esc(run.role)}</span></td>
          <td class="time-cell">${fmtTime(run.updated_at)}</td>
        </tr>`;
      })
      .join('');
    els.queueMeta.textContent = `${state.runs.length} 条运行 · 每 2.5 秒刷新`;
  }

  function renderMeta(run) {
    const stepCount = run.plan && Array.isArray(run.plan.steps) ? run.plan.steps.length : 0;
    const items = [
      ['发起人', `${run.requester} / ${run.role}`],
      ['创建时间', fmtTime(run.created_at)],
      ['更新时间', fmtTime(run.updated_at)],
      ['完成时间', fmtTime(run.completed_at)],
      ['计划步骤', stepCount ? `${stepCount} 步` : '尚未生成'],
      ['审批模式', run.require_plan_approval ? '计划 + 高风险工具' : '仅高风险工具'],
    ];
    els.detailMeta.innerHTML = items
      .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`)
      .join('');
  }

  function renderGate(run) {
    const approval = run.pending_approval;
    if (!approval) {
      els.approvalGate.hidden = true;
      state.gateApprovalId = null;
      return;
    }
    els.approvalGate.hidden = false;
    if (state.gateApprovalId !== approval.id) {
      els.approvalNote.value = '';
      state.gateApprovalId = approval.id;
    }
    const allowed = APPROVER_ROLES.includes(state.role);
    const steps = run.plan && Array.isArray(run.plan.steps) ? run.plan.steps : [];

    if (approval.kind === 'plan') {
      const count = approval.args && Array.isArray(approval.args.steps) ? approval.args.steps.length : steps.length;
      els.gateKicker.textContent = '计划审批';
      els.gateTitle.textContent = '执行计划等待签核';
      els.gateBody.textContent = `共 ${count} 个步骤 · ${approval.reason}`;
      els.gateArgs.textContent = JSON.stringify(
        (approval.args && approval.args.steps) || approval.args || {},
        null,
        2
      );
    } else {
      const step = steps.find((item) => item.id === approval.step_id);
      els.gateKicker.textContent = '高风险工具审批';
      els.gateTitle.textContent = `${approval.tool} 等待签核`;
      els.gateBody.textContent = `步骤 ${step ? step.title : approval.step_id} · ${approval.reason}`;
      els.gateArgs.textContent = JSON.stringify(approval.args || {}, null, 2);
    }

    els.approvalNote.disabled = !allowed;
    const buttons = els.approvalGate.querySelectorAll('[data-decision]');
    buttons.forEach((button) => {
      button.disabled = !allowed;
    });
    els.gateHint.textContent = allowed
      ? '审批结果会写入审计链，并立即恢复流程。'
      : '当前角色不能审批。把右上角角色切换为 approver 或 admin。';
  }

  function renderResult(run) {
    if (run.status === 'completed') {
      const summary =
        (run.result && run.result.summary) || '流程已完成，详情见执行步骤与审计记录。';
      els.resultBanner.hidden = false;
      els.resultBanner.className = 'notice notice--result is-ok';
      els.resultBanner.innerHTML = `<h3>执行完成</h3><p>${esc(summary)}</p>`;
    } else if (run.status === 'failed') {
      els.resultBanner.hidden = false;
      els.resultBanner.className = 'notice notice--result is-bad';
      els.resultBanner.innerHTML = `<h3>执行失败</h3><p>${esc(run.error || '工作流未能完成。')}</p>`;
    } else if (run.status === 'rejected') {
      els.resultBanner.hidden = false;
      els.resultBanner.className = 'notice notice--result is-bad';
      els.resultBanner.innerHTML = `<h3>流程已驳回</h3><p>${esc(run.error || '人工审批未通过。')}</p>`;
    } else {
      els.resultBanner.hidden = true;
    }
  }

  function renderSpine(run) {
    const steps = run.plan && Array.isArray(run.plan.steps) ? run.plan.steps : [];
    if (!steps.length) {
      els.stepSpine.innerHTML = `<li class="step-empty">${
        run.status === 'planning' ? '规划器正在拆解目标…' : '暂无执行步骤。'
      }</li>`;
      return;
    }
    const pending = run.pending_approval;
    els.stepSpine.innerHTML = steps
      .map((step, index) => {
        const meta = STEP_META[step.status] || { label: step.status, tone: '' };
        const waiting =
          Boolean(pending) && pending.kind === 'tool' && pending.step_id === step.id;
        const chip = waiting
          ? '<span class="status-chip is-wait"><i class="status-dot"></i>等待签核</span>'
          : stepChip(step.status);
        let nodeText = String(index + 1).padStart(2, '0');
        if (step.status === 'succeeded') nodeText = '✓';
        else if (step.status === 'failed' || step.status === 'rejected') nodeText = '×';
        else if (waiting) nodeText = '!';
        const tool = state.tools.find((item) => item.name === step.tool);
        const riskBadge =
          tool && tool.requires_approval
            ? '<span class="risk risk--high">高风险</span>'
            : '';
        const approvalBadge = step.approval_id
          ? `<span class="risk">审批 ${esc(step.approval_id)}</span>`
          : '';
        const error = step.error
          ? `<div class="step-error">${esc(step.error)}</div>`
          : '';
        let result = '';
        if (step.result) {
          result = `<details class="step-result"><summary>查看返回数据</summary><pre>${pretty(step.result)}</pre></details>`;
        } else if (step.status === 'pending' || waiting) {
          result = '<div class="step-result"><span class="muted">尚未执行</span></div>';
        }
        return `<li class="step step--${esc(step.status)}${waiting ? ' step--waiting' : ''}">
          <div class="step-node" aria-hidden="true">${nodeText}</div>
          <div class="step-body">
            <div class="step-top"><h3>${esc(step.title)}</h3>${chip}</div>
            <p class="step-tool">${esc(step.tool)}${step.attempts ? ` · 尝试 ${step.attempts} 次` : ''}</p>
            <div class="step-tags">${riskBadge}${approvalBadge}</div>
            ${error}
            ${result}
          </div>
        </li>`;
      })
      .join('');
  }

  function renderResultNote(run) {
    const note = run.result && run.result.model_note;
    if (!note) {
      els.resultNote.hidden = true;
      return;
    }
    els.resultNote.hidden = false;
    els.resultNote.textContent = `摘要模型：${note}`;
  }

  function renderTabs() {
    const isPlan = state.tab === 'plan';
    els.tabPlan.classList.toggle('is-active', isPlan);
    els.tabAudit.classList.toggle('is-active', !isPlan);
    els.tabPlan.setAttribute('aria-selected', String(isPlan));
    els.tabAudit.setAttribute('aria-selected', String(!isPlan));
    els.planPanel.hidden = !isPlan;
    els.auditPanel.hidden = isPlan;
  }

  function renderDetail() {
    const run = state.detail;
    if (!run) return;
    els.detailPanel.hidden = false;
    els.emptyState.hidden = true;
    els.detailId.textContent = run.id;
    els.detailGoal.textContent = run.goal;
    els.detailStatus.innerHTML = statusChip(run.status);
    renderMeta(run);
    renderGate(run);
    renderResult(run);
    els.planRationale.textContent =
      (run.plan && run.plan.rationale) ||
      (run.status === 'planning' ? '规划器正在拆解目标与权限…' : '暂无规划说明。');
    renderSpine(run);
    renderResultNote(run);
    renderTabs();
  }

  function renderAudit(trail) {
    const valid = Boolean(trail.chain_valid);
    els.chainBanner.className = `chain-banner ${valid ? 'is-ok' : 'is-bad'}`;
    els.chainBanner.innerHTML = `<strong>${valid ? '哈希链完整' : '检测到审计链不一致'}</strong><span>${trail.events.length} 条事件 · SHA-256 前序哈希逐条校验</span>`;
    if (!trail.events.length) {
      els.auditRows.innerHTML =
        '<tr><td colspan="6" class="table-empty">暂无审计事件。</td></tr>';
      return;
    }
    els.auditRows.innerHTML = trail.events
      .map((event) => {
        const meta = eventMeta(event.event_type);
        const payload = event.payload || {};
        const details = `<details class="audit-payload">
          <summary>查看载荷与哈希</summary>
          <pre>${pretty(payload)}</pre>
          <div class="hash-line">hash ${esc(event.hash.slice(0, 18))}… · prev ${esc(event.prev_hash.slice(0, 18))}…</div>
        </details>`;
        return `<tr>
          <td>${event.seq}</td>
          <td><div class="event-cell"><span class="event-name ${meta.tone}">${esc(meta.label)}</span><code class="event-code">${esc(event.event_type)}</code></div></td>
          <td>${esc(event.actor)}</td>
          <td>${esc(event.step_id || '—')}</td>
          <td><span class="payload-hint">${esc(payloadHint(payload))}</span>${details}</td>
          <td>${fmtTime(event.created_at)}</td>
        </tr>`;
      })
      .join('');
  }

  async function loadAudit(options = {}) {
    const { silent = false } = options;
    if (!state.selectedRunId) return;
    const runId = state.selectedRunId;
    try {
      const trail = await api(`/api/v1/runs/${encodeURIComponent(runId)}/audit`);
      if (state.selectedRunId !== runId) return;
      state.audit = trail;
      const signature = JSON.stringify(trail);
      if (signature !== state.auditSig) {
        state.auditSig = signature;
        renderAudit(trail);
      }
    } catch (error) {
      if (!silent) {
        els.chainBanner.className = 'chain-banner is-bad';
        els.chainBanner.textContent = `审计记录加载失败：${error.message}`;
      }
    }
  }

  function setTab(tab, options = {}) {
    const { load = true } = options;
    state.tab = tab;
    renderTabs();
    if (tab === 'audit' && load) loadAudit();
  }

  let detailInFlight = false;
  async function loadDetail(options = {}) {
    const { silent = false } = options;
    const runId = state.selectedRunId;
    if (!runId || detailInFlight) return;
    detailInFlight = true;
    try {
      const detail = await api(`/api/v1/runs/${encodeURIComponent(runId)}`);
      if (state.selectedRunId !== runId) return;
      state.detail = detail;
      const signature = JSON.stringify(detail);
      if (signature !== state.detailSig) {
        state.detailSig = signature;
        renderDetail();
      }
      if (state.tab === 'audit') loadAudit({ silent: true });
    } catch (error) {
      if (error.status === 404) {
        state.selectedRunId = null;
        state.detail = null;
        state.detailSig = '';
        state.audit = null;
        state.auditSig = '';
        els.detailPanel.hidden = true;
        els.emptyState.hidden = false;
        renderRuns();
      } else if (!silent) {
        toast(`运行详情加载失败：${error.message}`, 'bad');
      }
    } finally {
      detailInFlight = false;
    }
  }

  async function selectRun(runId, options = {}) {
    const { scroll = true } = options;
    if (!runId) return;
    state.selectedRunId = runId;
    state.detail = null;
    state.detailSig = '';
    state.audit = null;
    state.auditSig = '';
    state.gateApprovalId = null;
    setTab('plan', { load: false });
    renderRuns();
    els.detailPanel.hidden = false;
    els.emptyState.hidden = true;
    await loadDetail();
    if (scroll) {
      const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      els.detailPanel.scrollIntoView({
        behavior: reduceMotion ? 'auto' : 'smooth',
        block: 'start',
      });
    }
  }

  let runsInFlight = false;
  async function loadRuns(options = {}) {
    const { silent = false } = options;
    if (runsInFlight) return;
    runsInFlight = true;
    try {
      const runs = await api('/api/v1/runs?limit=50');
      state.runs = Array.isArray(runs) ? runs : [];
      renderRuns();
      renderCounts();
      if (state.selectedRunId) loadDetail({ silent: true });
      if (!state.selectedRunId && state.runs.length && !state.autoSelected) {
        state.autoSelected = true;
        selectRun(state.runs[0].id, { scroll: false });
      }
    } catch (error) {
      if (!silent) toast(`运行队列加载失败：${error.message}`, 'bad');
    } finally {
      runsInFlight = false;
    }
  }

  async function submitRun(event) {
    event.preventDefault();
    const goal = els.goal.value.trim();
    if (goal.length < 5) {
      toast('业务目标至少需要 5 个字符。', 'bad');
      els.goal.focus();
      return;
    }
    const faultKey = els.faultScenario.value;
    const faults = FAULT_OPTIONS[faultKey] || {};
    const originalLabel = els.createBtn.textContent;
    els.createBtn.disabled = true;
    els.createBtn.textContent = '创建中…';
    try {
      const run = await api('/api/v1/runs', {
        method: 'POST',
        body: {
          goal,
          require_plan_approval: els.requirePlanApproval.checked,
          faults,
        },
      });
      state.autoSelected = true;
      state.selectedRunId = run.id;
      state.detail = run;
      state.detailSig = JSON.stringify(run);
      state.audit = null;
      state.auditSig = '';
      setTab('plan', { load: false });
      renderDetail();
      renderRuns();
      toast('运行已创建，规划器开始拆解目标。', 'ok');
      const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      els.detailPanel.scrollIntoView({
        behavior: reduceMotion ? 'auto' : 'smooth',
        block: 'start',
      });
      loadRuns({ silent: true });
    } catch (error) {
      toast(error.message, 'bad');
    } finally {
      els.createBtn.disabled = false;
      els.createBtn.textContent = originalLabel;
    }
  }

  async function decide(approved) {
    const run = state.detail;
    if (!run || !run.pending_approval) return;
    if (!APPROVER_ROLES.includes(state.role)) {
      toast('请把右上角角色切换为 approver 或 admin。', 'bad');
      return;
    }
    const approval = run.pending_approval;
    const note = els.approvalNote.value.trim() || null;
    const buttons = els.approvalGate.querySelectorAll('[data-decision]');
    buttons.forEach((button) => {
      button.disabled = true;
    });
    try {
      await api(
        `/api/v1/runs/${encodeURIComponent(run.id)}/approvals/${encodeURIComponent(approval.id)}/decision`,
        {
          method: 'POST',
          body: { approved, note },
        }
      );
      toast(approved ? '已批准，流程恢复执行。' : '已驳回该审批请求。', approved ? 'ok' : 'bad');
      state.detailSig = '';
      await loadRuns({ silent: true });
      await loadDetail();
      if (state.tab === 'audit') await loadAudit();
    } catch (error) {
      toast(error.message, 'bad');
    } finally {
      buttons.forEach((button) => {
        button.disabled = !APPROVER_ROLES.includes(state.role);
      });
    }
  }

  function bindEvents() {
    els.role.addEventListener('change', () => {
      setIdentity(els.role.value);
    });
    els.userId.addEventListener('input', () => {
      state.userId = els.userId.value.trim() || PRESET_USERS[state.role];
      persistIdentity();
    });
    els.goal.addEventListener('input', updateGoalCount);
    els.runForm.addEventListener('submit', submitRun);
    els.refreshBtn.addEventListener('click', () => loadRuns());
    els.tabPlan.addEventListener('click', () => setTab('plan'));
    els.tabAudit.addEventListener('click', () => setTab('audit'));
    document.querySelectorAll('[role="tab"]').forEach((tab) => {
      tab.addEventListener('keydown', (event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const next = state.tab === 'plan' ? 'audit' : 'plan';
        setTab(next);
        (next === 'plan' ? els.tabPlan : els.tabAudit).focus();
      });
    });

    document.addEventListener('click', (event) => {
      const scenario = event.target.closest('[data-scenario]');
      if (scenario) {
        event.preventDefault();
        applyScenario(scenario.dataset.scenario);
      }
    });

    els.runRows.addEventListener('click', (event) => {
      const row = event.target.closest('[data-run-id]');
      if (row) selectRun(row.dataset.runId);
    });
    els.runRows.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      const row = event.target.closest('[data-run-id]');
      if (row) {
        event.preventDefault();
        selectRun(row.dataset.runId);
      }
    });

    els.approvalGate.addEventListener('click', (event) => {
      const button = event.target.closest('[data-decision]');
      if (!button) return;
      decide(button.dataset.decision === 'approve');
    });
  }

  initIdentity();
  bindEvents();
  updateGoalCount();
  loadTools();
  loadHealth();
  loadRuns();

  window.setInterval(() => {
    if (!document.hidden) loadRuns({ silent: true });
  }, 2500);
  window.setInterval(() => {
    if (!document.hidden) loadHealth();
  }, 30000);
})();
