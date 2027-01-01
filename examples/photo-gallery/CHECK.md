# What the check found: photo gallery

An AI tool built this example from `PROMPT.md` and put it on Render. A second one then tested the live app without seeing the build.

**Result: passed, with findings.** It is a teaching example, not a finished product.

The faults that matter if you copy it:

- Requirement 5 (a gallery opens within 1 second) is close to its limit: 0.87 to 0.90 seconds, and it broke twice while the checker's machine was busy.
- A photo that gets stuck stays stuck: the owner has no button to retry or remove it.
- Adding the same photo again keeps its old tag and date.
- No backup had been taken yet on the day of the check.

Cost as built: about $38.55 a month on Render, with the smallest database. Today's default is one size larger, about $13 a month more.

Your build will differ from this one, so have it checked the same way: by a second AI tool that did not build it.
