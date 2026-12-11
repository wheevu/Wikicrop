import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '../../..');

function makeElement(tagName) {
  const el = {
    tagName: tagName.toUpperCase(),
    className: '',
    id: '',
    value: '',
    style: {},
    attributes: {},
    children: [],
    parentNode: null,
    _text: '',
    listeners: {},
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return Object.hasOwn(this.attributes, k) ? this.attributes[k] : null; },
    removeAttribute(k) { delete this.attributes[k]; },
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    appendChild(child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    replaceWith(other) {
      if (!this.parentNode) return;
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) {
        other.parentNode = this.parentNode;
        this.parentNode.children[idx] = other;
      }
      this.parentNode = null;
    },
    querySelector(sel) {
      if (sel.startsWith('.')) {
        const cls = sel.slice(1);
        for (const ch of this.children) {
          if ((ch.className || '').split(/\s+/).includes(cls)) return ch;
          const nested = ch.querySelector(sel);
          if (nested) return nested;
        }
      }
      return null;
    },
    get textContent() {
      if (this.children.length === 0) return this._text;
      return this._text + this.children.map((c) => c.textContent).join('');
    },
    set textContent(v) {
      this._text = String(v);
      this.children = [];
    },
  };
  return el;
}

test('WikiChatbot preserves legacy plain textContent contract and supports GraphRAG citations without innerHTML', async () => {
  const src = fs.readFileSync(path.join(repoRoot, 'extensions/WikiChatbot/modules/ext.chatbot.js'), 'utf8');
  assert.equal(src.includes('innerHTML'), false);

  const messages = makeElement('div');
  messages.id = 'chat-messages';
  const input = makeElement('input');
  input.id = 'chat-input';
  const sendBtn = makeElement('button');
  sendBtn.id = 'send-btn';
  const toggler = makeElement('button');
  toggler.id = 'chatbot-toggler';
  const closeBtn = makeElement('span');
  closeBtn.id = 'close-chat';
  const container = makeElement('div');
  container.id = 'chatbot-container';

  const byId = {
    'chat-messages': messages,
    'chat-input': input,
    'send-btn': sendBtn,
    'chatbot-toggler': toggler,
    'close-chat': closeBtn,
    'chatbot-container': container,
  };

  let fetchCalls = [];
  let nextResponse = { answer: '<script>xss</script>' };
  let nextOk = true;

  const sandbox = {
    document: {
      getElementById: (id) => byId[id] || null,
      createElement: (tag) => makeElement(tag),
      createTextNode: (t) => ({ textContent: String(t), children: [] }),
    },
    window: {},
    mw: {
      config: {
        get: (k) => (k === 'WikiChatbotApiUrl' ? '/w/rest.php/wikikg/v1/ask' : undefined),
      },
    },
    $: (cb) => cb(),
    AbortController,
    setTimeout,
    clearTimeout,
    fetch: async (url, opts) => {
      fetchCalls.push({ url, body: JSON.parse(opts.body) });
      return {
        ok: nextOk,
        json: async () => {
          if (nextResponse === null) throw new Error('invalid json');
          return nextResponse;
        },
      };
    },
  };

  vm.runInNewContext(src, sandbox);

  // 1. Plain {answer} response keeps textContent literal and plain {query} body
  input.value = 'test <img onerror=alert(1)>';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  assert.deepEqual(fetchCalls[0], {
    url: '/w/rest.php/wikikg/v1/ask',
    body: { query: 'test <img onerror=alert(1)>' },
  });
  assert.equal(messages.children.at(-1).textContent, '<script>xss</script>');

  // 2. Full GraphRAG response renders status badge + clickable safe link citations
  nextResponse = {
    status: 'answered',
    answer: 'OM5451 có thời gian sinh trưởng 95-100 ngày.',
    citations: [
      {
        claim_id: 'a'.repeat(64),
        page_title: 'Lúa_OM5451',
        revision_id: 630,
        span: '95-100 ngày',
        url: 'http://127.0.0.1:8080/w/index.php?title=L%C3%BAa_OM5451&oldid=630',
      },
    ],
    release: { release_id: 'b'.repeat(64), stale: false },
  };
  input.value = 'Thời gian sinh trưởng OM5451?';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  const botMsg = messages.children.at(-1);
  assert.ok(botMsg.textContent.includes('Đã kiểm chứng'));
  assert.ok(botMsg.textContent.includes('OM5451 có thời gian sinh trưởng 95-100 ngày.'));
  assert.ok(botMsg.textContent.includes('Lúa_OM5451 (rev #630)'));

  // 3. HTTP 403 structured JSON refusal displays server login prompt rather than generic failure
  nextOk = false;
  nextResponse = {
    status: 'refused',
    answer: 'Vui lòng đăng nhập tài khoản có quyền xem đồ thị tri thức để sử dụng trợ lý hỏi đáp.',
    reasons: ['authorization_failed'],
    citations: [],
  };
  input.value = 'OM5451 trồng ở đâu?';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  const deniedMsg = messages.children.at(-1);
  assert.ok(deniedMsg.textContent.includes('Chưa đủ bằng chứng'));
  assert.ok(deniedMsg.textContent.includes('Vui lòng đăng nhập tài khoản'));

  // 4. Non-JSON HTTP 500 falls back cleanly
  nextOk = false;
  nextResponse = null;
  input.value = 'test 500';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(messages.children.at(-1).textContent.includes('Không nhận được phản hồi'));
});

test('Article panel script safely builds source dialog via textContent', () => {
  const src = fs.readFileSync(path.join(repoRoot, 'extensions/WikiKGExtractor/resources/wikikg.panel.js'), 'utf8');
  assert.equal(src.includes('innerHTML'), false);
});

test('WikiChatbot enhanced mode supports starters, mode switch, wikikg:ask bridge, suggestions, disambiguation, and login CTA', async () => {
  const src = fs.readFileSync(path.join(repoRoot, 'extensions/WikiChatbot/modules/ext.chatbot.js'), 'utf8');
  assert.equal(src.includes('innerHTML'), false);

  const messages = makeElement('div');
  messages.id = 'chat-messages';
  const input = makeElement('input');
  input.id = 'chat-input';
  const sendBtn = makeElement('button');
  sendBtn.id = 'send-btn';
  const toggler = makeElement('button');
  toggler.id = 'chatbot-toggler';
  const closeBtn = makeElement('button');
  closeBtn.id = 'close-chat';
  const newBtn = makeElement('button');
  newBtn.id = 'chat-new-btn';
  const expandBtn = makeElement('button');
  expandBtn.id = 'chat-expand-btn';
  const pageCtx = makeElement('div');
  pageCtx.id = 'chat-page-ctx';
  const starters = makeElement('div');
  starters.id = 'chat-starters';
  const container = makeElement('section');
  container.id = 'chatbot-container';

  const modeA1 = makeElement('button');
  modeA1.setAttribute('data-chat-mode', 'graphrag');
  const modeA0 = makeElement('button');
  modeA0.setAttribute('data-chat-mode', 'text_only');
  container.querySelectorAll = (sel) => (sel === '[data-chat-mode]' ? [modeA1, modeA0] : []);

  const byId = {
    'chat-messages': messages,
    'chat-input': input,
    'send-btn': sendBtn,
    'chatbot-toggler': toggler,
    'close-chat': closeBtn,
    'chat-new-btn': newBtn,
    'chat-expand-btn': expandBtn,
    'chat-page-ctx': pageCtx,
    'chat-starters': starters,
    'chatbot-container': container,
  };

  const winListeners = {};
  const fetchCalls = [];
  let nextResponse = {
    status: 'answered',
    mode: 'graphrag',
    answer: 'Theo dữ liệu đã duyệt từ WikiCrop:\n- Lúa Demo kháng Bệnh đạo ôn.',
    citations: [
      {
        claim_id: 'a'.repeat(64),
        page_title: 'Lúa_Demo',
        revision_id: 12,
        span: 'kháng bệnh đạo ôn',
        url: '/w/index.php?title=L%C3%BAa_Demo&oldid=12',
      },
    ],
    suggestions: ['Lúa Demo trồng ở vùng nào?'],
  };
  let nextOk = true;

  const configMap = {
    WikiChatbotApiUrl: '/w/rest.php/wikikg/v1/ask',
    WikiChatbotPageContext: { page_id: 50, title: 'Lúa Demo' },
    WikiChatbotGraphFeatures: {
      enabled: true,
      graphUrl: '/wiki/Special:WikiKGGraph',
      loginUrl: '/wiki/Special:UserLogin',
      isRegistered: true,
      pageTitle: 'Lúa Demo',
    },
  };

  const sandbox = {
    document: {
      getElementById: (id) => byId[id] || null,
      createElement: (tag) => makeElement(tag),
      createTextNode: (t) => ({ textContent: String(t), children: [] }),
      addEventListener: () => {},
    },
    window: {
      addEventListener: (type, fn) => { (winListeners[type] ||= []).push(fn); },
    },
    mw: {
      config: { get: (k) => configMap[k] },
    },
    $: (cb) => cb(),
    AbortController,
    setTimeout,
    clearTimeout,
    fetch: async (url, opts) => {
      fetchCalls.push({ url, body: JSON.parse(opts.body) });
      return { ok: nextOk, json: async () => nextResponse };
    },
  };

  vm.runInNewContext(src, sandbox);

  // Starters and page context bar are rendered immediately
  assert.equal(starters.hidden, false);
  assert.ok(starters.textContent.includes('Tóm tắt dữ liệu trang này'));
  assert.ok(pageCtx.textContent.includes('Ngữ cảnh: Lúa Demo'));

  // Cross-surface wikikg:ask event opens chat and sends query with conversation_id + mode + page_context
  assert.equal(typeof winListeners['wikikg:ask']?.[0], 'function');
  winListeners['wikikg:ask'][0]({ detail: { query: 'Thông tin về Lúa Demo?', open: true } });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(container.style.display, 'flex');
  assert.equal(starters.hidden, true);
  assert.equal(fetchCalls[0].body.query, 'Thông tin về Lúa Demo?');
  assert.equal(fetchCalls[0].body.mode, 'graphrag');
  assert.ok(fetchCalls[0].body.conversation_id.startsWith('wc-'));
  assert.deepEqual(fetchCalls[0].body.page_context, { page_id: 50, title: 'Lúa Demo' });

  const firstBot = messages.children.at(-1);
  assert.ok(firstBot.textContent.includes('Lúa Demo kháng Bệnh đạo ôn.'));
  assert.ok(firstBot.textContent.includes('Mở đồ thị'));
  assert.ok(firstBot.textContent.includes('Lúa Demo trồng ở vùng nào?'));

  // Switch to text_only (A0) and trigger disambiguation + login CTA responses
  modeA0.listeners.click[0]();
  nextOk = false;
  nextResponse = {
    status: 'refused',
    reasons: ['authorization_failed'],
    answer: 'Vui lòng đăng nhập.',
    citations: [],
  };
  input.value = 'test auth';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(fetchCalls[1].body.mode, 'text_only');
  const authBot = messages.children.at(-1);
  assert.ok(authBot.textContent.includes('Yêu cầu đăng nhập'));
  assert.ok(authBot.textContent.includes('Đăng nhập WikiCrop'));

  // Ambiguity candidates render clickable disambiguation buttons
  nextOk = true;
  nextResponse = {
    status: 'refused',
    reasons: ['unresolved_identity'],
    answer: 'Khớp nhiều thực thể.',
    diagnostics: {
      ambiguities: [
        { mention: 'om1', candidates: [{ entity_id: 'variety:lua-om1', label: 'OM1 Lúa' }] },
      ],
    },
    citations: [],
  };
  input.value = 'OM1?';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  const ambBot = messages.children.at(-1);
  assert.ok(ambBot.textContent.includes('OM1 Lúa'));

  // Reset conversation restores starters and rotates conversation_id
  const prevConvId = fetchCalls[0].body.conversation_id;
  newBtn.listeners.click[0]();
  assert.equal(starters.hidden, false);
  input.value = 'fresh';
  sendBtn.listeners.click[0]();
  await new Promise((r) => setTimeout(r, 15));
  assert.notEqual(fetchCalls.at(-1).body.conversation_id, prevConvId);
});
