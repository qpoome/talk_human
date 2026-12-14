import { dailyCount, peacePair, peaceScore, popcorn, recordConfirmed, scoreLabel } from '../core/peace';
import { locale, roast, t, type Locale } from '../core/i18n';
import { getScenarios, getStyles, rewrite } from '../core/relay';
import type { EngineConfig } from '../types';
import { escapeHtml as esc } from './render';
import { exportComparison } from './exportCard';

const paths = {
  book: 'M12 6C9 4 6 3 2 5v14c4-2 7-1 10 1 3-2 6-3 10-1V5c-4-2-7-1-10 1v14',
  globe: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM2 12h20M12 2q-9 10 0 20 9-10 0-20Z',
  trophy: 'M7 3h10v6a5 5 0 0 1-10 0ZM7 5H3v2q0 5 5 5m9-7h4v2q0 5-5 5m-4 2v6m-4 1h8',
  popcorn: 'M5 10h14l-2 11H7ZM6 10Q1 5 7 5q1-4 5-2 5-2 6 3 5 1 1 4M10 10l1 11m3-11-1 11',
  swap: 'M4 8h16l-4-4M20 16H4l4 4',
  reload: 'M3 4v6h6M3 10a9 9 0 1 1 2 8',
  send: 'M21 3 3 10l8 3 3 8 7-18Zm0 0L11 13',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  tune: 'M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0m8 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  bubble: 'M21 11c0 5-4 8-9 8H9l-5 2 1-5a8 8 0 0 1-2-5c0-5 4-8 9-8s9 3 9 8ZM8 11h.1M12 11h.1M16 11h.1',
};
export function icon(name: keyof typeof paths): string {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}

export const logo = `<svg viewBox="0 0 44 44" aria-hidden="true">
  <path d="M22 6v9" stroke="#73ebbf" stroke-width="3"/><circle cx="22" cy="5" r="3" fill="#73ebbf"/>
  <path d="M5 21Q5 12 15 12H29Q39 12 39 21V27Q39 36 29 36H19L11 41V35Q5 34 5 27Z" fill="#73ebbf"/>
  <rect x="10" y="18" width="24" height="12" rx="6" fill="#112a29"/>
  <path d="M17 23v2m10-2v2" stroke="#73ebbf" stroke-width="3" stroke-linecap="round"/>
</svg>`;

function avatar(side: number) {
  return `<svg viewBox="0 0 52 52" class="pet" aria-hidden="true">
    <circle cx="26" cy="26" r="26" fill="${side ? '#d2cafa' : '#ffe5b5'}"/>
    <g stroke="#392f32" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">
      <path d="M9 29 10 11Q11 7 22 17Q26 16 30 17Q41 7 42 11L43 29Q46 43 26 43T9 29Z" fill="${side ? '#c77b4b' : '#ffb34e'}"/>
      ${side ? '<path fill="#fff6e3" stroke="none" d="M10 31Q15 40 22 31Q26 26 30 31Q38 40 42 31Q42 42 26 42T10 31"/><path d="m16 23 3-1m14 0 3 1" stroke="#ffeed3" stroke-width="3"/>' :
        '<path d="M21 18v4m5-5v6m5-5v4" stroke="#b46b31" stroke-width="2.6"/><path d="m13 32-7-1m7 4-6 2m32-5 7-1m-7 4 6 2"/>'}
      <path stroke-width="3.5" d="M18 28v1m16-1v1"/><path d="M25 31h2l-1 1Z"/><path d="M21 34q2 3 5-1 3 4 5 1" fill="none"/>
    </g>
  </svg>`;
}

interface Line { side: number; raw: string; neutral: string }

export interface RelaySnapshot {
  lines?: Line[];
  scenario: string;
  visible: number;
  active: number;
  commentary?: 'roast' | 'popcorn';
  drafts: {raw: string; preview: string; editing: boolean; style: string; unread: boolean}[];
}

export function mountRelay(root: HTMLElement, config: EngineConfig, saved?: RelaySnapshot) {
  const names = [t('nameA'), t('nameB')];
  const scenarios = getScenarios();
  const styles = getStyles();
  let history: Line[] = [];
  const defaultIndex = Math.max(0, scenarios.findIndex(item => item.id === 'dinner'));
  root.innerHTML = `
    <div class="relay-heading">
      <div><h2>${t('relay')}</h2><p>${t('intro')}</p></div>
      <div class="scene-actions">
        <select aria-label="${t('scenario')}" id="scenario">
          ${scenarios.map((scene, i) => `<option value="${i}">${esc(scene.title)}</option>`).join('')}
          <option value="-1">${t('blank')}</option>
        </select>
        <button type="button" id="room-reset" title="${t('restart')}">${icon('reload')}${t('again')}</button>
      </div>
    </div>
    <div class="peace-strip">
      <details id="peace-details">
        <summary title="${t('peaceLabel')}">
          <span class="peace-title">${icon('globe')}${t('peaceTitle')}</span>
          <span class="score-display"><span id="score-context"></span>
          <strong id="peace-value"></strong><span class="meter" aria-hidden="true"><i></i></span>
          <span id="peace-mood"></span></span>
          <span class="daily">${icon('trophy')}${t('peaceDaily')} <b id="daily-count"></b></span>
        </summary>
        <div class="score-info">${t('peaceInfo')} ${t('dailyInfo')}</div>
      </details>
      <button type="button" id="popcorn" aria-expanded="false" aria-controls="commentary">${icon('popcorn')}${t('popcorn')}</button>
    </div>
    <div class="role-switch">${names.map((name, i) => `<button data-role-index="${i}">${avatar(i)}${name}<i></i></button>`).join('')}</div>
    <div class="room">
    ${names.map((name, i) => `
      <section class="side" aria-label="${t('view', {name})}">
        <header>${avatar(i)}<strong>${name}</strong><small>${t('side', {side: i ? 'B' : 'A'})}</small>
          <select aria-label="${t('styleFor', {name})}">${Object.entries(styles).map(([id, s]) => `<option value="${id}">${esc(t('styleName', {name: s.name}))}</option>`).join('')}</select>
        </header>
        <div class="transcript" role="log" aria-live="polite"></div>
        <form>
          <div class="preview" hidden>
            <label>${t('editFor', {name: names[1-i]})}<textarea aria-label="${t('previewFor', {name})}" maxlength="1800" rows="3" required></textarea></label>
            <div><button type="button" data-back>${t('cancel')}</button><button class="primary">${icon('send')}${t('send')}</button></div>
          </div>
          <div class="draft">
            <textarea aria-label="${t('rawFor', {name})}" rows="2" maxlength="1500" placeholder="${t('say', {name})}" required></textarea>
            <div><button type="button" data-sample>${t('sample')}</button>
              <button class="primary">${icon('swap')}${t('preview')}</button></div>
          </div>
          <p class="feedback" role="status"></p>
        </form>
      </section>`).join('')}
    </div>
    <div class="room-note"><span id="room-engine"></span><div class="room-tools"><button id="roast" aria-expanded="false" aria-controls="commentary">${icon('bubble')}${t('roast')}</button><button id="compare">${icon('download')}${t('export')}</button></div></div>
    <aside id="commentary" hidden>
      <div>
        <select aria-label="${t('voice')}">
          <option value="zh-TW">${t('taiwan')}</option><option value="en-US">${t('america')}</option>
        </select>
        <small>${t('aside')}</small>
      </div>
      <p aria-live="polite"></p>
    </aside>`;

  const scene = root.querySelector<HTMLSelectElement>('#scenario')!;
  const sides = [...root.querySelectorAll<HTMLElement>('.side')];
  const tabs = [...root.querySelectorAll<HTMLButtonElement>('[data-role-index]')];
  const compare = root.querySelector<HTMLButtonElement>('#compare')!;
  const roastButton = root.querySelector<HTMLButtonElement>('#roast')!;
  const audience = root.querySelector<HTMLButtonElement>('#popcorn')!;
  const aside = root.querySelector<HTMLElement>('#commentary')!;
  const voice = aside.querySelector('select')!;
  voice.value = locale;
  let commentary: RelaySnapshot['commentary'];
  function updateAside() {
    aside.hidden = !commentary;
    audience.setAttribute('aria-expanded', String(commentary === 'popcorn'));
    roastButton.setAttribute('aria-expanded', String(commentary === 'roast'));
    const output = aside.querySelector('p')!;
    output.lang = voice.value;
    output.textContent = '';
    if (!commentary) return;
    const last = history.at(-1);
    const lang = voice.value as Locale;
    if (commentary === 'popcorn') {
      root.querySelector('.peace-strip')!.after(aside);
      aside.querySelector('small')!.textContent = t('popcornNote');
      let other: Line | undefined;
      for (let i = history.length - 2; i >= 0; i--) {
        if (history[i].side !== last?.side) { other = history[i]; break; }
      }
      output.textContent = popcorn(other?.raw ?? '', last?.raw ?? '', lang);
    } else {
      root.querySelector('.room-note')!.after(aside);
      aside.querySelector('small')!.textContent = t('aside');
      output.textContent = last ? roast(last.raw, lang) : '';
    }
  }
  function toggle(kind: 'roast' | 'popcorn') {
    commentary = commentary === kind ? undefined : kind;
    updateAside();
    if (!aside.hidden) aside.scrollIntoView({block: 'nearest'});
  }
  voice.onchange = updateAside;
  roastButton.onclick = () => toggle('roast');
  audience.onclick = () => toggle('popcorn');

  let active = 0;
  function refreshScore() {
    const side = sides[active];
    const raw = side.querySelector<HTMLTextAreaElement>('.draft textarea')!.value.trim();
    const preview = side.querySelector<HTMLTextAreaElement>('.preview textarea')!;
    const editing = !preview.disabled;
    const pairs = raw ? [] : history.slice(-2).map(line => peacePair(line.raw, line.neutral));
    let before: number | null = null;
    let after: number | null = null;
    if (raw) {
      before = peaceScore(raw);
      after = editing ? peaceScore(preview.value) : before;
    } else if (pairs.length && pairs.every(p => p !== null)) {
      before = Math.round(pairs.reduce((sum, p) => sum + p!.before, 0) / pairs.length);
      after = Math.round(pairs.reduce((sum, p) => sum + p!.after, 0) / pairs.length);
    }
    const empty = (!history.length && !raw) || (editing && !preview.value.trim());
    const valid = before !== null && after !== null;
    const strip = root.querySelector<HTMLElement>('.peace-strip')!;
    strip.querySelector('#score-context')!.textContent = raw ? t(editing ? 'peacePreview' : 'peaceLive') : t('peaceLast');
    strip.querySelector('#peace-value')!.textContent = !valid ? '—' :
      raw && !editing ? String(before) : `${before} → ${after}`;
    strip.querySelector('#peace-mood')!.textContent = after === null || before === null
      ? t(empty ? 'peaceEmpty' : 'peaceSpace') : scoreLabel(after);
    strip.querySelector('#daily-count')!.textContent = t('peaceCount', { count: dailyCount() });
    const meter = strip.querySelector<HTMLElement>('.meter i')!;
    meter.style.width = valid ? after + '%' : '0';
    meter.style.background = after === null || after >= 80 ? 'var(--mint)' : after >= 50 ? '#ffcd79' : '#ffa490';
  }
  root.querySelector('#peace-details')!.addEventListener('toggle', refreshScore);

  let revision = 0;
  let edited = false;
  let visible = 0;
  function role(index: number) {
    visible = index;
    active = index;
    refreshScore();
    sides.forEach((side, i) => {
      side.classList.toggle('current', index === i);
      tabs[i].setAttribute('aria-pressed', String(index === i));
    });
    tabs[index].classList.remove('unread');
    const log = sides[index].querySelector('.transcript')!;
    log.scrollTop = log.scrollHeight;
  }
  function render() {
    roastButton.disabled = compare.disabled = history.length === 0;
    if (!history.length) commentary = undefined;
    refreshScore();
    updateAside();
    sides.forEach((side, i) => {
      const feed = side.querySelector('.transcript')!;
      feed.innerHTML = history.map(line => {
        const own = i === line.side;
        return `<article class="${own ? 'own' : 'incoming'}">
          <small>${own ? t('myWords') : t('theirWords')}</small>
          <div>${esc(own ? line.raw : line.neutral)}</div>
        </article>`;
      }).join('') || `<p class="quiet">${t('emptyChat')}</p>`;
      feed.scrollTop = feed.scrollHeight;
    });
  }
  function reset() {
    revision++;
    edited = false;
    const current = scenarios[Number(scene.value)];
    history = current ? current.lines.map((line, i) => ({...line, side: i % 2})) : [];
    sides.forEach((side, i) => {
      tabs[i].classList.remove('unread');
      side.querySelector('form')!.reset();
      side.querySelector('select')!.value = 'neutral';
      side.querySelector<HTMLElement>('.draft')!.hidden = false;
      side.querySelector<HTMLElement>('.preview')!.hidden = true;
      side.querySelector('.feedback')!.textContent = '';
      side.querySelectorAll('textarea,button,select').forEach(el => el.removeAttribute('disabled'));
      side.querySelector<HTMLTextAreaElement>('.preview textarea')!.disabled = true;
    });
    render();
    role(0);
  }
  function confirmReset() {
    const drafts = sides.some(s => s.querySelector<HTMLTextAreaElement>('.draft textarea')!.value);
    return (!edited && !drafts) || confirm(t('resetConfirm'));
  }
  const selected = saved?.scenario;
  const match = scenarios.findIndex(item => item.id === selected);
  scene.value = String(selected === '' ? -1 : match < 0 ? defaultIndex : match);
  let previous = scene.value;
  scene.onchange = () => {
    if (!confirmReset()) { scene.value = previous; return; }
    previous = scene.value;
    reset();
  };
  root.querySelector<HTMLButtonElement>('#room-reset')!.onclick = () => { if (confirmReset()) reset(); };
  compare.onclick = () => {
    const last = history.at(-1);
    if (last && confirm(t('downloadConfirm'))) {
      exportComparison(last.raw, last.neutral);
    }
  };
  sides.forEach((side, i) => {
    tabs[i].onclick = () => role(i);
    const form = side.querySelector('form')!;
    const style = side.querySelector('select')!;
    const draft = form.querySelector<HTMLElement>('.draft')!;
    const input = draft.querySelector('textarea')!;
    const preview = form.querySelector<HTMLElement>('.preview')!;
    const result = preview.querySelector('textarea')!;
    const feedback = form.querySelector('.feedback')!;
    const sample = form.querySelector<HTMLButtonElement>('[data-sample]')!;
    function observe() { active = i; refreshScore(); }
    form.addEventListener('input', observe);
    form.addEventListener('focusin', observe);
    let sampleIndex = i;
    sample.onclick = () => {
      if (input.value.trim() && !confirm(t('replaceConfirm'))) return;
      const lines = scenarios.flatMap(s => s.lines);
      input.value = lines[sampleIndex % lines.length].raw;
      sampleIndex += 2;
      input.focus();
      observe();
    };
    function composing(value: boolean) {
      preview.hidden = value;
      draft.hidden = !value;
      input.disabled = !value;
      result.disabled = value;
      style.disabled = !value;
      feedback.textContent = '';
      (value ? input : result).focus();
      observe();
    }
    form.querySelector<HTMLButtonElement>('[data-back]')!.onclick = () => composing(true);
    form.onsubmit = async e => {
      e.preventDefault();
      const raw = input.value.trim();
      if (!preview.hidden) {
        if (!result.value.trim()) return;
        edited = true;
        const neutral = result.value.trim();
        const earned = recordConfirmed(raw, neutral);
        history.push({side: i, raw, neutral});
        input.value = result.value = '';
        composing(true);
        render();
        if (visible === i) tabs[1-i].classList.add('unread');
        feedback.textContent = t('sentTo', {name: names[1-i]}) + (earned ? '  ·  ' + t('peaceEarned') : '');
        return;
      }
      if (!raw || input.disabled) return;
      const start = revision;
      const button = draft.querySelector<HTMLButtonElement>('.primary')!;
      input.disabled = style.disabled = button.disabled = sample.disabled = true;
      feedback.textContent = t('rewriting');
      try {
        const text = await rewrite({...config}, raw, style.value);
        if (revision !== start) return;
        result.value = text;
        composing(false);
        if (raw === text) feedback.textContent = t('unchanged');
      } catch {
        if (revision !== start) return;
        composing(true);
        feedback.textContent = t('rewriteFailed');
      } finally {
        if (revision === start) button.disabled = sample.disabled = false;
      }
    };
  });
  reset();
  if (saved) {
    if (saved.lines) {
      edited = true;
      history = saved.lines;
      render();
    }
    saved.drafts.forEach(({raw, preview, editing, style, unread}, i) => {
      const side = sides[i];
      const input = side.querySelector<HTMLTextAreaElement>('.draft textarea')!;
      const result = side.querySelector<HTMLTextAreaElement>('.preview textarea')!;
      input.value = raw;
      result.value = preview;
      side.querySelector('select')!.value = style;
      side.querySelector<HTMLElement>('.draft')!.hidden = input.disabled = side.querySelector('select')!.disabled = editing;
      side.querySelector<HTMLElement>('.preview')!.hidden = result.disabled = !editing;
      tabs[i].classList.toggle('unread', unread);
    });
    role(saved.visible);
    active = saved.active;
    commentary = saved.commentary;
    updateAside();
    refreshScore();
  }
  function snapshot(): RelaySnapshot {
    return {
      lines: edited ? history : undefined, visible, active, commentary, scenario: scenarios[Number(scene.value)]?.id ?? '',
      drafts: sides.map((side, i) => ({
        raw: side.querySelector<HTMLTextAreaElement>('.draft textarea')!.value,
        preview: side.querySelector<HTMLTextAreaElement>('.preview textarea')!.value,
        editing: !side.querySelector<HTMLElement>('.preview')!.hidden,
        style: side.querySelector('select')!.value, unread: tabs[i].classList.contains('unread'),
      })),
    };
  }
  function updateProvider() {
    root.querySelector('#room-engine')!.textContent = config.provider === 'demo'
      ? t('offlineHint')
      : config.provider === 'webllm' ? t('onDevice') : t('cloudHint', {provider: config.provider});
  }
  return { snapshot, updateProvider, refreshScore, lastLine: () => history.at(-1)?.raw ?? '', busy: () => !!root.querySelector('.draft .primary:disabled') };
}
