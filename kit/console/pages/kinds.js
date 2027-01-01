// The kinds of work of a design, and which kind a work id belongs to. The same rules as in kit/record/kinds.py.

const DUE = '\\d{4}-\\d\\d-\\d\\d(?:-\\d{4}b?)?';          // the {due} of a schedule's message
const NOTHING = { one: 'piece of work', many: 'pieces of work' };
const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const whole = (form) => new RegExp(`^(?:${form})$`);
const like = (pattern, text) => whole(pattern.split('*').map(escape).join('.*')).test(text);
const doing = (action) => (action === 'put' ? 'put on' : action);

export const pluralOf = (one) => (/[^aeiou]y$/.test(one) ? `${one.slice(0, -1)}ies` : one + (/(s|x|ch|sh)$/.test(one) ? 'es' : 's'));

// Is this line of the record the step a path names? e.bad is worked out by prepare() in record.js.
function matches(step, e) {
  if (['actor', 'block', 'action'].some((k) => k in step && doing(e[k]) !== doing(step[k]))) return false;
  if (Object.entries(step.with || {}).some(([k, v]) => e.detail[k] !== v)) return false;
  return !('subject' in step) || like(step.subject, e.subject);
}

function kind(raw, one, many, auto = false) {
  const made = { name: one, one, many, auto, path: raw.path || [], actions: raw.actions || [], cases: raw.cases || [],
    ids: [raw.ids || []].flat(), short: raw.short, scheduled: [] };
  made.claims = () => Boolean(made.ids.length || made.scheduled.length);
  made.named = (id) => made.ids.some((p) => like(p, id));
  made.timed = (id) => made.scheduled.some((form) => whole(form).test(id));
  return made;
}

const formOf = (schedule) => {
  const template = 'put_on' in schedule ? schedule.message || '{name}-{due}' : '{name}-{due}';
  return template.replaceAll('{name}', schedule.name).split('{due}').map(escape).join(DUE);
};

export function kindsOf(design) {
  const listed = Array.isArray(design.work);
  const declared = (listed ? design.work : [design.work || {}]).map((raw) => {
    const one = raw.one || NOTHING.one;
    return kind(raw, one, raw.many || (listed ? pluralOf(one) : NOTHING.many));
  });
  const fires = (k, block, name) => k.path.some((s) => s.block === block && s.action === 'fired' && (!('subject' in s) || like(s.subject, name)));
  const auto = [];
  // A finisher's own schedule makes no kind of work: it looks after the others.
  const times = (design.blocks || []).filter((b) => b.type === 'Time');
  const finishing = new Set([...(listed ? design.work : [design.work || {}]), ...times.flatMap((b) => b.schedules || [])]
    .map((x) => x.finisher?.schedule).filter(Boolean));
  for (const block of times) {
    for (const schedule of block.schedules || []) {
      if (finishing.has(schedule.name)) continue;
      const one = schedule.one || schedule.name.replace(/[-_]+/g, ' ');
      const owner = declared.find((k) => k.name === one);
      if (owner) owner.scheduled.push(formOf(schedule));
      else if (!declared.some((k) => fires(k, block.name, schedule.name))) {
        let made = auto.find((k) => k.name === one);
        if (!made) auto.push(made = kind({}, one, schedule.many || pluralOf(one), true));
        made.scheduled.push(formOf(schedule));
      }
    }
  }
  const usual = declared.find((k) => !k.claims()) || (declared.length === 1 ? declared[0] : null);
  const nothing = kind({}, NOTHING.one, NOTHING.many);
  const all = [...declared, ...auto];
  const named = (name) => all.find((k) => k.name === name);
  return {
    all, declared, nothing, named,
    multi: all.length > 1,
    // Every action and case, over all kinds.
    actions: declared.flatMap((k) => k.actions),
    cases: [...(design.cases || []), ...declared.flatMap((k) => k.cases.map((c) => ({ ...c, kind: k.name })))],
    // The words for a line about this kind. No name: the design's one word, if it has only one.
    words: (name) => named(name) || (declared.length === 1 ? declared[0] : nothing),
    // events: the lines of this piece of work.
    of(id, events = []) {
      const claimed = declared.find((k) => k.timed(id)) || declared.find((k) => k.named(id));
      if (claimed) return claimed;
      const timed = auto.find((k) => k.timed(id));
      if (timed && !(usual && usual.path.some((step) => events.some((e) => matches(step, e))))) return timed;
      return usual || nothing;
    },
  };
}

// ---------- the few letters that stand for one piece of work on the diagram ----------

// 06 for land-06, 06aa for 06aa39b270.
export function short(id) {
  const tail = /-([A-Za-z0-9]{1,4})$/.exec(id);
  return tail ? tail[1] : id.slice(0, 4);
}

const partsOf = (id) => id.split(/[-_.]+/).filter(Boolean);
const distinct = (ids, label) => new Set(ids.map(label)).size === ids.length;

// {id: label} for the ids of one kind that are on the screen. wanted: "short" of the design, which parts of the id
// to show (1 the first, -1 the last, or a list). Without it: the usual label, and where two ids would look the same,
// the part that differs between them.
export function labels(ids, wanted) {
  const out = new Map();
  if (wanted !== undefined && wanted !== null) {
    for (const id of ids) {
      const parts = partsOf(id);
      const picked = [wanted].flat().map((n) => parts[n > 0 ? n - 1 : parts.length + n]).filter((p) => p !== undefined);
      out.set(id, picked.join('-') || short(id));
    }
    return out;
  }
  const families = new Map();          // ids with the same number of parts are compared with each other
  for (const id of ids) {
    const n = partsOf(id).length;
    if (!families.has(n)) families.set(n, []);
    families.get(n).push(id);
  }
  for (const [n, family] of families) {
    let label = short;
    if (!distinct(family, short)) {
      const split = new Map(family.map((id) => [id, partsOf(id)]));
      const differs = [...Array(n).keys()].filter((i) => new Set(family.map((id) => split.get(id)[i])).size > 1);
      const pick = (positions) => (id) => positions.map((i) => split.get(id)[i]).join('-');
      const tries = [...differs.map((i) => [i]), ...differs.flatMap((i, k) => differs.slice(k + 1).map((j) => [i, j])), differs];
      const found = n > 1 && tries.find((positions) => positions.length && distinct(family, pick(positions)));
      if (found) label = pick(found);
      else {                           // one part each, such as a code: as much of its beginning as it takes
        let long = 5;
        const most = Math.max(...family.map((id) => id.length));
        while (long < most && !distinct(family, (id) => id.slice(0, long))) long++;
        label = (id) => id.slice(0, long);
      }
    }
    for (const id of family) out.set(id, label(id));
  }
  return out;
}
