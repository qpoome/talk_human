import { t } from '../core/i18n';
import { decode, examples, type Lens } from '../core/peace';
import { escapeHtml as esc } from './render';

export interface DecoderState {
  mode: Lens;
  drafts: Partial<Record<Lens, string>>;
}

export function mountDecoders(root: HTMLElement, lastLine: () => string, state: DecoderState) {
  root.innerHTML = `
    <div class="relay-heading">
      <div><h2>${t('lensTitle')}</h2><p>${t('lensIntro')}</p></div>
      <div class="decoder-switch" role="group" aria-label="${t('lensNav')}">
        <button data-lens="office">${t('office')}</button>
        <button data-lens="culture">${t('culture')}</button>
      </div>
    </div>
    <div class="decoder-body">
      <section class="decoder-input">
        <header><label for="phrase">${t('source')}</label>
          <button type="button" id="use-last">${t('lensPaste')}</button>
        </header>
        <textarea id="phrase" maxlength="1800" rows="3" placeholder="${t('lensPlaceholder')}"></textarea>
        <div class="decoder-controls"><span>${t('lensLocal')}</span><button id="clear-phrase">${t('lensClear')}</button></div>
        <h3>${t('lensExamples')}</h3>
        <div id="phrase-examples"></div>
      </section>
      <section class="decoder-output" aria-live="polite"></section>
    </div>`;

  const input = root.querySelector('textarea')!;
  const result = root.querySelector<HTMLElement>('.decoder-output')!;
  const sampleList = root.querySelector<HTMLElement>('#phrase-examples')!;
  const useLast = root.querySelector<HTMLButtonElement>('#use-last')!;
  const modes = root.querySelectorAll<HTMLButtonElement>('[data-lens]');
  function render() {
    const blocks = decode(state.mode, input.value.trim());
    result.innerHTML = blocks.map(({title, body}, i) => `
      <div class="reading"><h3><span>0${i + 1}</span>${esc(title)}</h3><p>${esc(body)}</p></div>`
    ).join('') || `<p class="quiet">${t('lensEmpty')}</p>`;
    if (blocks.length > 1 && state.mode === 'culture') {
      const note = document.createElement('small');
      note.textContent = t('lensDisclaimer');
      result.append(note);
    }
    sampleList.querySelectorAll('button').forEach(button =>
      button.setAttribute('aria-pressed', String(button.textContent === input.value)));
  }
  function change(text: string) {
    state.drafts[state.mode] = input.value = text;
    render();
  }
  function select(mode: Lens) {
    state.mode = mode;
    modes.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.lens === mode)));
    const samples = examples(mode);
    sampleList.replaceChildren(...samples.map(text => {
      const button = document.createElement('button');
      button.textContent = text;
      button.onclick = () => change(text);
      return button;
    }));
    input.value = state.drafts[mode] ?? samples[0];
    render();
  }
  function refresh() { useLast.disabled = !lastLine(); }
  input.oninput = () => {
    state.drafts[state.mode] = input.value;
    render();
  };
  useLast.onclick = () => change(lastLine());
  root.querySelector<HTMLButtonElement>('#clear-phrase')!.onclick = () => { change(''); input.focus(); };
  modes.forEach(btn => btn.onclick = () => select(btn.dataset.lens as Lens));
  select(state.mode);
  refresh();
  return { refresh };
}
