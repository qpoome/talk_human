import { scenarios, styles, rewrite } from '../core/relay';
import type { EngineConfig } from '../types';
import { escapeHtml as esc } from './render';
import { exportComparison } from './exportCard';

const names = ['小橘', '阿柴'];
const paths = {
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

export function mountRelay(root: HTMLElement, config: EngineConfig) {
  let history: Line[] = [];
  const defaultIndex = Math.max(0, scenarios.findIndex(item => item.title === '晚餐吃什麼'));
  root.innerHTML = `
    <div class="relay-heading">
      <div><h2>和平傳聲筒</h2><p>同機雙人試玩。預覽後，對方只收到確認稿。</p></div>
      <div class="scene-actions">
        <select aria-label="試玩情境" id="scenario">
          ${scenarios.map((scene, i) => `<option value="${i}">${esc(scene.title)}</option>`).join('')}
          <option value="-1">空白對話</option>
        </select>
        <button type="button" id="room-reset" title="重新開始">${icon('reload')}重來</button>
      </div>
    </div>
    <div class="role-switch">${names.map((name, i) => `<button data-role-index="${i}">${avatar(i)}${name}<i></i></button>`).join('')}</div>
    <div class="room">
    ${names.map((name, i) => `
      <section class="side" aria-label="${name}的視角">
        <header>${avatar(i)}<strong>${name}</strong><small>${i ? 'B' : 'A'} 方視角</small>
          <select aria-label="${name}的改寫風格">${Object.entries(styles).map(([id, s]) => `<option value="${id}">${esc(s.name)}模式</option>`).join('')}</select>
        </header>
        <div class="transcript" role="log" aria-live="polite"></div>
        <form>
          <div class="preview" hidden>
            <label>傳給${names[1-i]}的版本 · 可編輯<textarea aria-label="${name}的預覽" maxlength="1800" rows="3" required></textarea></label>
            <div><button type="button" data-back>取消</button><button class="primary">${icon('send')}確認送出</button></div>
          </div>
          <div class="draft">
            <textarea aria-label="${name}的原話" rows="2" maxlength="1500" placeholder="以${name}的身分說點什麼…" required></textarea>
            <div><button type="button" data-sample>試一句</button>
              <button class="primary">${icon('swap')}預覽改寫</button></div>
          </div>
          <p class="feedback" role="status"></p>
        </form>
      </section>`).join('')}
    </div>
    <div class="room-note"><span id="room-engine"></span><button id="compare">${icon('download')}匯出上一句對照圖</button></div>`;

  const scene = root.querySelector<HTMLSelectElement>('#scenario')!;
  const sides = [...root.querySelectorAll<HTMLElement>('.side')];
  const tabs = [...root.querySelectorAll<HTMLButtonElement>('[data-role-index]')];
  const compare = root.querySelector<HTMLButtonElement>('#compare')!;
  let revision = 0;
  let edited = false;
  let visible = 0;
  function role(index: number) {
    visible = index;
    sides.forEach((side, i) => {
      side.classList.toggle('current', index === i);
      tabs[i].setAttribute('aria-pressed', String(index === i));
    });
    tabs[index].classList.remove('unread');
    const log = sides[index].querySelector('.transcript')!;
    log.scrollTop = log.scrollHeight;
  }
  function render() {
    compare.disabled = history.length === 0;
    sides.forEach((side, i) => {
      const feed = side.querySelector('.transcript')!;
      feed.innerHTML = history.map(line => {
        const own = i === line.side;
        return `<article class="${own ? 'own' : 'incoming'}">
          <small>${own ? '我的原話' : '收到的版本'}</small>
          <div>${esc(own ? line.raw : line.neutral)}</div>
        </article>`;
      }).join('') || '<p class="quiet">這裡會顯示你說的話和對方傳來的版本。</p>';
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
    return (!edited && !drafts) || confirm('要清除這次試玩的對話和草稿嗎？');
  }
  scene.value = String(defaultIndex);
  let previous = scene.value;
  scene.onchange = () => {
    if (!confirmReset()) { scene.value = previous; return; }
    previous = scene.value;
    reset();
  };
  root.querySelector<HTMLButtonElement>('#room-reset')!.onclick = () => { if (confirmReset()) reset(); };
  compare.onclick = () => {
    const last = history.at(-1);
    if (last && confirm('對照圖會包含最後一句原話和改寫，確定下載到本機嗎？')) {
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
    let sampleIndex = i;
    sample.onclick = () => {
      if (input.value.trim() && !confirm('要用範例取代目前的草稿嗎？')) return;
      const lines = scenarios.flatMap(s => s.lines);
      input.value = lines[sampleIndex % lines.length].raw;
      sampleIndex += 2;
      input.focus();
    };
    function composing(value: boolean) {
      preview.hidden = value;
      draft.hidden = !value;
      input.disabled = !value;
      result.disabled = value;
      style.disabled = !value;
      feedback.textContent = '';
      (value ? input : result).focus();
    }
    form.querySelector<HTMLButtonElement>('[data-back]')!.onclick = () => composing(true);
    form.onsubmit = async e => {
      e.preventDefault();
      const raw = input.value.trim();
      if (!preview.hidden) {
        if (!result.value.trim()) return;
        edited = true;
        history.push({side: i, raw, neutral: result.value.trim()});
        input.value = result.value = '';
        composing(true);
        render();
        if (visible === i) tabs[1-i].classList.add('unread');
        feedback.textContent = '已送到' + names[1-i] + '的試玩視窗。';
        return;
      }
      if (!raw || input.disabled) return;
      const start = revision;
      const button = draft.querySelector<HTMLButtonElement>('.primary')!;
      input.disabled = style.disabled = button.disabled = sample.disabled = true;
      feedback.textContent = '正在改寫…';
      try {
        const text = await rewrite({...config}, raw, style.value);
        if (revision !== start) return;
        result.value = text;
        composing(false);
        if (raw === text) feedback.textContent = '沒有改動，請確認語氣或手動修改。';
      } catch {
        if (revision !== start) return;
        composing(true);
        feedback.textContent = '改寫失敗，請確認訊息或引擎設定。尚未送出。';
      } finally {
        if (revision === start) button.disabled = sample.disabled = false;
      }
    };
  });
  reset();
  return () => {
    root.querySelector('#room-engine')!.textContent = config.provider === 'demo'
      ? '離線試玩 · 範例與文字規則，重新整理即清空'
      : config.provider === 'webllm' ? 'WebLLM · 本機改寫' : '改寫時，原話將送至 ' + config.provider;
  };
}
