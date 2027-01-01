"""What the manual says `why` of Queue.put shows."""
import unittest

import redis

from kit.blocks.queue import Queue
from kit.record.story import Teller
from tests import common, console


class WhyItWasPut(unittest.TestCase):
    def test_in_the_story_and_on_the_diagram(self):
        run_id = common.new_run()
        line = Queue(common.recorder("order-service"), "order-queue", redis.Redis.from_url(common.REDIS, decode_responses=True))
        line.put(run_id, "land-06", why="paid")
        self.addCleanup(line.clear, run_id)
        [found] = common.events(run_id, 1)
        event = {**{k: found[k] for k in ("id", "trace_id", "actor", "block", "block_type", "action", "subject", "detail")},
                 "at": found["at"].timestamp()}

        [step] = Teller({"blocks": []}).tell([event], {})
        self.assertNotIn("paid", step["says"])
        self.assertIn(["Why", "paid"], step["facts"])
        own = {"blocks": [], "work": {"words": [{"action": "put on", "says": "In line: {why}."}]}}
        self.assertEqual(Teller(own).tell([event], {})[0]["says"], "In line: paid.")

        said = console.run("""
            const { prepare, say } = await import('./kit/console/pages/record.js');
            out(say(prepare([given], [{ name: 'order-queue', type: 'Queue' }]).list[0], 'order'));
        """, event)
        self.assertEqual(said, "order-service put order 06 on order-queue, 1 waiting, paid")
