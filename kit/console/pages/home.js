// The one place where the console, and a product's page, turn a moment into the home time of design.json
// ("home_zone"). A page loads it like listen.js:  <script src="home.js"></script>  and then
//     homeTime.use('America/Los_Angeles');          // design.json's home_zone, as your Service tells it
//     homeTime.say(value)     "6 Jan 2027, 09:00 PST"      value: seconds since 1970, or text such as an API gives
//     homeTime.time(value)    the time of day, as the reader's language writes it
//     homeTime.zone()         "America/Los_Angeles (PST)": say it once on a page
(function (page) {
  let zone = 'UTC';
  const moment = (value) => new Date(typeof value === 'number' ? value * 1000 : value);
  const written = (value, language, options) => moment(value).toLocaleString(language, { ...options, timeZone: zone });
  const short = (value) => new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'short' })
    .formatToParts(moment(value)).find((part) => part.type === 'timeZoneName').value;

  page.homeTime = {
    use(name) {
      if (!name) return;
      new Intl.DateTimeFormat('en-US', { timeZone: name });          // throws for a name that is none
      zone = name;
    },
    name: () => zone,
    zone: (at = Date.now() / 1000) => (zone === 'UTC' ? 'UTC' : `${zone} (${short(at)})`),
    time: (value) => written(value, [], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
    dayTime: (value, options = { day: 'numeric', month: 'short' }) => written(value, 'en-GB', { weekday: 'short', ...options, hour: '2-digit', minute: '2-digit' }),
    say: (value) => `${written(value, 'en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })} ${short(value)}`,
  };
}(globalThis));
