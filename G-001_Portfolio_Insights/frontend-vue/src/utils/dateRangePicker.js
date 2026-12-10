// Date-range picker, ported from AI-Borne web (public/js/lib/date-range-picker.js).
// Replaces the native calendar popup with a vertically scrolling month list:
//   1. While scrolling / hovering, the panel's top-left shows the year / month under the pointer
//      (falls back to the top visible month when the pointer is outside the list).
//   2. Picking one end auto-opens the other end, limited to the valid side of the picked date
//      (start picked → end ≥ start; end picked → start ≤ end); after the second pick the panel closes.
// The inputs stay native date inputs (typing still works, .value / .min / .max unchanged). Picks are
// held until the session ends, then `input` fires on each changed input and `change` fires once on
// the last changed one — every page's change handler reads both values, so one change = one reload.
// Call enhanceDateRange(el) once the field is mounted.

const pad = n => String(n).padStart(2, '0');
const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const monthKey = (y, m) => y * 12 + m;             // m: 0-11
const keyOf = s => monthKey(+s.slice(0, 4), +s.slice(5, 7) - 1);
const MIN_KEY = monthKey(2000, 0), MAX_KEY = monthKey(2100, 11);
const CHUNK = 12;                                   // months rendered per extension

let panel, ymEl, roleEl, body;
let cur = null;      // { from, to, active: 'from'|'to', step: 1|2, orig: {from,to}, lo, hi }
let range = null;    // rendered month keys [first, last]
let pointer = null;  // last pointer position over the list

function build() {
  panel = document.createElement('div');
  panel.className = 'drp';
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  panel.innerHTML = `
    <div class="drp-head">
      <span class="drp-ym" aria-live="polite"></span>
      <span class="drp-role"></span>
      <button type="button" class="drp-today" title="滚动到本月">今天</button>
    </div>
    <div class="drp-week">${'一二三四五六日'.split('').map((w, i) => `<span${i > 4 ? ' class="we"' : ''}>${w}</span>`).join('')}</div>
    <div class="drp-body"></div>`;
  document.body.appendChild(panel);
  ymEl = panel.querySelector('.drp-ym');
  roleEl = panel.querySelector('.drp-role');
  body = panel.querySelector('.drp-body');

  panel.addEventListener('mousedown', e => e.preventDefault()); // keep focus on the input
  panel.querySelector('.drp-today').addEventListener('click', () => scrollToMonth(keyOf(ymd(new Date())), true));
  body.addEventListener('click', e => {
    const b = e.target.closest('.drp-day');
    if (b && !b.disabled) pick(b.dataset.date);
  });
  body.addEventListener('mousemove', e => { pointer = { x: e.clientX, y: e.clientY }; updateLabel(); });
  body.addEventListener('mouseover', e => { const b = e.target.closest('.drp-day'); paintRange(b && !b.disabled ? b.dataset.date : null); });
  body.addEventListener('mouseleave', () => { pointer = null; updateLabel(); paintRange(null); });
  body.addEventListener('scroll', () => { extendIfNeeded(); updateLabel(); }, { passive: true });

  document.addEventListener('mousedown', e => {
    if (!cur || panel.contains(e.target) || e.target === cur.from || e.target === cur.to) return;
    close();
  }, true);
  document.addEventListener('keydown', e => { if (cur && e.key === 'Escape') { e.preventDefault(); close(); } });
  window.addEventListener('resize', () => cur && place());
  window.addEventListener('scroll', e => { if (cur && !panel.contains(e.target)) place(); }, true);
}

// ---- rendering --------------------------------------------------------------------------------
function monthHtml(k) {
  const y = Math.floor(k / 12), m = k % 12;
  const lead = (new Date(y, m, 1).getDay() + 6) % 7; // Monday-first
  const days = new Date(y, m + 1, 0).getDate();
  const today = ymd(new Date());
  let cells = '<span class="drp-blank"></span>'.repeat(lead);
  for (let d = 1; d <= days; d++) {
    const s = `${y}-${pad(m + 1)}-${pad(d)}`;
    const wd = (lead + d - 1) % 7;
    cells += `<button type="button" class="drp-day${wd > 4 ? ' we' : ''}${s === today ? ' is-today' : ''}" data-date="${s}">${d}</button>`;
  }
  return `<section class="drp-month" data-ym="${k}"><div class="drp-mlabel">${m === 0 ? `${y}年 ` : ''}${m + 1}月</div><div class="drp-grid">${cells}</div></section>`;
}

function render(centerKey) {
  const [minK, maxK] = monthBounds();
  const first = Math.max(minK, centerKey - CHUNK), last = Math.min(maxK, centerKey + CHUNK);
  let html = '';
  for (let k = first; k <= last; k++) html += monthHtml(k);
  body.innerHTML = html;
  range = [first, last];
}

function extendIfNeeded() {
  const [minK, maxK] = monthBounds();
  if (body.scrollTop < 240 && range[0] > minK) {
    const first = Math.max(minK, range[0] - CHUNK);
    let html = '';
    for (let k = first; k < range[0]; k++) html += monthHtml(k);
    const before = body.scrollHeight;
    body.insertAdjacentHTML('afterbegin', html);
    body.scrollTop += body.scrollHeight - before;
    range[0] = first;
    refreshDays();
  }
  if (body.scrollHeight - body.scrollTop - body.clientHeight < 240 && range[1] < maxK) {
    const last = Math.min(maxK, range[1] + CHUNK);
    let html = '';
    for (let k = range[1] + 1; k <= last; k++) html += monthHtml(k);
    body.insertAdjacentHTML('beforeend', html);
    range[1] = last;
    refreshDays();
  }
}

const getRangeInputs = field => field.querySelectorAll('input[type=date], input[data-date-input]');
const getMin = el => el.getAttribute('min') || el.min || '';
const getMax = el => el.getAttribute('max') || el.max || '';

// Months the list may show: the inputs' own min / max (e.g. max = today), else 2000-01 .. 2100-12
function monthBounds() {
  const mins = [getMin(cur.from), getMin(cur.to)].filter(v => DATE_RE.test(v)).map(keyOf);
  const maxs = [getMax(cur.from), getMax(cur.to)].filter(v => DATE_RE.test(v)).map(keyOf);
  return [mins.length ? Math.max(MIN_KEY, Math.min(...mins)) : MIN_KEY, maxs.length ? Math.min(MAX_KEY, Math.max(...maxs)) : MAX_KEY];
}

function scrollToMonth(k, smooth) {
  const [minK, maxK] = monthBounds();
  k = Math.min(maxK, Math.max(minK, k));
  if (!range || k < range[0] || k > range[1]) { render(k); refreshDays(); }
  const sec = body.querySelector(`.drp-month[data-ym="${k}"]`);
  if (sec) body.scrollTo({ top: sec.offsetTop - body.offsetTop, behavior: smooth ? 'smooth' : 'auto' });
  updateLabel();
}

// Top-left label: month under the pointer, else the first month visible at the top of the list
function updateLabel() {
  let sec = null;
  if (pointer) sec = document.elementFromPoint(pointer.x, pointer.y)?.closest('.drp-month');
  if (!sec) {
    const top = body.getBoundingClientRect().top + 1;
    sec = [...body.children].find(s => s.getBoundingClientRect().bottom > top);
  }
  if (!sec) return;
  const k = +sec.dataset.ym;
  const text = `${Math.floor(k / 12)}年${k % 12 + 1}月`;
  if (ymEl.textContent !== text) ymEl.textContent = text;
}

// Disabled days + selection state for every rendered day
function refreshDays() {
  const { lo, hi } = cur;
  for (const b of body.querySelectorAll('.drp-day')) {
    const d = b.dataset.date;
    b.disabled = (lo && d < lo) || (hi && d > hi);
  }
  paintRange(null);
}

function paintRange(hover) {
  if (!cur) return;
  let a = cur.from.value, z = cur.to.value;
  let preview = false;
  if (hover) {
    if (cur.active === 'to' && a && hover >= a) { z = hover; preview = true; }
    else if (cur.active === 'from' && z && hover <= z) { a = hover; preview = true; }
  }
  for (const b of body.querySelectorAll('.drp-day')) {
    const d = b.dataset.date;
    b.classList.toggle('is-start', d === a);
    b.classList.toggle('is-end', d === z);
    b.classList.toggle('in-range', !!(a && z && d > a && d < z));
    b.classList.toggle('is-preview', preview && !!(a && z && d >= a && d <= z));
  }
}

// ---- positioning ------------------------------------------------------------------------------
function place() {
  const r = cur[cur.active].getBoundingClientRect();
  const w = panel.offsetWidth, h = panel.offsetHeight, m = 8;
  let left = Math.min(r.left, innerWidth - w - m);
  let top = r.bottom + 6;
  if (top + h > innerHeight - m && r.top - h - 6 > m) top = r.top - h - 6;
  panel.style.left = `${Math.max(m, left)}px`;
  panel.style.top = `${Math.max(m, Math.min(top, innerHeight - h - m))}px`;
}

// ---- session ----------------------------------------------------------------------------------
function open(input) {
  const field = input.closest('.date-range');
  const [from, to] = getRangeInputs(field);
  if (cur && cur.from === from) { setActive(input === from ? 'from' : 'to'); return; }
  if (cur) close();
  cur = { from, to, active: input === from ? 'from' : 'to', step: 1, orig: { from: from.value, to: to.value }, lo: '', hi: '' };
  panel.hidden = false;
  range = null;
  setActive(cur.active);
}

// Point the panel at one end; `step` 2 = chained pick, limited to the far side of the other end
function setActive(which) {
  cur.active = which;
  const self = cur[which], other = cur[which === 'from' ? 'to' : 'from'];
  const chained = cur.step === 2 && DATE_RE.test(other.value);
  cur.lo = [getMin(self), which === 'to' && chained ? other.value : ''].filter(Boolean).sort().pop() || '';
  cur.hi = [getMax(self), which === 'from' && chained ? other.value : ''].filter(Boolean).sort()[0] || '';
  cur.from.classList.toggle('drp-active', which === 'from');
  cur.to.classList.toggle('drp-active', which === 'to');
  roleEl.textContent = which === 'from'
    ? (chained ? `开始 ≤ ${other.value}` : '选择开始日期')
    : (chained ? `结束 ≥ ${other.value}` : '选择结束日期');
  const target = DATE_RE.test(self.value) ? self.value : (chained ? other.value : ymd(new Date()));
  if (!range) render(keyOf(target));
  refreshDays();
  place();
  scrollToMonth(keyOf(target), false);
}

function pick(date) {
  const which = cur.active, otherKey = which === 'from' ? 'to' : 'from';
  cur[which].value = date;
  // Keep the range ordered: a start after the end (or an end before the start) drags the other end along
  const other = cur[otherKey];
  if (other.value && (which === 'from' ? other.value < date : other.value > date)) other.value = date;
  if (cur.step === 1) {
    cur.step = 2;
    setActive(otherKey);
  } else {
    close();
  }
}

function close() {
  if (!cur) return;
  const { from, to, orig } = cur;
  from.classList.remove('drp-active');
  to.classList.remove('drp-active');
  panel.hidden = true;
  cur = null;
  pointer = null;
  const changed = [from, to].filter(el => el.value !== orig[el === from ? 'from' : 'to']);
  for (const el of changed) el.dispatchEvent(new Event('input', { bubbles: true }));
  if (changed.length) changed[changed.length - 1].dispatchEvent(new Event('change', { bubbles: true }));
}

// ---- wiring -----------------------------------------------------------------------------------
export function enhanceDateRange(field) {
  if (!panel) build();
  const inputs = getRangeInputs(field);
  if (inputs.length !== 2 || field.dataset.drp) return;
  field.dataset.drp = '1';
  for (const input of inputs) {
    input.addEventListener('click', e => {
      if (input.type === 'date') e.preventDefault();
      open(input);
    });
    input.addEventListener('keydown', e => {
      if ((e.altKey && e.key === 'ArrowDown') || e.key === 'F4') { e.preventDefault(); open(input); }
      else if (e.key === 'Enter' && cur && (e.target === cur.from || e.target === cur.to)) close();
    });
  }
}
