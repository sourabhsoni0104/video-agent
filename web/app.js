'use strict';
const page = document.getElementById('page'), sound = document.getElementById('sound'), notice = document.getElementById('notice');
const KINDS = [['decisions', 'Decisions', 'No decisions were made.'], ['tasks', 'Tasks', 'No tasks were given out.'], ['questions', 'Open questions', 'No questions were left open.']];
const ICONS = { play: 'M7 4l14 8-14 8z', pause: 'M6 4h4v16H6zM14 4h4v16h-4z' };
let item = null, stopWatching = () => {}, noticeTimer;

function el(tag, options = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(options)) {
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (name === 'class') node.className = value;
    else if (value === true) node.setAttribute(name, '');
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.flat().filter(child => child != null && child !== false));
  return node;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); path.setAttribute('d', ICONS[name]); svg.append(path);
  return svg;
}
function say(text) { notice.textContent = text; clearTimeout(noticeTimer); noticeTimer = setTimeout(() => { notice.textContent = ''; }, 5000); }
function clock(value) {
  const s = Math.floor(value), two = n => String(n).padStart(2, '0');
  return s >= 3600 ? `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}
async function call(path, method = 'GET', body) {
  let response;
  try { response = await fetch('/api/' + path, { method, body: body instanceof Blob ? body : body && JSON.stringify(body) }); }
  catch { throw new Error('The app is not running any more. Start it again and reload this page.'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'That did not work. Try again.');
  return data;
}

/* ---------- first page ---------- */
async function home() {
  document.title = 'Video Agent';
  let status, recordings;
  try { [status, recordings] = await Promise.all([call('status'), call('recordings')]); }
  catch (error) { page.replaceChildren(el('section', { class: 'open' }, el('p', {}, error.message))); return; }
  const ready = status.speech && status.writing && status.ffmpeg;
  const link = el('input', { id: 'link', type: 'url', placeholder: 'https://www.youtube.com/watch?v=…', autocomplete: 'off', required: true });
  const language = el('select', { id: 'language' }, [['auto', 'Work it out'], ['en', 'English'], ['hi', 'Hindi'], ['hinglish', 'Hindi and English']].map(([value, label]) => el('option', { value }, label)));
  const file = el('input', { type: 'file', accept: 'audio/*,video/*', 'aria-label': 'Choose a video or audio file', disabled: !ready });
  const drop = el('div', { class: 'drop' }, 'Or drop a video or audio file here', file);
  const button = el('button', { disabled: !ready }, 'Make notes');
  const form = el('form', { class: 'from' }, el('div', {}, el('label', { for: 'link' }, 'Video link'), link), el('div', {}, el('label', { for: 'language' }, 'Spoken language'), language), button);
  const work = el('div', { class: 'work', hidden: true });

  async function run(begin) {
    form.hidden = drop.hidden = true; work.hidden = false;
    const fill = el('i'), step = el('p', { role: 'status' }, 'Sending the recording');
    work.replaceChildren(step, el('div', { class: 'bar' }, fill));
    try {
      const { job } = await begin();
      for (;;) {
        const state = await call('jobs/' + job);
        if (state.error) throw new Error(state.error);
        if (state.done) { if (work.isConnected) location.hash = state.done; else say('Your notes are ready.'); return; }
        if (step.textContent !== state.step) step.textContent = state.step;
        fill.style.width = state.part * 100 + '%';
        await new Promise(done => setTimeout(done, 700));
      }
    } catch (error) {
      work.replaceChildren(el('p', { role: 'alert' }, error.message)); form.hidden = drop.hidden = false;
    }
  }
  const send = chosen => chosen && ready && run(() => call(`upload?name=${encodeURIComponent(chosen.name)}&language=${language.value}`, 'PUT', chosen));
  form.addEventListener('submit', event => { event.preventDefault(); run(() => call('recordings', 'POST', { url: link.value.trim(), language: language.value })); });
  file.addEventListener('change', () => send(file.files[0]));
  for (const type of ['dragenter', 'dragover']) drop.addEventListener(type, event => { event.preventDefault(); drop.classList.add('over'); });
  for (const type of ['dragleave', 'drop']) drop.addEventListener(type, () => drop.classList.remove('over'));
  drop.addEventListener('drop', event => { event.preventDefault(); send(event.dataTransfer.files[0]); });

  const setup = !status.ffmpeg ? el('p', {}, 'ffmpeg is missing. Install it, then start the app again.')
    : !ready ? el('p', {}, 'To make your own notes, put a Mistral or Groq key in the ', el('code', {}, '.env'), ' file and start the app again. ', el('a', { href: '#example' }, 'You can look at the example now.')) : null;
  page.replaceChildren(...[
    setup && el('div', { class: 'setup' }, setup),
    el('section', { class: 'open' }, el('h1', {}, 'Skip to the part that matters.'),
      el('p', {}, 'Give it a meeting, talk or video. You get a transcript, a summary, and every decision, task and open question linked to the moment it was said.'), form, drop, work),
    el('section', { class: 'kept' }, el('h2', {}, 'Your recordings'), recordings.length
      ? el('ul', {}, recordings.map(kept => el('li', {}, el('a', { href: '#' + kept.id }, el('b', {}, kept.title), el('span', {}, describe(kept))))))
      : el('p', { class: 'none' }, 'Nothing here yet. Recordings and notes are kept on this computer.')),
  ].filter(Boolean));
}
function describe(kept) {
  const count = (number, one) => number ? `${number} ${one}${number > 1 ? 's' : ''}` : '';
  return [clock(kept.seconds), count(kept.counts.decisions, 'decision'), count(kept.counts.tasks, 'task'), count(kept.counts.questions, 'question'),
    new Date(kept.made * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })].filter(Boolean).join(', ');
}

/* ---------- one recording ---------- */
async function recording(id) {
  const example = id === 'example';
  try { item = example ? await (await fetch('example.json')).json() : await call('recordings/' + id); }
  catch (error) { page.replaceChildren(el('section', { class: 'kept' }, el('h2', {}, error.message), el('a', { href: '#' }, 'Back to all recordings'))); return; }
  document.title = item.title + ' | Video Agent';
  let at = 0, current = -1;
  const total = item.seconds || 1;
  if (example) sound.removeAttribute('src'); else sound.src = `/api/recordings/${id}/audio`;

  const title = el('h1', example ? {} : { contenteditable: 'plaintext-only', spellcheck: 'false', role: 'textbox', 'aria-label': 'Title, edit to rename' }, item.title);
  title.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); title.blur(); } });
  title.addEventListener('blur', () => {
    const next = title.textContent.trim();
    if (!next || next === item.title) { title.textContent = item.title; return; }
    call('recordings/' + id, 'PATCH', { title: next }).then(saved => { item.title = saved.title; say('Renamed.'); }, error => { title.textContent = item.title; say(error.message); });
  });

  const play = el('button', { class: 'play', 'aria-label': 'Play' }, icon('play'));
  const head = el('div', { class: 'head' }), time = el('span', { class: 'time' });
  const slide = el('input', { type: 'range', min: 0, max: total, step: 1, value: 0, 'aria-label': 'Position in the recording' });
  const said = item.lines.map(line => { const node = el('i', { class: 'said' }); node.style.left = line.start / total * 100 + '%'; node.style.width = Math.max(.15, (line.end - line.start) / total * 100 - .2) + '%'; return node; });
  const marks = KINDS.flatMap(([kind]) => item.notes[kind].map(entry => {
    const start = item.lines[entry.line].start;
    const node = el('button', { class: 'mark ' + kind, title: entry.text, 'aria-label': `${clock(start)} ${entry.text}`, tabindex: -1, onclick: () => go(entry.line) });
    node.style.left = Math.max(.6, Math.min(99.4, start / total * 100)) + '%';
    return node;
  }));
  const rows = item.lines.map((line, index) => el('li', {}, el('button', { onclick: () => go(index, false) }, el('time', {}, clock(line.start)), el('span', {}, el('span', { class: 'words' }, line.text)))));
  let speaker;
  item.lines.forEach((line, index) => {
    if (line.speaker != null && line.speaker !== speaker) rows[index].querySelector('span').prepend(el('b', {}, 'Speaker ' + line.speaker));
    speaker = line.speaker;
  });

  function show(seconds) {
    at = seconds;
    head.style.width = Math.min(100, seconds / total * 100) + '%';
    time.textContent = `${clock(seconds)} / ${clock(total)}`;
    slide.value = seconds; slide.setAttribute('aria-valuetext', clock(seconds));
    let index = -1;
    for (let i = 0; i < item.lines.length && item.lines[i].start <= seconds + .05; i++) index = i;
    if (index === current) return;
    rows[current]?.classList.remove('now'); rows[index]?.classList.add('now'); current = index;
  }
  function seek(seconds) { if (!example) sound.currentTime = seconds; show(seconds); }
  function go(index, scroll = true) {
    seek(item.lines[index].start);
    if (scroll) {
      if (rows[index].hidden) { search.value = ''; filter(); }
      rows[index].scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    }
    if (!example) sound.play().catch(() => {});
  }
  slide.addEventListener('input', () => seek(+slide.value));
  play.addEventListener('click', () => example ? say('The example has no sound. Your own recordings play here.') : sound.paused ? sound.play().catch(() => say('The sound could not be played.')) : sound.pause());
  const paint = () => { play.replaceChildren(icon(sound.paused ? 'play' : 'pause')); play.setAttribute('aria-label', sound.paused ? 'Play' : 'Pause'); };
  const move = () => { if (!example) show(sound.currentTime); };
  const keys = event => {
    if (example || event.target.closest('input,select,button,a,[contenteditable]') || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === ' ') { event.preventDefault(); play.click(); }
    if (event.key === 'ArrowLeft') seek(Math.max(0, at - 10));
    if (event.key === 'ArrowRight') seek(Math.min(total, at + 10));
  };
  sound.addEventListener('timeupdate', move); sound.addEventListener('play', paint); sound.addEventListener('pause', paint); document.addEventListener('keydown', keys);
  stopWatching = () => { sound.pause(); sound.removeEventListener('timeupdate', move); sound.removeEventListener('play', paint); sound.removeEventListener('pause', paint); document.removeEventListener('keydown', keys); stopWatching = () => {}; };

  const search = el('input', { type: 'search', placeholder: 'Find a word', 'aria-label': 'Find a word in the transcript' });
  const nothing = el('p', { class: 'none', hidden: true }, 'No line has those words.');
  function filter() {
    const wanted = search.value.trim().toLocaleLowerCase();
    let shown = 0;
    rows.forEach((row, index) => {
      const text = item.lines[index].text, place = text.toLocaleLowerCase().indexOf(wanted), words = row.querySelector('.words');
      row.hidden = wanted !== '' && place < 0; shown += !row.hidden;
      words.replaceChildren(...(wanted && place >= 0 ? [text.slice(0, place), el('mark', {}, text.slice(place, place + wanted.length)), text.slice(place + wanted.length)] : [text]));
    });
    nothing.hidden = shown > 0;
  }
  search.addEventListener('input', filter);
  const jump = index => el('button', { class: 'at', 'aria-label': 'Go to ' + clock(item.lines[index].start), onclick: () => go(index) }, clock(item.lines[index].start));

  const blocks = KINDS.map(([kind, label, empty]) => el('section', { class: 'block ' + kind }, el('h2', {}, el('i'), label), item.notes[kind].length
    ? el('ul', { class: 'items' }, item.notes[kind].map((entry, number) => {
      const extra = [entry.owner, entry.due && 'due ' + entry.due].filter(Boolean).join(', '), text = el('span', {}, entry.text, extra && el('small', {}, extra));
      if (kind !== 'tasks') return el('li', {}, text, jump(entry.line));
      const box = el('input', { type: 'checkbox' }); box.checked = entry.done;
      box.addEventListener('change', () => { if (!example) call('recordings/' + id, 'PATCH', { task: number, done: box.checked }).catch(error => { box.checked = !box.checked; say(error.message); }); });
      return el('li', {}, el('label', {}, box, text), jump(entry.line));
    })) : el('p', { class: 'none' }, item.problem ? 'Not written yet.' : empty)));

  const question = el('input', { placeholder: 'What was said about the budget?', 'aria-label': 'Your question', required: true, maxlength: 500 }), answers = el('div', { 'aria-live': 'polite' }), askButton = el('button', {}, 'Ask');
  const ask = el('section', { class: 'block ask' }, el('h2', {}, 'Ask about this recording'), el('form', { onsubmit: async event => {
    event.preventDefault();
    const asked = question.value.trim(); if (!asked) return;
    askButton.disabled = true; askButton.textContent = 'Reading…';
    try {
      const reply = await call(`recordings/${id}/ask`, 'POST', { question: asked });
      answers.prepend(el('div', { class: 'answer' }, el('p', {}, asked), el('p', {}, reply.answer), reply.lines.map(jump))); question.value = '';
    } catch (error) { say(error.message); }
    askButton.disabled = false; askButton.textContent = 'Ask';
  } }, question, askButton), answers);

  const again = el('button', {}, 'Write the notes again');
  again.addEventListener('click', async () => {
    again.disabled = true; again.textContent = 'Writing…';
    try { await call(`recordings/${id}/notes`, 'POST', {}); stopWatching(); recording(id); } catch (error) { say(error.message); again.disabled = false; again.textContent = 'Write the notes again'; }
  });
  const remove = el('button', { class: 'plain' }, 'Delete');
  remove.addEventListener('click', async () => {
    if (remove.textContent === 'Delete') { remove.textContent = 'Delete the recording and notes?'; setTimeout(() => { remove.textContent = 'Delete'; }, 4000); return; }
    try { await call('recordings/' + id, 'DELETE'); location.hash = ''; say('Deleted.'); } catch (error) { say(error.message); }
  });

  const from = item.source && el('a', { href: item.source, target: '_blank', rel: 'noreferrer' }, 'Open the original');
  page.replaceChildren(...[
    item.problem && el('div', { class: 'problem' }, el('p', {}, 'The transcript is ready, but the notes were not written. ' + item.problem), again),
    el('div', { class: 'top' }, title, el('p', {}, example ? 'An invented meeting, to show what you get. There is no sound.' : from || `Transcript by ${item.speech}`)),
    el('div', { class: 'tape' }, play, el('div', { class: 'track' }, head, said, slide, marks), time),
    el('div', { class: 'both' },
      el('div', {}, item.notes.summary.length ? el('section', { class: 'block' }, el('h2', {}, 'Summary'), el('ul', {}, item.notes.summary.map(point => el('li', {}, point)))) : null, blocks, example ? null : ask,
        example ? null : el('div', { class: 'tools' }, el('a', { class: 'button plain', href: `/api/recordings/${id}/notes.md` }, 'Save notes'), el('a', { class: 'button plain', href: `/api/recordings/${id}/subtitles.srt` }, 'Save subtitles'), remove)),
      el('section', {}, el('div', { class: 'find' }, el('h2', {}, 'Transcript'), search), nothing, el('ol', { class: 'lines' }, rows))),
  ].filter(Boolean));
  show(0); paint();
}

function route() {
  stopWatching(); sound.removeAttribute('src');
  const id = location.hash.slice(1);
  scrollTo(0, 0);
  return id ? recording(id) : home();
}
addEventListener('hashchange', () => route().then(() => page.focus({ preventScroll: true })));
route();
