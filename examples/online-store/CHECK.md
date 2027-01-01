# What the check found: online store

An AI tool built this example from `PROMPT.md` and put it on Render. Independent checkers then tested the live shop twice. All cards, money and emails in it are pretend.

**Result: failed the first check. Passed the second, with findings, after one round of mending.** It is a teaching example, not a finished product.

Why it failed: one mug was sold to two paying customers. The owner had her Change form open while a customer bought the last one, and saving her new price wrote the old count back. The kit's engineering defaults now carry a rule for this.

The faults that matter if you copy it:

- It can still oversell in a rarer case: the owner types a count that happens to equal the count now.
- A customer can pay twice if an answer is lost and they change the basket before trying again.
- It asks for no name and no delivery address.
- The database runs over its memory target on the smallest size. Kit 0.15.1 uses the next size up by default.

Cost as built: about $59.55 a month on Render, a quarter of it for two pretend companies a real shop would not pay for. That was with the smallest database. Today's default is one size larger, about $13 a month more.

Your build will differ from this one, so have it checked the same way: by a second AI tool that did not build it.
