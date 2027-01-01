# Business defaults

**Whoever writes the page decides these, on the page.** Each is a choice that a customer, the owner or a support person can notice, made here only because the page is silent. What the page says always beats a row here. Engineering numbers are in the other file, `kit/ENGINEERING-DEFAULTS.md`.

**Writing a page?** Read this first. Want a row different? Write it on the page.

**Builder:** list every row you applied, by name and value, at the top of your final report and in the README, under "Business defaults the page did not choose". If a person can notice something and neither the page nor a row covers it, choose the simplest thing and add it to that list, marked "chosen by the builder".

| Name | What happens | Value | Who notices | To change it, write on the page |
|---|---|---|---|---|
| **Payments** | | | | |
| `price-shown` | The price is shown before the customer agrees, and stays | fixed | customer | "The price may change until we pack the order." |
| `refused-payment` | Nothing is taken. The customer can choose another card on the same page. Without a clear no, they cannot | same card never tried again by itself | customer, owner | "Try a refused card once more the next day." |
| `outside-silent` | We keep asking. The customer reads "The card company is not answering. We ask again by ourselves, and you will be charged once." | no button to press | customer | "Say: we will send your receipt later." |
| `outside-given-up` | We stop asking, and the owner sees why, in red | after 24 hours | customer, owner | "Stop asking after 2 hours." |
| `unpaid-work` | It stays on the customer's page, and in red on the owner's board. They may still order again | until paid or cancelled | customer, owner | "No new order while one is unpaid." |
| **Limits** | | | | |
| `caller-limit` | One address (a home, a room) can send only so many. Then they read that nothing was saved, when to try again and whom to call | 10 in 10 minutes; 200 for a session in a room | customer | "One address may order 30 times in 10 minutes." |
| `total-limit` | The same, for everybody together | 600 an hour | customer, owner | "Take up to 2,000 orders an hour." |
| **Waiting and giving up** | | | | |
| `answer-time` | The customer hears "we have it" | within 2 seconds | customer | "Answer within 1 second." |
| `who-goes-first` | When something comes free | whoever waited longest | customer | "Members go first." |
| `free-wait` | Longest wait while something is free | 5 seconds; 10 if a program broke | customer | "Nobody waits over 20 seconds for a free table." |
| `long-wait` | They read that they are still in line and whom to call. The owner sees it in red | after 30 minutes | customer, owner | "Tell them after 10 minutes." |
| `wait-ends` | The system cancels it and tells both | after 4 hours | customer, owner | "Cancel at closing time." |
| `after-outage` | What an outside company or a broken program held up is done, once that works again | within 2 minutes | customer | "Within 10 minutes is fine." |
| `longer-than-usual` | They read "This is taking longer than usual. We are still trying." | 2 minutes late | customer | "Say so after 1 minute." |
| `stopped` | They read "This has stopped. Please tell us your number" | given up, or 11 minutes late | customer, owner | "Say so after 30 minutes." |
| `unseen-step` | A step by somebody with no page is taken by itself. The owner's board has a button to do it now | after 60 seconds | customer, owner | "Packing takes 5 minutes." |
| **Telling a person** | | | | |
| `telling-owner` | What needs the owner stands in red on their board, or on the support desk if there is no board | no message sent | owner | "Text Ana when an order stops." |
| `telling-customer` | News is on the page only | no text or email | customer | "Email a receipt." |
| `own-action` | What a person has just done stands on their own page, also if they were looking at an older part of a list | at once, and the page goes to it | customer, owner | "Stay where I am, and say that it was sent." |
| `new-elsewhere` | Something new came that their part of the list does not show. The page says so, with a button that goes there | "New messages", or the word for what it is | customer, owner | "Do not tell them while they read old ones." |
| `number-to-call` | We name the owner. No number is made up | no number | customer | "Call Ana at (number)." |
| `stuck-on-desk` | The support desk calls a step stuck | after 30 seconds; 60 in line or asking outside; waiting for something scarce: at the moment of `long-wait` | support | "Call it stuck after 10 minutes." |
| **Cancelling** | | | | |
| `customer-cancels` | Only a support person cancels | customer cannot | customer, support | "They can cancel until we pack." |
| `cancelled-work` | What was held is free again | nothing charged | customer, owner | "A late cancellation costs $5." |
| `asks-first` | A button that removes, cancels or destroys something says what will be gone and asks "Are you sure?", or can be undone | asks first | customer, owner, support | "Remove at once, with an Undo for ten seconds." |
| **Who sees what** | | | | |
| `no-sign-in` | The browser remembers the customer's order. Cleared, it forgets | no password | customer | "Customers sign in by email." |
| `finished-work` | Finished work goes when they leave the page | no list of old orders | customer | "Show their last ten orders." |
| `board-word` | One secret word opens the owner's board | shared by all who have it | owner | "Each manager has their own word." |
| `names-hidden` | The support desk finds work by number | no customer names | support | "Support may see first names." |
| `data-place` | Programs and saved data are kept in one place | Oregon, in the United States | owner | "Keep everything in Europe." |
