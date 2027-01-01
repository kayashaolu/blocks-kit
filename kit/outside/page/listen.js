// listen(url, show, { after, onState }) - for a product's page. See "Push to open pages" in kit/manual/push.md.
//   url      the route of the Service that answers with live.stream(...)
//   show     show(data, number), once for each number, in order
//   after    the number of the newest thing the page already shows, or 0
//   onState  optional: onState(true) when it is connected, onState(false) when it is not, or when nothing at all has
//            come for so long that the line must be dead: the page may be old, and a new line is being opened
// Returns stop().
//
// The Service gives a sign of life after 15 quiet seconds (kit/outside/live.py), and says how many. A line on which two of them
// did not come, and 5 seconds more, is dead though nobody closed it: 35 seconds. One lost sign alone is not enough: a
// phone that changes its network can hold everything up for some seconds and then deliver it.
(function (page) {
  page.listen = function listen(url, show, { after = 0, onState = () => {} } = {}) {
    let last = after;
    let source = null;
    let again = null;
    let silence = null;
    let patience = 35;                            // seconds
    let dead = false;                             // the last line went silent, and nothing has come since
    let stopped = false;

    function reopenAfter(seconds) {
      clearTimeout(silence);
      silence = setTimeout(() => { dead = true; onState(false); open(); }, seconds * 1000);
    }

    // Something came. From now the line may be silent for so long, and no longer.
    function alive() {
      dead = false;
      reopenAfter(patience);
    }

    function close() {
      clearTimeout(again);
      clearTimeout(silence);
      if (source) source.close();
      source = null;
    }

    function open() {
      close();
      if (stopped) return;
      const one = new page.EventSource(`${url}${url.includes('?') ? '&' : '?'}after=${last}`);
      source = one;
      // The browser may send the new line over another old connection, as dead as the first: then it is soon tried again.
      reopenAfter(dead ? 10 : patience);
      one.onopen = () => { alive(); onState(true); };
      one.addEventListener('alive', (e) => {
        if (Number(e.data) > 0) patience = 2 * Number(e.data) + 5;
        alive();
      });
      one.onmessage = (e) => {
        alive();
        const number = Number(e.lastEventId);
        if (!(number > last)) return;             // seen already
        last = number;
        show(JSON.parse(e.data), number);
      };
      one.onerror = () => {
        onState(false);
        // The browser comes back by itself, except when the answer was not a stream (503: full, or a deploy).
        if (one.readyState === 2 && source === one) again = setTimeout(open, 3000 + Math.random() * 3000);
      };
    }

    // A phone that was put away may hold a connection that is dead and does not know it.
    const back = () => { if (page.document.visibilityState === 'visible') open(); };
    if (page.document) page.document.addEventListener('visibilitychange', back);
    // The network was away and is here again: the line that was open before it may be dead.
    if (page.addEventListener) page.addEventListener('online', open);
    open();

    return function stop() {
      stopped = true;
      if (page.document) page.document.removeEventListener('visibilitychange', back);
      if (page.removeEventListener) page.removeEventListener('online', open);
      close();
    };
  };
}(globalThis));
