/*!
 * Thimphu TechPark – embeddable website chatbot
 * Usage: <script src="script.js" defer></script>
 *
 * Optional, set before loading the script:
 *   window.TechParkChatConfig = { apiUrl: "https://…/chat", faqs: [{ label: "…", q: "…" }] };
 * Optional on the script tag:
 *   data-api-url="https://…/chat"  (address of the TTPL chatbot proxy)
 *   data-logo="path/to/logo.png"   (replaces the built-in robot avatar)
 */
(function () {
  if (window.__techparkChatLoaded) return;
  window.__techparkChatLoaded = true;

  var CONFIG = window.TechParkChatConfig || {};
  var script = document.currentScript;

  /* Built-in robot avatar (SVG), so no image file is needed.
     To use your own picture instead: data-logo="path/to/logo.png" on the script tag,
     or window.TechParkChatConfig = { logo: "path/to/logo.png" }. */
  var DEFAULT_LOGO = "data:image/svg+xml;utf8," + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect x="48.4" y="24" width="3.2" height="10" fill="#1F2A44"/><circle cx="50" cy="21" r="5.2" fill="#43BAFF"/><circle cx="48.6" cy="19.6" r="1.6" fill="#9ADBFF"/><rect x="21.5" y="49" width="8" height="17" rx="4" fill="#43BAFF"/><rect x="70.5" y="49" width="8" height="17" rx="4" fill="#43BAFF"/><path d="M45 71h16L47 83z" fill="#D5D7DD"/><rect x="26" y="35" width="48" height="37" rx="17" fill="#E6E8ED"/><rect x="31" y="41" width="38" height="25" rx="11.5" fill="#14213F"/><path d="M52 41h6L45 66h-6z" fill="#fff" opacity=".1"/><rect x="38.5" y="47" width="7.5" height="13" rx="3.75" fill="#43BAFF"/><rect x="54" y="47" width="7.5" height="13" rx="3.75" fill="#43BAFF"/><path d="M68 27l-3 6 8-3z" fill="#D9DBE1"/><ellipse cx="78" cy="20.5" rx="16" ry="10.5" fill="#D9DBE1"/><circle cx="71.2" cy="20.5" r="2.3" fill="#4B5168"/><circle cx="78" cy="20.5" r="2.3" fill="#4B5168"/><circle cx="84.8" cy="20.5" r="2.3" fill="#4B5168"/></svg>'
  );
  var LOGO = (script && script.getAttribute("data-logo")) || CONFIG.logo || DEFAULT_LOGO;

  /* The TTPL chatbot proxy (proxy/app.py). Receives { message, session_id } and returns { answer, session_id }.
     Set it with data-api-url="https://…/chat" on the script tag, or window.TechParkChatConfig = { apiUrl: "…" }.
     The default is the proxy running on this computer, for local testing only. */
  var API_URL = (script && script.getAttribute("data-api-url")) || CONFIG.apiUrl || "http://localhost:8000/chat";
  var STREAM_URL = API_URL.replace(/\/+$/, "") + "/stream"; // same proxy, but the answer arrives word by word
  var MAX_CHARS = 500; // keep equal to MAX_MESSAGE_CHARS in the proxy's .env

  /* ---- EDIT HERE: typing speed ----
     How fast the bot's answer appears, in words per second. Higher is faster. */
  var WORDS_PER_SECOND = 15;

  var TIME_ZONE = "Asia/Thimphu"; // Bhutan Time (UTC+6)

  var GREETING =
    "Hello! \uD83D\uDC4B Welcome to Thimphu TechPark. Ask me about our services, products, careers, tenders or how to reach us.";

  /* ---- EDIT HERE: quick-question buttons ----
     label = text on the button, q = the question that gets sent. */
  var FAQS = (CONFIG.faqs || [
    { label: "Location", q: "Where is Thimphu TechPark located?" },
    { label: "Tenders & careers", q: "What tenders and career openings are available?" },
    { label: "Products", q: "What products and services does Thimphu TechPark offer?" }
  ]).slice(0, 3);

  var CSS = `
    :host { all: initial; }
    *, *::before, *::after { box-sizing: border-box; }
    .tp {
      --navy: #262051;
      --navy-2: #2F2767;
      --sky: #43BAFF;
      --sky-pale: #DDF1FD;
      --sky-line: #B9E2FA;
      --sky-dark: #1F8FD6;
      --mist: #F0F0F0;
      --mist-2: #F7F7F9;
      --line: #D9D9E3;
      --muted: #7C7A99;
      font-family: "Inter", -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: var(--navy);
      position: fixed; right: 24px; bottom: 24px; z-index: 2147483000;
    }

    /* ---------- launcher bubble ---------- */
    .launcher {
      position: absolute; right: 0; bottom: 0;
      width: 62px; height: 62px; border-radius: 50%; border: 0; cursor: pointer;
      background: linear-gradient(135deg, var(--navy-2), var(--navy));
      color: var(--sky); display: grid; place-items: center;
      box-shadow: 0 10px 28px rgba(38, 32, 81, .5);
      transition: transform .2s ease;
    }
    .launcher:hover { transform: scale(1.06); }
    .launcher:focus-visible, .close:focus-visible, .reset:focus-visible,
    .chip:focus-visible, .send:focus-visible { outline: 3px solid var(--sky); outline-offset: 2px; }
    .launcher svg { width: 28px; height: 28px; position: absolute; transition: transform .25s ease, opacity .2s ease; }
    .launcher .i-close { opacity: 0; transform: rotate(-90deg) scale(.6); }
    .tp.open .launcher .i-chat { opacity: 0; transform: rotate(90deg) scale(.6); }
    .tp.open .launcher .i-close { opacity: 1; transform: none; }

    /* ---------- panel ---------- */
    .panel {
      position: absolute; right: 0; bottom: 80px;
      width: 392px; height: min(720px, calc(100vh - 120px));
      background: var(--mist); border-radius: 28px; overflow: hidden;
      display: flex; flex-direction: column;
      box-shadow: 0 24px 60px rgba(38, 32, 81, .28);
      opacity: 0; visibility: hidden; transform: translateY(16px) scale(.96);
      transform-origin: bottom right;
      transition: opacity .22s ease, transform .22s ease, visibility 0s linear .22s;
    }
    .tp.open .panel { opacity: 1; visibility: visible; transform: none; transition-delay: 0s; }

    /* ---------- header ---------- */
    .head {
      display: flex; align-items: center; gap: 14px;
      padding: 18px 20px; background: linear-gradient(90deg, var(--navy), var(--navy-2));
    }
    .avatar {
      position: relative; flex: none; width: 52px; height: 52px; border-radius: 50%;
      border: 3px solid var(--sky); background: #fff;
    }
    .avatar.sm { width: 34px; height: 34px; border: 1.5px solid var(--line); }
    .avatar .crop { position: absolute; inset: 0; border-radius: 50%; overflow: hidden; display: grid; place-items: center; }
    .avatar img { width: 78%; height: 78%; object-fit: contain; }
    .dot {
      position: absolute; right: -6px; bottom: -4px; width: 16px; height: 16px;
      border-radius: 50%; background: #4cb782; border: 3px solid var(--navy);
    }
    .who { flex: 1; min-width: 0; }
    .name {
      display: flex; align-items: center; gap: 8px; white-space: nowrap;
      font-size: 17px; font-weight: 800; letter-spacing: -.02em; color: #fff;
    }
    .badge {
      flex: none; background: var(--sky); color: var(--navy);
      font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 999px;
    }
    .sub { margin-top: 3px; font-size: 12.5px; font-weight: 500; line-height: 1.3; color: var(--sky); }
    .actions { flex: none; display: flex; gap: 8px; }
    .close, .reset {
      width: 36px; height: 36px; border-radius: 50%; cursor: pointer;
      border: 1px solid rgba(255, 255, 255, .3); background: rgba(255, 255, 255, .12);
      color: #fff; display: grid; place-items: center;
    }
    .close:hover, .reset:hover { background: rgba(255, 255, 255, .22); }
    .close svg { width: 16px; height: 16px; }
    .reset svg { width: 17px; height: 17px; transition: transform .35s ease; }
    .reset:hover svg { transform: rotate(-180deg); }

    /* ---------- messages ---------- */
    .body {
      flex: 1; overflow-y: auto; overscroll-behavior: contain; padding: 20px 18px 8px;
      background: linear-gradient(var(--mist), var(--mist-2));
      display: flex; flex-direction: column; gap: 14px; scroll-behavior: smooth;
    }
    .stamp {
      align-self: center; font-size: 12.5px; font-weight: 500; color: var(--navy);
      background: var(--sky-pale); padding: 4px 12px; border-radius: 999px;
    }
    .row { display: flex; align-items: flex-end; gap: 8px; max-width: 100%; }
    .row.user { justify-content: flex-end; }
    .col { display: flex; flex-direction: column; max-width: 78%; }
    .row.user .col { align-items: flex-end; }
    .msg {
      padding: 13px 17px; font-size: 15.5px; line-height: 1.5;
      border-radius: 22px; overflow-wrap: anywhere;
      background: #fff; border: 1px solid var(--line); color: var(--navy);
    }
    .row.bot .msg { border-bottom-left-radius: 8px; }
    .row.user .msg { background: var(--navy); border-color: var(--navy); color: #fff; border-bottom-right-radius: 8px; }
    .msg p { margin: 0 0 10px; }
    .msg p:last-child { margin-bottom: 0; }
    .msg ol, .msg ul { margin: 6px 0 10px; padding-left: 22px; }
    .msg li { padding-left: 3px; margin: 4px 0; }
    .row.bot .msg a { color: var(--sky-dark); text-decoration: underline; }
    .time { margin: 5px 6px 0; font-size: 12px; color: var(--muted); }
    .typing { display: inline-flex; gap: 4px; padding: 4px 0; }
    .typing i {
      width: 7px; height: 7px; border-radius: 50%; background: var(--sky);
      animation: blink 1s infinite ease-in-out;
    }
    .typing i:nth-child(2) { animation-delay: .15s; }
    .typing i:nth-child(3) { animation-delay: .3s; }
    .typing.more { padding: 0; margin-left: 6px; }
    @keyframes blink { 0%, 80%, 100% { opacity: .3; } 40% { opacity: 1; } }

    /* ---------- footer ---------- */
    .chips { display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 18px 6px; background: var(--mist-2); }
    .chip {
      border: 1px solid var(--sky-line); cursor: pointer; font: inherit;
      font-size: 14px; font-weight: 500; color: var(--navy);
      background: var(--sky-pale); padding: 9px 14px; border-radius: 999px;
      transition: background .15s ease;
    }
    .chip:hover { background: #cbe9fb; }
    .composer { padding: 8px 18px 18px; background: var(--mist-2); }
    .compose {
      display: flex; align-items: center; gap: 8px; padding: 6px 6px 6px 18px;
      border: 1.5px solid var(--line); border-radius: 22px; background: var(--mist);
    }
    .compose:focus-within { border-color: var(--sky); }
    .compose input {
      flex: 1; min-width: 0; border: 0; outline: 0; background: transparent;
      font: inherit; font-size: 15.5px; color: var(--navy); padding: 10px 0;
    }
    .compose input::placeholder { color: var(--muted); }
    .send {
      flex: none; width: 46px; height: 46px; border-radius: 16px; border: 0; cursor: pointer;
      background: var(--sky); color: var(--navy); display: grid; place-items: center;
      box-shadow: 0 6px 14px rgba(67, 186, 255, .45);
    }
    .send:hover { background: #2fb0fb; }
    .send svg { width: 20px; height: 20px; }

    /* ---------- small screens ---------- */
    @media (max-width: 480px) {
      .tp { right: 16px; bottom: 16px; }
      .panel { position: fixed; inset: 0; width: 100%; height: 100%; border-radius: 0; }
      .tp.open .launcher { display: none; }
    }
    @media (prefers-reduced-motion: reduce) {
      * { transition: none !important; animation: none !important; scroll-behavior: auto !important; }
    }
    /* ---------- compact size ---------- */
    .name { font-size: 15px; gap: 6px; }
    .badge { font-size: 10px; padding: 2px 8px; }
    .sub { font-size: 11.5px; margin-top: 2px; }
    .head { gap: 10px; padding: 12px 14px; }
    .avatar { width: 40px; height: 40px; border-width: 2px; }
    .avatar.sm { width: 28px; height: 28px; }
    .dot { width: 13px; height: 13px; border-width: 2px; }
    .close, .reset { width: 30px; height: 30px; }
    .close svg { width: 13px; height: 13px; }
    .reset svg { width: 14px; height: 14px; }
    .actions { gap: 6px; }

    .body { padding: 14px 12px 6px; gap: 10px; }
    .stamp { font-size: 11px; padding: 3px 10px; }
    .row { gap: 6px; }
    .msg { font-size: 13.5px; padding: 9px 12px; border-radius: 16px; }
    .row.bot .msg { border-bottom-left-radius: 6px; }
    .row.user .msg { border-bottom-right-radius: 6px; }
    .time { font-size: 10.5px; margin-top: 3px; }

    .chips { gap: 6px; padding: 8px 12px 4px; }
    .chip { font-size: 12.5px; padding: 6px 11px; }
    .composer { padding: 6px 12px 12px; }
    .compose { gap: 6px; padding: 4px 4px 4px 14px; border-radius: 17px; }
    .compose input { font-size: 13.5px; padding: 7px 0; }
    .send { width: 36px; height: 36px; border-radius: 13px; }
    .send svg { width: 17px; height: 17px; }

    /* desktop only, so phones stay full screen */
    @media (min-width: 481px) {
      .tp { right: 20px; bottom: 20px; }
      .launcher { width: 52px; height: 52px; }
      .launcher svg { width: 24px; height: 24px; }
      .panel { width: 340px; height: min(580px, calc(100vh - 100px)); bottom: 66px; border-radius: 20px; }
    }
    /* 16px on phones stops iOS zooming in when the input is tapped */
    @media (max-width: 480px) {
      .compose input { font-size: 16px; }
    }
      
    /* ---------- expand button ---------- */
    .expand {
      width: 30px; height: 30px; border-radius: 50%; cursor: pointer;
      border: 1px solid rgba(255, 255, 255, .3);
      background: rgba(255, 255, 255, .12); color: #fff;
      display: grid; place-items: center;
    }
    .expand:hover { background: rgba(255, 255, 255, .22); }
    .expand:focus-visible { outline: 3px solid var(--sky); outline-offset: 2px; }
    .expand svg { width: 13px; height: 13px; }
    @media (min-width: 481px) {
      .panel { width: 360px; } /* a little wider, to fit the third button */
      .panel { transition: opacity .22s ease, transform .22s ease, width .25s ease, height .25s ease, visibility 0s linear .22s; }
      .panel.expanded { width: min(640px, calc(100vw - 40px)); height: min(820px, calc(100vh - 100px)); }
    }
    @media (max-width: 480px) {
      .expand { display: none; } /* the chat already fills the screen on phones */
    }
  `;

  var ICON = {
    chat: '<svg class="i-chat" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg>',
    x: '<svg class="i-close" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    closeSm: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    reset: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
    expand: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="M21 3l-7 7"/><path d="M3 21l7-7"/></svg>',
    shrink: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14h6v6"/><path d="M20 10h-6V4"/><path d="M14 10l7-7"/><path d="M3 21l7-7"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>'
  };

  function avatar(small) {
    return (
      '<span class="avatar' + (small ? " sm" : "") + '"><span class="crop"><img src="' + LOGO + '" alt=""></span>' +
      (small ? "" : '<span class="dot"></span>') + "</span>"
    );
  }

  var HTML =
    '<div class="tp">' +
      '<section class="panel" role="dialog" aria-label="Thimphu TechPark chat" aria-hidden="true">' +
        '<header class="head">' + avatar(false) +
          '<div class="who"><div class="name">Thimphu TechPark <span class="badge">AI</span></div>' +
          '<div class="sub">Q&A Bot</div></div>' +
          '<div class="actions">' +
            '<button class="reset" aria-label="Start a new conversation" title="New conversation">' + ICON.reset + "</button>" +
            '<button class="expand" aria-label="Make bigger" title="Make bigger">' + ICON.expand + "</button>" +
            '<button class="close" aria-label="Close chat" title="Close">' + ICON.closeSm + "</button>" +
          "</div>" +
        "</header>" +
        '<div class="body" aria-live="polite"></div>' +
        '<div class="chips"></div>' +
        '<div class="composer"><div class="compose">' +
          '<input type="text" placeholder="Write a message..." aria-label="Write a message" autocomplete="off" maxlength="' + MAX_CHARS + '">' +
          '<button class="send" aria-label="Send message">' + ICON.arrow + "</button>" +
        "</div></div>" +
      "</section>" +
      '<button class="launcher" aria-label="Open chat" aria-expanded="false">' + ICON.chat + ICON.x + "</button>" +
    "</div>";

  var host = document.createElement("div");
  host.id = "techpark-chat-root";
  var root = host.attachShadow({ mode: "open" });
  root.innerHTML = "<style>" + CSS + "</style>" + HTML;

  var $ = function (s) { return root.querySelector(s); };
  var wrap = $(".tp"), panel = $(".panel"), body = $(".body");
  var input = $(".compose input"), launcher = $(".launcher");
  var greeted = false;
  var sessionId = null; // conversation ID from the proxy, so follow-up questions keep their context
  var activeRequest = null; // the answer being received, so a reset can cancel it
  var finishTyping = null; // set while an answer is being typed out; calling it shows the rest at once
  var convo = 0; // bumps on every reset so late replies from an old chat are dropped
  var FALLBACK = "I couldn\u2019t find a response. Please try again.";

  /* ---------- time ---------- */
  function now() {
    return new Date().toLocaleTimeString("en-US", { timeZone: TIME_ZONE, hour: "numeric", minute: "2-digit" });
  }

  function dateLine() {
    var parts = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: TIME_ZONE, weekday: "long", day: "numeric", month: "short", year: "numeric" })
      .formatToParts(new Date()).forEach(function (p) { parts[p.type] = p.value; });
    return parts.weekday + ", " + parts.day + " " + parts.month + " " + parts.year;
  }

  function addStamp() {
    var el = document.createElement("div");
    el.className = "stamp";
    el.textContent = dateLine();
    body.appendChild(el);
  }

  /* ---------- rendering bot text (paragraphs, lists, **bold**, [links](https://…), plain https://… links) ---------- */
  function makeLink(href, label) {
    var link = document.createElement("a");
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = label;
    return link;
  }

  function appendInline(parent, text) {
    // 1: [label](url)   3: **bold**   4: a plain https://… address (trailing punctuation is left out)
    var pattern = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*(.+?)\*\*|(https?:\/\/[^\s<]*[^\s<.,;:!?)\]'"])/g;
    var last = 0, match;
    while ((match = pattern.exec(text))) {
      if (match.index > last) parent.appendChild(document.createTextNode(text.slice(last, match.index)));
      if (match[1] !== undefined) {
        parent.appendChild(makeLink(match[2], match[1]));
      } else if (match[4] !== undefined) {
        parent.appendChild(makeLink(match[4], match[4]));
      } else {
        var strong = document.createElement("strong");
        strong.textContent = match[3];
        parent.appendChild(strong);
      }
      last = pattern.lastIndex;
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
  }

  function renderBotText(container, text) {
    // Some replies put all numbered steps on one line; separate those before parsing.
    var lines = String(text).replace(/\s+(?=\d{1,2}\.\s)/g, "\n").split(/\r?\n/);
    var list = null;
    lines.forEach(function (line) {
      var item = line.match(/^\s*(\d{1,2}\.|[-*\u2022])\s+(.+)$/);
      if (item) {
        var ordered = /^\d+\./.test(item[1]);
        var type = ordered ? "ol" : "ul";
        if (!list || list.tagName.toLowerCase() !== type) {
          list = document.createElement(type);
          container.appendChild(list);
        }
        var li = document.createElement("li");
        appendInline(li, item[2]);
        list.appendChild(li);
      } else if (line.trim()) {
        list = null;
        var p = document.createElement("p");
        appendInline(p, line.trim());
        container.appendChild(p);
      } else {
        list = null;
      }
    });
  }

  function addMessage(who, text) {
    var row = document.createElement("div");
    row.className = "row " + who;
    if (who === "bot") row.insertAdjacentHTML("beforeend", avatar(true));
    var col = document.createElement("div");
    col.className = "col";
    var msg = document.createElement("div");
    msg.className = "msg";
    if (who === "bot") renderBotText(msg, text);
    else msg.textContent = text;
    var time = document.createElement("div");
    time.className = "time";
    time.textContent = now();
    col.appendChild(msg);
    col.appendChild(time);
    row.appendChild(col);
    body.appendChild(row);
    body.scrollTop = body.scrollHeight;
    return msg;
  }

  function showTyping() {
    var row = document.createElement("div");
    row.className = "row bot";
    row.insertAdjacentHTML("beforeend", avatar(true));
    row.insertAdjacentHTML("beforeend", '<div class="col"><div class="msg"><span class="typing"><i></i><i></i><i></i></span></div></div>');
    body.appendChild(row);
    body.scrollTop = body.scrollHeight;
    return row;
  }

  /* ---------- talking to the API ---------- */
  function extractReply(data) {
    if (typeof data === "string") return data;
    if (!data || typeof data !== "object") return FALLBACK;
    var candidates = [data.answer, data.detail, data.response, data.message, data.reply, data.result, data.data];
    for (var i = 0; i < candidates.length; i++) {
      var value = candidates[i];
      if (typeof value === "string" && value.trim()) return value;
      if (value && typeof value === "object") {
        var nested = extractReply(value);
        if (nested !== FALLBACK) return nested;
      }
    }
    return FALLBACK;
  }

  function post(url, text, signal) {
    return fetch(url, {
      method: "POST",
      headers: { "Accept": "application/json, text/event-stream", "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: sessionId }),
      signal: signal
    });
  }

  function friendlyError(message) {
    var problem = new Error(message);
    problem.friendly = true; // safe to show to the visitor
    return problem;
  }

  // Reads a normal reply: the whole answer, or an error, in one piece of JSON.
  function readJson(response) {
    return response.text().then(function (raw) {
      var data;
      try { data = raw ? JSON.parse(raw) : null; }
      catch (_) { data = raw; }
      if (!response.ok) {
        // The proxy explains expected problems in "detail" (too long, too many messages, too slow).
        throw data && typeof data.detail === "string" ? friendlyError(data.detail) : new Error("HTTP " + response.status);
      }
      return { answer: extractReply(data), session_id: data && data.session_id };
    });
  }

  // Reads a streamed reply. The proxy sends events, each a "data: {...}" line followed by an empty line:
  //   token: the next piece of text   done: the full answer   error: a friendly message
  function readStream(response, onText) {
    var reader = response.body.getReader();
    var decoder = new TextDecoder();
    var buffer = "", answer = "";
    function next() {
      return reader.read().then(function (part) {
        buffer += part.done ? decoder.decode() : decoder.decode(part.value, { stream: true });
        var events = buffer.split("\n\n");
        buffer = events.pop(); // the last piece may be incomplete, so keep it for the next round
        for (var i = 0; i < events.length; i++) {
          if (events[i].indexOf("data: ") !== 0) continue;
          var event = JSON.parse(events[i].slice(6));
          if (event.type === "token") { answer += event.text; onText(answer); }
          else if (event.type === "done") return event;
          else if (event.type === "error") throw friendlyError(event.detail);
        }
        if (part.done) throw new Error("The answer was cut off.");
        return next();
      });
    }
    return next();
  }

  // Asks the proxy. onText is called with the text so far, each time more of it arrives.
  function getReply(text, onText, signal) {
    return post(STREAM_URL, text, signal).then(function (response) {
      // An older proxy without streaming: ask for the whole answer instead.
      if (response.status === 404 || response.status === 405) return post(API_URL, text, signal).then(readJson);
      var type = response.headers.get("content-type") || "";
      if (!response.ok || type.indexOf("text/event-stream") < 0 || !response.body) return readJson(response);
      return readStream(response, onText);
    });
  }

  // One step of the typing effect: the next word, together with a list marker ("- " or "1. ") in front of it.
  // A [label](link) counts as one word, so visitors never see half of it.
  var NEXT_WORD = /\s*(?:(?:[-*\u2022]|\d{1,2}\.)\s+)?(?:\[[^\]\n]*\]\([^)\s]*\)|\S+)/y;
  var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");

  function send(text) {
    text = (text || "").trim();
    if (!text || activeRequest) return; // one question at a time
    if (finishTyping) finishTyping();   // the last answer has arrived but is still being typed out
    addMessage("user", text);
    input.value = "";
    var typing = showTyping();
    var id = convo;
    var msg = null;       // the bot's message, created when the first word is shown
    var latest = "";      // all the text received so far
    var shown = 0;        // how many characters of it are on screen
    var complete = false; // true once the whole answer has been received
    var credit = 1;       // how many words may be shown now; it grows with time
    var last = 0;         // when the previous step ran
    var frame = 0;
    var request = activeRequest = new AbortController();

    function draw() {
      // Follow the answer down, unless the visitor has scrolled up to read something.
      var follow = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
      if (!msg) {
        typing.remove();
        msg = addMessage("bot", "");
        msg.setAttribute("aria-busy", "true"); // screen readers wait for the finished answer
        follow = true;
      }
      var visible = latest.slice(0, shown);
      if (visible.split("**").length % 2 === 0) { // bold text that hasn't ended yet: hide its ** for now
        var mark = visible.lastIndexOf("**");
        visible = visible.slice(0, mark) + visible.slice(mark + 2);
      }
      msg.textContent = "";
      renderBotText(msg, visible);
      if (follow) body.scrollTo({ top: body.scrollHeight, behavior: "instant" });
    }

    // Moving dots after the last word: more of the answer is still coming.
    function showDots() {
      if (!msg || msg.querySelector(".more")) return;
      var end = msg.lastElementChild;
      if (end.tagName === "UL" || end.tagName === "OL") end = end.lastElementChild; // the last list item
      end.insertAdjacentHTML("beforeend", '<span class="typing more"><i></i><i></i><i></i></span>');
    }

    // Where the next word ends, or 0 if it hasn't fully arrived yet.
    function nextStop() {
      NEXT_WORD.lastIndex = shown;
      var word = NEXT_WORD.exec(latest);
      if (!word) return 0;
      var end = shown + word[0].length;
      return end < latest.length || complete ? end : 0;
    }

    function step(now) {
      frame = 0;
      if (id !== convo) return; // the visitor started a new chat
      // Usually WORDS_PER_SECOND, but faster for long answers, so nobody waits for the typing.
      var waiting = latest.slice(shown).split(/\s+/).length;
      credit += Math.max(0, now - last) / 1000 * Math.max(WORDS_PER_SECOND, waiting / 3);
      last = now;
      var before = shown, stop = nextStop();
      while (stop && (credit >= 1 || (reducedMotion && reducedMotion.matches))) {
        shown = stop;
        credit--;
        stop = nextStop();
      }
      if (shown > before) draw();
      if (stop) frame = requestAnimationFrame(step);
      else if (complete) showAll();
      else {
        credit = Math.min(credit, 1); // waiting for more text: don't save up time for a burst
        showDots();
      }
    }

    function start() {
      if (frame) return;
      last = performance.now();
      frame = requestAnimationFrame(step);
    }

    // Shows everything received so far and ends the typing effect.
    function showAll() {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      if (finishTyping === showAll) finishTyping = null;
      if (latest.trim()) { shown = latest.length; draw(); }
      if (msg) msg.removeAttribute("aria-busy");
    }

    getReply(text, function (soFar) { latest = soFar; start(); }, request.signal).then(function (reply) {
      if (id !== convo) return;
      activeRequest = null;
      if (reply.session_id) sessionId = reply.session_id;
      var answer = String(reply.answer || "").trim() ? reply.answer : FALLBACK;
      var same = answer.slice(0, shown) === latest.slice(0, shown);
      latest = answer;
      complete = true;
      finishTyping = showAll;
      if (same) start();
      else showAll(); // the final text differs from what was typed: just show it
    }).catch(function (problem) {
      if (id !== convo) return; // the visitor started a new chat
      activeRequest = null;
      showAll(); // keep the part of the answer that did arrive
      typing.remove();
      addMessage("bot", problem && problem.friendly
        ? problem.message
        : "Sorry, I couldn\u2019t reach support just now. Please try again, or email enquiries@thimphutechpark.bt.");
    });
  }

  /* ---------- conversation ---------- */
  function greet() {
    addStamp();
    addMessage("bot", GREETING);
  }

  function resetChat() {
    convo++;
    if (activeRequest) { activeRequest.abort(); activeRequest = null; } // stop an answer still being written
    finishTyping = null;
    sessionId = null; // a new conversation gets a new ID from the proxy
    body.innerHTML = "";
    input.value = "";
    greeted = true;
    greet();
    input.focus();
  }

  function setOpen(open) {
    wrap.classList.toggle("open", open);
    panel.setAttribute("aria-hidden", String(!open));
    launcher.setAttribute("aria-expanded", String(open));
    launcher.setAttribute("aria-label", open ? "Close chat" : "Open chat");
    if (open) {
      if (!greeted) {
        greeted = true;
        greet();
      }
      setTimeout(function () { input.focus(); }, 250);
    } else {
      launcher.focus();
    }
  }

  /* ---------- quick questions ---------- */
  var chips = $(".chips");
  FAQS.forEach(function (item) {
    var label = typeof item === "string" ? item : item.label || item.q;
    var question = typeof item === "string" ? item : item.q || item.label;
    var b = document.createElement("button");
    b.className = "chip";
    b.textContent = label;
    b.addEventListener("click", function () { send(question); });
    chips.appendChild(b);
  });
  if (!FAQS.length) chips.style.display = "none";

  /* ---------- events ---------- */
  launcher.addEventListener("click", function () { setOpen(!wrap.classList.contains("open")); });
  $(".reset").addEventListener("click", resetChat);
  $(".expand").addEventListener("click", function () {
    var big = panel.classList.toggle("expanded");
    this.innerHTML = big ? ICON.shrink : ICON.expand;
    this.title = big ? "Make smaller" : "Make bigger";
    this.setAttribute("aria-label", this.title);
  });
  $(".close").addEventListener("click", function () { setOpen(false); });
  // Scrolling anywhere on the chat must not move the page behind it.
  ["wheel", "touchmove"].forEach(function (type) {
    panel.addEventListener(type, function (e) {
      var zooming = e.ctrlKey || (e.touches && e.touches.length > 1);
      var chatScrolls = body.contains(e.target) && body.scrollHeight > body.clientHeight;
      if (!zooming && !chatScrolls) e.preventDefault();
    }, { passive: false });
  });
  $(".send").addEventListener("click", function () { send(input.value); });
  input.addEventListener("keydown", function (e) { if (e.key === "Enter") send(input.value); });
  root.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && wrap.classList.contains("open")) setOpen(false);
  });

  function mount() { document.body.appendChild(host); }
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);

  window.TechParkChat = {
    open: function () { setOpen(true); },
    close: function () { setOpen(false); },
    reset: resetChat
  };
})();