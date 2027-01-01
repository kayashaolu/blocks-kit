# Sign Painter's Gallery

A sign painter wants to show each finished job as an album that anyone can open from a link.
**Category:** read heavy. Many people look, and one person changes things. The page is [PROMPT.md](PROMPT.md).

- **Service**, two of them: one for the owner, who changes things, and one for visitors, which can only read.
- **File Store**: the photos and the lists that say what is in each album.
- **Key-Value Store**: fast copies, so that a thousand visitors do not each wait for the files.

A Worker and a Queue are added only when a requirement forces it, such as many people adding photos at once.

Built from this page by an AI tool and checked by a second one. What the check found is in CHECK.md.
