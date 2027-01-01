// The support desk: health, the stuck list, the cases, the list of recent work, and one story. All of it is generic.
// It draws into the panel. On a phone the panel is the whole screen; on a desk it stands beside the diagram.
//   createDesk(app) gives { load, view, health, tidy }. app holds what the console shares with it (see app.js).
import { el, ago, cap, clock, theLast } from './page.js';
import { plural, duration } from './record.js';
import { kindsOf } from './kinds.js';

const MARK = { green: '✓', amber: '!', red: '✕', unknown: '?' };
const WORDS = { green: 'healthy', amber: 'look at this', red: 'needs help', unknown: 'not known' };
// How work stands, as the store has it (kit/record/standing.py). Nothing here works it out.
const COLOUR = { stuck: 'red', finished: 'green', moving: 'moving', closed: 'closed', 'not saved': 'closed' };
const STALE = 25;                // seconds. Live health is read every ten: older than this, an answer is missing
const SHORT = 5;                 // rows of a list on the first screen
const SHARED = 'This is the live system. Only its owner can change it, with the owner’s key.';
const NOT_YOURS = 'Somebody else started this run. Start a case of your own to try the actions.';

export function createDesk(app) {
  const { design, read, route, goTo } = app;
  const kinds = kindsOf(design);
  const work = kinds.words();              // the design's word for its work, or "piece of work" if it has several
  const words = (part) => kinds.words(part?.kind);
  const chosen = () => kinds.multi && kinds.named(route().kind);      // the kind picked in the list, if any
  const kept = { desk: null, list: null, story: null, error: {} };
  let readAt = 0;                // when health was last read, by this browser's clock
  let silent = false;            // the latest question about health got no answer
  const opened = new Set();      // steps of the story that are open
  let acting = null;             // the action being taken on the open story: { key, id, step: 'confirm', 'working' or 'done', text }
  let typed = '';
  let turn = 0;

  const caseNow = () => kinds.cases.find((c) => c.id === route().caseId);
  const mine = (part) => (part && part.run === route().run ? part : null);

  // ---------- reading ----------

  async function get(part, key, path, query) {
    const now = ++turn;
    kept.asking = { ...kept.asking, [part]: now };
    const ask = () => read(path, query).catch((e) => {
      if (part === 'desk' && kept.asking[part] === now && (e.neverAnswered || e.status >= 500)) { silent = true; app.redraw(); }
      throw e;
    });
    try {
      const data = await app.patiently(ask, () => kept.asking[part] === now);
      if (!data || kept.asking[part] !== now) return;
      if (part === 'story') {
        if (data.run_id !== query.run_id || data.id !== query.id) app.replace({ run: data.run_id, id: data.id });    // found by its first letters, or in another run
        key = storyKey();
        openProof(data);
      }
      kept[part] = { ...data, run: part === 'story' ? data.run_id : query.run_id, key };
      kept.error[part] = null;
      if (part === 'desk') { readAt = Date.now(); silent = false; }
    } catch (e) {
      if (kept.asking[part] !== now) return;
      kept[part] = null;
      kept.error[part] = { key, run: query.run_id, text: e.message };
    }
  }
  // What the open screen needs. Health is needed everywhere: the diagram shows it on its blocks.
  async function load() {
    const { tab, run, id, only, page } = route();
    if (kept.desk && kept.desk.run !== run) kept.desk = null;
    const asks = [get('desk', run, 'desk', { run_id: run })];
    if (tab === 'bookings') {
      const kind = chosen() ? chosen().name : '';
      const key = [run, only || '', page || 1, kind].join(' ');
      if (kept.list && kept.list.key !== key) kept.list = null;
      asks.push(get('list', key, 'work', { run_id: run, only: only || '', page: page || 1, ...(kind ? { kind } : {}) }));
    }
    if (tab === 'story' && id) {
      const key = storyKey();
      if (kept.story && kept.story.key !== key) kept.story = null;
      asks.push(get('story', key, 'story', { run_id: run, id, case: caseNow()?.id }));
    }
    app.redraw();
    await Promise.all(asks.map((ask) => ask.then(app.redraw)));
  }

  // The lights come from the Service. If that is the program that died, nobody says "red": what it said last is then
  // shown as not known, and never as how things are. A practice run that is long over is not read again, and does not age.
  function health() {
    const d = mine(kept.desk);
    if (!d || !(silent || d.run === app.live && Date.now() - readAt > STALE * 1000)) return d;
    return { ...d, stale: true, blocks: d.blocks.map((b) => ({ block: b.block, colour: 'unknown', says: 'Not known now.', why: `At ${clock(d.now)}: ${b.says}` })) };
  }
  const storyKey = () => [route().run, route().id, route().caseId || ''].join('~');

  // ---------- small pieces ----------

  const button = (text, onclick, name = 'button') => el(name, { type: 'button', onclick }, text);
  const light = (colour) => el(`i.light.${colour}`, { 'aria-label': WORDS[colour], role: 'img' }, MARK[colour]);
  const waitOr = (part, text = 'Reading…') => (kept.error[part] ? el('p.wrong', { role: 'status' }, kept.error[part].text) : el('p.soft', text));

  function row(w) {
    return el('li', el(`button.row.${COLOUR[w.state]}`, { type: 'button', onclick: () => goTo({ tab: 'story', id: w.id }) },
      el('b', `${cap(words(w).one)} ${w.id}`), el('span', w.says), el('i.go', { 'aria-hidden': 'true' }, '›')));
  }

  // "an order, a report or a payment"
  function anyOf() {
    const all = kinds.all.map((k) => `${/^[aeiou]/i.test(k.one) ? 'an' : 'a'} ${k.one}`);
    return `${all.slice(0, -1).join(', ')} or ${all[all.length - 1]}`;
  }

  function finder() {
    const input = el('input', { type: 'text', id: 'find', name: 'find', value: typed, placeholder: kinds.multi ? 'Id' : `${cap(work.one)} id`, autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', enterkeyhint: 'search' });
    input.addEventListener('input', () => { typed = input.value; });
    return el('form.find', { onsubmit: (e) => {
      e.preventDefault();
      const given = typed.trim().replace(/^#/, '');
      input.blur();
      if (!given) return;
      const [run, id] = given.includes('~') ? given.split('~') : [route().run, given];
      goTo({ tab: 'story', run, id });
    } }, el('label', { for: 'find' }, kinds.multi ? `Type or paste the id of ${anyOf()}. The first letters are enough.` : `Type or paste a ${work.one} id. The first letters are enough.`), el('div', input, el('button.primary', { type: 'submit' }, 'Find it')));
  }

  // ---------- a case ----------

  function ticket() {
    const one = caseNow();
    if (!one) return null;
    return el('section.ticket', el('p.tag', `Support ticket: ${one.title}`), el('p.ask', `“${one.ticket}”`),
      route().tab === 'story' ? null : opened.has('hint') ? el('p', `Hint: ${one.hint}`)
        : button('Give me a hint', () => { opened.add('hint'); app.redraw(); }, 'button.link'),
      button('Close this case', () => goTo({ tab: 'desk', run: app.live, id: null, caseId: null }), 'button.link'));
  }

  // A case with "mend" is about something still broken: it is solved when that one is finished. The others are solved by finding it.
  const closeTo = (tag, text, ...more) => el('section.answer.not', el('p.tag', tag), el('p', text), more);
  function answer(story) {
    const one = caseNow();
    if (!one) return null;
    const work = words(story);
    const again = button(`Back to the ${work.many}`, () => goTo({ tab: 'desk', id: null }));
    if (!one.mend) {
      return proven(story)
        ? el('section.answer', el('p.tag', 'You found it'), el('p', one.answer), el('p.soft', 'The steps that prove it are marked below.'))
        : closeTo('Not this one', `Nothing in this story fits the ticket. ${one.hint}`, again);
    }
    if (story.state === 'stuck') {
      return story.helped
        ? closeTo('Not fixed yet', 'It stopped again. See what should have happened next, and try something else.')
        : closeTo('This is the one', 'It is still broken. See where it stopped, and then choose what to do about it.');
    }
    if (!story.helped) return closeTo('Not this one', `Nothing is wrong with this ${work.one}. ${one.hint}`, again);
    if (story.state === 'finished') {
      return el('section.answer', el('p.tag', 'Solved'), el('p', `The ${work.one} is finished, because somebody stepped in.`), el('p', one.answer),
        button('See what was done in this run', () => goTo({ tab: 'desk', id: null })));
    }
    if (story.state === 'moving') return closeTo('Now watch', `The ${work.one} goes on by itself. New steps appear below. This page looks again every few seconds.`);
    return closeTo('Closed, but not put right', `Nothing is stuck any more, but the ticket asked for more than that. Take the case again to try another way.`);
  }

  function cases() {
    if (!kinds.cases.length || caseNow()) return null;
    const busy = app.busy() || app.mayStart?.() === false;
    return el('section', el('h2', 'Find out what happened'),
      el('p.soft', 'Each one is a ticket like a support desk gets. Starting it runs a simulation of its own, for less than a minute. Then you look for the answer, and where something is still broken, you put it right. The live system is not touched.'),
      app.mayStart?.() === false ? el('p.soft', 'Only the owner can start one here, with the owner’s key.') : null,
      el('ul.cards', kinds.cases.map((c) => el('li', el('b', c.title), c.mend ? el('p.soft', 'Something is still broken here') : null, el('p', c.ticket),
        el('button.primary', { type: 'button', disabled: busy ? '' : null, onclick: () => app.startCase(c) }, 'Take this case')))));
  }

  // ---------- the first screen ----------

  // The words for a number of things: of their kind if they are all of one. part: "stuck", "moving" or "in_all".
  function counted(d, part) {
    const found = Object.entries(d.kinds || {}).filter(([, k]) => k[part]);
    return found.length === 1 ? kinds.words(found[0][0]) : work;
  }

  function overall(d) {
    if (d.stale) {
      return el('div.overall.unknown', { role: 'status' }, light('unknown'), el('p', el('b', 'Not known now. The system is not answering.'),
        ` It answered last at ${clock(d.now)}. What stands below is from then.`));
    }
    const bad = d.blocks.filter((b) => b.colour !== 'green');
    const worst = d.blocks.some((b) => b.colour === 'red') || d.stuck_in_all ? 'red' : bad.length ? 'amber' : 'green';
    const live = d.run === app.live;
    // With work stuck, only a red block is named beside it: an amber one must not point the reader away from the fault.
    const named = d.stuck_in_all ? bad.filter((b) => b.colour === 'red') : bad;
    const names = named.map((b) => b.block).join(' and ');
    const first = named.length ? `${names} ${named.length === 1 ? 'needs' : 'need'} a look.` : d.stuck_in_all ? '' : `All ${d.blocks.length} blocks are healthy.`;
    const stuck = d.stuck_in_all ? `${plural(d.stuck_in_all, counted(d, 'stuck').one, counted(d, 'stuck').many)} ${d.stuck_in_all === 1 ? 'is' : 'are'} stuck.` : 'Nothing is stuck.';
    const quiet = live && !d.moving && !d.stuck_in_all ? ` It is quiet: ${d.last ? `the last ${work.one} moved ${ago(d.last)}` : `no ${work.many} in ${theLast(design.keep_hours)}`}.` : '';
    const moving = d.moving ? ` ${plural(d.moving, counted(d, 'moving').one, counted(d, 'moving').many)} on the way.` : '';
    return el(`div.overall.${worst}`, light(worst), el('p', el('b', (d.stuck_in_all ? `${stuck} ${first}` : `${first} ${stuck}`).trim()), `${quiet}${moving}`));
  }

  const lines = (d) => el('ul.health', d.blocks.map((b) => el('li', el('button', { type: 'button', onclick: () => app.openBlock(b.block) }, light(b.colour),
    el('span', el('b', `${b.block}:`), ` ${b.says}`, b.why ? el(`span.why.${b.colour}`, ` ${b.why}`) : null)))));

  function stuckList(d) {
    const all = opened.has('stuck');
    return el('section', el('h2', d.stale ? `What was stuck at ${clock(d.now)}` : 'What is stuck'), d.stuck.length
      ? [el('ul.rows', d.stuck.slice(0, all ? 50 : SHORT).map(row)),
        d.stuck.length > SHORT && !all ? button(`Show all ${d.stuck_in_all}`, () => { opened.add('stuck'); app.redraw(); }) : null,
        all && d.stuck_in_all > 50 ? el('p.soft', `The 50 that wait longest, of ${d.stuck_in_all}.`) : null]
      : el('p.empty', light(d.stale ? 'unknown' : 'green'), d.stale ? 'Nothing was stuck then.' : 'Nothing is stuck.', d.in_all ? el('span.soft', ` ${d.finished} of ${plural(d.in_all, counted(d, 'in_all').one, counted(d, 'in_all').many)} finished.`) : null));
  }

  function deskView() {
    const live = route().run === app.live;
    const running = app.runningHere();
    const d = health();
    const intro = live ? el('div.intro', el('p', el('b', design.about || design.name)), el('p', `See here if it is healthy, and find out what happened to any ${kinds.multi ? 'piece of work' : work.one}.`)) : null;
    if (running) return [ticket(), running, el('p.soft', 'Health and stuck work are shown when it ends. Nothing is asked of the system while it is busy.')];
    return [intro, ticket(),
      app.message() ? el('p.message', { role: 'status' }, app.message()) : null,
      el('section', el('h2', live ? 'Is it healthy right now?' : 'How did this run go?'),
        live ? null : el('p.soft', app.runTitle(route().run)), d?.clock ? el('p.soft', d.clock) : null, d ? [overall(d), lines(d)] : waitOr('desk')),
      d ? stuckList(d) : null, d ? doneList(d) : null,
      live ? null : button(`See all ${kinds.multi ? 'work' : work.many} of this run`, () => goTo({ tab: 'bookings', only: null, page: 1, kind: null }), 'button.link'),
      cases()];
  }

  // ---------- the list, and finding one ----------

  // A row of kinds to pick from, when the design has several.
  function kindPicker() {
    if (!kinds.multi) return null;
    const pick = (text, name) => el('button.chip', { type: 'button', 'aria-pressed': String((chosen()?.name || null) === name), onclick: () => goTo({ kind: name, page: 1 }) }, text);
    return el('div.chips.kinds', { role: 'group', 'aria-label': 'Kind of work' }, pick('All kinds', null), kinds.all.map((k) => pick(cap(k.many), k.name)));
  }

  function listView() {
    const { only, page = 1 } = route();
    const list = kept.list;
    const one_ = chosen() || work;
    const pick = (text, value) => el('button.chip', { type: 'button', 'aria-pressed': String((only || null) === value), onclick: () => goTo({ only: value, page: 1 }) }, text);
    return [ticket(), el('h2', `Find one ${kinds.multi ? 'piece of work' : work.one}`), finder(),
      el('h2', route().run === app.live ? `${kinds.multi && !chosen() ? 'Work' : cap(one_.many)} of ${theLast(design.keep_hours)}` : app.runTitle(route().run)),
      kindPicker(),
      el('div.chips', pick('All', null), pick('Stuck', 'stuck')),
      list ? [list.works.length ? el('ul.rows', list.works.map(row)) : el('p.empty', light(health()?.stale ? 'unknown' : 'green'), only ? health()?.stale ? 'Nothing was stuck when the system last answered.' : 'Nothing is stuck.' : `No ${one_.many} here yet. The first ${one_.one} shows here.`),
        page > 1 || list.more ? el('div.chips', el('button.chip', { type: 'button', disabled: page > 1 ? null : '', onclick: () => goTo({ page: page - 1 }) }, 'Newer'),
          el('button.chip', { type: 'button', disabled: list.more ? null : '', onclick: () => goTo({ page: page + 1 }) }, 'Older'), el('span.soft', `${list.in_all} in all`)) : null]
        : waitOr('list')];
  }

  // ---------- one story ----------

  // The steps that prove a case: marked, and opened the first time.
  const proven = (story) => (caseNow()?.proof || []).every((_, i) => story.steps.some((s) => s.proves.includes(i)));
  function openProof(story) {
    if (!caseNow()?.proof || kept.story?.version === story.version || !proven(story)) return;
    story.steps.forEach((s) => { if (s.proves.length) opened.add(s.ids[0]); });
  }

  // ---------- what a support person can do ----------

  const theActions = () => kinds.actions;
  // The kit's own button, for live work whose tries are spent. story.try_again: the name of its kind.
  // No action of a design has a colon in its id.
  const AGAIN = { id: 'kit:try-again', name: 'Try again', will: 'The system gets its tries back. If it is still halfway, it tries it again at its next run.' };
  const sameStory = (part) => (part && part.key === storyKey() ? part : null);
  function choose(id) {
    acting = { key: storyKey(), id, step: 'confirm' };
    document.activeElement?.blur?.();
    app.redraw();
    const box = document.querySelector('.confirm');
    box?.focus({ preventScroll: true });
    box?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
  async function doIt(action, story) {
    const mine_ = { key: storyKey(), id: action.id, step: 'working' };
    acting = mine_;
    app.redraw();
    const said = {};
    try {
      const who = { run_id: story.run_id, key: app.keyOf(story.run_id) };
      const data = action === AGAIN
        ? await app.send(`/observe/try-again/${encodeURIComponent(story.id)}`, { ...who, kind: story.try_again }, 30000)
        : await app.send(`/support/${encodeURIComponent(action.id)}/${encodeURIComponent(story.id)}`, who, 30000);
      Object.assign(said, { step: 'done', ended: data.ended, text: data.message });
    } catch (e) {
      const unknown = e.neverAnswered || e.status === 503;      // it may have been done all the same
      Object.assign(said, { step: 'done', ended: unknown ? 'unknown' : 'not possible', text: e.neverAnswered ? 'No answer came. Look below whether it was done. Pressing again does no harm.' : e.message });
    }
    if (acting === mine_ && sameStory(mine_)) await load();          // how it stands now is saved already: the old buttons go
    Object.assign(mine_, said);
    app.redraw();
  }
  function actionsPart(story) {
    if (!theActions().length && !story.try_again && !sameStory(acting)) return null;
    const work = words(story);
    const live = story.run_id === app.live;
    if (live && !app.isOwner?.()) return el('p.soft.shared', SHARED);
    const now = sameStory(acting);
    if (now?.step === 'working') return el('section.do', el('p', { role: 'status' }, el('i.spin', { 'aria-hidden': 'true' }), ' Working…'));
    const result = now?.step === 'done' ? el(`p.outcome${now.ended === 'done' ? '.done' : ''}`, { role: 'status' }, el('b', { done: 'Done. ', unknown: 'Not known. ' }[now.ended] || (now.text?.includes('Nothing was changed') ? '' : 'Nothing was changed. ')), now.text) : null;
    if (story.state !== 'stuck') return result && story.state !== 'finished' ? el('section.do', result) : null;
    if (!live && !app.keyOf(story.run_id)) return el('p.soft.shared', NOT_YOURS);
    const fit = [...theActions().filter((a) => story.can.includes(a.id)), ...(story.try_again ? [AGAIN] : [])];
    const asked = now?.step === 'confirm' && fit.find((a) => a.id === now.id);
    if (asked) {
      return el('section.do', el('div.confirm', { tabindex: -1, role: 'group', 'aria-label': 'Are you sure?' }, el('p.tag', `${asked.name}?`),
        el('p', `This is about ${work.one} ${story.id}, and no other. ${asked.will}`),
        el('div.pair', el('button.primary', { type: 'button', onclick: () => doIt(asked, story) }, 'Yes, do it'),
          button('No, go back', () => { acting = null; app.redraw(); }))));
    }
    return el('section.do', el('h3', 'What you can do'), result, fit.length
      ? el('ul.choices', fit.map((a) => el('li', el('button', { type: 'button', onclick: () => choose(a.id) }, el('b', a.name), el('span', a.will)))))
      : result && now.id === AGAIN.id ? null : el('p.soft', 'Nothing here can be done from this screen.'));
  }

  // Every action taken in a run, oldest first.
  function doneList(d) {
    if (!d.helped?.length) return null;
    const name = (id) => theActions().find((a) => a.id === id)?.name || id;
    return el('section', el('h2', 'What was done in this run'), el('ol.rows', [...d.helped].sort((a, b) => a.at - b.at).map((h) => el('li',
      el(`button.row.${h.ended === 'done' ? 'green' : 'amber'}`, { type: 'button', onclick: () => goTo({ tab: 'story', id: h.id }) },
        el('b', `${name(h.what)}: ${words(h).one} ${h.id}`), el('span', `${h.ended === 'done' ? 'Done' : cap(h.ended)}. ${h.said}`),
        el('span.soft', `${clock(h.at)}, by ${h.who === 'the owner' ? h.who : `support person ${h.who}`}`), el('i.go', { 'aria-hidden': 'true' }, '›'))))));
  }

  const factList = (facts) => el('dl', facts.map(([k, v]) => [el('dt', cap(k)), el('dd', v)]));
  function stepItem(s, begun, at, isNow, marked) {
    const key = s.ids[0];
    const isOpen = opened.has(key);
    const now = at === null ? '' : s.when > at ? '.later' : isNow ? '.current' : '';
    return [s.after >= 1 ? el('li.pause', `${duration(s.after)} ${/^1 /.test(duration(s.after)) ? 'passes' : 'pass'}`) : null,
      el(`li.${s.kind}${now}${marked && s.proves.length ? '.proves' : ''}`, el('button', { type: 'button', 'aria-expanded': String(isOpen), onclick: () => { if (isOpen) opened.delete(key); else opened.add(key); app.redraw(); } },
        el('span.when', el('b', String(s.n)), `${(s.when - begun).toFixed(1)} s`),
        el('span.what', marked && s.proves.length ? el('b.proofmark', 'This proves it') : null, el('span', s.says), s.tag ? el('em', s.tag) : null, s.changed.map((c) => el('span.change', c)))),
      isOpen ? el('div.more', s.parts
        ? el('ol', s.parts.map((p) => el('li', el('p', `${(p.when - begun).toFixed(1)} s. ${p.says}`), factList(p.facts.filter(([k]) => k !== 'Where')))))
        : factList(s.facts)) : null)];
  }

  function storyView() {
    const { run, id } = route();
    const story = kept.story;
    const work = words(story);
    const back = button(`‹ ${cap(work.many)}`, () => goTo({ tab: caseNow() ? 'desk' : 'bookings', id: null }), 'button.back');
    if (!story) return [back, ticket(), kept.error.story ? [el('h2', 'Not found'), waitOr('story'), finder()] : waitOr('story', `Looking for ${work.one} ${id}…`)];
    const begun = story.steps[0]?.when || story.begun;
    const marked = Boolean(caseNow()?.proof) && proven(story);
    const to = story.path.filter((s) => s.state === 'next' || s.state === 'later');
    const passed = story.path.filter((s) => s.state === 'passed').map((s) => `“${s.name}”`).join(', ');
    const far = `It reached step ${story.path.length - to.length} of ${story.path.length}.${passed && ` Nothing was saved of ${passed}.`}`;
    const colour = COLOUR[story.state];
    const at = app.playedTo(`${story.run_id}~${story.id}`);
    return [back, ticket(), el('h2', `${cap(work.one)} ${story.id}`),
      el('p.soft', `${story.run_id === app.live ? 'In the live system' : app.runTitle(story.run_id).replace(/\.$/, '')}, ${ago(story.begun)}`),
      kept.desk?.run === story.run_id && kept.desk.clock ? el('p.soft', kept.desk.clock) : null,
      el(`div.overall.${colour}`, colour === 'moving' ? el('i.light.moving', { 'aria-hidden': 'true' }, '…') : colour === 'closed' ? el('i.light', { 'aria-hidden': 'true' }, '–') : light(colour),
        el('p', el('b', story.says))),
      answer(story), actionsPart(story),
      // Work that a schedule started, off the design's path, has no steps to compare with.
      story.path.length ? [el('div.path', { role: 'img', 'aria-label': far }, story.path.map((s) => el(`i.${s.state}`))),
      el('p.soft', far)] : null,
      button(app.wide() ? 'Play it on the diagram' : 'Watch it on the diagram', () => app.playStory(story.run_id, `${story.run_id}~${story.id}`), 'button'),
      el('p.soft', 'Tap a step to see what changed.'),
      el('ol.story', story.steps.map((s, i) => stepItem(s, begun, at, !(story.steps[i + 1]?.when <= at), marked)),
        story.state === 'finished' ? el('li.end', el('span.what', el('b', 'Finished.'), ' Nothing more should happen.'))
          : story.state === 'closed' ? el('li.end', el('span.what', el('b', story.says)))
          : [story.stop ? el('li.end.stop', el('span.what', el('b', `${story.stop.n}. `), story.stop.says)) : null,
            to.map((s, i) => el('li.missing', el('span.what', el('b', s.name), ` ${i ? 'Not yet.' : 'This should come next.'}`)))]),
      button('Copy a link to this story', async (e) => {
        const { target } = e;
        try { await navigator.clipboard.writeText(location.href); target.textContent = 'Copied'; } catch (_) { target.textContent = location.href; }
      }, 'button.link')];
  }

  return {
    load, health,
    begin: () => { typed = ''; opened.clear(); kept.story = null; acting = null; },
    storyOf: () => kept.story,
    view: () => ({ desk: deskView, bookings: listView, story: storyView }[route().tab] || deskView)(),
  };
}
