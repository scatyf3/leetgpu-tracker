// 看板的手写 DOM 部分(首页 / 详情 / 📈 / ⏸)。照着 leetcode/tracker 的 app.js 做的, 换成 LeetGPU:
//   - 分组来自 data/roadmap.ts(lib/plan.ts)
//   - 题卡多一排「实现等级」角标: 路线要求 torch / triton, 写过的亮起来(由解法文件认出来)
//   - 题面是 LeetGPU 的 spec HTML, 公式走 lib/spec.ts 渲染
//   - ▶ 运行 只跑 PyTorch 解法(本机没 GPU 时在 CPU 上), Triton / CUDA 的提交到 LeetGPU 测
// 纯计算在 ./lib/*.ts(有单测), 复习面板是 ./components/ReviewPanel.vue。
import { createApp } from 'vue';
import ReviewPanel from './components/ReviewPanel.vue';
import { api, postJSON } from './api';
import { esc } from './lib/esc';
import { FAM, FAM_LEVELS, L_NEXT, depthOf, famCls, famInfo, famKey, famOf, famShown } from './lib/fam';
import { dAdd, daysSince, fmtDays, mmdd, todayStr, weekStart } from './lib/dates';
import { highlightPython } from './lib/highlight';
import { renderMd } from './lib/markdown';
import { renderSpec } from './lib/spec';
import { buildPlan, groupIds, implMet, implProgress } from './lib/plan';
import * as Q from './lib/queue';
import { buildQuiz as buildQuizFor } from './lib/quiz';
import { TL_GONE, buildTimeline as buildTimelineFor } from './lib/timeline';
import { roadmap } from './data/roadmap';
import snapshot from './data/challenges.json';

const $ = (s) => document.querySelector(s);
// 空安全绑定: 只要有一个元素不存在(浏览器拿了缓存的旧 index.html 配新 app.js), 一个 TypeError
// 就会掐断整个顶层脚本, 连 reload() 都跑不到。宁可少绑一个按钮, 也不能让页面起不来。
const on = (sel, ev, fn, opt) => {
  const el = $(sel);
  if (el) el.addEventListener(ev, fn, opt);
  else console.warn(`[wire] 找不到 ${sel} —— 该按钮不会响应。多半是 index.html 是旧的, 强刷一下`);
};

const REVIEW_CAP = 10;     // 每天最多复习几张; 逾期堆得再多也不一次清
const IMPL_LABEL = { torch: 'torch', triton: 'triton', cuda: 'cuda' };

let PROBLEMS = [];
let CHALLENGES = snapshot;  // /api/challenges 回来之前先用仓库快照, 首页不用等网络
let PLAN = buildPlan(roadmap, CHALLENGES);
let RUNTIME = null;         // /api/runtime: 跑解法用哪个 python, 有没有 CUDA
let CURRENT = null;         // 详情浮层里那道题

const byId = () => new Map(PROBLEMS.map((p) => [p.id, p]));
const titleOf = (id) => (CHALLENGES.find((c) => c.id === id) || {}).title || `#${id}`;
const md = (src) => renderMd(src, byId());

// ---- detail ----
async function openDetail(id) {
  CURRENT = await api(`/api/problems/${id}`);
  const d = CURRENT;
  $('#d-id').textContent = '#' + d.id;
  $('#d-title').textContent = d.title;
  $('#d-src').setAttribute('href', d.url);
  const doc = $('#d-doc');
  doc.textContent = d.doc ? `题解页 ${d.doc}` : '';
  doc.classList.toggle('hidden', !d.doc);
  TAGS = { patterns: d.patterns.slice(), techniques: d.techniques.slice() };
  renderChips();
  renderImpls(d);
  $('#e-difficulty').value = d.difficulty || '';
  // idea 只在熟练度下拉里出现; 状态下拉显示成 todo, 存的时候再合回去(autoSaveMeta)
  $('#e-status').value = d.status === 'idea' ? 'todo' : (d.status || 'solved');
  const shown = famShown(d);
  $('#e-familiarity').value = shown === null ? '' : String(shown);
  syncIdeaOption();
  $('#e-paused').checked = !!d.paused;
  $('#e-paused').title = d.paused ? `自 ${d.paused} 起暂停` : '勾上后不进复习队列, interval 也一起冻住';
  $('#e-pit').value = d.pit || '';
  $('#note-file').textContent = d.note_file;
  $('#note-edit').value = d.note;
  $('#note-msg').textContent = '';
  $('#meta-msg').textContent = '';
  exitEdit();
  buildSolTabs(d);
  $('#overlay').classList.remove('hidden');
  $('#attempt-msg').textContent = '';
  renderAttemptBtn();
  loadAttempts().then(renderAttemptBtn);
  if (!RUNTIME) loadRuntime().then(() => { if (CURRENT) showItem(SOL_ITEMS[activeSol] || EMPTY_SOL); });
}

async function loadRuntime() {
  try { RUNTIME = await api('/api/runtime'); } catch { RUNTIME = { python: null, cuda: false } }
  return RUNTIME;
}

// 详情页的「实现」那一格: 写过的等级亮, 路线要求了但还没写的灰着
function renderImpls(d) {
  const req = new Set(PLAN.flatMap((g) => g.items.filter((it) => it.id === d.id).flatMap((it) => it.impl)));
  const have = new Set(d.impls || []);
  const keys = ['torch', 'triton', 'cuda'].filter((k) => have.has(k) || req.has(k));
  $('#d-impls').innerHTML = keys.length
    ? keys.map((k) => `<span class="impl ${have.has(k) ? 'on' : ''}" title="${
        have.has(k) ? '写过' : '路线要求, 还没写'}">${IMPL_LABEL[k]}</span>`).join('')
    : '<span class="hint">还没写</span>';
}

// ---- 「＋ 做了一遍」: 每日 / 本周唯一的入口 ----------------------------------
// 故意**不碰 familiarity** —— 打卡说的是"我动手了", 升不升档是另一件事。
// 一天一题只记一次, 再点一下是撤销(手滑用)。
function renderAttemptBtn() {
  const b = $('#d-attempt');
  if (!b || !CURRENT) return;
  const a = attemptToday(CURRENT.id);
  b.classList.toggle('on', !!a);
  if (a) {
    const m = AT_META[a.kind] || { label: a.kind };
    b.textContent = `✓ 今天记过 · ${m.label}`;
    b.title = `打卡时 ${a.fam === null || a.fam === undefined ? '未评' : 'L' + a.fam} → 计入「${m.label}」。点一下撤销`;
  } else {
    // 按钮上先说清这一下会记进哪一类。判据来自服务端(detail 的 attempt_next), 不在这儿重算
    const nx = CURRENT.attempt_next || {};
    const m = AT_META[nx.kind] || AT_META.warm;
    const L = famOf(CURRENT);
    b.textContent = '＋ 做了一遍';
    b.title = `记一次「做了一遍」→ 计入「${m.label}」（${
      nx.first ? '以前没碰过' : '以前做过'}，当前 ${L === null ? '未评' : 'L' + L}）。不改熟练度，做成什么样都算数`;
  }
}

async function punchAttempt() {
  if (!CURRENT) return;
  const had = !!attemptToday(CURRENT.id);
  const r = await postJSON('/api/attempts', { id: CURRENT.id, op: had ? 'undo' : 'punch' });
  if (!r || r.ok === false) { $('#attempt-msg').textContent = (r && r.error) || '记不上'; return; }
  // 服务端打卡会把 todo / idea 翻成 solved, 下拉框要跟上, 不然下次自动保存又写回去
  if (!had && $('#e-status').value === 'todo') {
    $('#e-status').value = 'solved';
    leaveIdea();
    await reloadKeepOpen();
  }
  ATTEMPTS = null;
  await loadAttempts();
  renderAttemptBtn();
  $('#attempt-msg').textContent = had ? '已撤销' : '记下了';
  setTimeout(() => { if ($('#attempt-msg')) $('#attempt-msg').textContent = ''; }, 1800);
  renderDaily();
}

// ---- editable tag chips (patterns / techniques) ----
let TAGS = { patterns: [], techniques: [] };
const TAG_FIELDS = ['patterns', 'techniques'];

// 建议全部来自 PROBLEMS: 先按亲缘度(用过这个标签的题里, 和当前题共享的模式最多的那个的重合个数),
// 再按被用次数, 最后字典序。已经挂在这题上的不再列出来。
function suggestFor(field) {
  const have = new Set(TAGS[field]);
  const kin = new Set(TAGS.patterns);
  const freq = new Map(), akin = new Map();
  for (const p of PROBLEMS) {
    if (CURRENT && p.id === CURRENT.id) continue;
    const shared = (p.patterns || []).filter((t) => kin.has(t)).length;
    for (const t of p[field] || []) {
      if (have.has(t)) continue;
      freq.set(t, (freq.get(t) || 0) + 1);
      akin.set(t, Math.max(akin.get(t) || 0, shared));
    }
  }
  return [...freq.keys()]
    .sort((a, b) => (akin.get(b) - akin.get(a)) || (freq.get(b) - freq.get(a)) || a.localeCompare(b, 'zh'))
    .map((t) => ({ t, n: freq.get(t), near: akin.get(t) > 0 }));
}

function renderChips() {
  for (const field of TAG_FIELDS) {
    const box = document.querySelector(`.chipfield[data-field="${field}"]`);
    const sug = suggestFor(field);
    box.innerHTML =
      TAGS[field].map((t, i) =>
        `<span class="ce-chip ${field}">${esc(t)}<button class="ce-x" data-i="${i}" title="删除">×</button></span>`
      ).join('') +
      `<input class="ce-input" data-field="${field}" placeholder="+ tag · ↓ 选已有" list="ce-sug-${field}"
         title="点开或按 ↓ 从全库已有的标签里选, 同类的排前面">` +
      `<datalist id="ce-sug-${field}">${sug.map((s) =>
        `<option value="${esc(s.t)}" label="${s.near ? '同类 · ' : ''}${s.n} 题在用">`).join('')}</datalist>`;
  }
}

function addTag(field, raw) {
  let added = false;
  for (const t of raw.split(/[,，]/).map((s) => s.trim()).filter(Boolean)) {
    if (!TAGS[field].includes(t)) { TAGS[field].push(t); added = true; }
  }
  if (added) { renderChips(); autoSaveMeta(); }
  document.querySelector(`.ce-input[data-field="${field}"]`).focus();
}

function removeTag(field, i) {
  TAGS[field].splice(i, 1);
  renderChips(); autoSaveMeta();
}

// 做过的题不能标 idea only: 会清掉熟练度, 还会退出复习队列
function syncIdeaOption() {
  $('#e-familiarity option[value="idea"]').disabled = $('#e-status').value !== 'todo';
}
function leaveIdea() {
  if ($('#e-familiarity').value === 'idea' && $('#e-status').value !== 'todo') $('#e-familiarity').value = '';
  syncIdeaOption();
}

async function autoSaveMeta() {
  const fam = $('#e-familiarity').value;
  await putMeta(CURRENT.id, {
    patterns: TAGS.patterns, techniques: TAGS.techniques,
    difficulty: $('#e-difficulty').value, status: fam === 'idea' ? 'idea' : $('#e-status').value,
    familiarity: fam === '' || fam === 'idea' ? null : +fam,
    paused: $('#e-paused').checked,        // 服务端幂等: 已经暂停的再发 true 不会重新计时
    pit: $('#e-pit').value,
  });
  $('#meta-msg').textContent = '已保存 ✓';
  setTimeout(() => { if ($('#meta-msg')) $('#meta-msg').textContent = ''; }, 1500);
  await reloadKeepOpen();
}

// reload the board data without disturbing the open detail modal
async function reloadKeepOpen() {
  PROBLEMS = await api('/api/problems');
  buildGrid();
  updateReviewBadge();
}

// ---- note: render-by-default, double-click to edit source ----
let EDITING = false;

function enterEdit() {
  EDITING = true;
  $('#note-preview').classList.add('hidden');
  $('#note-edit').classList.remove('hidden');
  $('#save-note').classList.remove('hidden');
  $('#note-mode').textContent = '编辑中 · Ctrl+S 保存';
  $('#note-edit').focus();
}

function exitEdit(save) {
  const changed = CURRENT && $('#note-edit').value !== CURRENT.note;
  if (save && changed) saveNote();
  EDITING = false;
  const v = $('#note-edit').value;
  $('#note-preview').innerHTML = v.trim() ? md(v) : '<p class="hint">（空笔记 — 双击这里开始写）</p>';
  $('#note-edit').classList.add('hidden');
  $('#save-note').classList.add('hidden');
  $('#note-preview').classList.remove('hidden');
  $('#note-mode').textContent = '';
}

async function saveNote() {
  const content = $('#note-edit').value;
  await postJSON(`/api/problems/${CURRENT.id}/note`, { content }, 'PUT');
  CURRENT.note = content;
  $('#note-msg').textContent = '已保存 ✓';
  setTimeout(() => ($('#note-msg').textContent = ''), 1500);
}

// ---- solutions: tab 列表 + 双击编辑 + 新建 (和 note 同一套交互) ----
let activeSol = 0, SOL_ITEMS = [], SOL_EDITING = false;

const EMPTY_SOL = { name: '', readonly: true, content: '(还没有解法 —— 点「+ 新解法」新建)' };
const NO_DESC = '<p class="hint">(没抓到题面 —— 离线时建的题? 删掉 problem.html 外的东西不用动, 重新建一次文件夹就会补上)</p>';

const editableSol = (it) => !!it && it.html === undefined && !it.readonly;
// 能不能在本机跑: PyTorch 解法总能跑(CPU 也行); Triton 要 CUDA; .cu 不在本地编译
const langOf = (it) => it.lang || (it.name.endsWith('.cu') ? 'cuda' : /^\s*(import triton|from triton)/m.test(it.content) ? 'triton' : 'torch');
const runnableSol = (it) => editableSol(it) && it.name.endsWith('.py')
  && (langOf(it) === 'torch' || (langOf(it) === 'triton' && !!(RUNTIME && RUNTIME.cuda)));
function runTarget() {
  if (runnableSol(SOL_ITEMS[activeSol])) return activeSol;
  return SOL_ITEMS.findIndex(runnableSol);
}

function buildSolTabs(d) {
  SOL_ITEMS = [
    ...(d.description ? [{ name: '📄 题目', html: renderSpec(d.description) }] : []),
    ...d.solutions.map((s) => ({ ...s })),
  ];
  SOL_EDITING = false;
  $('#sol-msg').textContent = '';
  $('#sol-out').classList.add('hidden');
  // 有写过的解法就先给看解法, 都是空壳就先看题面
  const firstWritten = SOL_ITEMS.findIndex((s) => s.written);
  renderSolTabs(firstWritten >= 0 ? firstWritten : 0);
}

function renderSolTabs(select) {
  const tabs = $('#sol-tabs');
  tabs.innerHTML =
    SOL_ITEMS.map((s, i) => `<span class="tab" data-i="${i}">${esc(s.name)}${
      s.lang && s.html === undefined ? `<i class="tab-lang ${esc(langOf(s))}${s.written === false ? ' stub' : ''}">${esc(langOf(s))}</i>` : ''}</span>`).join('') +
    `<span class="tab tab-new" title="新建一个解法文件: 名字带 triton 的用 Triton starter, .cu 用 CUDA starter">+ 新解法</span>`;
  tabs.querySelectorAll('.tab[data-i]').forEach((t) => t.addEventListener('click', () => selectSol(+t.dataset.i)));
  tabs.querySelector('.tab-new').addEventListener('click', newSolution);
  selectSol(select);
}

function selectSol(i) {
  exitSolEdit(true);                         // 切 tab 前先把改动落盘
  activeSol = i;
  $('#sol-tabs').querySelectorAll('.tab[data-i]').forEach((t) => t.classList.toggle('active', +t.dataset.i === i));
  showItem(SOL_ITEMS[i] || EMPTY_SOL);
}

function runHint(item) {
  if (!item || item.html !== undefined || item.readonly) return '';
  const lang = langOf(item);
  if (lang === 'cuda') return 'CUDA 解法本地不编译 —— 提交到 LeetGPU 上测';
  if (lang === 'triton' && !(RUNTIME && RUNTIME.cuda)) return '本机没有 NVIDIA GPU, Triton 跑不了 —— 提交到 LeetGPU 上测';
  return '';
}

function showItem(item) {
  const desc = $('#sol-desc'), code = $('#sol-code');
  $('#sol-edit-wrap').classList.add('hidden');
  const t = runTarget();
  $('#sol-run').classList.toggle('hidden', t < 0);
  $('#sol-mode').textContent = runHint(item);
  if (item.html !== undefined) {
    desc.innerHTML = item.html;
    desc.scrollTop = 0;
    desc.classList.remove('hidden');
    code.classList.add('hidden');
    return;
  }
  code.firstChild.innerHTML = item.name.endsWith('.py') ? highlightPython(item.content) : esc(item.content);
  code.scrollTop = 0;
  code.classList.remove('hidden');
  desc.classList.add('hidden');
}

function enterSolEdit() {
  const item = SOL_ITEMS[activeSol];
  if (!editableSol(item)) return;
  SOL_EDITING = true;
  $('#sol-edit').value = item.content;
  renderHl();
  $('#sol-code').classList.add('hidden');
  $('#sol-desc').classList.add('hidden');
  $('#sol-edit-wrap').classList.remove('hidden');
  $('#sol-save').classList.remove('hidden');
  $('#sol-mode').textContent = '编辑中 · 停手 1 秒自动保存';
  $('#sol-edit').focus();
}

function exitSolEdit(save) {
  if (!SOL_EDITING) return;
  const item = SOL_ITEMS[activeSol];
  const v = $('#sol-edit').value;
  if (save && editableSol(item) && v !== item.content) saveSol(v);
  SOL_EDITING = false;
  $('#sol-edit-wrap').classList.add('hidden');
  $('#sol-save').classList.add('hidden');
  if (item) showItem(item);
}

// 点开代码区会触发 blur -> 存盘(不 await); ▶ 运行 要等这次存完再跑, 所以把它记下来
let SOL_SAVE_P = Promise.resolve(true);
function saveSol(content, okMsg) {
  clearTimeout(SOL_AUTOSAVE_T);
  SOL_SAVE_P = doSaveSol(content, okMsg);
  return SOL_SAVE_P;
}

async function doSaveSol(content, okMsg = '已保存 ✓') {
  const item = SOL_ITEMS[activeSol];
  if (!editableSol(item)) return false;
  const isNew = !CURRENT.solutions.some((x) => x.name === item.name);
  item.content = content;
  item.lang = undefined;                     // 内容变了, 语言重新认(加了 import triton 之类)
  const r = await postJSON(`/api/problems/${CURRENT.id}/solutions/${encodeURIComponent(item.name)}`, { content }, 'PUT');
  if (!r.ok) { flashSol('文件名不合法 ✗'); return false; }
  if (isNew) CURRENT.solutions.push({ name: item.name, content });
  else CURRENT.solutions.find((x) => x.name === item.name).content = content;
  flashSol(okMsg);
  // 实现等级由解法文件认出来, 写了一个就可能多一级 —— 背后的看板跟着刷新(不打断编辑)
  api('/api/problems').then((rows) => {
    PROBLEMS = rows;
    buildGrid();
    const p = PROBLEMS.find((x) => CURRENT && x.id === CURRENT.id);
    if (p) { CURRENT.impls = p.impls; renderImpls(CURRENT); }
  });
  return true;
}

// ---- ▶ 运行: 存盘 -> server 用装了 torch 的 python 跑 run_sol.py <file> -> 输出贴在代码下面 ----
// 跑的是整个文件, 自测写在末尾的 if __name__ == "__main__": 里; DEVICE / check 由 run_sol.py 提供
let SOL_RUNNING = false;

async function runSol() {
  if (SOL_RUNNING) return;
  const t = runTarget();
  if (t < 0) return;
  if (t !== activeSol) selectSol(t);
  const item = SOL_ITEMS[activeSol];
  const onDisk = CURRENT.solutions.some((x) => x.name === item.name);
  const ok = SOL_EDITING && ($('#sol-edit').value !== item.content || !onDisk)
    ? await saveSol($('#sol-edit').value)
    : await SOL_SAVE_P;
  if (!ok && !CURRENT.solutions.some((x) => x.name === item.name)) return;

  const pid = CURRENT.id, btn = $('#sol-run');
  SOL_RUNNING = true;
  btn.disabled = true;
  btn.textContent = '运行中…';
  $('#sol-out').classList.remove('hidden');
  const status = $('#sol-out-status'), text = $('#sol-out-text');
  status.className = '';
  status.textContent = `python ${item.name} …`;
  text.innerHTML = '';
  let res;
  try {
    res = await postJSON(`/api/problems/${pid}/run`, { name: item.name });
  } catch (e) {
    res = { ok: false, error: `请求失败: ${e}` };
  } finally {
    SOL_RUNNING = false;
    btn.disabled = false;
    btn.textContent = '▶ 运行';
  }
  if (!CURRENT || CURRENT.id !== pid) return;   // 跑的时候换题了, 结果作废
  showRunResult(item.name, res);
}

function showRunResult(name, res) {
  const status = $('#sol-out-status'), text = $('#sol-out-text');
  if (!res.ok) {
    status.className = 'fail';
    status.textContent = `✗ ${res.error || '运行失败'}`;
    text.innerHTML = '';
    return;
  }
  const pass = !res.timeout && res.code === 0;
  status.className = pass ? 'pass' : 'fail';
  status.textContent = res.timeout
    ? `⏱ ${name} 超时，已被杀掉 (${(res.ms / 1000).toFixed(1)} s)`
    : `${pass ? '✓' : '✗'} ${name} · 退出码 ${res.code} · ${res.ms} ms · ${res.device} · torch ${res.torch}`;
  const out = esc(res.stdout) + (res.stderr ? `<span class="err">${esc(res.stderr)}</span>` : '');
  text.innerHTML = out || (pass
    ? '<span class="hint">(没有输出 —— 在文件末尾的 if __name__ == "__main__": 里照题面 Example 写几个 check(out, 期望))</span>'
    : '');
  text.scrollTop = text.scrollHeight;
}

function flashSol(msg) {
  $('#sol-msg').textContent = msg;
  setTimeout(() => ($('#sol-msg').textContent = ''), 1500);
}

// 新文件的初始内容: 名字带 triton 的给 Triton starter, .cu 给 CUDA starter, 其余给 PyTorch starter
function starterFor(name) {
  const s = (CURRENT && CURRENT.starters) || {};
  if (name.endsWith('.cu')) return s.cuda || '';
  if (/triton/i.test(name)) return s.triton || '';
  return s.pytorch || '';
}

// 「+ 新解法」: 在 tab 条上就地开个输入框问文件名。只在内存里建 tab, 第一次保存才落盘。
function newSolution() {
  const tabs = $('#sol-tabs'), btn = tabs.querySelector('.tab-new');
  if (tabs.querySelector('.sol-new-in')) return;
  btn.classList.add('hidden');
  const inp = document.createElement('input');
  inp.className = 'sol-new-in';
  inp.placeholder = 'sol_triton.py / sol2.py / sol.cu  (Enter 确认 / Esc 取消)';
  inp.spellcheck = false;
  tabs.appendChild(inp);
  inp.focus();

  let closed = false;
  const close = () => { if (closed) return; closed = true; inp.remove(); btn.classList.remove('hidden'); };
  inp.addEventListener('blur', close);
  inp.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    if (e.key !== 'Enter') return;
    e.preventDefault();
    let name = inp.value.trim();
    if (!name) { close(); return; }
    if (!/\.(py|cu)$/.test(name)) name += '.py';
    close();
    // 和 server 的 sol_path 对齐: 挡在前面, 免得建完 tab 才发现存不上
    if (/[\/\\]/.test(name) || /^\.(py|cu)$/.test(name)) { flashSol('文件名不合法 ✗'); return; }
    if (name === 'triton.py' || name === 'torch.py') { flashSol('别叫 triton.py / torch.py —— 会盖掉真正的包'); return; }
    const hit = SOL_ITEMS.findIndex((x) => x.name === name);
    if (hit >= 0) { selectSol(hit); flashSol('同名文件已存在，切过去了'); return; }
    SOL_ITEMS.push({ name, content: starterFor(name) });
    renderSolTabs(SOL_ITEMS.length - 1);
    enterSolEdit();
  });
}

// 代码 textarea 里的最小编辑器行为: Tab 插 4 个空格, Shift+Tab 去缩进, 回车保留缩进(行尾 ':' 再多缩 4)。
// 走 execCommand('insertText') 而不是直接改 value, 这样 Ctrl+Z 还能撤销。
function codeKeys(e) {
  const ta = e.target;
  if (e.key === 'Tab' && !e.ctrlKey && !e.altKey && !e.metaKey) {
    e.preventDefault();
    const { selectionStart: a, selectionEnd: b, value: v } = ta;
    if (!e.shiftKey && a === b) { document.execCommand('insertText', false, '    '); return; }
    const lineStart = v.lastIndexOf('\n', a - 1) + 1;
    const lineEnd = v.indexOf('\n', b > a && v[b - 1] === '\n' ? b - 1 : b);
    const end = lineEnd < 0 ? v.length : lineEnd;
    const out = v.slice(lineStart, end).split('\n')
      .map((l) => (e.shiftKey ? l.replace(/^ {1,4}/, '') : '    ' + l)).join('\n');
    ta.setSelectionRange(lineStart, end);
    document.execCommand('insertText', false, out);
    ta.setSelectionRange(lineStart, lineStart + out.length);
    return;
  }
  if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.isComposing) {
    const { selectionStart: a, value: v } = ta;
    const line = v.slice(v.lastIndexOf('\n', a - 1) + 1, a);
    let indent = line.match(/^[ \t]*/)[0];
    if (/[:{]\s*(#.*|\/\/.*)?$/.test(line)) indent += '    ';
    e.preventDefault();
    document.execCommand('insertText', false, '\n' + indent);
  }
}

// 自动保存: 停手 1 秒存一次。只在编辑态, 存的是当前 tab
let SOL_AUTOSAVE_T = null;
function scheduleSolAutosave() {
  clearTimeout(SOL_AUTOSAVE_T);
  const idx = activeSol;
  SOL_AUTOSAVE_T = setTimeout(() => {
    SOL_AUTOSAVE_T = null;
    if (!SOL_EDITING || activeSol !== idx) return;
    const item = SOL_ITEMS[idx], v = $('#sol-edit').value;
    if (editableSol(item) && v !== item.content) saveSol(v, '已自动保存 ✓');
  }, 1000);
}

// 编辑态高亮: 每次输入重画底下那层 <pre>, 滚动跟着 textarea 走。末尾补一个空格, 最后一行是空行时也有高度
function renderHl() {
  const ta = $('#sol-edit'), item = SOL_ITEMS[activeSol];
  $('#sol-hl').firstChild.innerHTML = (item && item.name.endsWith('.py') ? highlightPython(ta.value) : esc(ta.value)) + ' ';
  syncHl();
}
function syncHl() {
  const ta = $('#sol-edit'), hl = $('#sol-hl');
  hl.scrollTop = ta.scrollTop;
  hl.scrollLeft = ta.scrollLeft;
}

function closeDetail() { setSolving(false); $('#overlay').classList.add('hidden'); CURRENT = null; }

// ---- ⛶ 解题模式: 浮层铺满, 左题面右代码(直接进编辑), Esc 先退编辑再退解题 ----
let SOLVING = false;

function setSolving(on) {
  if (on === SOLVING) return;
  if (!on) exitSolEdit(true);
  SOLVING = on;
  $('#overlay').classList.toggle('solving', on);
  $('#d-solve').classList.toggle('on', on);
  $('#d-solve').textContent = on ? '退出解题' : '⛶ 解题';
  if (!on) return;
  $('#solve-desc').innerHTML = CURRENT.description ? renderSpec(CURRENT.description) : NO_DESC;
  $('#solve-desc').scrollTop = 0;
  // 右边切到第一个能编辑的解法直接进编辑; 一个都没有就开一个 sol.py(第一次保存才落盘)
  let t = SOL_ITEMS.findIndex(editableSol);
  if (t < 0) {
    SOL_ITEMS.push({ name: 'sol.py', content: starterFor('sol.py') });
    renderSolTabs(SOL_ITEMS.length - 1);
  } else {
    selectSol(t);
  }
  enterSolEdit();
  // 光标放到 solve 函数体里那个 pass 上(starter 留空的地方), 没有就放开头
  const ta = $('#sol-edit'), v = ta.value;
  const m = /def solve\([\s\S]*?\):\s*\n(\s*)pass/.exec(v);
  const pos = m ? m.index + m[0].length : 0;
  ta.setSelectionRange(m ? pos - 4 : 0, pos);
  const line = v.slice(0, pos).split('\n').length - 1;
  ta.scrollTop = Math.max(0, (line - 6) * (parseFloat(getComputedStyle(ta).lineHeight) || 20));
  syncHl();
}

// ---- 🧠 FSRS 复习 -----------------------------------------------------------
// 排队规则在 lib/queue.ts, 面板在 components/ReviewPanel.vue。这里只把行接上去。
const isCard = Q.isCard;
const rvEligible = Q.rvEligible;
const queuePool = () => Q.queuePool(PROBLEMS, 'problems');
const buildQueue = (mode = 'fsrs') => Q.orderQueue(queuePool(), mode, 'problems');
const reviewedToday = () => PROBLEMS.filter((p) => p.last_review === todayStr()).length;
const rvCapLeft = () => Math.max(0, REVIEW_CAP - reviewedToday());
const deckDue = () => queuePool().length;

function updateReviewBadge() {
  const n = deckDue();
  $('#review-n').textContent = n;
  $('#review-n').classList.toggle('hidden', !n);
  renderPaused();
  return n;
}

// 复习面板和看板之间只走这一个口子(见 ReviewPanel.vue 的 ReviewHost)。
// 全写成箭头函数: putMeta 这些在文件更下面才声明, 现在就取值会撞上 TDZ。
const RV = createApp(ReviewPanel, {
  host: {
    rows: () => PROBLEMS,
    queue: (mode) => buildQueue(mode).slice(0, rvCapLeft()),
    quiz: (d) => buildQuizFor(d, PROBLEMS),
    md: (src) => md(src),
    spec: (html) => renderSpec(html),
    refresh: () => { buildGrid(); return updateReviewBadge(); },
    badge: () => updateReviewBadge(),
    putMeta: (id, body) => putMeta(id, body),
    openStats: () => openStats(),
    reviewsChanged: () => { REVIEWS = null; },
  },
}).mount('#review-app');

// ---- 📈 复习进度: 到期预测 / 记忆强度 / 复习历史 / 掌握度时间轴 ---------------
// 每个数字都从 /api/problems 的 fsrs 列 + /api/reviews **现算**, 不落第二份统计。
let REVIEWS = null;                 // reviews.jsonl 的全部行; null = 还没拉过
let EDITS = null;                   // edits.jsonl 的全部行; null = 还没拉过
let ATTEMPTS = null;                // attempts.jsonl 的全部行; null = 还没拉过

const RATE_LABEL = { 1: '忘了', 2: '勉强', 3: '想起来了', 4: '很熟' };
const FORECAST_DAYS = 30;
const HISTORY_DAYS = 30;
const SBUCKETS = [[1, '<1天'], [3, '1-3天'], [7, '3-7天'], [14, '1-2周'],
                  [30, '2-4周'], [90, '1-3月'], [180, '3-6月'], [Infinity, '>6月']];
const sBucket = (d) => SBUCKETS.findIndex(([hi]) => d < hi);

// 柱状图。cols: [{label, tip, on, n, parts:[{cls,n}]}]; 高度按全图最大值归一, 堆叠从下往上。
function chartHTML(cols, h = 96) {
  const max = Math.max(1, ...cols.map((c) => c.parts.reduce((s, p) => s + p.n, 0)));
  const body = cols.map((c) => {
    const tot = c.parts.reduce((s, p) => s + p.n, 0);
    const bars = c.parts.filter((p) => p.n > 0)
      .map((p) => `<i class="${p.cls}" style="height:${(100 * p.n / max).toFixed(2)}%"></i>`).join('');
    return `<div class="col${c.on ? ' on' : ''}" title="${esc(c.tip)}">
        <div class="col-n">${esc(c.n !== undefined ? c.n : (tot || ''))}</div>
        <div class="col-bars">${bars}</div>
        <div class="col-x">${esc(c.label || '')}</div>
      </div>`;
  }).join('');
  return `<div class="chart" style="--ch:${h}px">${body}</div>`;
}

const stile = (v, label, sub) =>
  `<div class="stile"><b>${esc(v)}</b><span>${esc(label)}</span>${sub ? `<em>${esc(sub)}</em>` : ''}</div>`;
const sblock = (title, hint, body) => `<section class="sblock">
    <div class="sblock-head"><b>${esc(title)}</b>${hint ? `<span class="hint">${esc(hint)}</span>` : ''}</div>
    ${body}</section>`;
const slegend = (items) => `<div class="slegend">${items
  .map(([cls, label, n]) => `<span class="skey"><i class="${cls}"></i>${esc(label)}${
    n === undefined ? '' : ` <b>${n}</b>`}</span>`).join('')}</div>`;

// ---- 掌握度时间轴: 每天各档各有几道题 ----------------------------------------
// 最右边那一列直接来自 /api/problems(真相), 往左靠 edits.jsonl 的 from 值一步步倒推。
// 分母是**路线 ∪ 仓库**: 路线上还没建文件夹的题也占一格, 看的是「未做」那一层在被吃掉。
let TL_MODE = 'L';
const TL_ROWS = {
  L: FAM_LEVELS.map((f) => [famKey(f), famCls(f), f === null ? '未评' : FAM[f].short])
      .concat([[TL_GONE, 'fgone', '未做']]),
  S: [['3', 's3', 'S3 讲得清'], ['2', 's2', 'S2 写得对'], ['1', 's1', 'S1 思路清楚'],
      ['0', 'fnone', '还没到 S1'], [TL_GONE, 'fgone', '未做']],
};
const tlKey = (s) => (!s.exists ? TL_GONE
  : TL_MODE === 'L' ? famKey(s.fam) : String(depthOf({ familiarity: s.fam })));
const roadmapGroups = () => PLAN.filter((g) => !g.extra);
const buildTimeline = () => buildTimelineFor({
  planGroups: roadmapGroups().map((g) => ({ problems: groupIds(g).map((id) => [id]) })),
  problems: PROBLEMS, edits: EDITS, keyOf: tlKey,
});

function timelineHTML() {
  const tl = buildTimeline();
  if (!tl) {
    return sblock('掌握度时间轴', '还没有可用的历史',
      `<p class="empty-hint">dashboard/edits.jsonl 还是空的。<br>
       <span class="hint">改一次熟练度就会开始记。</span></p>`);
  }
  const rows = TL_ROWS[TL_MODE];
  const last = tl.days.length - 1;
  const cols = tl.days.map((day, k) => ({
    label: k === last ? '今天' : (k % 5 === 0 ? mmdd(day.date) : ''),
    on: k === last,
    n: '',
    tip: `${day.date}${k === last ? ' (今天)' : ''} · ` + rows.filter(([key]) => day.c[key])
      .map(([key, , label]) => `${label} ${day.c[key]}`).join(' · '),
    parts: rows.map(([key, cls]) => ({ cls, n: day.c[key] || 0 })),
  }));
  const cur = tl.days[last].c;
  return `<section class="sblock">
    <div class="sblock-head"><b>掌握度时间轴</b>
      <span class="hint">${esc(tl.days[0].date)} 起 · 每列一天 · 分母 ${tl.total} 题(路线 ∪ 仓库)</span>
      <span class="tl-mode" id="tl-mode">${['L', 'S']
        .map((m) => `<button class="tab${m === TL_MODE ? ' on' : ''}" data-mode="${m}">按 ${m}</button>`)
        .join('')}</span></div>
    ${chartHTML(cols, 120)}
    ${slegend(rows.map(([key, cls, label]) => [cls, label, cur[key] || 0]))}</section>`;
}

function renderStats() {
  const box = $('#stats-body');
  const today = todayStr();
  const cards = PROBLEMS.filter(isCard);
  const eligible = PROBLEMS.filter(rvEligible);
  const rvs = REVIEWS || [];
  if (!cards.length && !rvs.length) {
    box.innerHTML = `<p class="empty-hint">还没有任何复习记录。<br>
      <span class="hint">去 🧠 复习 评第一道题, 这里就有东西了 ——
      现在有 <b>${eligible.length}</b> 道题(status 是 solved / review)在等第一次入队。</span></p>`
      + timelineHTML();
    bindTimeline(box);
    return;
  }

  const byDay = new Map();                        // date -> [_, r1, r2, r3, r4]
  for (const e of rvs) {
    const a = byDay.get(e.date) || [0, 0, 0, 0, 0];
    if (a[e.rating] !== undefined) a[e.rating]++;
    byDay.set(e.date, a);
  }
  let streak = 0;
  for (let d = byDay.has(today) ? today : dAdd(today, -1); byDay.has(d); d = dAdd(d, -1)) streak++;

  const overdue = cards.filter((p) => p.due < today).length;
  const dueToday = cards.filter((p) => p.due === today).length;
  const fresh = eligible.filter((p) => !isCard(p)).length;
  const stabs = cards.map((p) => +p.stability || 0).filter((x) => x > 0).sort((a, b) => a - b);
  const median = stabs.length ? stabs[Math.floor(stabs.length / 2)] : 0;
  const mean = stabs.length ? stabs.reduce((a, b) => a + b, 0) / stabs.length : 0;
  // 留存率只算**老卡**: 新卡的第一次评分测的是"做过没有", 不是"记没记住"
  const real = rvs.filter((e) => e.state && e.state !== 'new');
  const recalled = real.filter((e) => e.rating >= 2).length;

  let h = `<div class="stiles">
    ${stile(buildQueue().length, '今天要复习', `到期 ${overdue + dueToday} · 新卡 ${fresh}`)}
    ${stile(`${cards.length}/${eligible.length}`, '已入队 / 可复习', fresh ? `还有 ${fresh} 道没进过队列` : '全部进过队列')}
    ${stile(fmtDays(median), '记忆强度中位数', `平均 ${fmtDays(mean)}`)}
    ${stile(real.length ? `${(100 * recalled / real.length).toFixed(0)}%` : '—', '留存率',
            real.length ? `${real.length} 次老卡回忆` : '还没有老卡复习过')}
    ${stile(rvs.length, '累计复习', `${byDay.size} 天 · 连续 ${streak} 天`)}
  </div>`;

  const dueBy = new Map();
  for (const p of cards) dueBy.set(p.due, (dueBy.get(p.due) || 0) + 1);
  let ahead = 0;
  const fc = [];
  for (let i = 0; i < FORECAST_DAYS; i++) {
    const d = dAdd(today, i);
    const n = dueBy.get(d) || 0;
    ahead += n;
    const parts = [{ cls: 'b-due', n }];
    if (i === 0 && overdue) parts.unshift({ cls: 'b-over', n: overdue });
    fc.push({
      label: i === 0 ? '今天' : (i % 5 === 0 ? mmdd(d) : ''),
      on: i === 0,
      tip: `${d}${i === 0 ? ' (今天)' : ''} · 到期 ${n} 道${i === 0 && overdue ? ` · 另有逾期 ${overdue} 道` : ''}`,
      parts,
    });
  }
  h += sblock('未来到期', `接下来 ${FORECAST_DAYS} 天共 ${ahead + overdue} 道 · 鼠标停在柱子上看当天`,
    chartHTML(fc) + slegend([['b-due', '到期', ahead]].concat(overdue ? [['b-over', '逾期', overdue]] : [])));

  const sc = SBUCKETS.map(() => 0);
  for (const p of cards) { const s = +p.stability || 0; if (s > 0) sc[sBucket(s)]++; }
  h += sblock('记忆强度分布', 'stability = 回忆概率掉到 90% 需要的天数, 越靠右这题记得越牢',
    chartHTML(SBUCKETS.map(([, label], i) => ({
      label, tip: `记忆强度 ${label}: ${sc[i]} 道`, parts: [{ cls: `b-s${i}`, n: sc[i] }],
    })), 84));

  const hist = [];
  for (let i = HISTORY_DAYS - 1; i >= 0; i--) {
    const d = dAdd(today, -i);
    const a = byDay.get(d) || [0, 0, 0, 0, 0];
    const tot = a[1] + a[2] + a[3] + a[4];
    hist.push({
      label: i === 0 ? '今天' : (i % 5 === 0 ? mmdd(d) : ''),
      on: i === 0,
      tip: `${d} · 共 ${tot} 次${tot ? ' · ' + [1, 2, 3, 4].filter((r) => a[r])
        .map((r) => `${RATE_LABEL[r]} ${a[r]}`).join(' / ') : ''}`,
      parts: [1, 2, 3, 4].map((r) => ({ cls: `b-r${r}`, n: a[r] })),
    });
  }
  const rc = { 1: 0, 2: 0, 3: 0, 4: 0 };
  for (const e of rvs) if (rc[e.rating] !== undefined) rc[e.rating]++;
  h += sblock('复习历史', `最近 ${HISTORY_DAYS} 天 · 按评分堆叠`,
    chartHTML(hist) + slegend([1, 2, 3, 4].map((r) => [`b-r${r}`, RATE_LABEL[r], rc[r]])));

  h += timelineHTML();
  box.innerHTML = h;
  bindTimeline(box);
}

const bindTimeline = (box) => box.querySelectorAll('#tl-mode .tab').forEach((el) =>
  el.addEventListener('click', () => { TL_MODE = el.dataset.mode; renderStats(); }));

async function openStats() {
  $('#stats-overlay').classList.remove('hidden');
  $('#stats-body').innerHTML = '<p class="empty-hint">读取中…</p>';
  await loadReviews();
  if (EDITS === null) {
    try { EDITS = (await api('/api/edits')).edits || []; } catch { EDITS = []; }
  }
  renderStats();
}

function closeStats() { $('#stats-overlay').classList.add('hidden'); }
const statsOpen = () => !$('#stats-overlay').classList.contains('hidden');

// ---- ⏸ 暂停: 暂停中的题一览, 就地恢复 / 按题号再加 ----------------------------
// 真相还是各题 meta.json 的 paused(见 server.set_paused), 这里只是个集中入口
let PAUSED_MSG_T = null;
function flashPaused(msg, ms = 2500) {
  clearTimeout(PAUSED_MSG_T);
  $('#paused-msg').textContent = msg;
  PAUSED_MSG_T = setTimeout(() => ($('#paused-msg').textContent = ''), ms);
}

function renderPaused() {
  const rows = PROBLEMS.filter((p) => p.paused)
    .sort((a, b) => a.paused.localeCompare(b.paused) || a.id - b.id);
  $('#paused-n').textContent = rows.length;
  $('#paused-n').classList.toggle('hidden', !rows.length);
  $('#paused-list').innerHTML = rows.length
    ? rows.map((p) => {
        const n = daysSince(p.paused);
        return `<div class="todo-item">
          <span class="dot ${p.difficulty || 'none'}" title="${p.difficulty || 'none'}"></span>
          <span class="todo-text openable" data-open="${p.id}" title="打开 #${p.id}">${p.id} ${esc(p.title)}</span>
          <span class="paused-since" title="自 ${esc(p.paused)} 起暂停">${n > 0 ? `${n} 天` : '今天'}</span>
          <button class="paused-resume" data-id="${p.id}" title="恢复复习: due 一起往后推 ${n} 天">恢复</button>
        </div>`;
      }).join('')
    : '<div class="todo-empty">没有暂停中的题。</div>';
  $('#paused-list').querySelectorAll('.paused-resume').forEach((el) =>
    el.addEventListener('click', () => setPaused(+el.dataset.id, false)));
  $('#paused-list').querySelectorAll('.todo-text.openable').forEach((el) =>
    el.addEventListener('click', () => { closePausedPop(); openDetail(+el.dataset.open); }));
}

async function setPaused(id, on) {
  let ok = false;
  try { ok = (await putMeta(id, { paused: on })).ok; } catch { ok = false; }
  if (!ok) return flashPaused('没存上(服务没起?)');
  PROBLEMS = await api('/api/problems');           // 恢复会改 due, 得重拉
  buildGrid();
  updateReviewBadge();
  flashPaused(on ? `#${id} 已暂停` : `#${id} 已恢复 ✓`);
}

function addPaused() {
  const raw = $('#paused-in').value.trim().replace(/^#/, '');
  if (!raw) return;
  const p = PROBLEMS.find((x) => x.id === +raw);
  if (!p) return flashPaused(`看板里没有 #${raw}`);
  if (p.paused) return flashPaused(`#${p.id} 已经在暂停了`);
  $('#paused-in').value = '';
  setPaused(p.id, true);
}

function closePausedPop() { $('#paused-pop').classList.add('hidden'); }
function togglePausedPop() {
  const pop = $('#paused-pop');
  if (!pop.classList.contains('hidden')) return closePausedPop();
  renderPaused();
  pop.classList.remove('hidden');
  $('#paused-in').focus();
}

// ---- 首页: 今天 / 每日 / 专题熟练度 + 题目(按路线分组) -------------------------
// 深度不另存: 由每题 meta.json 的 familiarity 算出来(lib/fam.ts 的 depthOf):
//   L0 讲得清 -> S3 · L1–L2.5 写得对 -> S2 · L3 思路清楚 -> S1 · L3.5 / L4 / 未评 / 没建文件夹 -> 还没到 S1
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// 题卡左边那个方块的颜色: 按熟练度的档(和专题熟练度那根条同一套色), 没建文件夹 = 不加类
const stCls = (rec) => (rec ? 'fm-' + (FM_BUCKETS.find(([, , f]) => f(famShown(rec))) || ['nr'])[0] : '');

// 折叠区的展开状态存本地 —— 评档都会整块重画, 不存就回到默认
function gridFolds() {
  try { return new Set(JSON.parse(localStorage.getItem('lgpu-grid-folds') || '[]')); } catch (e) { return new Set(); }
}
function foldOpen(k, def) {
  const s = gridFolds();
  return s.has(k) || (def && !s.has('!' + k));
}
const foldAttrs = (k, def = false) =>
  ` data-fold="${esc(k)}"${def ? ' data-def="1"' : ''}${foldOpen(k, def) ? ' open' : ''}`;
function saveFold(el) {
  const k = el.dataset.fold, def = !!el.dataset.def;
  if (el.open === foldOpen(k, def)) return;
  const s = gridFolds();
  s.delete(k); s.delete('!' + k);
  if (el.open !== def) s.add(el.open ? k : '!' + k);
  try { localStorage.setItem('lgpu-grid-folds', JSON.stringify([...s])); } catch (e) { /* private mode */ }
}

// 一张题卡。两个点击区: 左边方块翻熟练度(没建文件夹的整张卡都是「开始这道题」), 右边打开详情。
// 实现角标: 路线上的题按路线要求画 torch / triton, 写过的亮; 路线外的只画写过的。
function chipHTML(it, recs) {
  const rec = recs.get(it.id);
  const L = rec ? famShown(rec) : undefined;
  const d = depthOf(rec);
  const badge = rec === undefined ? '+' : famInfo(L).short;
  const tip = rec === undefined ? '还没建文件夹 — 点击建（去 LeetGPU 抓题面 + starter）'
    : L === null ? '还没评熟练度 — 点击标 L4'
    : L === 'idea' ? `${famInfo(L).label} — 点击标 L4` : `${famInfo(L).short} ${famInfo(L).label} — 点击往熟的方向走一档`;
  const have = (rec && rec.impls) || [];
  const tags = it.impl.length
    ? it.impl.map((r) => `<i class="impl ${implMet(r, have) ? 'on' : ''}">${r}</i>`).join('')
    : have.map((k) => `<i class="impl on">${IMPL_LABEL[k]}</i>`).join('');
  const title = `${it.title}${it.note ? ' — ' + it.note : ''}${it.optional ? ' (选做)' : ''}`;
  return `<button class="gr-chip${it.optional ? ' opt' : ''}" data-id="${it.id}" data-d="${d}" title="${esc(title)}">
      <span class="gr-st s${d} ${stCls(rec)}" title="${esc(it.title)} — ${esc(tip)}">${badge}</span>
      <span class="gr-id">${it.id}</span>
      <span class="gr-nm">${esc(it.title)}</span>
      ${tags ? `<span class="impls">${tags}</span>` : ''}
      <span class="dot ${it.difficulty || 'none'}"></span></button>`;
}

function buildGrid() {
  const recs = byId();
  const good = PROBLEMS.filter((p) => depthOf(p) >= 2).length;
  $('#count').textContent = `${PROBLEMS.length} 题 · 熟 ${good}`;
  $('#count').title = '熟 = L0–L2.5(写得对)';

  // --- 题目, 按路线的阶段 -> 组; 路线外的折在最底下 ---
  let g = '', gx = '', stage = null;
  PLAN.forEach((grp, gi) => {
    const fm = topicFam(grp, recs);
    const ip = implProgress(grp, (id) => (recs.get(id) || {}).impls);
    const add = `<div class="gr-grp" id="gr-g-${gi}">
      <div class="gr-grp-h"><h3>${esc(grp.name)}</h3>
        ${grp.desc ? `<span class="gr-sub">${esc(grp.desc)}</span>` : ''}
        <span class="gr-grp-c" title="熟 = L0–L2.5${ip.need ? ` · 实现 = 路线要求的 (题, 等级) 里写过几格` : ''}">
          ${ip.need ? `<span class="gr-impl-c">实现 <b>${ip.met}</b>/${ip.need}</span>` : ''}
          <span class="fm-bar fm-mini">${famBarHTML(fm)}</span><b>${fm.good}</b>/${fm.N}</span></div>
      <div class="gr-chips">${grp.items.map((it) => chipHTML(it, recs)).join('')}</div></div>`;
    if (grp.extra) { gx += add; return; }
    if (grp.stage !== stage) { stage = grp.stage; g += `<div class="gr-stage">${esc(stage)}</div>`; }
    g += add;
  });

  const fold = (k, label, body, def = false) =>
    `<details class="gr-more"${foldAttrs(k, def)}><summary>${label}</summary>${body}</details>`;
  $('#grid-view').innerHTML = `
    <section class="kpis" id="gr-kpi">${kpiHTML()}</section>
    <section class="gr-sec">
      <div class="gr-sec-h"><h2>每日</h2></div>
      <div class="dl-row">
        <div class="card" id="gr-heat"><p class="empty-hint">读取历史…</p></div>
        <div class="card" id="gr-bars"></div>
      </div>
      <div id="gr-today"></div>
    </section>
    <section class="gr-sec" id="gr-fam">${famSecHTML(recs)}</section>
    ${fold('problems', '题目 · 路线', g, true)}
    ${gx ? fold('extra', `路线外 · ${PLAN.filter((x) => x.extra).reduce((s, x) => s + x.items.length, 0)} 题`, gx) : ''}`;
  $('#grid-view').querySelectorAll('details[data-fold]').forEach((el) =>
    el.addEventListener('toggle', () => saveFold(el)));
  renderDaily();
}

// 改标签的**唯一**出口 —— 服务器每次都会往 edits.jsonl 追一行, 顺手把时间轴的缓存作废。
const postProblem = (query) => { EDITS = null; return postJSON('/api/problems', { query: String(query) }); };
const putMeta = (id, body) => {
  EDITS = null;
  return fetch(`/api/problems/${id}/meta`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
};

async function cycleL(id) {
  const rec = byId().get(id);
  if (!rec) return;
  const L = famShown(rec);
  // 评了档就不是 idea only 了; 没打过卡, 所以退回 todo 而不是 solved
  await putMeta(id, { familiarity: L_NEXT[famKey(L)], ...(L === 'idea' ? { status: 'todo' } : {}) });
  await reload();
}

// 全局轻提示
let FLASH_T = null;
function flash(msg, ms = 5000) {
  let el = $('#flash');
  if (!el) { el = document.createElement('div'); el.id = 'flash'; document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.add('on');
  clearTimeout(FLASH_T);
  FLASH_T = setTimeout(() => el.classList.remove('on'), ms);
}

// 没人接的报错一律亮出来: 一个 await 抛了, 页面就那么定在原地, 而复习的时候没人开着 console
const bang = (what, err) => {
  console.error(what, err);
  flash(`⚠ 前端出错(${what}): ${(err && err.message) || err} —— 刷新一下, 详情看 console`);
};
window.addEventListener('unhandledrejection', (e) => bang('异步', e.reason));
window.addEventListener('error', (e) => { if (e.error) bang('脚本', e.error); });

// 还没建文件夹的题, 点一下 = 开始这道题: 抓题面 + starter + 建目录。建中给个态, 失败留在原地并写明原因
async function startProblem(id, chip) {
  if (chip.classList.contains('busy')) return;
  chip.classList.add('busy');
  chip.classList.remove('failed');
  const badge = chip.querySelector('.gr-st');
  const old = badge.textContent;
  badge.textContent = '…';
  let r;
  try { r = await postProblem(id); } catch { r = null; }
  if (!r || !r.ok) {
    badge.textContent = old;
    chip.classList.remove('busy');
    chip.classList.add('failed');
    chip.title = (r && r.error) || '建不了(离线?) — 再点一下重试';
    return;
  }
  if (r.created && r.description === false) flash(`#${id} 文件夹建好了, 但题面没抓到(离线?)`);
  await reload();
  openDetail(id);
}

// ---- 做题打卡: 新题 / 复习重做 / 巩固 -------------------------------------------
// 读的是 attempts.jsonl(动作: 哪天做了哪道题、打卡当时是什么档), 效果一概不参与。
// 分档在服务端定死一处(server.py 的 attempt_state), 前端不重算。
const AT_META = {
  new:  { label: '新题',     cls: 'b-new',  tip: '以前没碰过 · 第一次做' },
  redo: { label: '复习重做', cls: 'b-redo', tip: '以前做过 · 打卡时 L3 / L3.5 / L4' },
  warm: { label: '巩固',     cls: 'b-warm', tip: '以前做过 · 打卡时已 L0–L2.5 或未评' },
};
const AT_ORDER = ['new', 'redo', 'warm'];

async function loadAttempts() {
  if (ATTEMPTS === null) {
    try { ATTEMPTS = (await api('/api/attempts')).attempts || []; } catch { ATTEMPTS = []; }
  }
  return ATTEMPTS;
}
const attemptToday = (id) => (ATTEMPTS || []).find((a) => a.id === id && a.date === todayStr());

async function loadReviews() {
  if (REVIEWS === null) {
    try { REVIEWS = (await api('/api/reviews')).reviews || []; } catch { REVIEWS = []; }
  }
  return REVIEWS;
}

// date -> { a: 做题数, r: 复习数, k: {new, redo, warm} }; 两份日志有一份没拉到就是 null
const ZERO_DAY = { a: 0, r: 0, k: { new: 0, redo: 0, warm: 0 } };
function activityByDay() {
  if (ATTEMPTS === null || REVIEWS === null) return null;
  const m = new Map();
  const get = (d) => m.get(d) || m.set(d, { a: 0, r: 0, k: { new: 0, redo: 0, warm: 0 } }).get(d);
  for (const a of ATTEMPTS) {
    const x = get(a.date);
    x.a++;
    if (x.k[a.kind] !== undefined) x.k[a.kind]++;
  }
  for (const r of REVIEWS) if (r.date) get(r.date).r++;
  return m;
}

// 连续天数: 做题或复习有一样就算这天没断。今天还没动的话从昨天往回数 —— 早上打开页面不该看到 0
function streakOf(act) {
  const on = (d) => { const x = act.get(d); return !!x && x.a + x.r > 0; };
  let d = todayStr();
  if (!on(d)) d = dAdd(d, -1);
  let cur = 0;
  while (on(d)) { cur++; d = dAdd(d, -1); }
  let best = 0, run = 0, prev = null;
  for (const x of [...act.keys()].filter(on).sort()) {
    run = prev && dAdd(prev, 1) === x ? run + 1 : 1;
    best = Math.max(best, run);
    prev = x;
  }
  return { cur, best: Math.max(best, cur), todayOn: on(todayStr()) };
}

// ---- 首屏 KPI: 今天做题 / 本周 / 连续 / 今日复习 ----------------------------------
function kpiHTML() {
  const today = todayStr();
  const act = activityByDay();
  const tile = (k, v, sub, cls = '', attrs = '') => `<div class="kpi${cls ? ' ' + cls : ''}"${attrs}>
      <span class="kpi-k">${k}</span><b class="kpi-v">${v}</b><span class="kpi-s">${sub}</span></div>`;
  let t1, t2, t3;
  if (!act) {
    t1 = tile('今天做题', '…', ''); t2 = tile('本周做题', '…', ''); t3 = tile('连续', '…', '');
  } else {
    const x = act.get(today) || ZERO_DAY;
    const parts = AT_ORDER.filter((k) => x.k[k]).map((k) => `${AT_META[k].label} ${x.k[k]}`);
    t1 = tile('今天做题', `${x.a}<small> 道</small>`, parts.join(' · ') || '详情页「＋ 做了一遍」打卡', x.a ? 'met' : '');
    const ws = weekStart(today);
    const days = [...Array(7)].map((_, i) => dAdd(ws, i));
    const per = days.map((d) => (act.get(d) || ZERO_DAY).a);
    const mx = Math.max(1, ...per);
    const bars = days.map((d, i) => `<i class="wk-b${d === today ? ' now' : ''}${d > today ? ' fut' : ''}"
        title="${esc(mmdd(d))} · 做题 ${per[i]} · 复习 ${(act.get(d) || ZERO_DAY).r}"><u style="height:${
        per[i] ? Math.max(12, Math.round((per[i] / mx) * 100)) : 0}%"></u><em>${'一二三四五六日'[i]}</em></i>`).join('');
    t2 = `<div class="kpi kpi-wk"><span class="kpi-k">本周做题</span>
      <div class="kpi-wk-row"><b class="kpi-v">${per.reduce((a, b) => a + b, 0)}<small> 道</small></b>
      <div class="wk-bars">${bars}</div></div></div>`;
    const s = streakOf(act);
    t3 = tile('连续', `${s.cur}<small> 天</small>`,
      `${s.todayOn ? '今天已动' : s.cur ? '今天还没动' : '从今天开始'} · 最长 ${s.best} 天`,
      s.todayOn ? 'met' : '', ' title="做题或复习有一样就算"');
  }
  const left = Math.min(deckDue(), rvCapLeft());
  const rated = reviewedToday();
  const t4 = tile('今日复习', left ? `${left}<small> 张</small>` : '✓',
    left ? `已评 ${rated} · 点这里开始 →` : `已评 ${rated} 张`,
    left ? 'go' : 'met', ` data-review="1" role="button" tabindex="0" title="每天上限 ${REVIEW_CAP} 张"`);
  return t1 + t2 + t3 + t4;
}

function renderKpi() {
  const box = $('#gr-kpi');
  if (box) box.innerHTML = kpiHTML();
}

// 热力图: 周一开头的列, 一列一周, 最右一列是本周
const HEAT_WEEKS = 20;
function heatHTML(act) {
  const today = todayStr();
  const start = dAdd(weekStart(today), -7 * (HEAT_WEEKS - 1));
  const lvl = (n) => (n === 0 ? 0 : n <= 2 ? 1 : n <= 5 ? 2 : n <= 10 ? 3 : 4);
  let cells = '', months = '', active = 0, A = 0, R = 0;
  for (let w = 0; w < HEAT_WEEKS; w++) {
    const d0 = dAdd(start, 7 * w);
    const first = [...Array(7)].map((_, i) => dAdd(d0, i)).find((d) => d.endsWith('-01'));
    months += `<span>${first ? `${+first.slice(5, 7)}月` : ''}</span>`;
    for (let i = 0; i < 7; i++) {
      const d = dAdd(d0, i);
      if (d > today) { cells += '<i class="hm-c fut"></i>'; continue; }
      const x = act.get(d) || ZERO_DAY;
      const n = x.a + x.r;
      if (n) active++;
      A += x.a; R += x.r;
      cells += `<i class="hm-c l${lvl(n)}${d === today ? ' now' : ''}" title="${esc(mmdd(d))} 周${'一二三四五六日'[i]} · 做题 ${x.a} · 复习 ${x.r}"></i>`;
    }
  }
  const key = [0, 1, 2, 3, 4].map((l) => `<i class="hm-c l${l}"></i>`).join('');
  return `<div class="card-h"><b>活跃</b><span class="hint">近 ${HEAT_WEEKS} 周 · ${active} 天 · 做题 ${A} · 复习 ${R}</span></div>
    <div class="hm" style="--w:${HEAT_WEEKS}">
      <div></div><div class="hm-months">${months}</div>
      <div class="hm-days"><span>一</span><span></span><span>三</span><span></span><span>五</span><span></span><span>日</span></div>
      <div class="hm-grid">${cells}</div>
    </div>
    <div class="hm-key">少 ${key} 多</div>`;
}

// 最近 28 天的做题柱, 按 kind 堆叠
const BAR_DAYS = 28;
function barsHTML(act) {
  const today = todayStr();
  const days = [...Array(BAR_DAYS)].map((_, i) => dAdd(today, i - BAR_DAYS + 1));
  const rows = days.map((d) => act.get(d) || ZERO_DAY);
  const mx = Math.max(3, ...rows.map((x) => x.a));
  const cols = days.map((d, i) => {
    const x = rows[i];
    const segs = AT_ORDER.filter((k) => x.k[k]).map((k) =>
      `<u class="${AT_META[k].cls}" style="height:${((x.k[k] / mx) * 100).toFixed(1)}%"></u>`).join('');
    const tip = [`${mmdd(d)}`, ...AT_ORDER.filter((k) => x.k[k]).map((k) => `${AT_META[k].label} ${x.k[k]}`), `复习 ${x.r}`].join(' · ');
    return `<div class="db-c${d === today ? ' now' : ''}" title="${esc(tip)}">
      <div class="db-bar">${segs}</div><em>${(BAR_DAYS - 1 - i) % 7 === 0 ? esc(mmdd(d)) : ''}</em></div>`;
  }).join('');
  const sum = rows.reduce((a, x) => a + x.a, 0);
  const legend = AT_ORDER.map((k) => `<span class="skey" title="${esc(AT_META[k].tip)}"><i class="${AT_META[k].cls}"></i>${AT_META[k].label}</span>`).join('');
  return `<div class="card-h"><b>做题</b><span class="hint">近 ${BAR_DAYS} 天 ${sum} 道 · 日均 ${(sum / BAR_DAYS).toFixed(1)}</span></div>
    <div class="db" style="--n:${BAR_DAYS}">${cols}</div>
    <div class="db-key">${legend}</div>`;
}

// ---- 专题熟练度: 路线上每组各档几道 ----------------------------------------------
// 分母 = 这组的题(同一题只算一次), 没建文件夹的算「没建」。「熟」= L0–L2.5。
const FM_BUCKETS = [
  ['l0', 'L0 讲得清', (L) => L === 0],
  ['l1', 'L1 · L1.5', (L) => L === 1 || L === 1.5],
  ['l2', 'L2 · L2.5', (L) => L === 2 || L === 2.5],
  ['l3', 'L3 · L3.5', (L) => L === 3 || L === 3.5],
  ['l4', 'L4', (L) => L === 4],
  ['idea', 'idea only', (L) => L === 'idea'],
  ['nr', '未评', (L) => L === null],
  ['gone', '没建', () => false],
];
function topicFam(grp, recs) {
  const ids = groupIds(grp);
  const c = Object.fromEntries(FM_BUCKETS.map(([k]) => [k, 0]));
  let sum = 0, rated = 0;
  for (const id of ids) {
    const rec = recs.get(id);
    if (!rec) { c.gone++; continue; }
    const L = famOf(rec);
    const b = FM_BUCKETS.find(([, , f]) => f(famShown(rec)));
    c[b ? b[0] : 'nr']++;
    if (L !== null) { sum += L; rated++; }
  }
  const N = ids.length;
  const good = c.l0 + c.l1 + c.l2;
  return { c, N, good, pct: N ? good / N : 0, avg: rated ? sum / rated : null };
}
const famBarHTML = (fm) => FM_BUCKETS.filter(([k]) => fm.c[k]).map(([k, label]) =>
  `<i class="fm-s ${k}" style="flex:${fm.c[k]}" title="${esc(label)} · ${fm.c[k]} 道"></i>`).join('');

function fmSort() {
  try { return localStorage.getItem('lgpu-fm-sort') === 'weak' ? 'weak' : 'plan'; } catch { return 'plan'; }
}
function famSecHTML(recs) {
  const rows = PLAN.map((grp, gi) => ({ grp, gi, fm: topicFam(grp, recs),
    ip: implProgress(grp, (id) => (recs.get(id) || {}).impls) })).filter((r) => !r.grp.extra);
  if (fmSort() === 'weak') rows.sort((a, b) => a.fm.pct - b.fm.pct || b.fm.N - a.fm.N);
  const row = ({ grp, gi, fm, ip }) => `<button class="fm-row" data-jump-g="${gi}"
      title="${esc(grp.stage)} · ${esc(grp.name)} · 熟 ${fm.good}/${fm.N}${fm.avg !== null ? ` · 平均 L${fm.avg.toFixed(1)}` : ''} · 实现 ${ip.met}/${ip.need} · 点击跳到这组的题">
      <span class="fm-nm">${esc(grp.name)}</span>
      <span class="fm-bar">${famBarHTML(fm)}</span>
      <span class="fm-n"><b>${fm.good}</b>/${fm.N}</span>
      <span class="fm-p fm-impl" title="路线要求的 (题, 等级) 里写过几格">${ip.met}/${ip.need}</span></button>`;
  const legend = FM_BUCKETS.map(([k, label]) => `<span class="skey"><i class="fm-s ${k}"></i>${esc(label)}</span>`).join('');
  const sort = fmSort();
  return `<div class="gr-sec-h fm-h"><h2 title="熟 = L0–L2.5 · 右边一列 = 路线要求的实现写过几格">专题熟练度</h2>
      <div class="groupby"><button class="gb-btn${sort === 'plan' ? ' on' : ''}" data-fm-sort="plan">按路线</button><button
        class="gb-btn${sort === 'weak' ? ' on' : ''}" data-fm-sort="weak">最生的在前</button></div></div>
    <div class="card fm-card"><div class="fm-list">${rows.map(row).join('')}</div>
    <div class="db-key fm-key">${legend}<span class="skey">右列 = 实现写过 / 路线要求</span></div></div>`;
}

// 今天打过卡的题。用 .gr-chip 的壳, 点一下开详情这件事就白捡了(#grid-view 那个委托监听)
function todayHTML() {
  const today = todayStr();
  const recs = byId();
  const done = (ATTEMPTS || []).filter((a) => a.date === today).sort((a, b) => (a.ts || 0) - (b.ts || 0));
  if (!done.length) return '';
  const chips = done.map((a) => {
    const rec = recs.get(a.id);
    const L = rec ? famShown(rec) : null;
    const famTxt = (a.fam === null || a.fam === undefined) ? '未评' : 'L' + a.fam;
    return `<button class="gr-chip td-chip ${esc(a.kind)}" data-id="${a.id}"
        title="${esc(AT_META[a.kind] ? AT_META[a.kind].label : a.kind)} · 打卡时 ${esc(famTxt)}">
        <span class="gr-st s${depthOf(rec)} ${stCls(rec)}">${esc(famInfo(L).short)}</span>
        <span class="gr-id">${a.id}</span>
        <span class="gr-nm">${esc(rec ? rec.title : titleOf(a.id))}</span></button>`;
  }).join('');
  return `<div class="td-done"><span class="td-done-k">今天打过卡</span>
      <div class="gr-chips td-chips">${chips}</div></div>`;
}

async function renderDaily() {
  if (!$('#gr-today')) return;
  await Promise.all([loadAttempts(), loadReviews()]);
  const act = activityByDay();
  const put = (sel, html) => { const el = $(sel); if (el) el.innerHTML = html; };
  put('#gr-today', todayHTML());
  if (act) { put('#gr-heat', heatHTML(act)); put('#gr-bars', barsHTML(act)); }
  renderKpi();
}

// 全量题目清单: 先用仓库快照画出来, /api/challenges(LeetGPU 线上清单, server 缓存一周)回来了再补新题
async function loadChallenges() {
  try {
    const r = await api('/api/challenges');
    if (r && Array.isArray(r.challenges) && r.challenges.length) {
      CHALLENGES = r.challenges;
      PLAN = buildPlan(roadmap, CHALLENGES);
      buildGrid();
    }
  } catch { /* 离线: 快照就够用 */ }
}

async function reload() {
  PROBLEMS = await api('/api/problems');
  buildGrid();
  updateReviewBadge();
}

// 笔记里的题号链接(#12 / LC 12) —— 详情浮层直接盖在当前浮层上
document.addEventListener('click', (e) => {
  const a = e.target.closest('a.pid');
  if (!a) return;
  e.preventDefault();
  openDetail(+a.dataset.pid);
});

// ---- wire global controls ----
on('#sync', 'click', async () => { await postJSON('/api/sync', {}); ATTEMPTS = null; REVIEWS = null; EDITS = null; reload(); });
// 首屏「今日复习」那格 = 开复习。先把焦点从格子上拿走: 不然面板里按空格揭晓时,
// 事件先冒泡到这格的 keydown, 等于又点了一次「开复习」, 队列被重开。
const startReview = (tile) => { tile.blur(); RV.start(); };
on('#grid-view', 'click', (e) => {
  const rv = e.target.closest('[data-review]');
  if (rv) return void startReview(rv);
  const srt = e.target.closest('[data-fm-sort]');
  if (srt) {
    try { localStorage.setItem('lgpu-fm-sort', srt.dataset.fmSort); } catch { /* private mode */ }
    return void buildGrid();
  }
  const jump = e.target.closest('[data-jump-g]');
  if (jump) {
    const el = document.getElementById(`gr-g-${jump.dataset.jumpG}`);
    if (!el) return;
    for (let d = el.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
    el.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'start' });
    el.classList.remove('flash-hl'); void el.offsetWidth; el.classList.add('flash-hl');
    return;
  }
  const chip = e.target.closest('.gr-chip');
  if (!chip) return;
  const id = +chip.dataset.id;
  if (!byId().get(id)) return void startProblem(id, chip);
  if (e.target.closest('.gr-st') && !chip.classList.contains('td-chip')) return void cycleL(id);
  openDetail(id);
});
on('#grid-view', 'keydown', (e) => {
  const rv = e.target.closest('[data-review]');
  if (rv && !RV.open && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); startReview(rv); }
});
on('#d-attempt', 'click', punchAttempt);
on('#close', 'click', closeDetail);
on('#save-note', 'click', () => { saveNote(); exitEdit(); });
on('#note-preview', 'dblclick', enterEdit);
on('#sol-code', 'dblclick', enterSolEdit);
on('#sol-save', 'click', () => exitSolEdit(true));
on('#sol-run', 'mousedown', (e) => e.preventDefault());   // 不抢焦点: 编辑中点 ▶ 运行 不退出编辑
on('#sol-run', 'click', runSol);
on('#sol-out-close', 'click', () => $('#sol-out').classList.add('hidden'));
on('#sol-edit', 'blur', () => {
  // 解题模式下点去左边看题面: 只存盘, 不退出编辑 —— 回来接着写
  if (SOLVING && SOL_EDITING) {
    const item = SOL_ITEMS[activeSol], v = $('#sol-edit').value;
    if (editableSol(item) && v !== item.content) saveSol(v);
    return;
  }
  exitSolEdit(true);
});
on('#sol-edit', 'keydown', codeKeys);
on('#sol-edit', 'input', () => { renderHl(); scheduleSolAutosave(); });
on('#sol-edit', 'scroll', syncHl);
on('#d-solve', 'click', () => setSolving(!SOLVING));
on('#note-edit', 'blur', () => exitEdit(true));
on('#e-difficulty', 'change', autoSaveMeta);
on('#e-status', 'change', () => { leaveIdea(); autoSaveMeta(); });
on('#e-familiarity', 'change', autoSaveMeta);
on('#e-paused', 'change', autoSaveMeta);
on('#e-pit', 'change', autoSaveMeta);

// chip editor: remove on ✕, add on Enter/comma, delete-last on Backspace
document.addEventListener('click', (e) => {
  const x = e.target.closest('.ce-x');
  if (x) removeTag(x.closest('.chipfield').dataset.field, +x.dataset.i);
});
document.addEventListener('keydown', (e) => {
  // 复习面板的快捷键归 Vue 那边管(RV.onKey), 这里只负责把事件转过去
  if (RV.open && RV.onKey(e)) { e.preventDefault(); e.stopPropagation(); return; }
  const inp = e.target.closest('.ce-input');
  if (!inp) return;
  const field = inp.dataset.field;
  if (e.key === 'Enter' || e.key === ',' || e.key === '，') {
    e.preventDefault();
    if (inp.value.trim()) addTag(field, inp.value); inp.value = '';
  } else if (e.key === 'Backspace' && !inp.value && TAGS[field].length) {
    removeTag(field, TAGS[field].length - 1);
  }
});
// 从 datalist 里点中一项就直接成 chip(insertReplacementText), 手打到和某个建议一样时不抢
document.addEventListener('input', (e) => {
  const inp = e.target.closest('.ce-input');
  if (!inp) return;
  if (e.inputType && e.inputType !== 'insertReplacementText') return;
  const v = inp.value.trim();
  const dl = document.getElementById(`ce-sug-${inp.dataset.field}`);
  if (!v || !dl || ![...dl.options].some((o) => o.value === v)) return;
  inp.value = '';
  addTag(inp.dataset.field, v);
});

on('#overlay', 'click', (e) => { if (e.target.id === 'overlay') closeDetail(); });
on('#open-paused', 'click', (e) => { e.stopPropagation(); togglePausedPop(); });
on('#paused-pop', 'click', (e) => e.stopPropagation());
on('#paused-in', 'keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); addPaused(); } });
document.addEventListener('click', closePausedPop);
on('#open-review', 'click', () => RV.start());
on('#open-stats', 'click', openStats);
on('#stats-close', 'click', closeStats);
on('#stats-overlay', 'click', (e) => { if (e.target.id === 'stats-overlay') closeStats(); });

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 's' && CURRENT) {
    e.preventDefault();
    if (SOL_EDITING) { saveSol($('#sol-edit').value); return; }
    saveNote();
    return;
  }
  // Ctrl+Enter = ▶ 运行 (详情面板开着、这题有能跑的解法时)
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && CURRENT && !EDITING && runTarget() >= 0) {
    e.preventDefault();
    runSol();
    return;
  }
  if (e.key === 'Escape') {
    if (!$('#paused-pop').classList.contains('hidden')) { closePausedPop(); return; }
    if (RV.open) { RV.onEsc(); return; }
    if (statsOpen()) { closeStats(); return; }
    if (CURRENT) {
      if (SOL_EDITING) { exitSolEdit(true); return; }
      if (SOLVING) { setSolving(false); return; }
      EDITING ? exitEdit(true) : closeDetail();
    }
  }
});

reload();
loadChallenges();
