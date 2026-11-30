'use strict';

const $ = selector => document.querySelector(selector);
const icons = {
  sparkles: '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z"/><path d="m20 2 .6 1.4L22 4l-1.4.6L20 6l-.6-1.4L18 4l1.4-.6Z"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>',
  inbox: '<path d="m3 13 3-9h12l3 9v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1Z"/><path d="M3 13h5l2 3h4l2-3h5"/>',
  heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>',
  shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
  refresh: '<path d="M20 8a8 8 0 1 0 0 8M20 3v5h-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 11h18m-13 4h3"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
  'arrow-up-right': '<path d="M7 17 17 7M7 7h10v10"/>',
  'arrow-right': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="m12 12 7-7"/><circle cx="12" cy="12" r="1"/>',
  activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  alert: '<path d="m10.3 4-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3l-8-14a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 4h.01"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  sort: '<path d="M4 7h15M4 12h10M4 17h5m10-4v8m-3-3 3 3 3-3"/>',
  leaf: '<path d="M20 3C9 2 2 8 5 15c3 7 17 3 15-12ZM4 21l11-11"/>',
  x: '<path d="m6 6 12 12M6 18 18 6"/>',
  'chevron-down': '<path d="m6 9 6 6 6-6"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/>',
  user: '<circle cx="12" cy="8" r="3.5"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',
  play: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3Z"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  file: '<path d="M14 3H5v18h14V8Zm0 0v5h5M8 12h8m-8 4h6"/>',
  film: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 8h4m-4 8h4M17 8h4m-4 8h4"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V3H3v13h5"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  message: '<path d="M21 11a8 8 0 0 1-8 8H5l-3 3V11a9.5 9.5 0 0 1 19 0Z"/><path d="M7 10h9m-9 4h6"/>',
  minus: '<path d="M5 12h14"/>',
  star: '<path d="m12 3 2.8 5.8 6.4.9-4.6 4.5 1.1 6.4-5.7-3-5.7 3 1.1-6.4-4.6-4.5 6.4-.9Z"/>'
};
const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.sparkles}</svg>`;
document.querySelectorAll('[data-icon]').forEach(element => { element.innerHTML = icon(element.dataset.icon); });

let snapshot = null;
let selected = -1;
let activeTab = 'overview';
let dirty = false;
let busy = false;
let loading = false;
let connected = false;
let originalDraft = '';
let toastTimer;
let pollTimer;
let stateEpoch = 0;
let filterState = { search: '', source: '', review: '', sort: 'default' };

const esc = value => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
const text = value => Array.isArray(value) ? value.map(text).join('\n') : value && typeof value === 'object' ? Object.entries(value).map(([key, item]) => `${key}：${text(item)}`).join('\n') : String(value ?? '');
const reviewed = row => Object.values(row['用户反馈'] || {}).some(value => value !== '' && value != null);
const liked = row => ['认可', true, 1, '是'].includes((row['用户反馈'] || {})['是否认可']);
const count = value => Number(value || 0).toLocaleString('zh-CN');
const views = value => Number(value) >= 10000 ? `${(value / 10000).toFixed(1)}万` : count(value);
const rows = () => snapshot?.data.results || [];
const running = () => snapshot?.job.state === 'running';
const motion = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';

function toast(message) {
  $('#toast').textContent = message;
  $('#toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 4200);
}

async function api(path, body) {
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: body ? { 'Content-Type': 'application/json', 'X-App-Token': snapshot.token } : {},
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(15000)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请求失败，请稍后重试');
  return data;
}

function renderConnection(ok, message = '') {
  connected = ok;
  $('#connection-status').classList.toggle('offline', !ok);
  $('#connection-status span').textContent = ok ? '本地工作空间' : '连接已中断';
  $('#connection-error').hidden = ok;
  $('#connection-error-text').textContent = message;
  renderJob();
}

function renderTop() {
  const data = snapshot.data;
  $('#stat-total').textContent = count(rows().length);
  $('#stat-pending').textContent = count(rows().filter(row => !reviewed(row)).length);
  $('#stat-liked').textContent = count(rows().filter(liked).length);
  $('#stat-pool').textContent = count(data['发现合规候选数']);
  $('#batch-date').textContent = data['运行时间'] ? new Date(data['运行时间'] * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }) : '还没有发现记录';
  $('#batch-model').textContent = data['语义模型'] || '本地灵感库';
  $('#footer-info').textContent = data['失败跳过数'] ? `本轮 ${count(data['失败跳过数'])} 条未完成分析 · 可展开日志查看` : '让灵感有迹可循。';
  // Idle snapshots may contain historical diagnostics but have no live log to expand.
  if (data['失败跳过数'] && snapshot.job.state === 'idle') $('#footer-info').textContent = `本轮 ${count(data['失败跳过数'])} 条未完成分析`;
  renderJob();
}

function renderJob() {
  $('#new-run').disabled = !snapshot || !connected || running() || busy;
  $('#new-run-label').textContent = running() ? '采集分析中…' : '开始新一轮';
  if (snapshot) {
    const job = snapshot.job;
    $('#job-panel').hidden = job.state === 'idle';
    $('#job-panel').classList.toggle('error', job.state === 'error');
    $('#job-panel').classList.toggle('running', running());
    $('#job-message').textContent = job.message;
    const logs = job.logs.join('\n');
    if ($('#logs').textContent !== logs) {
      const log = $('#logs');
      const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
      log.textContent = logs;
      if (atBottom) log.scrollTop = log.scrollHeight;
    }
  }
  const form = $('#feedback-form');
  if (!form) return;
  Array.from(form.elements).forEach(element => { element.disabled = running() || busy || !connected; });
  $('#save-feedback').disabled = !dirty || running() || busy || !connected;
  $('#discard-feedback').hidden = !dirty;
  $('#save-feedback-label').textContent = busy ? '正在保存…' : '保存反馈';
  if (running()) $('#save-hint').textContent = '采集进行中，完成后即可继续保存反馈';
  else if ($('#save-hint').textContent === '采集进行中，完成后即可继续保存反馈') {
    $('#save-hint').textContent = dirty ? '有修改尚未保存' : '已有反馈，随时可以修改';
  }
}

function getFilters() {
  return Object.fromEntries(['search', 'source', 'review', 'sort'].map(key => [key, $(`#${key}`).value]));
}

function filtered() {
  const query = $('#search').value.trim().toLowerCase();
  const source = $('#source').value;
  const review = $('#review').value;
  const sort = $('#sort').value;
  const result = rows().map((row, index) => ({ row, index })).filter(({ row }) => {
    const matchesQuery = !query || [row['创意名称'], row['来源视频标题'], row['视频作者'], text(row['创意说明'])].join(' ').toLowerCase().includes(query);
    const matchesSource = !source || (row['候选池来源'] || []).includes(source);
    const matchesReview = !review || (review === 'pending' && !reviewed(row)) || (review === 'liked' && liked(row)) || (review === 'reviewed' && reviewed(row));
    return matchesQuery && matchesSource && matchesReview;
  });
  const sortKeys = { views: row => Number(row['播放量']) || 0, rating: row => Number(row['用户反馈']?.['评分']) || 0, recent: row => Number(row['发布时间']) || 0 };
  if (sortKeys[sort]) result.sort((a, b) => sortKeys[sort](b.row) - sortKeys[sort](a.row) || a.index - b.index);
  return result;
}

function tag(source) {
  const type = { '热门视频': 'hot', 'AI生成与二次元': 'ai', '原神': 'game' }[source] || '';
  return `<span class="tag ${type}">${esc(source || '视频灵感')}</span>`;
}

function empty(title, description, symbol = 'search', action = '') {
  return `<div class="empty"><span class="empty-icon" data-icon="${symbol}">${icon(symbol)}</span><b>${esc(title)}</b><p>${esc(description)}</p>${action}</div>`;
}

function renderList() {
  const visible = filtered();
  const position = $('.detail-position');
  if (position) position.textContent = `第 ${visible.findIndex(item => item.index === selected) + 1} / ${visible.length} 个灵感`;
  const hasFilters = Boolean($('#search').value || $('#source').value || $('#review').value || $('#sort').value !== 'default');
  $('#list-count').textContent = count(visible.length);
  $('#list-summary').textContent = visible.length === rows().length ? `共 ${visible.length} 个灵感，等你发现` : `找到 ${visible.length} / ${rows().length} 个灵感`;
  $('#reset-filters').hidden = !hasFilters;
  $('#idea-list').setAttribute('aria-busy', 'false');
  document.querySelectorAll('.rail-button').forEach(button => {
    const active = (button.dataset.view === 'all' ? '' : button.dataset.view) === $('#review').value;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  $('#idea-list').innerHTML = visible.length ? visible.map(({ row, index }) => `<button class="idea-card ${index === selected ? 'active' : ''}" data-index="${index}" aria-pressed="${index === selected}">
    <div class="card-top">${tag((row['候选池来源'] || [])[0])}<span class="card-number">${index === selected ? icon('arrow-up-right') : ''}${String(index + 1).padStart(2, '0')}</span></div>
    <h3>${esc(row['创意名称'] || '未命名创意')}</h3><p class="card-desc">${esc(text(row['创意说明'] || row['推荐理由']))}</p>
    <div class="card-bottom"><span class="card-author">${icon('user')}<span>${esc(row['视频作者'] || '未知作者')} · ${views(row['播放量'])}播放</span></span><span class="card-status ${liked(row) ? 'liked' : ''}">${liked(row) ? '已认可' : reviewed(row) ? '已评阅' : '待评阅'}</span></div></button>`).join('') : empty(rows().length ? '暂时没有匹配的灵感' : '灵感库，等待第一次发现', rows().length ? '试试其他关键词，或放宽筛选条件。' : '点击「开始新一轮」，让好点子来到这里。', rows().length ? 'search' : 'sparkles', rows().length ? '<button class="text-button" data-reset>清除筛选条件</button>' : '');
}

function applyFilters() {
  if (!snapshot) return;
  const visible = filtered();
  const nextSelected = visible.some(item => item.index === selected) ? selected : (visible[0]?.index ?? -1);
  if (nextSelected !== selected && !canLeave()) {
    Object.entries(filterState).forEach(([key, value]) => { $(`#${key}`).value = value; });
    return;
  }
  filterState = getFilters();
  const changed = selected !== nextSelected;
  selected = nextSelected;
  renderList();
  if (changed) { activeTab = 'overview'; renderDetail(); }
}

function resetFilters() {
  ['search', 'source', 'review'].forEach(key => { $(`#${key}`).value = ''; });
  $('#sort').value = 'default';
  applyFilters();
}

function section(title, value, number, callout = false) {
  if (!value || (Array.isArray(value) && !value.length)) return '';
  return `<section class="section ${callout ? 'callout' : ''}"><h3><span class="section-number">${esc(number)}</span>${esc(title)}</h3>${Array.isArray(value) ? `<ul>${value.map(item => `<li>${esc(text(item))}</li>`).join('')}</ul>` : `<p>${esc(text(value))}</p>`}</section>`;
}

function sourceURL(row) {
  try {
    const url = new URL(row['来源视频链接']);
    if (['https:', 'http:'].includes(url.protocol) && /(^|\.)bilibili\.com$/.test(url.hostname)) return url;
  } catch { /* A missing or invalid source is rendered as plain text. */ }
  return null;
}

function timestampURL(row, timestamp) {
  const url = sourceURL(row);
  if (!url) return '';
  const value = String(timestamp || '').trim();
  let seconds;
  if (/^\d+(?:\.\d+)?\s*(?:秒|s)?$/i.test(value)) seconds = parseFloat(value);
  else if (/^\d{1,2}:\d{2}(?::\d{2})?$/.test(value)) seconds = value.split(':').reduce((total, item) => total * 60 + Number(item), 0);
  if (!Number.isFinite(seconds)) return '';
  url.searchParams.set('t', String(Math.floor(seconds)));
  return url.href;
}

function panel(row) {
  if (activeTab === 'overview') {
    return section('这个点子是什么', row['创意说明'], '01', true) + section('为什么值得做', row['推荐理由'], '02') + section('可以学到什么', row['值得学习的部分'], '03') + section('新增创意与知识', row['新增创意或知识'], '04') || empty('暂未记录创意概览', '可以查看制作指令或视频证据。', 'file');
  }
  if (activeTab === 'prompt') {
    const prompt = text(row['完整AI视频制作指令']);
    return `<div class="prompt-toolbar"><strong>把灵感，写成可执行的指令。</strong><button class="button secondary" id="copy-prompt" ${prompt ? '' : 'disabled'}>${icon('copy')}<span>复制制作指令</span></button></div><p class="prompt-intro">复制到你的 AI 视频工具，并加入自己的创作。</p><div class="prompt" tabindex="0">${esc(prompt || '暂未生成制作指令')}</div>` + section('原创改造要求', row['原创改造要求'], '01') + section('避免直接复制', row['禁止直接复制的元素'], '02');
  }
  return section('原视频讲了什么', row['视频核心内容'], '01') + `<section class="section"><h3><span class="section-number">02</span>关键帧证据</h3><p class="prompt-intro">${sourceURL(row) ? '点击时间戳，在 B站查看对应片段。以下为关键帧的文字分析。' : '以下为关键帧的文字分析。'}</p>${(row['关键时间戳'] || []).map(item => {
    const url = timestampURL(row, item['时间']);
    const stamp = esc(item['时间'] || '—');
    return `<div class="timeline">${url ? `<a class="stamp" href="${esc(url)}" target="_blank" rel="noopener noreferrer" aria-label="在 B站查看 ${stamp} 的片段">${stamp} ↗</a>` : `<span class="stamp">${stamp}</span>`}<div><p>${esc(item['证据'] || text(item))}</p><small>${esc(item['可用于研究'] || '')}</small></div></div>`;
  }).join('') || '<p>暂无关键帧记录</p>'}</section>` + section('与历史创意的关系', row['与历史创意的关系'], '03');
}

const tabs = [['overview', '创意概览', 'grid'], ['prompt', '制作指令', 'file'], ['evidence', '视频证据', 'film']];

function renderDetail() {
  const row = rows()[selected];
  $('#detail').setAttribute('aria-busy', 'false');
  if (!row) {
    $('#detail').innerHTML = rows().length ? empty('给灵感多一点可能。', '当前筛选没有结果，换个关键词再看看。', 'leaf', '<button class="button secondary" data-reset>查看全部灵感</button>') : empty('你的下一个好点子，从这里开始。', '发现、拆解、改编，把灵感变成下一支视频。', 'sparkles', '<button class="button primary" data-start>开启第一次发现</button>');
    return;
  }
  const feedback = row['用户反馈'] || {};
  const url = sourceURL(row);
  const scores = [['AI制作可用性', 'AI 可用性'], ['创意有效性置信度', '创意有效性'], ['内容理解置信度', '理解置信度'], ['版权与模仿风险', '模仿风险']];
  const visible = filtered();
  $('#detail').innerHTML = `<div class="detail-head">
    <div class="detail-kicker"><div class="detail-kicker-left"><span class="idea-id">IDEA ${String(selected + 1).padStart(2, '0')}</span>${(row['候选池来源'] || []).map(tag).join('')}</div><span class="detail-position">第 ${visible.findIndex(item => item.index === selected) + 1} / ${visible.length} 个灵感</span></div>
    <h2 id="idea-title">${esc(row['创意名称'] || '未命名创意')}</h2>
    <div class="source-card"><span class="source-icon">${icon('play')}</span><div class="source-info"><span class="source-caption">灵感来源 · BILIBILI</span>${url ? `<a class="source-link" href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${esc(row['来源视频标题'] || '查看来源视频')}${icon('arrow-up-right')}</a>` : `<span class="source-link">${esc(row['来源视频标题'] || '暂无来源视频')}</span>`}</div></div>
    <div class="meta"><span>${icon('user')}${esc(row['视频作者'] || '未知作者')}</span><span>${icon('eye')}${views(row['播放量'])} 次播放</span><span>${icon('clock')}${esc(row['视频时长'] ?? '—')} 秒</span><span class="bvid">${esc(row['视频BVID'] || '')}</span></div>
    <div class="assessment-heading"><span>${icon('sparkles')}AI 分析参考</span><span>模型评估 · 模仿风险越高，越需原创改造</span></div>
    <div class="score-row">${scores.map(([key, label], index) => {
      const value = typeof row[key] === 'number' && Number.isFinite(row[key]) ? Math.max(0, Math.min(100, Math.round(row[key] * 100))) : null;
      return `<div class="score ${index === 3 ? 'risk' : ''}" title="${index === 3 ? '数值越高，越需要谨慎进行原创改造' : '模型评估，仅供参考'}"><span>${label}</span><strong>${value === null ? '—' : `${value}<small>%</small>`}</strong>${value === null ? '' : `<progress max="100" value="${value}" aria-label="${label} ${value}%"></progress>`}</div>`;
    }).join('')}</div>
    </div><nav class="tabs" role="tablist" aria-label="创意详情分类">${tabs.map(([id, label, symbol]) => `<button class="tab ${activeTab === id ? 'active' : ''}" id="tab-${id}" data-tab="${id}" role="tab" aria-selected="${activeTab === id}" aria-controls="detail-panel" tabindex="${activeTab === id ? 0 : -1}">${icon(symbol)}${label}</button>`).join('')}</nav>
    <div class="tab-content" id="detail-panel" role="tabpanel" aria-labelledby="tab-${activeTab}" tabindex="0">${panel(row)}</div>
    <form class="feedback" id="feedback-form" aria-label="我的创意反馈"><div class="feedback-head"><span class="feedback-icon" data-icon="message">${icon('message')}</span><div><h3>这个灵感，你怎么看？</h3><p>留下你的判断，让下一轮发现更合心意。</p></div></div>
    <div class="feedback-fields"><fieldset><legend>是否值得做</legend><div class="feedback-options">${[['', '暂未决定', 'minus'], ['认可', '认可，值得尝试', 'check'], ['不认可', '不太适合我', 'x']].map(([value, label, symbol]) => `<label class="feedback-choice"><input type="radio" name="accepted" value="${value}"><span>${icon(symbol)}${label}</span></label>`).join('')}</div></fieldset>
    <fieldset><legend>实用评分</legend><div class="feedback-options rating-options"><label class="feedback-choice"><input type="radio" name="rating" value=""><span>暂不评分</span></label>${[1, 2, 3, 4, 5].map(value => `<label class="feedback-choice"><input type="radio" name="rating" value="${value}"><span>${value} 分</span></label>`).join('')}</div><small class="rating-help">1 分不实用 · 5 分很有用</small></fieldset></div>
    <label class="note-label" for="feedback-note">给未来的自己留个便签<span id="note-count">${String(feedback['备注'] || '').length} / 5000</span></label><textarea id="feedback-note" name="note" maxlength="5000" placeholder="记下你的改编方向，或者不喜欢的原因…">${esc(feedback['备注'] || '')}</textarea>
    <div class="feedback-actions"><span class="save-hint" id="save-hint" role="status">${icon('shield')}${reviewed(row) ? '已有反馈，随时可以修改' : '仅保存在本地，由你定义好创意'}</span><div class="feedback-buttons"><button type="button" class="text-button" id="discard-feedback" hidden>撤销修改</button><button class="button primary" id="save-feedback" type="submit" disabled>${icon('check')}<span id="save-feedback-label">保存反馈</span></button></div></div></form>`;
  const form = $('#feedback-form');
  const accepted = liked(row) ? '认可' : feedback['是否认可'] === '不认可' || feedback['是否认可'] === false ? '不认可' : '';
  form.querySelectorAll('[name="accepted"]').forEach(input => { input.checked = input.value === accepted; });
  form.querySelectorAll('[name="rating"]').forEach(input => { input.checked = input.value === String(feedback['评分'] || ''); });
  originalDraft = draft();
  form.addEventListener('input', updateDirty);
  form.addEventListener('submit', saveFeedback);
  renderJob();
}

function draft() {
  const form = $('#feedback-form');
  return JSON.stringify({ accepted: form.elements.accepted.value, rating: form.elements.rating.value, note: form.elements.note.value });
}

function updateDirty() {
  dirty = draft() !== originalDraft;
  $('#feedback-form').classList.toggle('is-dirty', dirty);
  $('#save-hint').textContent = dirty ? '有修改尚未保存' : '反馈与已保存的内容一致';
  $('#note-count').textContent = `${$('#feedback-note').value.length} / 5000`;
  renderJob();
}

function canLeave() {
  if (!dirty && !busy) return true;
  toast(busy ? '正在保存反馈，请稍候' : '反馈尚未保存，请先保存或撤销修改');
  $('#save-feedback')?.focus({ preventScroll: true });
  return false;
}

async function saveFeedback(event) {
  event.preventDefault();
  if (busy || !dirty || running() || !connected) return;
  const form = $('#feedback-form');
  const body = { revision: snapshot.revision, index: selected, rating: form.elements.rating.value ? Number(form.elements.rating.value) : '', accepted: form.elements.accepted.value, note: form.elements.note.value };
  busy = true;
  stateEpoch += 1; // Ignore a poll that started before this write.
  renderJob();
  try {
    snapshot = await api('/api/feedback', body);
    dirty = false;
    form.elements.note.value = snapshot.data.results[selected]['用户反馈']['备注'];
    originalDraft = draft();
    form.classList.remove('is-dirty');
    renderTop();
    const visible = filtered();
    if (!visible.some(item => item.index === selected)) {
      selected = visible[0]?.index ?? -1;
      renderDetail();
    }
    renderList();
    if ($('#save-hint')) $('#save-hint').textContent = '✓ 已保存到本地';
    if ($('#note-count')) $('#note-count').textContent = `${$('#feedback-note').value.length} / 5000`;
    toast('反馈已保存，下一轮发现会参考你的偏好');
  } catch (error) {
    toast(`保存失败：${error.message}。你的修改仍保留在这里。`);
  } finally {
    busy = false;
    renderJob();
  }
}

function activateTab(id, focus = false) {
  if (!tabs.some(([key]) => key === id) || !rows()[selected]) return;
  activeTab = id;
  document.querySelectorAll('[data-tab]').forEach(button => {
    const active = button.dataset.tab === id;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', String(active));
    button.tabIndex = active ? 0 : -1;
    if (active && focus) button.focus();
  });
  $('#detail-panel').setAttribute('aria-labelledby', `tab-${id}`);
  $('#detail-panel').innerHTML = panel(rows()[selected]);
}

function openRunDialog() {
  if (!snapshot || !connected || running() || !canLeave()) return;
  $('#run-dialog').showModal();
}

async function refresh(manual = false) {
  if (manual && !canLeave()) return;
  if (loading || busy) return;
  loading = true;
  const epoch = stateEpoch;
  if (manual) { $('#refresh').disabled = true; $('#refresh').classList.add('is-refreshing'); }
  try {
    const next = await api('/api/state');
    if (epoch !== stateEpoch || busy) return;
    const changed = !snapshot || snapshot.revision !== next.revision;
    const previousJob = snapshot?.job.state;
    renderConnection(true);
    if (dirty && changed) {
      snapshot.job = next.job;
      renderJob();
      $('#save-hint').textContent = '结果已更新；请保留备注，撤销修改后刷新再保存';
      return;
    }
    const previousBvid = rows()[selected]?.['视频BVID'];
    snapshot = next;
    renderTop();
    if (changed || manual) {
      const visible = filtered();
      selected = visible.find(item => previousBvid && item.row['视频BVID'] === previousBvid)?.index ?? visible[0]?.index ?? -1;
      renderList();
      renderDetail();
    }
    if (manual) toast('灵感库已更新');
    else if (previousJob === 'running' && next.job.state === 'done') toast(next.job.message);
  } catch (error) {
    renderConnection(false, '无法连接本地服务，请确认启动窗口仍在运行。');
    if (!snapshot) {
      $('#idea-list').setAttribute('aria-busy', 'false');
      $('#detail').setAttribute('aria-busy', 'false');
      $('#idea-list').innerHTML = empty('暂时无法读取灵感', '恢复连接后，你的灵感会重新出现在这里。', 'inbox');
      $('#detail').innerHTML = empty('工作台正在等待连接', '请启动 python app.py，然后点击「重新连接」。', 'activity');
    }
    if (manual) toast(`读取失败：${error.message}`);
  } finally {
    loading = false;
    $('#refresh').disabled = false;
    $('#refresh').classList.remove('is-refreshing');
    schedulePoll();
  }
}

function schedulePoll() {
  clearTimeout(pollTimer);
  if (!document.hidden) pollTimer = setTimeout(() => { if (!busy) refresh(); else schedulePoll(); }, running() ? 2500 : 12000);
}

$('#idea-list').addEventListener('click', event => {
  const button = event.target.closest('[data-index]');
  if (!button || Number(button.dataset.index) === selected || !canLeave()) return;
  selected = Number(button.dataset.index);
  activeTab = 'overview';
  renderList();
  renderDetail();
  const active = $('#idea-list .active');
  active?.focus({ preventScroll: true });
  if (matchMedia('(max-width: 780px)').matches) $('#detail').scrollIntoView({ behavior: motion(), block: 'start' });
});

$('#detail').addEventListener('click', async event => {
  const button = event.target.closest('[data-tab]');
  if (button) activateTab(button.dataset.tab);
  if (event.target.closest('#discard-feedback') && !busy) {
    dirty = false;
    renderDetail();
    toast('已撤销未保存的修改');
  }
  if (event.target.closest('#copy-prompt')) {
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents($('.prompt'));
    selection.removeAllRanges();
    selection.addRange(range);
    try {
      // Keep the native copy in the click gesture; embedded browsers may not
      // connect the async Clipboard API to the operating system clipboard.
      if (!document.execCommand('copy')) {
        await navigator.clipboard.writeText(text(rows()[selected]['完整AI视频制作指令']));
      }
      selection.removeAllRanges();
      toast('制作指令已复制，去创造你的版本吧');
    } catch {
      toast('已选中制作指令，请按 Ctrl/Cmd + C 复制');
    }
  }
});

$('#detail').addEventListener('keydown', event => {
  const button = event.target.closest('[data-tab]');
  if (!button || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const index = tabs.findIndex(([id]) => id === activeTab);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  activateTab(tabs[next][0], true);
});

document.addEventListener('click', event => {
  if (event.target.closest('[data-reset]')) resetFilters();
  if (event.target.closest('[data-start]')) openRunDialog();
  const view = event.target.closest('[data-view]');
  if (view && snapshot) {
    $('#search').value = '';
    $('#source').value = '';
    $('#review').value = view.dataset.view === 'all' ? '' : view.dataset.view;
    applyFilters();
    $('#workspace').scrollIntoView({ behavior: motion(), block: 'start' });
  }
});

$('#search').addEventListener('input', applyFilters);
['source', 'review', 'sort'].forEach(id => { $(`#${id}`).addEventListener('change', applyFilters); });
$('#reset-filters').addEventListener('click', resetFilters);
$('#refresh').addEventListener('click', () => refresh(true));
$('#retry').addEventListener('click', () => refresh());
$('#new-run').addEventListener('click', openRunDialog);
$('#close-dialog').addEventListener('click', () => $('#run-dialog').close());
$('#run-dialog').addEventListener('click', event => {
  if (event.target !== $('#run-dialog')) return;
  const rect = event.target.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) event.target.close();
});

$('#run-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.target;
  $('#confirm-run').disabled = true;
  try {
    await api('/api/run', { limit: Number(form.elements.limit.value), pool: Number(form.elements.pool.value), pages: Number(form.elements.pages.value) });
    $('#run-dialog').close();
    await refresh();
    toast('采集已开始，可以继续浏览已有灵感');
  } catch (error) { toast(error.message); }
  finally { $('#confirm-run').disabled = false; }
});

document.addEventListener('keydown', event => {
  const editing = event.target.matches('input, textarea, select, [contenteditable="true"]');
  if (event.key === '/' && !editing && !$('#run-dialog').open && !event.ctrlKey && !event.metaKey && !event.altKey) {
    event.preventDefault();
    $('#search').focus();
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's' && $('#feedback-form') && !$('#run-dialog').open) {
    event.preventDefault();
    $('#feedback-form').requestSubmit();
  }
});
window.addEventListener('beforeunload', event => { if (dirty || busy) { event.preventDefault(); event.returnValue = ''; } });
document.addEventListener('visibilitychange', () => { if (document.hidden) clearTimeout(pollTimer); else refresh(); });
refresh();
