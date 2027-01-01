# What the check found: messaging

An AI tool built this example from `PROMPT.md` and put it on Render. A second one then tested the live app without seeing the build.

**Result: passed, with findings.** It is a teaching example, not a finished product.

The faults that matter if you copy it:

- Some real names are refused: a name with the curly apostrophe an iPhone types, a name in Hindi, a name with a digit.
- A pasted message over 1,000 letters is cut short without a word.
- No backup was ready on the day of the check, though the builder's notes said one was.
- The support desk cannot find older messages.

What held: every message arrived once and in order across 150 open pages, and all 130 messages sent during a 30-second network cut were back 4.2 seconds after it ended.

Cost as built: about $13.30 a month on Render, with the smallest database. Today's default is one size larger, about $13 a month more: about $26 in all.

Your build will differ from this one, so have it checked the same way: by a second AI tool that did not build it.
