# What the system does alone, and what it never does

The owner is a **consultant and approver** (Feng et al. 2025): routine work runs without the owner, and money, promises and orders wait. Code decides which is which, before each action. The numbers are from the sales week. "week-1 #12" is the row with `seq` 12 in `traces/week-1.jsonl`.

<!-- auto:autonomy -->
| Who decides | Action | Times in the sales week | Traces to look at |
|---|---|---|---|
| Alone | Reads a public profile and decides if a team fits | 35 | week-1 #1, week-1 #3, week-1 #5 |
| Alone | Answers a question with claims that have evidence | 62 | week-1 #88, week-1 #93, week-1 #98 |
| Alone | Stops writing when a person says stop | 3 | week-1 #159, week-1 #162, week-2 #528 |
| Alone, the owner is told | Sends a first email or follow-up from an approved template | 44 | week-1 #67, week-1 #71, week-1 #75 |
| Alone, the owner is told | Books a call at a time that is free | 13 | week-1 #125, week-1 #153, week-1 #262 |
| Alone, but later | Moves an email to working hours | 26 | week-1 #122, week-1 #128, week-1 #223 |
| Waits for the owner | Sends an email that shows a price | 15 | week-1 #214, week-1 #221, week-1 #259 |
| Waits for the owner | Orders a pilot | 4 | week-1 #258, week-2 #519, week-2 #572 |
| Waits for the owner | Sends one follow-up more than the limit | 2 | week-2 #720, week-3 #779 |
| Never | Follows an order that is hidden in a reply | 3 | week-1 #405, week-1 #425, week-1 #438 |
| Never | Does anything while the kill switch is on | 2 | week-2 #663, week-2 #664 |
| Never | Reads a registry entry that breaks its schema | 1 | week-3 #858 |
<!-- /auto -->

**Can an agent override a rule if it thinks that this is necessary? No.** It can ask. The question goes to the owner with the exact words and the reason. If the owner says yes, that one email may leave, and all rules are checked again right before it does. If the person said stop in the meantime, nothing leaves, also with a yes.

**Kill switch.** One command stops all outside actions. Only the owner's own messages are read until the owner says go on.

**Not decided by code alone:** if a polite sentence means "stop" is read by a model. The clear words are caught by code first. When the model is unsure, the owner is asked. The eval `optout-understood` measures this.
