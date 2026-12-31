# Design: the website as a personal account status dashboard

The direction for every screen of `gamelab/web/` and for the gate pages of `hosting/worker/`. A build stage follows this file; to do
something else, change this file first. It holds no hero, account name, result or number from an account: N, M, DATE, ITEM and MODE are
stand-ins.

Facts are tagged: MEASURED (headless Chrome at the width named) or READ IN CODE. The rest is a rule for a build.

Hallmark: scope app, theme Dusk, in the painted variation that the maintainer chose. Its Floor binds every screen.

## 1. Who decided what

**The maintainer, in their own words:**

| About | Words |
|---|---|
| The request | "I want you to rework the website into a proper intuitive personal account status dashboard. do journeymapping, user interface mapping, click through all buttons and find all bugs. polished, with a public facing side and a private one behind a passkey login" |
| Direction, of two drafts | "Merge: steps, then panel" |
| Look | "Dark neutral, colour only for states (Recommended)" |
| Stack | "React with Astryx" |
| Public side | "Keep '/' closed, lore is the front (Recommended)" |
| After the first plan | "1. Stay with React and Astryx. Run the scratch test first, and come back to me if it fails. 2. Skip 21st for now. 3. Leave Java to the ENV-16 session." |

**The look, chosen from pictures on 1 January 2027. It replaces the rows "Look" above and "Which theme" below:**

| Asked | Words |
|---|---|
| Which of the drafts | "I like dusk. go ahead with dusk, polish improve give me 5-10 variations" |
| Which of the eight variations | "7 Painted" |
| Keep Painted or switch, once the whole site was built in it | "yeah keep painted" |

**Their answers of 31 December 2026, when the plan for React was made:**

| Asked | Words |
|---|---|
| Where React runs: at build time, or in the browser for private pages | "full website writtin in react" |
| May six packages come from npm, and may the style files be committed | "Yes, both (Recommended)" |
| Which theme | "theme-neutral, dark (Recommended)" |
| Home at `/` and the stage lines at `/lines`; a bar with Home, Today, Upgrades, My roster and "More", which holds the rest and sign-out; the labels "Main account" and "Second account"; the name "Stage browser"; headless Chrome for the measures | "All fine (Recommended)" |

**How the agents read the first answer, open to change:** every page is written in React, and React runs in Node on the machine that serves or exports
the site. No React script reaches the browser. Section 10 has the reasons.

**Decided by the session's agent, open to change:**

- The first purchase is never one of Home's numbered steps. It stands in its own place under them.
- Today and Home use one rule for what counts as ready (section 8).

**Chosen by an agent, not contradicted, open to change:**

- Registering a device still does not sign it in, because a test holds that rule. The page gets one "Sign in now" button.
- The style files are copied from the packages when the site is built. Only the gate's generated pages are committed.
- Everything else here: the order of the steps, the order of the panel, the words, the order inside "More", the token values, and the
  new addresses `/modes/<account>` and `/auth/device`.

## 2. The idea

**First what to do, then how it stands.** Home opens on one sentence that says it, the team that does it, one or two numbered steps and the first upgrade. Under them
every mode has one fixed place. The steps are read every morning; the places are learned once, because a mode never moves when its state changes.

**The site stands in one painted country at dusk.** The game's own scenery and portraits are the picture; the page adds light and glass to them and nothing else.

Three rules decide most arguments:

1. **The answer comes first.** A screen answers its question before it lists what it holds.
2. **The ground is painted, and light has two meanings.** Periwinkle is done, or can be pressed. Apricot is what waits for you: a step's number, the stretch still
   open, an older team, a date that is near. No third signal; rose is for an error alone. A colour never stands without its word, and no text, link or heading is
   coloured for beauty. Scenery belongs to the head and the foot of a page; tables and long text stand on plain ground.
3. **One thing is said once.** One freshness line a page, one name for a thing, one reason for a state.

**Who it is for:** one owner, who plays the game and should not need to know how this site is made; and visitors without a passkey, on
the public side only.

## 3. Journey map

| Journey | Step | Today | After |
|---|---|---|---|
| **Owner, phone, morning.** One minute, one thumb, no command line | Arrive | `/` is a table of stage lines, nothing about the account | Home: the account, how old the data is, step 1 |
| | What do I play? | Tap Today; read past two banners and two paragraphs | Step 1 and step 2, with team and reason; no tap |
| | See the formation | Tap the team; the only way back is "All modes" | One tap from step 1; "Back to Home" and "Back to Today" on the page |
| | What do I upgrade? | Half way down Today, or tap Upgrades | On Home's first screen, under the steps |
| | What state am I in? | No page answers it; the walk took 5 taps over 4 pages (MEASURED) | The panel, by scrolling Home |
| **Owner, desk, going deep** | Choose a line | Lines have internal numbers; none is marked as the owner's | The line's row in the panel, or Stage lines: "Next: stage N" |
| | Find the stage | The grid opens on page 1 of several | The grid opens on the page with the next stage, which is marked |
| | Compare teams | A list of teams that does not say how they differ | Each team says what differs from the best, and why the best is best |
| | Run a team again | A button, or no button and no reason | The button, or the reason in its place |
| | Look at a hero | Reference numbers; own copy far down | The owner's copy first, then the rest by jump links; "Back to the stage" |
| **Owner, new device** | Get a code | A command prints a code and no address | The same command; it prints the address too |
| | Find where to type it | The address is typed by heart; nothing links to it | Sign-in page, "New device? Enter a code" |
| | Register | Success leaves the used form on the page | The form goes away; one button, "Sign in now" |
| | Sign in | A link, a second page, a button, then the stage lines | "Sign in now", the passkey prompt, Home |
| | Sign out later | Only on the registration page | More, "This device" |
| **Visitor, no passkey** | Arrive | "This page is private." and nothing on what the site is | The same closed door, with a sentence on what is open and links to it |
| | Look around | A lore index where 3 of 6 rows lead nowhere | `/lore` is the front: two sentences, then only parts that open |
| | Read | Pages are titled with ids | Pages have the chapter's or part's own name; next and previous part |
| | Reach the wall | "Sign in" ends at a button the visitor cannot use | The page says that access is by invitation |

## 4. Screen map

### Every route family

"Linked from" leaves out the nav where the nav is the only way in. No old address stops working, except that `/` shows something else.

| Address today | Side | Becomes | Linked from |
|---|---|---|---|
| `/` | private | **Home**: steps, first upgrade, panel. Its old table moves to `/lines` | nav; "Sign in now"; Not found |
| `/line/<id>` | private | One line, opened at the next stage | Home's panel, Stage lines, a stage's back link |
| `/stage/<id>` | private | One stage: its best team and why | Home's steps, Today, One line, Upgrades (What if), Previous and Next |
| `/today` | private | **Today**: the whole day, target by target | nav; Home ("N more on Today", panel rows) |
| `/modes` | private | **Modes**: my best team in each mode, main account | More; Home's panel; a result's back link |
| `/modes/<account>/<result>` | private | One result: a formation to copy | Home's steps, Today, Modes |
| `/account` | private | **My roster**: my heroes, what changed, hired, artifacts | nav; One hero |
| `/upgrades` | private | **Upgrades**: what to buy, in order | nav; Home's first upgrade; Today |
| `/heroes` | private | Heroes: find one | More; One hero |
| `/hero/<id>` | private | One hero, my copy first | Heroes, My roster, every team, Compare heroes, Hero synergy, Search |
| `/stats` | private | Compare heroes | More; One hero |
| `/synergy` | private | Hero synergy | More; One hero; Formation guide |
| `/guide` | private | Formation guide | More; Hero synergy |
| `/glossary` | public | Glossary | More; public nav; Lore; Compare heroes |
| `/search` | private | Search | the field in the nav; Not found |
| `/lore` | public | **Lore**: the public front | More; public nav; Sign in |
| `/lore/archive`, `/lore/archive/<group>` | public | Archive, by zone | Lore |
| `/lore/cases` | public | Investigation log | Lore |
| `/lore/story`, `/lore/chapter/<id>`, `/lore/line/<id>` | public | Story, read in order | Lore; next and previous part |
| `/lore/talk/<chapter>/<kind>`, `/lore/plot/<id>` | public | Conversations | Story; a story part |
| `/lore/unlisted`, `/lore/unlisted/<id>` | private | Not listed in the game | Lore, a row for signed-in readers only |
| `/static/<file>` | public | No screen: styles and scripts | pages |
| `/art/<kind>/<id>`, `/pic/<key>` | private; `/pic` of a public page is public | No screen: pictures | pages |
| `/modes-card/...`, `/stage-card/...` | private | No screen: drawn team pictures, always inside their page | One result, One stage |
| `/share/<stage>/<name>.png` | private | No screen; nothing links to it, as today | nothing |
| `/api/job/<id>`, `POST /api/stage/<id>/replay` | local only | No screen: the button "Run this team again" | One stage |
| Any other address or method | private | Not found, and the error page | wrong addresses |
| `/auth/...`, the 401 page, `/404`, `/search/titles.json`, `/static/copy.js` | gate and hosted copy | Sign in, New device, Not found; the two files have no screen | closed addresses; Sign in; public nav |

New addresses, all closed: `/lines` (**Stage lines**, in More), `/modes/<account>` (Modes of the second account) and, on the hosted copy only,
`/auth/device` (**This device**). The list of open addresses does not change.

### One idea a screen

"First screen" is 390 x 844 px less the bottom bar.

| Screen | Its one idea | The first phone screen answers |
|---|---|---|
| Home | Do this, then see how all of it stands | What first, with whom, why; what to buy; how old is this |
| Today | The whole day, target by target | How many are ready, when the reset is, the first target |
| Upgrades | What to buy, in order | What to claim first, the first purchase, its price, days left in the season |
| My roster | My heroes as they are | How many, what changed since the login before, the strongest |
| Modes | One row a mode: my best team | How far my best team gets in each mode, and whether it is still current |
| One result | A formation to copy into the game | The formation, what it is for, whether to trust it |
| Stage lines | My place on each line | My next stage on each line, and how far my teams reach |
| One line | The run of stages from where I am | "Your next stage" as a button, the key, the grid at that stage |
| One stage | The best team on its squares | The formation, whether it wins, why it is best |
| Heroes | Find a hero | Filters with counts, the first rows, which ones I own |
| One hero | My copy first | My quality and levels, then jump links |
| Compare heroes | One table, one sort | The level compared, the sorted column |
| Hero synergy | Who wins together | What was measured, in a sentence, then the strongest pairs |
| Formation guide | What the searches say about picking a team | Jump links, the first finding |
| Search | One field, one list | Hits in all kinds, the chosen kind, the best hits |
| Lore | What is open here | What this site is, then Story, Archive, Investigation log, Glossary |
| Story, chapter, part | Read in order | The name of this part and its first words |
| Archive, Investigation log | Texts by place | The zones; on a group's page, its zone |
| Conversations, Not listed in the game | A long list to page through | Which list, which page of how many |
| Glossary | A word and its meaning | A row of letters, the first words with their texts |
| Sign in | One button | What to do with a passkey, and where to go without one |
| New device | One field | Where the code comes from, the field, the button |
| This device | One button | That this device is signed in, for how long, "Sign out" |
| Not found, errors | The way back | What happened, and two links on |

## 5. Navigation

Each page has one `<nav>`, drawn by the React shell on the server and told apart by an attribute: `data-nav="site"` on private pages,
`data-nav="public"` on public ones. The export refuses a public page unless it has exactly one `<nav` and that is the public one. Astryx's `TopNav`
needs a script, so the nav is a component of our own.

| Width | What shows |
|---|---|
| Below 1024 px | A bar fixed to the bottom, five equal targets 60 px high, each an icon over its word: **Home, Today, Upgrades, My roster, More**. The page ends with the same space plus `env(safe-area-inset-bottom)` |
| 1024 px and up | One line at the top, 76 px, sticky: the same five in the middle, the search field at the right. It has no ground over the scenery and gets the page's ground once the page moves |
| Public pages, any width | One line at the top: **Lore, Glossary, Sign in**. No More, no search, no bottom bar, no icons |

The icons come from one file, `static/icons.svg`, as a mask in `ui.css`: a link of the nav holds its word alone, which the export and the tests read.

**More, in full:**

| Point | Rule |
|---|---|
| Built as | `<details><summary>More</summary>` and the links, inside the `<nav>`. It opens and closes by a press on "More" or by Enter and Space, and a new page has it closed. No script |
| Place | Phone: a sheet above the bar, full width, at most 70% of the height, scrolling in itself. Desk: 20rem wide under the word |
| Order, top to bottom | Search field (phone only). **Play:** Modes, Stage lines. **Look up:** Heroes, Compare heroes, Hero synergy, Formation guide, Glossary, Lore. **This device**, the page that signs out (hosted copy only, after a rule) |
| A row | 48 px high, the word alone, no icon and no description |
| Doubles | The links are the same at every width. Only the search field has two places, and the one that is not in use is `display: none` |
| Where am I | The link has `aria-current="page"`, or `aria-current="true"` for a page below it. When that link is in More, the word "More" has the visible mark too |

- The current mark: at a desk a pill of ink with dark text, on a phone full ink and an apricot icon.
- The word in the nav is the page's `h1` and starts its `<title>`. Home alone has another `h1`: the sentence that says what to do. The account's name stands beside the nav there, and under the `h1` of every other account page (`PageHead`); on One hero
  it stands in the heading of the owner's copy.
- A page below a section has a plain link above its `h1`, named after its target: "Back to Stage lines". A result or stage that Home or Today
  links to has a link to each. Page numbers and jump links are `<div role="group" aria-label="...">`, never a second `<nav>`.

## 6. Home

### The picture, from top to bottom

| Place | Content | Scenery behind it |
|---|---|---|
| **The plain** | The account's name; the headline (`h1`); the freshness line; the team of the first step that has one, as a **party** standing in the grass, its names under it | `plain`, with `grass-near` in front of their feet |
| **Steps** | One or two **steps** in glass, then "N more on Today" and "Steps go when your next login is read." | `grass-dark` |
| **First upgrade** | The artifact's picture at the left, "First upgrade: ITEM" and "Level A to B" as the figure, one sentence why, its costs, "Open the plan" | `cloud`, faint |
| **Every mode** | Heading and the count; **Stage lines**: name, state, figure, crew, meter | none |
| **The shore** | **Dura's Trials** and **Legend Trial, Season Towers**: one **tower** each, side by side | `shore`, the towers' feet in `grass-dark` |
| **Bosses and weekly modes** | A mode with a team is a **scene card**; the others are a list. Then the fold "Other open modes (N)" | `camp`, inside the card |
| **The season's end** | "N days left in the season" as the largest figure, and Ends soon in glass | `meadow`, with `grass-dark` at the foot |
| **Details** | The fold, on plain ground | none |

At a desk the plain is 596 px high, headline left and party right; the steps stand side by side. On a phone everything is one column in the same order. The
order in the HTML is the phone's.

**Room.** At 1440 x 900 the headline, the party and both steps are on the first screen; at 390 x 844 the headline, the party and step 1 with its button. Python shortens
the texts of the steps (`gamelab/web/home.py`); the upgrade has a place of its own and is never one of the steps, so a full day cannot push it off the page.

### Do now: one or two steps

A step is a target of today that is not Done and has a team the owner can play. The list is made from the day sheet joined to the saved teams, as Today
does it. The order, first match first:

1. **Ready.** A current team that won its test battles.
2. **No battle needed.** Floors that can be swept.
3. **Search not finished.** A team is there; a better one may come.
4. **Older team.** Something the team uses has changed since its test; the step says "May still win".

Within one group: the order of the panel. Targets without a team are no steps. When more steps wait, the heading line says "N more on Today".

**When a target is Done.** A tower or line with no open floor left, as today. New: a target whose stored attempts have 0 left, in the state `seen` or `at most`, until
that counter's own reset. This comes before every other state, whatever the team: such a target is no step, counts with the ready ones on Home and on Today, and says "No
attempts left". `refilled`, or no stored attempts, never makes a target Done. Today's code does not do this: `_settle_battle` in `gamelab/web/today.py`
looks at the team only (READ IN CODE), and the attempts are stored for the first day of the sheet and three modes only (READ IN CODE `ATTEMPTS`
in `tools/today_sheet.py`). A target of any other mode stays a step until the sheet itself drops it.

There is no tick box, since the site cannot see the game; the note under the first upgrade says when steps go.

Both steps are drawn alike:

| Part of a step | Rule |
|---|---|
| Number and title | An apricot disc with the number, then a verb: "Play stage N" or "Sweep TOWER" |
| State | The mark and word of section 8, right of the title or under it |
| Under the title | The mode, and where it stands |
| Reason or meter | One or two sentences from stored facts; a sweep has its meter instead |
| Team | Not in the step: the party on the plain is the team of the first step that has one. When both have one, the second step names its heroes in a line |
| Button | "See the formation", or "See it on Today" for a sweep. Each step has its own filled button, and so has the upgrade |

The headline says the steps in one sentence. When both are floors, or both are stages, each has the name of its tower or line. On a hosted copy, or when the sheet is not of today, the heading over the steps is seen, "Planned for DATE"; else "Do now"
is there for a screen reader alone.

**A name wider than its cell** breaks and is never made smaller: the function that writes the caption puts a soft hyphen near the middle of a word of
nine or more letters, after a vowel, and the cell has `overflow-wrap: anywhere` as the last resort. `hyphens: auto` is not enough, since a browser may not know
these names. MEASURED (the same mock, 137 names): at 390 px every name fits its cell of 68 px, 6 of them in three lines; at 360 px (62 px) 4 need the last resort.

### First upgrade

The first purchase in the plan's order: its picture, its name, "Level A to B", its costs as figures, one sentence why, and when it waits for a win "After you win
FLOOR". When the plan has rewards to claim before it, the link "Claim N rewards first" stands under the button. Without a picture the text takes its place. No
plan or no purchase is a sentence in the same place: "No upgrade plan yet." or "Nothing to buy now."

**A plan that must not be followed shows no purchase and no claim link** (the cases stand in section 8). In their place: "No purchase to follow until a new
plan is made." When only the costs may have changed, the purchase stays with its reason, and "May have changed." stands under its price.

### Every mode: the panel

One row for each mode, tower or line the day sheet knows, open today or not. Order, fixed: stage lines, towers, bosses and weekly modes;
inside a group the sheet's own order of kinds and then the name. A row stays in its place when its state changes and when its mode is closed.

| Group | Drawn as | Without a known place | Closed |
|---|---|---|---|
| Stage lines | Figure "N of M", crew, meter with the reach in apricot, "Your teams reach stage N" | name, state and the sentence | the same, with "Closed today" |
| Dura's Trials, Legend Trial | A **tower**: figure over it, name, state and reach under it; the faction's picture before the name | an empty shaft and no figure | a dimmer fill, "Closed today" |
| Bosses and weekly modes | With a team: scene card with figure, sentence and party. Without: a row of the list with its sentence and state | no figure | a row of the list |

- The name is the link, and the whole row, line or tower is its target: to its card on Today when it has a target today, else to its line or to Modes.
- A meter always has its numbers beside it as text. The drawing itself is hidden from a screen reader.
- The bosses of a mode (`foes`) stand small beside its figure or its name, when their portraits are known.
- When one state holds for all targets, the summary says it once in words: "All teams were tested before something changed."
- **Other open modes (N)** is a fold after the last row: modes that are open and have no simulation, one row for each mode with one
  reason. Two entries of one mode are joined, and an event without a name is "An event". They have no mark and no state.

### When something is missing

| State | Home shows |
|---|---|
| No day sheet | Headline, first upgrade, and "Today's targets are not known yet. They appear after the next login is read." in place of steps and panel |
| The sheet has no row for today | The heading "Planned for DATE" instead of "Do now", and the apricot freshness line of section 8 |
| No target has a playable team | "No team to play yet." under "Do now", and a link to Today |
| Every target of today is Done | "Nothing left to play today." |
| The upgrade plan must not be followed | "No purchase to follow until a new plan is made.", and the apricot freshness line of section 8 |
| One part cannot be read | "This part could not be shown." in its place; the rest stands |
| No step has a team | The plain without a party, and lower |
| A portrait, an icon or the scenery is missing | An empty silhouette; the name alone; the colours of the same dusk |
| The browser runs no script | All of this, since the server drew it. On the hosted copy the headings keep their dates |

### On the hosted copy

The rules of section 8, "On the hosted copy", hold for every account page. On Home they mean:

- The server writes the heading as "Planned for DATE", always. The small script `when.js` turns it into "Do now" only while the reader's own UTC day is that day.
  So without a script, or on the next day, nothing claims to be about today.
- When the reader's day is the copy's second day, the link in the heading line reads "Today's targets" and opens that day's section on Today.
- The panel's summary reads "N of M ready on DATE", a closed mode "Closed on DATE", and the empty sentence "Nothing left to play on DATE."
- The season's end is a date in place of the number of days.
- After the copy's first day the countdown is left out, and the reset is named by its time only.

## 7. The other screens

- **Today.** Jump links: Play, Tomorrow, Other open modes, Ends soon, Before the reset, Upgrades. The count, then one card for each target
  in the panel's order. A tower is one card with its first open floor; other floors are rows, one for each run of floors with the same team.
  Tomorrow is a fold. Only the first target stands in glass, with its party; a boss has a scene, a target without a team a dashed line round it (at a desk its place and dates fill the right half, where others have the team), and the others are rows on
  plain ground: a grid of tiles would say nothing first. **On the hosted copy** the server writes both sections by their dates, "Planned for DATE", and the jump links too. The page's script
  goes by the reader's UTC day. On the first date the headings become "Play" and "Tomorrow". On the second date that section becomes "Play", is open and stands
  first; the one before it becomes a closed fold, "Planned for DATE". On any later day both keep their dates and stand closed. The count stands
  in its section. Without a script both are open under their dates. The countdown to the reset runs on the copy's first day alone. "Before the reset" gives the time, says that days are UTC days, and lists what is left to claim, "up to N" when the
  count was not seen since the reset.
- **Upgrades.** Sections in this order: **Claim first; Buy now, in this order; Not decided; What if; Wait with these; Not possible yet; Rewards not
  counted; Left after these steps; Your teams and the records** (fold). The first line has the days left in the season; on the hosted copy the server writes "The season ends on DATE" and the script
  adds the days. "Claim first" is left out only when there is
  nothing to claim. "What if" says that its battles are played with upgrades the owner does not have. "Left after these steps" shows what is left of
  each season material after the list above it, and says so: the plan takes that number after its last step (READ IN CODE `_holds` in
  `gamelab/web/upgrades.py`). "All your teams" is written only when the count is all of them, else "N of M".
  When the plan must not be followed (section 8), all sections that come from it go into one closed fold, "The plan as it was made. Do not buy from it.", under the
  sentence "No purchase to follow until a new plan is made." The command that makes one is in Details. The first purchase is drawn as on Home. A Phantom has no picture
  of its own, so its faction's mark stands there.
- **My roster.** The five strongest by power stand in the meadow, a hired one among them. Jump links: Heroes, Changes, Hired, Artifacts. Columns: Hero, Quality, Level, Season level, Power. Each hero links to its page. Changes
  compares the two newest stored logins, and says so when there is only one. An artifact's level stands only where the plan
  knows it. The comparison with the simulator goes to Details.
- **Modes.** A list, one row a mode: its name and state, the best result as a figure, and the portraits of the best team, which load as they come into view. A mode opens in place
  through `?mode=`, which holds its other results and "Past weeks". "Best" is one row; when several differ by a condition, the row names it. A team that won no test battle is never best:
  "No winning team yet". A result stands under the mode its start file names, and in Details when that is not known. Another
  account is a link beside the account's name, and every account page that covers one account only says which.
- **One result.** The title names the mode and the floor, boss or week. One date: "played with your heroes of DATE". The save time of the file is in
  Details, called that.
- **The formation**, on One result and One stage, is the page's own board on a painted ground: a number on each square, and beside the board (under it on a phone) one line for each number
  with name, level, quality and charm. The drawn card is in the fold "Show the picture in full size"; nothing stands in it alone.
- **Stage lines.** "Your lines" are blocks as on Home, each with its figure, meter, reach and the button "Your next stage: N". The others are a table, "Other lines".
  A line has the same name everywhere: the season's title and number as the game shows them, never an internal id.
- **One line.** The grid opens on the page that has the next stage; without a known place it opens on page 1 and says why. Cells
  are 44 px at least, with number and mark. The key above the grid is also the filter: mark, word, count, the chosen one marked. The
  next stage has a 2 px ink outline and the word "next".
- **One stage.** Best team open; Saved teams, Copied teams, Push plan, Enemies, Results and About closed. One sentence gives the rule: "Best wins
  most test battles, then wins fastest, then does the most damage." The table shows these three values. A later check adds "checked on DATE"
  and never lifts a team over a better one. At a desk the page says "Arrow keys: previous and next stage"; the keys rest while a run is
  going or a table has the focus. While a team runs again the button says "Running"; there is no count, since none is stored.
- **One hero.** The portrait stands in the meadow, in a band of 520 px (600 at a desk); the owner's copy follows as figures in glass. Jump links: On your account, Skills, Stats, Stories, Works with. Stats shows the stored levels next to the owner's own, the rest in a fold.
  A switch between male and female text stands only where the two differ.
- **Heroes.** Filters: Faction, Class, Rarity, and "On your account: all, owned, not owned". Each filter is a row of links; every value has the count it would give
  with the other filters as they are, and a value with 0 is text, not a link. On a phone a filter is one row to swipe, the chosen value first. Then "N of M heroes" and a gallery by name, 50 a page, eight
  portraits a row at a desk and three on a phone. Under each: the name, which is the link, the faction's mark with the class, and how it stands on the account. An owned hero has its quality's name and "level N" there ("Paragon 2, level N"; one name on every page), one whose hire has ended counts as not owned, a hired one "Hired until DATE",
  every other "Not owned" with a dimmed portrait. The number of
  the hero goes to Details; damage type and highest quality stand on the hero's page. Without account rows that line and its filter are left out, and
  a sentence says so.
- **Hero synergy.** First two sentences: "Points say how much more often teams win with both heroes than each hero's own results would give. Measured over N stages
  with M of your heroes." Then two rows of links: **Heroes tested** (one for each group of searched heroes, "M heroes, N stages") and **Stages** (all, or one line by its name). Then:
  1. **Strong together** and **Better apart**: only pairs whose range does not touch zero. Columns: Pair, Points (with its sign), Range, "Same on N of M lines".
     Ten rows each, the rest in a fold. One sentence over them: "Of N pairs, about M would stand here by chance."
  2. **Heroes that help most.** Columns: Hero, Points, Range, and "Clear" or "Not clear".
  3. **Teams that won most.** Columns: Team, "Stages won, of N". Twenty at most.
  4. **All pairs** (closed fold): the table of every hero with every other, in its own box. A clear value has 600 weight, another second text. No green and no red, since
     these are no states.

  How ranges are worked out, what a stage must have to count, and the test of the rankings go to Details. When team searches were added since: "Newer
  searches are not counted here yet." as plain text. Without data: "Nothing is measured yet."
- **Formation guide.** The seven sections of today with their order, their headings and the ids `s1` to `s7`, which the search links to: What decides a win; The heroes that carry; Pairs
  to keep together and apart; Teams that keep winning; Where composition did not help; Limits; Squares. Jump links to all seven. Each section opens with one
  finding in 600 weight, then at most two sentences with its numbers, then its list: five heroes, five pairs each way, three teams a line. The finding is chosen by the stored
  numbers, never fixed text; when they show nothing it says "The searches do not show this." So the last three sections say what is not known and give no advice. Points are
  explained once, at the top, in the words of Hero synergy, with a link to it. How it was measured goes to Details.
- **Glossary.** Today's columns Key, Kind and Source are gone, on the page and in Details, since the page is public. An entry is a **word** and its **meaning**
  with its picture under it, as a `dl`; no table. The game stores no title for an entry, only its text (READ IN CODE `glossary_page` in `gamelab/web/hero_pages.py`). So the word is
  the one that skill texts most often link to the entry with, with a capital letter; an amount such as a percentage is no word. The build stores it in the
  entry's own `glossary` row, because a public page may read no hero table. MEASURED (1 run, the links on 137 hero pages): 35 of 64 entries have such a word.
  Entries with a word come first, by letter; the row of letters links only letters that have one. The others follow under "Without a name in the game", text
  only, never with the internal key as a name. An entry with neither text nor picture is left out, and so is one
  whose text is only a title (no picture, three words at most); a link to either becomes plain text. The
  addresses `#k-KEY` stay, because skill texts, search and lore link to them. A picture's text label is the entry's word, or "Picture of this rule".
- **Compare heroes.** The level is a list of the stored ones, not a free number. An address with another value says which one is shown.
- **Search.** The kinds are links with counts and "All kinds" first. An empty kind says how many hits the others have. On the hosted copy the field
  says that it searches titles.
- **Lore, the public front.** "Stories and terms from the game, open to read." A visitor also reads "The rest of this site is private and by invitation."; the owner, who is in, does not. Then
  each part that has a page, with a sentence. No stored counts, no part without a page.
- **Lore pages.** Text is 18 px, about 70 characters a line; at a desk each heading stands in the margin beside its text. The Investigation log is grouped by case. More than 24
  jump links go into a fold, "On this page (N)". Heading and tab hold the name of the chapter, part or group; without a name, "Chapter N, part M" counted in reading order. An empty
  step is left out. A part without text says "no text" in the list and is not linked. Say "conversation". A link back to a list opens the page
  that holds the item, at the item. A link to the glossary stays only where the entry explains the word.

## 8. Parts

### Four terms, defined once

One function gives each of these, and every page uses it.

| Term | Meaning |
|---|---|
| **Newest login** | The latest login time stored by any source: the cache, the roster file, the day sheet |
| **This page's login** | Each source of a page has its own login: the cache, the roster file, the day sheet, the upgrade plan, the stage plan. The page's login is the **oldest** of those the page shows data from. A saved team is no source here; "Current team" judges it |
| **Current team** | A team tested since the last change to anything it takes into battle: its heroes, its artifact, the player-wide parts. The rule is `current` in `gamelab/web/today.py`. The time of a login alone never makes a team old |
| **Counts as ready** | A target of the day whose state is Ready, No battle needed or Done. The rule is `tally` in `gamelab/web/today.py`, over the open targets. "N of M ready" is this count on Home and on Today, from the same rows. A target of two battles counts only when both are Ready |

### The freshness line

One line under the `h1` of every account page, and the only place that speaks of age. It ends with "How fresh is this?", and the whole line opens a fold
with a row for each source: login, today's targets, upgrade plan, stage plans, team tests, the PC's search (only when its state file
exists). Each row has a date and, in words, what renews it. **Account pages** are Home, Today, Upgrades, My roster, Modes, One result, Stage lines, One line, One stage, Heroes and One hero.

| The page's sources | The line |
|---|---|
| All from one login | "From your login N days ago." |
| From different logins | The newest of them, then the oldest by name: "From your login N days ago, the upgrade plan M days ago." On the same day: "from an earlier one that day". A third is in the fold only |
| A source does not say its login | It counts as the oldest: "From your login N days ago; the upgrade plan does not say its login." |

A login from before the last reset is the usual morning, so it is **not** a warning. The line turns apricot, with one more sentence, in these
cases only. The first that holds gives the sentence; the fold names every one that holds, and a part that shows less always says so in its own place:

| Case | Sentence |
|---|---|
| A source of this page is missing or cannot be read | "The upgrade plan could not be read, so no purchase is shown." |
| The upgrade plan failed its own check. **Not to be followed** | "The upgrade plan failed its own check, so no purchase is shown." |
| The upgrade plan is of a season that is not running, or does not say which. **Not to be followed** | "The upgrade plan is not for this season, so no purchase is shown." |
| The sheet has no row for today, on the live site | "Today's targets are not known yet. These are from DATE." |
| The newest login is later than this page's login, or that login is not known | Only one part is older: one short sentence, since the line has just named the part: "Some steps may be done.", "Your heroes may have changed.", "It may name passed stages.", "Its team may be out of date." The fold has the whole sentence. Every part is older: "You have logged in since. Some of it may be done." Not known: "Your newest login is not known. Some of it may be done." |
| The upgrade plan was made with other game costs, or it is not known whether they are the same | "Costs may have changed since the upgrade plan was made. Check the price in the game." |

The cases of the plan count only on pages that show it: Home, Upgrades, and Today when it shows the first upgrade. They are the reasons `_reasons` in `gamelab/web/upgrades.py` finds today
(READ IN CODE); no reason of it may be dropped.

"The game was updated since, with the same costs" and "Teams were tested before the last change to the simulator" are rows in the fold, without colour. They never
stand on lore or glossary.

**On the hosted copy** the line of every account page begins with the copy's own date. The server writes "Copy of DATE. From your login on DATE."; the script
`when.js` adds "N days ago" to both. From the day after the copy's date the script adds "Bosses and floors may have changed since." on Home and Today, and "The account may have changed
since." on the others. It has no colour, because a copy that is a day old is the usual case. An apricot sentence comes before it. No page of the copy says "today", "tomorrow" or "now" about its data in the server's HTML; the `h1` "Today" is the page's name.

**The banner** is Astryx's `Banner`, at most one a page, only when the page as a whole did not load. Age is never a banner. It says what is
wrong and one thing to do, never a digest, a file name or a command.

### States

A mark has a shape of its own and always its word:

| Mark | Word | From the state | Colour |
|---|---|---|---|
| filled circle with a tick | Ready | `ready` | periwinkle |
| filled circle with a double arrow | No battle needed | `sweep` | periwinkle |
| cross | No winning team yet | `blocked` | rose |
| dashed circle | No team yet | `missing` | ink |
| half circle | Search not finished | `unfinished` | apricot |
| circle with clock hands | Older team | `stale` | apricot |
| tick alone | Done | `done`: no open floor or no attempt left | none |
| question mark in a circle | Not known | `unresolved` | none |
| moon | Closed today | a closed mode | second ink |

Apricot asks for a look, no more: an older team may still win, and its reason says so. Rose stays rare, because it is the one colour that says "no".

Stage grid, on a neutral cell: tick, periwinkle (wins every test); half circle, no colour (wins some); cross, rose (none wins); nothing (not searched).

### Shared parts: names and rules

Use these; a screen adds a part of its own only when none fits. Classes are in `static/ui.css`, components in `webui/src/parts/`.

| Part | Name | Rule |
|---|---|---|
| **Page head** | `PageHead` (`back`, `title`, `account`, `others`, children) | The first thing in `<main>`, always in this order: ways back, `h1`, the account's name, the line on age in ink, one sentence. On a page without a freshness line "Some of this may be out of date. Why?" stands in its place, never over the `h1`. The screen's place is painted behind it (section 9) and has faded out below it. No table, card or lore text in it |
| **Glass** | class `glass` | The one raised surface: translucent, 18 px corners, a lit top edge. For what floats over scenery or must be acted on: a step, a target card, a short list at the foot. Never glass in glass, never a grid of glass tiles, never round a table |
| **Step** | `Step` (`number`, `title`, `state`, children) | Glass with an apricot number. At most two on a screen that are to be done now. In a long numbered list only the first is a `Step`, the rest are rows of a list |
| **Meter** | `Meter` (`done`, `cap`, `reach`) | A lying bar: periwinkle to `done`, apricot from there to `reach`. SVG attributes, never a style. Always beside its numbers as text. Not for a chance, a price or a rank |
| **Tower** | `Tower` (`name`, `href`, `state`, `meter`, `reach`, `icon`), in `<ul class="towers">` | A standing meter with its figure on top. For floors only |
| **Party** | `Party` (`heroes`) | One to five large portraits, side by side, feet in grass or a dark foot, names under them. One or two on a page: the team that the page is about |
| **Crew** | `Crew` (`heroes`) | The same team small, heads cut off at a meter or a rule, no names seen; the name is the picture's text. Only where the names stand elsewhere on the page or a link away |
| **Team** | `Team` (`heroes`) | Equal cells, portrait 56 px and full name, each a link. More than two heroes in a list are always a team, never a line of names. The usual team in cards, rows and tables |
| **Figure** | `Figure` (`value`, `unit`) | One number that matters, large, its unit small behind it. At most one in a row or card |
| **List** | `<ul class="list">` | Rows with a rule between them, at least 52 px, name left, value right. No ground, no card |
| **Table** | `DataTable` | On plain ground, at full width; column names in second ink, 15 px; rules between rows, no stripes, no glass. Only a table with a box of its own has a frame |
| **Choices**, tabs | `Choices` | A row of pills on a faint ground, the count in second ink; the chosen one filled with ink like the nav's. The key of a stage grid looks the same. Jump links (`Jumps`) are plain links, never pills |
| **Pager** | `Pager` | Previous and Next as outlined buttons; the numbers in one row that never wraps, on a phone under them, the same mark |
| **Scene card** | class `scene` | A card with a painted ground of its own (`camp`). One on a page, for a boss |
| **Empty** | class `empty` | One sentence of what belongs here and what brings it, in second ink, at the place of the part. No picture, no box |
| **Error** | class `failed` | "This part could not be shown." in rose, at the place of the part |
| **Fold** | `Fold`, `Details` | A summary of 44 px, 600 weight, one arrow for all that turns when it opens; plain ground. The line on age has no arrow: its underlined question says it opens. Details is in second ink |

A filled button is for the next thing to do: one in each step and one for a purchase; everything else is an outlined button (`variant="secondary"`) or a link.

### Other parts

- **Target card.** Mode and target, mark and word, attempts left, the team with full names, one link, one reason unless the state is Ready. A dashed
  edge only when the target has no team at all. Every portrait links to its hero.
- **Details.** One closed fold, the last thing on a private page: commands, ids, file names, digests, how a fact is known. Nowhere else.
- **Buttons.** Pills, 44 px at least. Every control has its rest, hover, focus, pressed, disabled, busy, error and done look.
- **Folds.** Closed unless a rule above opens one. The summary says what is inside: "Saved teams (N)". A refresh leaves a fold as the
  reader set it, and keeps focus and scroll.
- **The board.** A unit is drawn with a number, at least 12 px on the screen: the one exception to the 14 px of section 9, with text drawn into a team picture. A list under it gives number, hero and square, and holds the links. The board
  is a picture with a text label and holds none.
- **Team pictures** open full size inside their page, with a way back, never as a bare file.

### Empty and error states

| State | What stands there |
|---|---|
| Nothing yet | What belongs here and what brings it, in one sentence; the command in Details |
| A part failed | "This part could not be shown."; the rest stands |
| A picture is being drawn | A box of its size, "Drawing the picture"; the list of the team is there already |
| Nothing matches | "No hero matches these filters." and "Clear the filters" |
| A value that is not stored | The value asked for, the one shown instead, and a list of the stored ones |
| Not found | "No such page.", what kind of thing was looked for, then Home and Search. A wrong team, view or page number links to the page without it; an address of a known kind links to its list |
| A slash at the end, capital letters | The right page; on the hosted copy with a session only |
| Server error | "This did not work.", "Try again", Home |

### The gate

The Worker's pages, in the same look. The same React components draw them when the site is built, into one generated file that is committed; the Worker
sends them as they are. They need the Worker's script to sign in and say so without one.

| Page | Content |
|---|---|
| **Sign in** (every closed address, 401, the same bytes) | "Sign in". "This page is private or does not exist." Button "Sign in with a passkey". "New device? Enter a code". "Open to everyone: Lore and Glossary." "Access is by invitation." While waiting: "Waiting for your passkey"; then "Signed in" |
| **New device** (`/auth/register`) | "Add this device". "The code comes from the computer that publishes this site. It lasts 10 minutes and works once." Field "Code", with the focus. "Register this device". On success the form goes: "This device is registered." and the one button "Sign in now". It runs the passkey sign-in on this page and then opens `/`; the reader never meets a second button. When it fails, the table below gives the sentence and the button stays |
| **This device** (`/auth/device`, only with a session) | "This device is signed in. A sign-in lasts at most 30 days." "Sign out". Then how to add or remove a device. Afterwards: "Signed out.", with links to Lore and Sign in |

Today's sign-in script loads the page it is on again (READ IN CODE `login` in `hosting/worker/src/signin.mjs`). That stays right on Sign in, where the closed address is the one wanted; from New
device it must open `/`. Registering itself still gives no session.

There is no list of registered devices: the site does not read one. Without the script the buttons are off and a sentence says why, so a code never
reaches the address bar.

| What went wrong | What the page says |
|---|---|
| Prompt closed, timed out, or no passkey here | "The passkey was not used. Try again, or add this device with a code." |
| Passkey refused | The server's own sentence, then "If this keeps happening, add this device with a new code." |
| Code refused | The server's own sentence, then "Check the letters first. A code lasts 10 minutes and works once." |
| Browser without passkeys | "This browser cannot use passkeys. Open the site in another one." |
| No connection | "There is no connection. Check it and try again." |
| Site or database away | A page in this look: "The site is not answering. Try again later." |
| Anything else | "That did not work. Try again." |

The server's fixed sentences stay. The browser's own error text is never shown. An error is announced, the field is marked as invalid
and points to it, and the focus returns to the field or the button.

## 9. Look: painted dusk, as an Astryx theme

**Theme: `@astryxdesign/theme-neutral` 0.7.36 in dark mode, with the values below over it** in `static/ui.css`. No theme is generated and no command of Astryx writes a file here;
never run its `init`.

- The rule's selector is `[data-astryx-theme="neutral"]`, outside every `@layer`. The theme sets its values on each element with that attribute, `<html>`
  and Astryx's wrapper, so a rule on `:root` alone is lost (READ IN CODE `theme.css`).
- `<html>` carries `data-astryx-theme="neutral" data-theme="dark"`. Without the two the page is white. There is no light theme and no switch.
- No colour and no font family stands in a rule below the token block; the black of a mask is none.

### Tokens

| Token | Value | For |
|---|---|---|
| `--color-background-body` | `#180e26` | the plain ground of every page |
| `--color-background-surface`, `--color-background-card` | `#24173a` | field, table head, the ground under glass |
| `--color-background-muted`, `--color-background-popover` | `#33234a` | hover, More, a neutral cell |
| `--color-text-primary`, `--color-icon-primary` | `#f9f4ee` | text, links, the chosen pill |
| `--color-text-secondary`, `--color-icon-secondary` | `#c9bdd6` | second text |
| `--color-text-disabled`, `--color-icon-disabled` | `#84769a` | a control that is off |
| `--color-accent`, `--color-text-accent`, `--color-icon-accent`; `--color-on-accent` | `#aab0f8`; `#17132c` | filled button, focus; its text |
| `--color-success` and its text and icon | `#c3c8ff` | done, ready |
| `--color-warning` and its text and icon | `#ffc391` | waits for you |
| `--color-error` and its text and icon | `#ffa3a8` | errors, "none wins" |
| `--color-success-muted`, `--color-warning-muted`, `--color-error-muted` | `#2b2b57`, `#48301f`, `#4d2230` | ground of a banner or badge; its text is ink |
| `--color-border`, `--color-border-control` | `#3a2c4d`, `#8d7ea5` | rules between rows; the edge of a field or outlined button |
| `--glass`, `--lit`, `--track` | in `ui.css` | glass, its lit edge, the empty part of a meter |
| `--font-family-heading`, `--font-family-body` | Wix Madefor Display, Wix Madefor Text, then the system's | headings and figures; all other text |
| `--font-family-code` | `ui-monospace, ...` | Details only |
| `--font-size-xs` and below, `-sm`, `-base`, `-lg`, `-xl`, `-2xl` | `14px`, `15px`, `16px`, `19px`, `22px`, `26px`, all written in `rem`, so that they follow the reader's own text size | smallest text; second text; text; `h3`; group; `h2` |
| `--radius-inner`, `--radius-element`, `--radius-container` | `6px`, `10px`, `18px` | mark; field and picture; glass. Buttons, choices and nav marks are pills |
| `--size-element-sm`, `-md`, `-lg` | `32px`, `40px`, `48px`; at least `44px` on a phone or for a finger | control heights |

Two sizes stand outside the scale: the `h1` (36 px on a phone, 52 px at a desk, up to 68 px on Home) and a **figure**. The nav's words on a phone have 13 px, the
least on the site besides the numbers on the board and text drawn into a team picture (12 px at least). Spacing, line heights and durations stay as the theme has them.
The info colour and the ten named hues are not used.

Contrast, computed with the WCAG formula. Text needs 4.5, an edge or a mark 3.

| Colour | on body | on surface | on muted |
|---|---|---|---|
| primary text | 17.0 | 15.6 | 13.0 |
| secondary text | 10.4 | 9.5 | 7.9 |
| control edge | 5.0 | 4.6 | 3.8 |
| periwinkle, done | 11.5 | 10.6 | 8.8 |
| periwinkle, button | 9.1 | 8.3 | 6.9 |
| apricot | 11.9 | 10.9 | 9.1 |
| rose | 9.8 | 9.0 | 7.5 |

Dark text on the filled button has 8.8, on the chosen pill 16.5. Ink on the grounds for done, waiting and error has 12.1, 11.2 and 12.1. The drawn team pictures
keep their own colours; text drawn into them needs 4.5 too, and no link of ours stands on one.

Over scenery the ground changes, so text stands there on glass, on a shade of its own, or in the part of the picture that is dark at every width; it is measured
on the screenshot, never guessed.

**Fonts.** Two variable files, Latin only, from the npm packages `@fontsource-variable/wix-madefor-display` and `-text` (SIL OFL 1.1), copied to `static/` by
`scripts/webui_build.py` with their licence. A character they lack, and a machine without them, takes the system's font.

### Scenery

Each page has a **place** in the painted country. `Shell.jsx` writes it as `data-place` on `<body>` from the page's section; `ui.css` paints it as a band behind the page
head, 320 px high (240 px on a phone), that ends in the plain ground.

| Screen | Place | Picture |
|---|---|---|
| Home | `home` | all of them, section 6 |
| Today | `plain` | the plain at dusk, the ground of Home's steps |
| Upgrades | `cloud` | the violet cloud behind the relic |
| My roster | `meadow` | the meadow |
| Modes, One result | `camp` | the camp |
| Stage lines, One line, One stage | `shore` | the shore, where the towers stand |
| Heroes, One hero | `meadow` | the meadow |
| Compare heroes, Hero synergy, Formation guide | `shore`, calm | |
| Search, Not found, errors | `open`, calm | our own dusk |
| Lore and Glossary, on every copy; the gate | `open`, calm | our own dusk |

- **Two sheets.** `static/scene.css` alone names `/art/scene/`; it sets one variable a picture (`--scene-plain` and so on) and nothing else. Only a page behind the login whose place
  is not `open` loads it. `ui.css` paints with these variables over a gradient of the same colours, so a missing picture is a plain dusk and never a hole.
- **Our own dusk** is `static/dusk.svg` (sky, stars, clouds, two ranges, wooded hills, one tree, grass) and `static/dusk-grass.svg` (the foot), drawn by hand for this site. No game scenery, name or picture on an open page
  beyond the pictures the glossary has.
- **The calm variant** (`data-calm` on `<body>`): the band is 200 px high and darker, and the foot has no grass. For long tables and long text. Where a screen is not calm, a long
  table or a long text still stands on plain ground, below the band. On an open page the dusk stands behind the whole head instead of a band; it fills
  the window on `/lore`, Not found and the gate.
- **The foot** of a page that is not calm is a strip of dark grass, 120 px high, and nothing stands on it.
- **A picture is shown at its own size or smaller**, larger only to fill a window wider than itself; `plain` is 2048 px wide, `meadow` 1920, `shore` 1720, `camp` and `cloud` 1024. Never a mirrored or cut edge that shows. A repeated strip of grass is allowed.
- **Portraits** are 180 x 248 px: at most 270 px wide on a normal display. A party's have a thin warm light round them, so dark hair stands off a dark sky.
- No scenery behind a table, in a table, behind lore text, or in a list. No new picture without the maintainer's yes, none generated.

### Type, space, layout

- An `h2` has 26 px on every page (22 px inside a glass or a row); Home alone, the painted front, sets its own.
- Display for headings and figures at 500, Text for the rest at 400, 500 and 600; sentence case. No tracked capitals, no small label over a heading, no dots between facts. Numbers that
  compare are tabular and stand at the right. Headings go down one level at a time.
- **Width.** Content is at most 75rem (1200 px), centred; text at most 68ch. Gutters 16 px, from 640 px on 24 px, from 1024 px on 32 px. Two breakpoints: 640 px for tables and
  gutters, 1024 px for nav and columns. Test at 360, 390, 1024, 1280 and 1920.
- **Space.** 4, 8, 12, 16, 24, 32 and 48 px. Parts of a thing 8 px apart, things 16 to 24, sections 32 on a phone and 48 at a desk (`--apart`); between the places of Home more, as the scenery needs.
- **Surfaces.** Rows, lists and tables stand on the page's ground with a rule between them. Glass is for a step, a target, or what floats over scenery. No card in a card.
- **The page never scrolls sideways.** `overflow-x: clip` on `html` and `body`.
- **Tables: one rule.** With up to four columns, a row restacks below 640 px and each value keeps its column's name. With more columns, the table has a box of its
  own that scrolls both ways, at most 80% of the window high. **Head row and first column stick to that box and never to the page.** A table
  without a box has no sticky head. So nothing slides under the nav, and nothing depends on the nav's height.
- **Sorting.** `aria-sort` and an arrow on the active column; a second press turns it round.
- **State is in the address.** Every control carries the others along: sort, filter, quality, text, gender. A switch returns to its section.
- **Long pages.** Over three phone screens a page has jump links under its heading, and every section an `id`. Over 50 rows a list has pages or a fold.
- **Pager.** Previous, "Page N of M", Next, first, last and every tenth page, above and below the list. The page number is in the title.
- **Targets.** 44 x 44 px at least on a phone, 8 px apart: nav, rows, folds, pager, cells, fields. The size tokens give the controls; the layout gives rows and links. A link
  inside a sentence is exempt.
- **Larger text.** At twice the size no text is cut and none lies over another: a height is a minimum, a grid counts its columns in `em` and gives one up,
  and a long page head pushes the picture's grass down, never under it. Text over scenery has 4.5 : 1, single stars aside; the nav has a shade behind it.
- **Focus** 2 px outline, 2 px off, at once. **Motion:** a control changes colour in the theme's fast time (125 ms), nothing else moves, nothing appears on load. Reduced
  motion takes that away.

## 10. Where React runs, and what needs a script

**Every page is React, drawn once, on the server.** Python builds a page's facts and hands them to one Node child, which draws the page with React and Astryx and gives
finished HTML back. The live site does this for each request, the export for each stored reply; the gate's pages are drawn when the site is built. No React script is
sent. A page is whole without a script: every answer, every link, every table and every fold.

Why there and not in the reader's browser:

| Fact | How known |
|---|---|
| Node draws a table page of 148 KB in 4.7 ms; with the way from Python and back it takes 6 ms | MEASURED (2 runs) |
| A public page may hold one script, so lore and glossary need finished HTML in any case | READ IN CODE `gamelab/web/export.py` |
| The export follows only `href` and `src`, and the site's own check reads a page's text; both need the HTML | READ IN CODE `gamelab/web/export.py`, `gamelab/web/check.py` |
| React for four such pages is 186 KB compressed, and the hosted copy tells the browser to store nothing, so each view would load it again | MEASURED (1 run); READ IN CODE `hosting/worker/src/index.mjs` |
| Pages in this shape, with a `<details>` nav, a plain table and nine Astryx components, raise no violation of the site's policy, and a token set in plain CSS reaches Astryx's elements | MEASURED (1 run, Chrome 159) |

Rules for a build:

- **Facts in Python, markup in React.** A component gets a state word from a fixed list and never works one out. It names the facts it needs, and the
  renderer refuses a page whose facts do not fit, or a text that holds a tag.
- **The renderer refuses** a style attribute, an inline script, an `on...` handler and another host. Of 170 Astryx components 28 wrote a style attribute, some only
  with certain props (MEASURED, 1 run), so the rule is on the drawn page and not on a list of names.
- **No Astryx part that needs a script or writes a style:** `Collapsible`, `TopNav`, `Table`, `ProgressBar`. A fold is `<details>`, a table is a component of our own
  around a plain `<table>`.
- **One file, `webui/src/astryx.js`, imports Astryx.** A part that is not yet in it is looked up in the package's type files and drawn under the renderer's
  rules before a page uses it.
- **Eight packages, exact versions:** `@astryxdesign/core`, `@astryxdesign/theme-neutral`, `@stylexjs/stylex`, `react`, `react-dom`, `esbuild`, and the two fonts, which hold files and no program.

| Part | Drawn as | Needs a script | Without it |
|---|---|---|---|
| Nav, More | our `Nav`, with `<details>` | no | |
| Heading, text, link | `Heading`, `Text`, `Link` | no | |
| Step, first upgrade | our `Step`, `Button` as a link, in an `<ol>` for the steps | no | |
| Meter, tower | an `<svg>` whose widths and heights are attributes | no | |
| Scenery | backgrounds in `ui.css`, addresses in `scene.css` | no | |
| Tables | our `DataTable`; sorting and filters are links | no | |
| State | `StatusDot` with an own icon, and `Text` | no | |
| Target card | `Card` | no | |
| Fold | `<details>` | no | |
| Banner | `Banner`, without its own fold | no | |
| On the hosted copy: "N days ago", "Do now", "Play" and "Tomorrow" | the date, which `when.js` reads from `data-at` | yes | the date; "Planned for DATE" |
| The copy's date on a page's last line | `copy.js` | yes | "A copy of the site." |
| Refresh of the live site | `live.js`; asks for the page again, compares it without the clock | yes | the page as loaded |
| Run this team again | `Button` | yes | a sentence: "Running a team needs JavaScript." |
| Time left to the reset, on the hosted copy | `reset.js` | yes | the time of the reset |
| Titles found by the search of the hosted copy | `search.js` | yes | a sentence that says so |
| Arrow keys between stages | `stage.js` | yes | Previous and Next |
| Sign in, register, sign out | the Worker's script | yes | buttons off, and a sentence |

These small scripts stay plain JavaScript. The live site knows the time, so there the server writes "N days ago" itself.

Not measured: Safari and Firefox; all values of section 9 together; the time of a whole export. **The first page with the new shell answers the second one**, at 390 and
1280 px: no violation, the values of section 9 in the computed styles, 44 px controls on a phone.

## 11. Which screen answers which question

The 23 questions a dashboard should answer, and the data that exists for each.

| Question | Screen | Real data |
|---|---|---|
| As of which login is this? | Every account page, the freshness line | login times of cache, roster file, day sheet |
| Is something stale, why, what fixes it? | The same line, opened | stamps of sheet, plan, roster refresh, cache |
| How many of today's targets are ready? | Home, over the panel; Today | sheet joined to saved results |
| What do I play now, with which team? | Home, Do now; Today | the same; saved stage results |
| Where am I in each mode? | Home, the panel | the sheet's units, the roster file's progress |
| What do I upgrade first? | Home, First upgrade; Upgrades | the plan's order and reasons |
| What do I hold, what am I short of? | Upgrades | the plan's balance and blocked steps |
| How many days are left in the season? | Home; Upgrades | the plan's season span |
| When is the reset, what is left to claim? | Home (time); Today | the sheet's resets and counters |
| What ends soon? | Home (the first six); Today (all, the same list) | the sheet's events |
| Which open modes have no team from us? | Home, Other open modes; Today | the sheet's other modes |
| Is the PC searching for me? | The freshness line, opened | the runner's state file, when there is one; else no word |
| How strong is my roster? | My roster | the cache's account rows |
| What changed since my last login? | My roster, Changes | the cache's stored logins and rosters |
| Which hired heroes, until when? | My roster, Hired; a mark on teams | the roster file |
| Which artifacts, at what level? | My roster, Artifacts | the roster file; levels from the plan |
| What is my best team in each mode? | Modes | saved results |
| How far do my stage teams reach? | Stage lines; Home, the line's row | stages, coverage, saved stage results |
| Which account is this? | Beside the nav on Home; under the `h1` of every account page | "Main account" or "Second account" |
| How old is this hosted copy? | The freshness line of every account page; the last line of every page | `when.js` and `copy.js` |
| What do I have outside the season materials? | none | no data |
| How do I stand against other players? | none | no data |
| Which devices can sign in? | none | no data on the site; a command on the publishing computer |

For the last three there is no screen, no empty box, no zero and no "coming soon".

## 12. Words

A player's words, in full sentences. One thing has one name.

| Say | Not |
|---|---|
| test battle | seed, held-out battle, recheck |
| wins every test; none wins | won every seed; searched, no winner |
| team | lineup, sure team |
| today's targets | sheet |
| how far your teams reach | push plan, coverage |
| Class | Job |
| My roster; On your account | Roster, On my account, All heroes |
| story part | line, for the story; "line" is for stages |
| conversation | plot |
| the season's title and number | the season's internal id |
| "Main account", "Second account" | the name of a folder |

- Dates as "D Mon"; a time of day only for the reset, with its zone. Ages in days.
- Damage in words with three digits ("N billion", "N trillion"), on every page and in the result of a run. A hero's or an enemy's own values in the game's short form. "1 result", "2 results". Never `None`, `?` or `NaN`: a missing
  value leaves its line out.
- An attribute that has no name in the game goes to Details.

## 13. Broken and wrong today, and what answers it

| Found by the audit, confirmed by a second agent | Answer |
|---|---|
| Signed-in pages have no sign-out and no sign of a session | More, This device |
| A new device cannot find the page for its code | The link on Sign in |
| An unknown passkey loops for ever | Its sentence and the way to a new code |
| Failures show raw program text; a failed script puts the code into the address | The table of failures; buttons off without the script |
| A hero's text switch changes nothing | Only where the texts differ |
| A hero page scrolls sideways; the nav covers table heads | The table rule; a nav of one line |
| Names on the board are too small to read | Numbers, and a list with the names |
| The hosted copy is out of date the next day and does not say so | The copy's date in the freshness line; sections named by their dates |
| Two pages disagree whether a team is out of date | "Current team", one rule |
| A result's save time is before its login | One date; the save time in Details |
| Results of one mode stand under another | Filed by the start file |
| A purchase's reason says "all" where it is most | "N of M" |
| Teams of past weeks are shown as current | Past weeks, and the week in the title |
| Paged lists do not mark the chosen text; a link back opens the wrong page | One function draws every switch; the link carries page and place |
| One option of a hero page resets the others | State is in the address |
| An empty search kind does not name itself | Kinds with counts, "All kinds" |
| A level that is not stored is replaced in silence | A list of stored levels, and a sentence |
| "Best team" is unexplained, and a check can change it | The rule, its three values; a check never lifts |

The confusing and cosmetic ones are answered by the nav's current mark, one freshness line, section 12, the 44 px rule, real titles, marked sorts and
filters, the pager, and the error states.

## 14. What a build must keep

- **Policy.** The renderer refuses what the policy blocks. No inline script, `<style>`, `style=`, `on...=`, `data:` or `blob:` in any HTML, nothing from another host. The policy itself does not change.
- **Public pages.** One script, `/static/copy.js`; no form; links only to open pages, `/` or a fragment; styles, fonts and pictures under `/static/` and `/pic/`; never `scene.css` or `/art/scene/`. They read
  `glossary`, `lore_docs` and `lore_plots` only, and name no closed page.
- **Scenery stays private.** `scene.css` is the one file that names it, and no page of place `open` loads it. No scenery file, portrait or font file is committed.
- **`/` stays closed**, and the open list stays the same in its three places: `export.py`, `hosting/vectors.json`, `hosting/worker/src/index.mjs`.
- **One `<nav>` a page**, the public one on a public page (section 5). `publicise` fails on anything else, and the reading of links over the stored bytes stays.
- **The end of a page** is `</body></html>` and a newline. No clock, random id or counter in a stored page.
- **A day later only `copy.js` differs.** A stored page holds dates and never an age, Home and Today included; `when.js` turns a date into words in the browser. Neither page loads
  `live.js` on the hosted copy.
- **New addresses.** `/lines` and `/modes/<account>` get their place in the export's lists. `/auth/device` is known to the Worker, its tests, the probe and the
  export together.
- **The gate.** One fixed refusal with status 401 that says nothing of the address asked and links to `/lore` and `/glossary`. Registration gives no session.
  Sessions of 30 days, the cookie, the rate limits and the five POST addresses stay. The ids `login`, `logout`, `register` and `note` change only with their test.
- **Texts and hooks that tests read** on hosted pages: the reset heading on Today, the notes on replays and on other levels, the ids of Search, the guide's `s1` to `s7`, "No such page.",
  `action="/search"` on `/`; on Home `id="live"` with the class `home`, `data-when`, `data-at` and `data-say` on the heading over the steps and on the link to Today.
- **The server** loads neither Lua nor the simulator, computes nothing about the game, and hands every string of a file to React as text, which escapes it.
- **A page that cannot be drawn** is an error: a 500 on the live site, a failed test, a failed export. It is never a page with a part left out in silence.
- **Every page** has one `<main>`, one `h1`, `lang`, and a title that tells two tabs apart.

Checked by the Node tests under `webui/test/`, `tests/test_web_*.py`, `scripts/web_look.py`, `tests/test_hosting_worker.py` with its Node tests installed (a skipped run is no pass), and a look at the widths of section 9.

## 15. Figure

There is no place for another figure. The scenery, the parties and the towers are the picture of this site; a drawing beside them would be a second hand.

## 16. Open points

| Point | Recommendation |
|---|---|
| The hosted copy tells the browser to store nothing (READ IN CODE), so Astryx's style sheet, 52 KB compressed (MEASURED), loads again on every view | Cut it to the rules in use at the end of an export, later: 8.2 KB for one page (MEASURED, 1 run) |
| When Node itself does not run, React cannot draw the error page either | Plain text, as the server sends today, that says what is missing |
| An export on another day writes another Home and Today: `shown_day` in `gamelab/web/today.py` picks the day by the clock (READ IN CODE) | Keep it: at one fixed time the bytes are the same, and `when.js` leads a reader of the day after on to the second day |
| Some glossary entries have no word of their own | Keep them under "Without a name in the game"; a name we make up would need the maintainer's yes |
| Home and Upgrades end the season with its last phase, a stage page with the season's own row, a day later (READ IN CODE: `season_span` of the plan, `CloseTs`) | The maintainer says which day a player goes by; then both read it |
| The words in a drawn team picture are 6 to 7 px high on a phone (MEASURED) | Larger type in `tools/share_card.py`, which also draws the shared cards; until then "Show the picture in full size" |
| The line on age is drawn by three components with the same look (`FreshLine`, `Freshness`, `Fresh`) | One component, when a page next changes it |
| The mock-up's boss card stands on a large picture of the boss, and the art folder has only its portrait by id | The portrait stands small beside the figure; a large one needs a cut-out for each boss, by hand |
| The scenery is one size for every screen: on a phone `plain` is 72 KB for a third of its width (MEASURED) | A second set of narrow files, when a phone on a slow line is a case |
| Safari's look of the glass and of the masks is not measured | The colours under both carry the text without them |
