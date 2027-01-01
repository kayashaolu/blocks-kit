window.SIMULATIONS = {
  1: async ({ runId, call, say, sleep }) => {
    const post = (path, body = {}) => call(path, { run_id: runId, ...body }, { retry: false });
    for (const [id, words] of [['cat', 'a grey cat on a chair'], ['dog', 'a dog in the snow'], ['boat', 'a red boat at sea'], ['blur', 'a blurred wall']]) {
      await post('/photos', { id, words });
      say(`${id} is in`);
      await sleep(0.3);
    }
    const found = (await post('/search', { words: 'grey cat' })).found;
    const printed = (await post('/print', { id: 'cat' })).ordered;
    const printedAgain = (await post('/print', { id: 'cat' })).ordered;
    await post('/search', { words: 'boat at sea' });
    await post('/remove', { id: 'blur' });
    await post('/clock/set', { moment: '2027-01-04T08:59:30-08:00' });
    // What the cron job does, for this run. The first call ever finds the morning before.
    const tick = async () => (await post('/kit/tick/daily-summary')).fired.length;
    await tick();
    await post('/clock/advance', { seconds: 60 });
    const first = await tick();
    const again = await tick();
    await post('/clock/advance', { seconds: 86400 });
    const next = await tick();
    say('two mornings have passed');
    await post('/clock/advance', { seconds: 3 * 86400 });
    const missed = await tick();
    say(`nothing ran for three days: ${missed} mornings made up`);
    let written = 0;
    for (let i = 0; i < 40 && written < 6; i++) {        // the Worker writes them in its own time
      await sleep(0.5);
      written = (await call(`/observe/files?block=photo-files&run_id=${runId}`)).files.filter((f) => f.path.startsWith('summaries/')).length;
    }
    const held = found[0].item_id === 'cat' && printed && !printedAgain && first === 1 && again === 0 && next === 1 && missed === 3 && written === 6;
    return { held, numbers: `4 photos saved, "grey cat" found ${found[0].item_id} first, 1 print for 2 orders, ${written} summaries, 3 of them for mornings that were missed` };
  },
  2: async ({ runId, call, say }) => {
    const post = (path, body = {}) => call(path, { run_id: runId, ...body }, { retry: false });
    // What a product page does: ask for a ticket, send the bytes straight to the File Store, say that they are there.
    const { path, ticket } = await post('/photos/ticket', { id: 'sunset', kind: 'image/png' });
    const picture = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0));
    const send = () => fetch(ticket.url, { method: ticket.method, headers: ticket.headers, body: picture });
    const sent = await send();
    const twice = await send();
    say(`the picture went straight to the File Store (${sent.status}); the ticket again: ${twice.status}`);
    await post('/photos/arrived', { id: 'sunset', path, words: 'an orange sunset' });
    const pages = await post('/crowd');
    say(`${pages.listeners} pages heard of each new photo`);
    const held = sent.status === 200 && twice.status === 409 && pages.all_in_time && pages.caught_up && pages.in_order
      && pages.missing === 0 && pages.twice === 0;
    return { held, numbers: `${pages.listeners} open pages, 5 new photos: slowest ${pages.slowest_ms} ms, `
      + `${pages.missing} missed and ${pages.twice} twice, also for the 5 that lost their connection; the ticket saved once` };
  },
  unindexed: async ({ runId, call, say, sleep }) => {
    const post = (path, body) => call(path, { run_id: runId, ...body }, { retry: false });
    await post('/photos', { id: 'beach', words: 'a long empty beach' });
    await post('/photos', { id: 'tower', words: 'a stone tower', lose_index: true });
    await post('/photos', { id: 'bird', words: 'a small brown bird' });
    say('three photos are in');
    await sleep(7);          // longer than the path gives the last step: then it counts as stuck
    return { held: null, numbers: '3 photos, 1 of them cannot be found' };
  },
};
