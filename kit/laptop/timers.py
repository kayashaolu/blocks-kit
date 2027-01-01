"""The times of a cron job, in UTC, as Render reads its "schedule"."""
from datetime import timedelta

NAMES = [{}, {}, {}, {n: i for i, n in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)},
         {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}]
LIMITS = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]


class Schedule:
    def __init__(self, text):
        fields = str(text).split()
        if len(fields) != 5:
            raise ValueError(f'"{text}" is not five fields: minute hour day month weekday')
        self.text = " ".join(fields)
        self.sets = [self._field(f, i) for i, f in enumerate(fields)]
        self.sets[4] = {d % 7 for d in self.sets[4]}                   # 7 is Sunday too
        self.either = not fields[2].startswith("*") and not fields[4].startswith("*")

    @staticmethod
    def _field(text, i):
        low, high = LIMITS[i]

        def number(word):
            value = NAMES[i].get(word.lower(), None)
            value = int(word) if value is None else value
            if not low <= value <= high:
                raise ValueError(f"{word} is not between {low} and {high}")
            return value
        found = set()
        for part in text.split(","):
            span, slash, step = part.partition("/")
            if span == "*":
                first, last = low, high
            else:
                a, dash, b = span.partition("-")
                first = number(a)
                last = number(b) if dash else high if slash else first
            found.update(range(first, last + 1, int(step) if slash else 1))
        return found

    def due(self, moment):
        minute, hour, day, month, weekday = self.sets
        if moment.minute not in minute or moment.hour not in hour or moment.month not in month:
            return False
        in_month, in_week = moment.day in day, (moment.weekday() + 1) % 7 in weekday
        return in_month or in_week if self.either else in_month and in_week

    def next_after(self, moment):
        at = moment.replace(second=0, microsecond=0) + timedelta(minutes=1)
        for _ in range(366 * 24 * 60):
            if self.due(at):
                return at
            at += timedelta(minutes=1)
        raise ValueError(f'"{self.text}" never comes')
