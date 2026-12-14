import { offlineRewrite } from '../web-local/src/core/relay';

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    for (const id of ['panel', 'overlay']) {
      const title = chrome.i18n.getMessage(id);
      chrome.contextMenus.create({id, title, contexts: ['selection'], documentUrlPatterns: ['http://*/*', 'https://*/*']});
    }
  });
  chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true});
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const text = info.selectionText?.trim();
  if (!text || tab?.id == null) return;
  if (info.menuItemId === 'panel') {
    const key = 'selection-' + tab.windowId;
    // Open on the actual user gesture. The panel consumes the temporary handoff.
    const opened = chrome.sidePanel.open({windowId: tab.windowId});
    await chrome.storage.session.set({[key]: {text: text.length <= 1500 ? text : '', time: Date.now()}});
    try {
      await opened;
    } catch {
      await chrome.storage.session.remove(key);
    }
  } else if (info.menuItemId === 'overlay') {
    let output = chrome.i18n.getMessage('size');
    if (text.length <= 1500) {
      try { output = offlineRewrite(text, 'neutral'); }
      catch { output = chrome.i18n.getMessage('blank'); }
    }
    await chrome.scripting.executeScript({
      target: {tabId: tab.id},
      args: [output, chrome.i18n.getMessage('close'), chrome.i18n.getMessage('heading')],
      func: (value, label, heading) => {
        const host = document.createElement('div');
        const shadow = host.attachShadow({mode:'closed'});
        const card = document.createElement('section');
        card.style.cssText = 'position:fixed;bottom:18px;right:18px;z-index:2147483647;box-sizing:border-box;padding:20px;max-width:min(400px,90vw);max-height:50vh;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;border-radius:16px;background:#191f26;color:#fff;font:16px/1.6 system-ui;box-shadow:0 8px 40px #0004';
        const close = document.createElement('button');
        close.textContent = label;
        close.style.cssText = 'float:right;margin-left:12px;color:#78e6c1;background:none;border:0;cursor:pointer';
        close.onclick = () => host.remove();
        card.append(close, heading + '\n', value);
        shadow.append(card);
        document.documentElement.append(host);
        setTimeout(() => host.remove(), 30000);
      },
    });
  }
});
