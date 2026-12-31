# Getting started with GridSim (no console needed)

This guide takes about 20–30 minutes the first time. After that, starting GridSim is one double-click.

**What you need:** a Windows 10 or 11 PC, an internet connection, and about 2 GB of free disk space.

---

## The easy way: the GridSim installer

GridSim now comes as one Windows program, like any other: you download **one file**, click **Install**, and from
then on GridSim is in the Start menu and on the desktop. It brings its own Python, opens in a window of its own with
**no black window**, and updates itself when you say so. This takes about five minutes, most of it waiting.

**With the installer you skip Steps 1 to 4 below.** They describe the old, manual way (Python, a ZIP, Setup GridSim)
and are only still there for anyone who needs it. Everything from *A quick tour* onwards applies either way,
except where it mentions the black window, the GridSim folder, *Schedule GridSim* or *Allow phone access*: with the
installer, use *Settings → Schedule*, the **Update now** line and the notes just below instead.

**Before you start**

1. **Check one Windows setting.** Open the Start menu, type **Windows Security** and open it → **App & browser
   control** → **Smart App Control settings**. If it says **Off** or **Evaluation**, carry on. If it says **On**,
   stop here: with that setting on, Windows blocks any program that isn't signed by its maker, GridSim's installer
   included, and offers no "run anyway". Keep using GridSim the way you do now and say that the setting is on.
2. **If the old GridSim is running, close it** (its black window). The installer does not do that for you.

**Install**

1. Download the installer: <https://github.com/Dierks27/GameSim/releases/latest/download/GridSim-Setup.exe>
   (a large file, around 200 MB; the link always gives the newest version).
2. Microsoft Edge will probably say that **GridSim-Setup.exe isn't commonly downloaded**. Point at that line, click
   the **three dots (…)** → **Keep** → **Show more** → **Keep anyway**. (The exact words can differ a little.)
3. Open the downloaded **GridSim-Setup.exe**. A blue box says **"Windows protected your PC"**: click **More info**
   → **Run anyway**. Windows shows this for a program whose maker hasn't bought a signature; it is the same box
   Setup GridSim used to cause.
4. Click **Install**. There is nothing to choose, and Windows does **not** ask for an administrator password.
   Copying takes a minute or two.
5. Leave **Start GridSim now** ticked and click **Finish**. Then **wait**: the first time, nothing shows for up to
   a minute or two before the GridSim window opens. Clicking the icon again does not speed it up.

GridSim is now in the **Start menu** and has a **GridSim icon on the desktop** (it replaces the old icon). It needs
about 1 GB of disk space.

**What is different from before**

- **Your data is found by itself.** It was never inside the program: it is in `C:\Users\<you>\GridSim Data`, and the
  new program reads the same folder. Nothing is moved, copied or imported. After the first start, look at the
  **Scorecard**: it is there as before. This week's numbers on *This Week* fill in a few minutes later, once
  GridSim has downloaded the data and simulated the games again (the line at the top says so). If something looks
  missing,
  *Settings → Your data → Bring in data from an old GridSim folder* adds it from the old folder without overwriting
  anything.
- **The first start takes longer**: about a minute until the window shows, and GridSim downloads the football data
  again (that part was kept in the old program folder and can always be downloaded again). A line at the top says
  what it is doing.
- **No black window.** GridSim is its window. **Closing the window closes GridSim**; double-clicking the icon while
  it is open brings that window to the front. **F5** reloads the page, as in a browser. An upkeep run that was
  already under way finishes on its own after you close the window (a few minutes; Task Manager shows *Python*
  until then), and so does a tuning run you started.
- **Updates:** when a newer version is out, GridSim shows a line saying so, with an **Update now** button. Click it,
  watch the progress bar, and GridSim closes, updates and opens again by itself. Nothing to download by hand, and
  the two warnings from the first install should not come back (the update doesn't go through the browser).
  Your data folder is not touched by an update. While it is open, GridSim looks for a new version by itself, at
  most once every 12 hours; to look right now, click **Check for updates** under the version line at the bottom of
  the left-hand menu. An update ends a tuning run that is going on at that moment (start it again afterwards);
  the automatic background run starts again by itself.
- **Background jobs:** if you had set up **Schedule GridSim** before, the installer points those jobs at the new
  program by itself. *Settings → Schedule* shows whether they are on and has buttons to switch them **on** or
  **off**; that page replaces the old *Schedule GridSim* file, and after an update there is nothing to do: the
  jobs carry over. It should show a green line saying the background jobs are on; if the line is yellow, press
  **Turn background jobs on** once. If it reports a problem, take a screenshot of it.
- **Phone access is off at first.** The new program is private to this PC until you say otherwise, so Windows shows
  no firewall question. To use GridSim from your phone on your home Wi-Fi: *Settings → Config → display →
  phone_access* → switch it on → **Save changes**, then close GridSim and start it again. Windows asks once whether
  to allow it: tick **Private networks** and click **Allow**. The phone then opens `http://<your PC's address>:8501`
  (Windows shows the address under *Settings → Network & internet →* your network *→ IPv4 address*; it is the
  same address as before). If the phone still can't connect, double-click **Allow phone access** in the old
  `C:\GridSim` folder once, before you delete that folder: it only adds the firewall rule. The advice in
  *Using GridSim on your phone* below still holds: there is no password, so home Wi-Fi only.
- **Uninstalling:** Windows *Settings → Apps → Installed apps → GridSim →* the three dots *→ Uninstall*. That
  removes the program, its icons and its background jobs. **Your data folder stays** exactly as it is.

**The old `C:\GridSim` folder**

Leave it where it is for about a week, as a fallback, but **don't start anything in it** any more (no *Start
GridSim*, no *Schedule GridSim*): the old and the new program would work on the same data at the same time. Once
the new GridSim has run through a week, delete the old folder by hand. The Python you installed for the old way can
stay or be uninstalled; the new program doesn't use it.

Four things only you can confirm, because they can't be checked on the machines that test the installer: the
window opens without any sign-in or welcome question, the taskbar shows the GridSim icon, GridSim is gone from the
taskbar after you close the window, and no black window flashes up. If one of them is not so, say which.

**Steps 1 to 4, from here to *A quick tour*, are the old, manual way. With the installer you don't need them.**

---

## Step 1 — Install Python (one time)

GridSim is written in Python, so Windows needs Python installed once.

1. Go to <https://www.python.org/downloads/windows/>.
2. **Skip** the "Latest Python install manager" and "Latest Python 3 Release" links at the top. Scroll to
   **Stable Releases**, find the first line that starts with **Python 3.14** or **Python 3.13** (for example
   *Python 3.14.10*), and click **Download Windows installer (64-bit)** right under it.
   Do **not** pick "install manager", "ARM64" or "32-bit" (even on an ARM / Snapdragon laptop, take the 64-bit one).
3. Open the downloaded installer.
4. **Important:** on the first screen, tick the box **"Add python.exe to PATH"** at the bottom.
5. Click **"Install Now"** and wait until it says *Setup was successful*. Close the installer.

> Already have Python? Setup (step 3) checks it for you: any 64-bit Python 3.11 or newer works.

## Step 2 — Get the GridSim files

The GridSim code lives on GitHub in the repository **Dierks27/GameSim**, on the branch
**`claude/friendly-turing-wk7xhb`**.

1. Open <https://github.com/Dierks27/GameSim/tree/claude/friendly-turing-wk7xhb> (sign in to GitHub if asked).
2. Click the green **"<> Code"** button, then **"Download ZIP"**.
3. Before opening it: right-click the downloaded ZIP → **Properties** → if there is an **"Unblock"** box at the
   bottom, tick it → **OK**. This stops Windows from warning about every file inside.
4. Right-click the ZIP → **Extract All…** → in the box, type **`C:\GridSim`** → **Extract**.
   (Don't extract into *Documents*, *Desktop* or *Downloads*: on most Windows 11 PCs those are synced to OneDrive,
   which would try to upload GridSim's ~11,000 private files.)
5. Open `C:\GridSim`. Inside is one folder named **GameSim-claude-friendly-turing-wk7xhb** — open it.
   **This is your GridSim folder**: it contains **Setup GridSim**, **Start GridSim**, **Schedule GridSim**,
   `config.yaml` and folders such as `app` and `gridsim`. Don't move or rename it after Setup (if you do, run Setup
   again).

> Prefer clicking "update" instead of re-downloading? Install **GitHub Desktop** (<https://desktop.github.com>),
> choose *File → Clone repository → URL* `Dierks27/GameSim`, set *Local path* to **`C:\GridSim\GameSim`**, then
> switch *Current branch* to `claude/friendly-turing-wk7xhb`. That folder is your GridSim folder. Later,
> **Fetch origin → Pull** gets the newest version.

## Step 3 — Run Setup (one time, 5–15 minutes)

1. In your GridSim folder, double-click **Setup GridSim**.
2. If a blue box says *"Windows protected your PC"*: click **More info → Run anyway**. (Windows says this about
   any file downloaded from the internet that isn't a signed app.)
3. A black window opens and works through five steps:
   find Python → create GridSim's own Python environment → install the libraries (the longest part — lines scroll by;
   a yellow *BuildBackendWarning* is normal) → download the NFL data → put a **GridSim** icon on your desktop.
4. When it says **Done!**, press any key to close it.

If it stops with a message starting with **[!]**, read the lines just above it — they say what to do (most often:
install Python with "Add python.exe to PATH" ticked, or check the internet connection). Running Setup again is
always safe.

## Step 4 — Start GridSim

1. Double-click the **GridSim** icon on your desktop (or **Start GridSim** in the GridSim folder).
2. A black window opens — **leave it open** while you use GridSim (you can minimize it). Closing it stops GridSim.
3. GridSim opens in **a window of its own** after a few seconds (it uses Microsoft Edge's app window, so there are
   no tabs and no address bar; on a PC without Edge or Chrome it opens as a tab in your browser instead). If nothing
   opens, open your browser and type <http://localhost:8501>.
4. The first time, Windows may ask whether to allow Python through the **firewall**: tick **Private networks**
   and click **Allow**. That's only needed for your phone; GridSim works on the PC either way. (Windows 11 often sets a
   new home network to *Public*, and then the phone still can't connect — see *Phone can't connect* in the
   troubleshooting table.)

**Everyday basics**
- **Stopping GridSim:** close the black window. Closing the GridSim window alone does not stop it — and
  double-clicking the icon again while it's still running just opens its window again.
- **Nothing to remember:** every time you start GridSim it does what is due **by itself**, in the background —
  fresh data, grading finished games, **learning from them** (see *GridSim learns from its grades* below), locking
  in predictions for the coming games (early in the week, and once more after Friday evening's final injury
  reports), a Kalshi price check and the weekly check-up. A line at the top says
  what it is doing; you can use the app meanwhile, and Home says what was done. After a few days away, just start it.
  And if you **leave GridSim running**, it keeps checking by itself every five minutes and does whatever has become
  due — no restart, no click; the page you have open refreshes its numbers when a job finishes. (With GridSim closed,
  the jobs run on Windows' timer if you set up **Schedule GridSim**; otherwise they catch up at the next start. A PC
  that is asleep does nothing until it wakes.)
- **Where things are saved:** everything GridSim can't download again lives in **your data folder**,
  `C:\Users\<you>\GridSim Data` — *not* in the GridSim program folder — and is backed up automatically. See
  *Your data and backups* below. Reports you download go to your browser's *Downloads* folder.

---

## A quick tour

Everything is on the left-hand menu. At the top is the fun part: **Watch** and **Beat GridSim**. Then the numbers, in
the order you would use them: **This week** (This Week, Game, Signals, My
positions), **Game tools** (Parlays, Player props, What-if & Live), **Track record** (Scorecard, Diagnose) and
**Upkeep** (Weekly routine, Settings). **Home** shows where things stand — games left this week, how many Kalshi
edges and leans the last price check found, your open positions — and four numbered steps to follow.

Below the list of pages is a small **Settings** box (season, week, sims per game, seed, player projections — not the
same as the *Settings* page). It applies to the game pages (This Week, Game, Player props, Parlays, What-if & Live,
Signals) and to **Lock in predictions**. 2,000 sims per game is a good default; more sims make the numbers steadier
but slower (about 3 seconds per 1,000 sims, plus a few seconds the first time). At the very bottom is the **version**
you are running.

**Under 50¢ or everything?** Wherever Kalshi contracts are listed (This Week, Game, Signals, Parlays) there is the
same choice: **All prices**, **Under 50¢** (long shots: they win less than half the time and pay more than double) or
**50¢ and up**. GridSim remembers what you picked, on every page and the next time you start it.

### Watch (the 3D field)

Football on GridSim's own field: 22 players, a full stadium, a scoreboard and TV cameras. Three things to watch, with the
buttons at the top:

- **Live games**: a real game as it happens. Pick the game and leave the page open: every new play is acted out on the
  field by itself, usually a few seconds to a minute behind your TV. Before kickoff it simply waits.
- **Replay a game**: any finished game, from the kickoff. The final score is not shown and the bar under the field only
  fills in as you go, so nothing is given away.
- **Simulate a game**: press **Play it** and GridSim makes up this week's game from start to finish. Press it again for
  a different one.

Under the field: pause, previous and next play, **Next score**, and the speed (1×, 2×, 4×, half). **Camera** changes
between TV, Behind the offense, Sky and Sideline; drag the picture to look around and double-click to put it back.
**Call it** stops before every snap and asks you run or pass (on fourth down: go for it or kick) and keeps count of how
often you were right. **Instant replay** shows the last play again in slow motion from up close. **Sky** changes the weather:
day, sunset, night, rain or snow (Auto follows the kickoff time). 🎙 turns on an announcer who reads the plays with your
computer's own voice, 🔇 turns the crowd on, ⛶ fills the screen.

The three small lights under each team are its **timeouts left**; one goes out when a timeout is taken, and they come back at
halftime. The players named in a play wear their real jersey numbers. The others wear numbers from the same team's roster that fit
the position, not necessarily those of whoever was really on the field.

Where the ball was snapped, caught and stopped is real. How the players run around it is acted out by GridSim, because
nobody gives that away for free. The live plays come from a free public feed that needs no key and no account; it could
change or stop one day, and then replays and simulated games still work.

### Beat GridSim (picks, no money)

Pick the winners before kickoff and see if you can beat GridSim and the betting market over the season. Type a name, pick
a badge, and tap the team you think wins. A long shot is worth more: an 80% favorite 12 points, a coin flip 20, a 20%
long shot 50. A wrong pick costs nothing. Once a week press **💥 Double it** on your best pick and it counts twice. You
can change your mind until the game kicks off. GridSim's pick stays hidden until you have made yours. Under **Players**
you add family and friends (or rename and remove them); everybody taps their own name before picking.

**The live scoreboard** is on the same page. The games that are on right now stand at the top, with the score, the quarter and
the clock, who has the ball (🏈), the timeouts left (yellow lights) and whether your pick is ahead. They refresh by themselves,
so you can leave the page open. **Watch on the field** opens that game on the 3D field. When a game ends, its points count
right away. No internet, no live scores: the rest of the page still works, and results come in with the next data update.
 Results, streaks and trophies fill in by themselves once GridSim has the final
scores.

### This Week
Every game on this week's slate as a card: kickoff time, the betting market's spread and total, and — once
simulated — GridSim's win %, fair spread and fair total, and how far GridSim is from the market. The last line of a
card is **Kalshi**: how many contracts of that game showed an edge or a lean at the last price check, and the top
one with its three chances — Kalshi's own, the sportsbooks' (if you have set up the sportsbook comparison, see
*Kalshi against the sportsbooks* below) and GridSim's. Sort the cards by kickoff, by the biggest spread gap or by
the **strongest Kalshi lean**.
Press **Sim all** to simulate the whole week (a minute or two), or **Sim this game** on one card. **Open game**
goes to the details. Results are saved and reused; they are recomputed automatically after you refresh the data,
change a setting, or change that game's lineup.

### Game
One game in depth. Pick the game at the top; if it hasn't been simulated yet, press **Simulate** first.
- **Win %** with its **± margin of error** (with 2,000 sims, about ±2 percentage points). If a number is within that
  margin of 50%, GridSim labels it **"too close to call at this sim count"**.
- **Fair spread** is always shown from the **home team's** side, the way sportsbooks write it: **MIN −2.0** means
  Minnesota is favored by 2; **MIN +3.5** means Minnesota is a 3.5-point underdog.
- **Fair total** is the total points GridSim expects (half the sims go over, half under).
- **Kalshi prices** tab (the first one): every contract you could buy for this game right now — who wins, every
  spread, every total, both the *Yes* and the *No* side. For each: what it **costs** (price plus Kalshi's fee), what
  **$1 returns** if it wins, and the chances side by side: **Kalshi**'s own (the middle of Kalshi's buy and sell
  price), the **sportsbooks**' (only with the sportsbook comparison set up: see *Kalshi against the sportsbooks*
  below) and **GridSim**'s (how often it happened in the simulations). **Edge** is the best outside estimate minus
  the cost: that estimate is the sportsbooks' chance when it was read together with Kalshi's prices, otherwise
  Kalshi's own middle price. **Lean** is GridSim minus cost. See *How the numbers are adjusted* below for why these
  differ. ⚪ **Lean** marks sides GridSim alone rates well above their cost — a second
  opinion on where to look, not proof the price is wrong. 🟢 🟡 🟠 mark edges (with a
  proven record, without one, or with a catch such as a thin market). Filter by price, by type, or to edges and
  leans only. The last column opens the game's page on Kalshi. GridSim never places orders: the table is facts, the
  decision is yours.
- **Lines & charts** tab: type any spread or total and see how often it covers in the sims — instantly.
- **Lineup** tab: who GridSim assumes is playing (injury report, depth chart). Mark a QB, running back, receiver,
  tight end or kicker **OUT** (or force him **IN**, or pick the starting QB) and press **Re-sim with these changes**.
  The change is saved for that week and used on every page, in locked-in predictions and in the Kalshi check. To
  undo, clear the boxes and press the button again.
- **Details** tab: download a one-file report (HTML) to keep or share.

### Parlays
A parlay pays only when every leg wins.
- **Auto parlay:** GridSim puts the sides it likes this week together for you — one leg per game, two to four
  legs — and lists them in three groups: **Safer** (hits at least about 1 time in 3), **Middle**, and **Long shot**
  (less than 1 time in 8, big payout). Each shows the chance that every leg hits (the adjusted one, with GridSim's
  own next to it), what it costs per $1 of payout, what $1 returns, and the value per $1. Two things to keep in mind:
  the cost is the legs' costs today multiplied together — a yardstick for what a combination at these prices would
  cost, not a way to buy (games played at the same time cannot be bought one after another, and buying the legs
  separately is not a parlay); Kalshi sells combinations itself, at its own price, so look before you buy. And by the
  adjusted numbers a parlay is worth about 10% less than it costs with two legs and about 15% less with three (the
  fees and the gap between buy and sell prices on every leg). The lists put the least costly ones first.
  Parlays are always measured against Kalshi's own price; where the sportsbooks' number for a leg is known it is
  shown beside it for comparison only.
- **Build your own:** pick a game, a *Leg type*, fill in the details and press **Add leg** (e.g. *MIN wins*, *over
  45.5*, *Jefferson over 64.5 receiving yards*). Pick another game and add more legs if you like, then press **Price
  it**. Legs in the same game are counted **together** in the same simulated games (so legs that help or hurt each
  other are priced right); different games are multiplied.

### Player props
Pick a game, a team, a player and a stat (passing yards, receiving yards, receptions, rushing yards, touchdowns…);
press **Simulate with players** if asked. Move the line slider and the over/under percentage updates immediately.

**These numbers do not beat Kalshi's prices.** Checked on 118 games of 2026 and 32,000 player contracts, with GridSim
given the real inactive lists: Kalshi's price was closer to the result for all 11 stats, and buying the sides GridSim
rated at least 5 points above their cost lost 2.4 points a contract. Its best-known weakness is the workload of the main
running back, which it sets too low.

### What-if & Live
- **What-if:** the same game with and without a player (or with a different QB), and who picks up his touches.
- **Live:** enter the score, quarter, clock, down, distance and field position of a game in progress and simulate
  the rest of it from there.

### Signals (read-only)
The whole week in one list. **Edges and leans this week** shows every contract of every upcoming game as of the last
price check; filter it by price (under 50¢ for the long shots), by game, by type and by rating. Press **Scan now**
(takes several minutes) to check the prices right now instead of waiting for the next scheduled check.
GridSim **never places orders and never touches any account** — it only reads public prices.
**Kalshi against the sportsbooks** (with the free key, see the section of that name below) lists the contracts that
cost less on Kalshi than the sportsbooks' lines say they are worth, as of the last time both were read together,
and keeps the record of how such gaps turned out.
Further down, **By the price paid** shows how the cheap contracts GridSim leaned to did compared with the dearer
ones: how many won against how many had to.
A market type (moneyline, spread or total) only becomes an **alert** after it has earned trust: at least 50 graded
games whose signals beat Kalshi's closing price on average, without losing money (a game counts once per market
type, however many of its lines showed up or how often). Until then everything shows as
**watchlist**. Every scan also records the prices, which is what grading needs — so with **Schedule GridSim** set up
(below), that record builds by itself over the season. **By the day the signal appeared** shows how signals first
seen on each weekday (Tuesday vs Friday, …) held up against Kalshi's closing price.

### My positions (read-only)
If you buy a contract on Kalshi, tell GridSim: open **Add a position**, pick the game, the contract, **Yes** or **No**,
the price you paid and how many. From then on GridSim keeps watch and alerts you (on this page, and on your phone if
you set up ntfy) when:
- **Kalshi's price for your side moves 6¢ or more** — a sudden move usually means news;
- **lineup news that matters** for either team: a different expected starting QB, a player on the injury report
  changing status, or a player GridSim expected to touch the ball going on a reserve list (or coming back). GridSim
  re-simulates and tells you its new number for your contract. Practice-squad shuffles are ignored;
- **GridSim's own chance moves 5 points or more beyond its margin of error** after it re-simulates with new data;
- **the game is final** — won or lost (a tie pays 50¢ per contract on "who wins"), and the profit or loss after
  Kalshi's fees.

Each alert gives the facts: what you paid, Kalshi's price now, what selling now would bring after fees, and GridSim's
chance. **GridSim never trades and never sees your Kalshi account** — a position is just a note you enter, and what to
do is always your decision. The price box starts at Kalshi's current price for the contract and side you picked:
change it to what you actually paid. **I sold it** records a sale; **Remove** deletes an entry made by mistake;
**Check now** checks immediately (if Kalshi or the internet doesn't answer, the page says so and keeps the last
numbers it read). With **Schedule GridSim** set up, positions are checked every 30 minutes, and every 10 minutes in
the last 3 hours before kickoff, following the schedule if a game is moved. (Once a game has kicked off the watch
stops until it is final.) *Scan now* on the Signals page does not check positions; *Check now* here does.

### Scorecard
GridSim's honest record: the predictions you locked in before kickoff, graded after the games, compared with the
betting market. **This is the number to trust**, more than any backtest. You can lock in as often as you like: the
record uses your **last** lock-in before each kickoff. **By lock-in day** grades every lock-in by the day you made
it and compares it with your final one on the same games — so you can see whether Tuesday's numbers hold up as well
as Friday's. (It also lists the developer's test runs on past seasons, for comparison.) **What GridSim has learned
from its grades** lists, team by team, how far GridSim has been off this season and how many points it now adds or
takes off because of it.

### Diagnose
A plain-English check-up of where GridSim is most likely wrong (for example "totals too high"), with details.

### Settings
Six tabs: **Config** (change a model setting — each shows its description; press **Save changes**; settings you
changed are marked *(yours)*, and **Reset to defaults** undoes them all), **Your data** (backups, restore, bringing in
an old GridSim folder — see *Your data and backups* below), **Data** (**Refresh data now**, and when each file was
downloaded), **Notifications** (test phone alerts), **Sportsbooks** (the free key for the sportsbook comparison — see
*Kalshi against the sportsbooks* below) and **Schedule** (background jobs on/off, and when things last ran). Your
changes are kept in your data folder, so updating GridSim never wipes them.

---

## Your weekly routine — the **Weekly routine** page

**You don't have to do any of this by hand.** GridSim does it by itself when you start it (see *Nothing to remember*
above), and, if you ran **Schedule GridSim**, on a timer even when the app is closed. The page is there for doing a
step yourself — for example locking in again on Sunday morning after a late scratch. **Tuning** (the last row) is
optional: the standard settings have held up in testing, and nothing else depends on it.

Open **Weekly routine** (under *Upkeep* in the menu). It has five numbered boxes, each with one blue button. If you
want to run the week by hand, these are the days:

| When | Do this | What it does |
|---|---|---|
| Tuesday (games are over) | box 1 → **Refresh data** | gets last week's final scores and plays |
| Tuesday | box 3 → check *Week to grade* shows the week that just ended → **Grade** | scores that week's locked-in predictions (see Scorecard). The very first time it will say *nothing new to grade* — that's normal: only weeks you locked in (box 2) can be graded. |
| Tuesday | box 4 → **Run check-up** | lists the top 3 things GridSim is getting wrong lately (a few minutes) |
| Wednesday, and again Friday evening | box 1 → **Refresh data**, then box 2 → **Lock in predictions** | saves time-stamped predictions for every game that hasn't started (the injury reports come out Wednesday–Friday) |
| Tuesday, if you like to act early (optional) | box 1 → **Refresh data**, then box 2 → **Lock in predictions** | saves Tuesday's numbers so the Scorecard can grade them separately (*By lock-in day*). Injury reports aren't out yet on Tuesday — mark anyone you already know is out on the Game → **Lineup** tab first |
| Sunday morning (optional) | Game → **Lineup** tab for late scratches, then box 2 → **Lock in predictions** | locking in again makes the Scorecard use the updated lineups (games already started are skipped) |
| Once a season (e.g. now, and again after the season ends), in the evening | box 5 → **Start tuning in the background** | GridSim tests better settings on the last few completed seasons (not this season's games — so running it again mid-season mostly repeats the same search). At 150 trials this takes many hours (overnight, or longer on a PC with less memory). It runs at low priority, leaves two processor cores free and keeps the whole PC under 80% memory, so the PC stays usable (Task Manager shows several *Python* entries — normal; both limits can be changed under *Settings → Config → resources*). To stop it early, restart the PC (nothing is harmed; that run's progress is lost). Come back later and press **Refresh status**. Only if the tuned settings did clearly better on a season they never saw (by more than the margin of error) do you get a **Use the tuned settings** button — you decide (it changes only the tuned values; anything else you set stays). A result found before a GridSim update that changed the model is not offered: run the tune once more after such an update. |

**Want it automatic?** Installed program: *Settings → Schedule →* **Turn background jobs on** (never the old
*Schedule GridSim* file). Old folder way: double-click **Schedule GridSim** in the GridSim folder and press **A**.
Windows will then,
in the background (no windows pop up):
- every **Tuesday at 9:00 am**: refresh the data, grade last week, run the check-up and lock in the new week;
- every **Friday at 7:00 pm**: lock in fresh predictions after the final injury reports;
- **Every day, every 10 minutes**: the position watch — it only does something if you entered positions under
  **My positions** and their game kicks off within 3 hours;
- **Every day, every 30 minutes from 8 am to midnight**: check Kalshi prices (and record them for
  grading).

They run while you are signed in to Windows (a locked screen is fine). If the PC was off or asleep at that time, the
Tuesday/Friday job runs as soon as it's back on. What each job did is written to `logs\scheduled.log` in your data
folder (`C:\Users\<you>\GridSim Data`). Run **Schedule GridSim** again and press **R** to remove the schedule.

---

## Using GridSim on your phone

1. Start GridSim on the PC (step 4) and leave it running.
2. In the black GridSim window, look for the line **Network URL: http://192.168.x.x:8501**.
3. On your phone (same Wi-Fi), open the browser and type exactly that address. (If it doesn't load, see *Phone can't
   connect* in the troubleshooting table below.)

**If it doesn't load:** double-click **Allow phone access** in the GridSim folder and say Yes when Windows asks for
permission. It adds the one firewall rule the phone needs, shows whether Windows treats your network as *Private*
(it must be, for a home network — the window offers to set it), and prints the address to type into the phone.

There is no password, so only do this on your own home Wi-Fi. **Don't put GridSim behind a public tunnel or a
forwarded port** (the way a game server is shared): anyone who found the address could use it. To reach it away from
home, a private network between your own devices (Tailscale is a free one) is the safe way: install it on the PC and
the phone, and use the PC's Tailscale address with `:8501` on the end.

## Phone alerts for Kalshi signals (optional)

1. Install the free **ntfy** app on your phone and subscribe to a topic name only you know (e.g. `gridsim-jeff-83k2`).
2. Open **Notepad**, type one line: `NTFY_TOPIC=gridsim-jeff-83k2` → *File → Save as* → go to your **data folder**
   (`C:\Users\<you>\GridSim Data`; *Settings → Your data → Open data folder* opens it) → *Save as type:*
   **All files** → *File name:* **`.env`** → **Save**. (An older `.env` in the GridSim program folder still works.)
3. In GridSim open the **Settings** page → **Notifications** tab: *ntfy push* should say **configured** (reload the
   page if not). Press **Send test notification**: it should say *Reached: ntfy…* and your phone should buzz.
   *Reached: toast* alone means only this PC was notified, not your phone.

Remember: alerts only start once a market type has earned trust (see *Signals* above); until then you'll see a
watchlist in GridSim but no phone alerts.

## Kalshi against the sportsbooks

Optional, and free.

**What it is.** A second, outside price for every Kalshi contract. For every NFL game the big sportsbooks (DraftKings,
FanDuel, BetMGM and seven more) post a who-wins price, a point spread and a total. GridSim reads those lines, takes
the sportsbooks' own margin out, takes the middle sportsbook, and works out what chance those lines give each Kalshi
contract. Next to Kalshi's price you then see the **sportsbooks** number, and where Kalshi costs clearly less than
that number, GridSim marks a **gap**.

**What it is not.** It is not a tip, and nobody knows yet whether buying such gaps makes money. A gap says that two
markets disagreed at one moment; the sportsbooks are not always the ones who are right. That is why GridSim writes
every gap down and grades it after the game (see *What "too few to say" means* below). GridSim never places bets and
never logs in anywhere: the key below only lets it read sportsbook lines from a data service called The Odds API. It
is not an account at a sportsbook, and it has nothing to do with your Kalshi account.

**Getting the free key (once, a few minutes)**

1. In your browser open **<https://the-odds-api.com>** and sign up for the **free** plan with your e-mail address.
   The free plan gives 500 lookup credits a month, which is what GridSim plans for. No payment details are needed.
2. The key arrives by e-mail: one row of letters and digits. Select it and copy it (**Ctrl+C**).
3. In GridSim open **Settings → Sportsbooks**, click in the box **Key from The Odds API**, paste (**Ctrl+V**) and
   press **Save key**. GridSim asks The Odds API once whether it knows the key (that question is free) and then
   says **Key saved (ends …)** with the key's last three characters.
4. That is all. GridSim reads the sportsbooks by itself from the next price check on.

To stop, press **Remove key** in the same place; the record made so far is kept. The key is kept as one line in the
file `.env` in your data folder. That file is part of every backup, so your backups (in OneDrive, if you have it)
hold the key too. Without a key every page that lists contracts says one line — *Sportsbook comparison is off. Add
a free key under Settings → Sportsbooks.* — and everything else works exactly as before.

**How often there is a gap: almost never, measured.** For all 208 games already played in 2026, Kalshi's price
just before kickoff was compared with the sportsbooks' closing line. The typical difference was under 1 point, less
than the 2.5 points it costs to buy. On who-wins and total contracts there was not one gap of 2 points in the whole
season; on the "wins by" contracts there were 19, nearly all of them "the favourite wins by 10.5 or more", where
GridSim's conversion and Kalshi differ a little every week. One single contract in 208 games reached the level this
page rates, and it lost. Kalshi and the sportsbooks were exactly as accurate as each other. So do not expect this
section to hand out bets. Its use is as a check: when GridSim's own number is far from Kalshi's, it is far from the
whole betting market. If a real gap ever shows, it will most likely be for a few minutes around news, when one of the
two has not caught up, and then nobody can say which one is stale.

**How often GridSim looks.** One look at the sportsbooks reads the whole week's games and costs 3 of the 500 credits.
GridSim looks about a day, 6 hours, 2 hours and 45 minutes before each kickoff time (games that start together share
a look), and once a day in between: about 23 looks, 69 credits, in a normal week, so a month fits. If the credits
would not last, GridSim cuts back by itself — first to two looks per kickoff time, then to the last one only, then it
pauses until the 1st, when the credits start again. It never looks because you open a page. **Scan now** on the
Signals page can add one look, at most one every 15 minutes and only while the month's credits are not running
short. A look is part of a price check, so the PC has to be on
with the background jobs running (or GridSim open); a missed last look before a kickoff means there is no closing
sportsbook number for that game. *Settings → Sportsbooks* and the Signals page show when GridSim last looked, how
many credits are left and when the next look is planned.

**What the numbers mean**

- **sportsbooks: 46%** — the sportsbooks' lines give this contract a 46% chance. GridSim needs at least 5 sportsbooks
  with a fresh line (changed or confirmed within 10 minutes of the look) to show a number.
- **46% · 3 h old** — the sportsbooks' lines were read 3 hours before the Kalshi prices beside them. The number is
  shown for comparison and is **not** used for the edge: an old line against a fresh Kalshi price is the classic
  false bargain. (In a table the age stands under the number.)
- **46% · not used** — there is a number, but GridSim does not count the edge from it. Either the contract is outside
  what the method was checked on (a spread line more than 10.5 points away from the sportsbooks' own spread, a total
  more than 9.5 points away from theirs, a game with a spread above 10.5), or Kalshi shows only one side of the
  price. A note under the table says which.
- **—** — no number for this contract.
- **Edge**, when the sportsbooks were read within 15 minutes of Kalshi's prices: the sportsbooks' chance minus what
  the contract costs on Kalshi (price plus fee). It counts as an edge only from 2 points **plus** an allowance for
  the method's own error (at least 1 point for who-wins, more for a heavy favourite; 2 for spreads and totals)
  **plus** an allowance for how far the sportsbooks disagree with each other. For a spread or total that comes to
  about 4 points.
- The rating: 🟠 **Catch** when the market is too thin to really buy at that price; 🟡 **Unproven** otherwise — and
  it stays unproven until GridSim's own record of such gaps covers 50 finished games of that type and shows that
  Kalshi's price moved toward the sportsbooks' number on average, after the fee, without losing money. Only then 🟢.
- A gap of 10 points or more gets the note *unusually large — check the news; one of the two prices is probably
  old*. Kalshi and the sportsbooks are rarely that far apart for long.
- **Where the spread and total numbers come from.** A sportsbook posts one spread and one total per game; Kalshi
  lists many lines. For spreads GridSim works the others out from a table of how NFL games have ended since 2015
  (3,236 games: a 3-point win is far more common than a 4-point win, and so on). Checked against the sportsbooks'
  own who-wins prices, that method is off by about 1 point on average and by no more than about 2 points nine
  times in ten. For totals it uses a plain bell curve around the sportsbooks' total; there is nothing to check
  that against directly, so its 2-point allowance is an estimate.

**On the Signals page**, the section *Kalshi against the sportsbooks* shows:

- one status line: when GridSim last looked, how many sportsbooks answered, credits left, next look;
- **The last comparison**: every side that cost at least 2 points less than the sportsbooks' number the last time
  both were read together — what you would buy, what it cost then and at the last price check, Kalshi's chance, the
  sportsbooks' chance, the gap, and the catch. (The big table at the top of the page is from the *last price check*,
  and most price checks are not a sportsbook look, so gaps would rarely show up there.)
- **How such gaps have done**: the graded record, in three groups — gaps over their threshold that could be bought,
  gaps over it in a thin market, and smaller ones.

**What "too few to say" means.** After each game GridSim grades the gaps it wrote down: did the contract win, and
did Kalshi's price move toward the sportsbooks' number between the gap and kickoff? The second question is the one
that can be answered first. If Kalshi usually moves toward the sportsbooks, their number carried information; if it
does not, a gap means nothing. With only a handful of games an average is mostly luck, so under 30 graded games in a
group GridSim only says *N games so far: too few to say.* From 30 games on it says *Kalshi's price moved X¢ toward*
(or *away from*) *the sportsbooks' number by kickoff (±Y)*, where ±Y is the margin of error; when X is smaller than
Y it adds that there is no clear move either way. Expect a first answer after about four weeks of games, for the
group that fills up fastest. Whether the gaps make **money** takes far longer to know, a season or more, because
single results swing much more than prices do.
One more thing to know when reading it: the movement compares the price you would have paid (Kalshi's buy price)
with the middle of Kalshi's buy and sell price at kickoff, so with no movement at all it comes out a little below
zero.

Gaps never reach your phone: the phone alerts are GridSim's own signals only.

## Getting updates

- **With GitHub Desktop:** *Fetch origin → Pull*, then double-click **Setup GridSim** once (it's quick when nothing
  new is needed).
- **With the ZIP:** download the new ZIP (step 2) and Unblock it. Close GridSim's black window. Right-click the ZIP →
  **Extract All…** → type exactly the same place as the first time (**`C:\GridSim`** — not the GameSim-… folder
  inside it) → **Extract** → choose **Replace the files in the destination**. Then double-click **Setup GridSim** once.

**Which version do I have?** Look at the bottom of the left-hand menu in GridSim: *GridSim version 2026.12.31 · …*
The version is the date the update was released, so after an update it shows a newer date. The same line is the
first thing in the black Start GridSim window.

Your locked-in predictions, lineup changes, Kalshi records, tuning history and setting changes live in your data
folder, so an update never touches them — even a completely fresh install in a new place finds them again
automatically.

- **Installed program:** click **Update now** on the line GridSim shows; there is nothing else to do, and the
  background jobs carry over by themselves. The points above and the next one are for the old folder way only.
- **Old folder way only, if you use Schedule GridSim:** after an update, double-click **Schedule GridSim** again and press **A**. The
  scheduled jobs live in Windows, not in the GridSim folder, so an update cannot change them; pressing A simply
  replaces the old jobs with the current ones (the price check on every day of the week, and the 10-minute
  position watch).
- **After an update that changes the model** (GridSim says so on the *Weekly routine* page, box 5): a tuning result
  found before it is not offered, and if you were already using one, the page offers **Go back to the standard
  settings**. Do that, then run the tune once more. The *Scorecard* lists the new version separately from the old.

## Your data and backups

GridSim keeps two kinds of files apart:

- **Re-downloadable** (NFL data, cached sims) stays in the GridSim program folder. Losing it costs nothing —
  **Refresh data** gets it back.
- **Irreplaceable** — locked-in predictions, the Kalshi signal record and saved prices, your lineup changes, tuning
  and check-up history, your settings and `.env` — lives in **your data folder**: `C:\Users\<you>\GridSim Data`.
  It is outside the program folder and outside OneDrive, so updating, re-installing or deleting the program folder
  never touches it.

**Automatic backups.** After every **Lock in predictions**, **Grade**, the Tuesday weekly run, lineup changes and
once a day, GridSim zips your data folder into **GridSim Backups** — in your **OneDrive** folder if you have one (so
there's always a copy off the PC), otherwise in your user folder. The newest 30 are kept (about three weeks; any backup holding something your folder no longer has is never deleted). You can choose another
place (a USB drive, for example) in *Settings → Your data → Where backups go*.

**Settings → Your data** has:
- **Back up now**, **Open data folder** and **Open backups folder**.
- **Restore a backup** — pick one and press **Restore this backup**. It *adds back* anything that's missing;
  nothing you have now is deleted or overwritten.
- **Bring in data from an old GridSim folder** — for an old install that still has your predictions and records.
  In Explorer, hold **Shift**, right-click the old folder → **Copy as path**, paste it into the box and press **Bring
  it in**. It merges: new records are added and nothing is overwritten (if you already have your own settings, they stay and the old folder's are saved beside them as `config.local.yaml.from-import`), and a backup is made first. Running it twice is harmless.
- **Recover a lost week** — only if a week's data is gone and isn't in any backup: **Fill in missing Kalshi closing
  prices** (from Kalshi's own price history, marked *backfilled*) and **Re-create that week's predictions**
  (re-simulated with only the data from before that week, marked *reconstructed*). Reconstructed predictions are
  shown separately on the Scorecard and **never count** toward your record or toward Signals trust — only predictions
  locked in before kickoff do.

**If your data folder is ever lost or replaced** (deleted by accident, a new PC with your OneDrive signed in…),
GridSim notices that the backups come from a data folder it doesn't know, and every page shows a red banner with a
**Restore the latest backup** button — press it before doing anything else. Until you decide, automatic backups pause
and the lost folder's backups are never deleted, so nothing good can be rotated away. (If you really want to start
over, the banner also has **Start fresh instead**.)

The first time you start this version, GridSim moves the data from the old place (inside the program folder) into
your data folder by itself — and does so again at every start, so anything an older copy of GridSim wrote there is
picked up too (each file only once, so something you reset or delete later stays that way). The old files are left
where they were.

## If something goes wrong

| Problem | Fix |
|---|---|
| Setup says Python wasn't found | Install Python (step 1) and make sure "Add python.exe to PATH" was ticked. If you forgot, run the Python installer again → *Modify* → *Next* → tick *Add Python to environment variables*. |
| Setup says it can't find the GridSim files | You opened it from inside the ZIP. Extract the ZIP first (step 2.4) and run Setup from the extracted folder. |
| "Windows protected your PC" | *More info → Run anyway* (or Unblock the ZIP before extracting, step 2.3). |
| GridSim shows a red "your data looks lost" banner | Press **Restore the latest backup**. If your data is in an old GridSim folder instead, use *Settings → Your data → Bring in data from an old GridSim folder*. |
| An error says a file was blocked by antivirus or an *Application Control policy* | Windows Security → *Virus & threat protection* → *Protection history* → allow / restore the file (or check your antivirus quarantine), then run Setup again. |
| Black window says *"Port 8501 is not available"* | GridSim is already open (or still starting) in another black window. Close this one, wait a few seconds, then use the GridSim window that is already open, or <http://localhost:8501>. |
| Browser didn't open | Open it yourself and go to <http://localhost:8501>. |
| A page says the schedule / data is missing | Weekly routine → box 1 → **Refresh data** (or run Setup again). |
| Phone can't connect | Installed program: first make sure *Settings → Config → display → phone_access* is on and GridSim was closed and started again since. Then: double-click **Allow phone access** in the GridSim folder (it adds the firewall rule and checks the network type). If the phone still can't connect after that, do these by hand: 1) Windows *Settings → Network & internet → Wi-Fi* (or *Ethernet* if the PC is plugged in by cable) *→* your network → set *Network profile type* to **Private** (Windows often sets new networks to Public, which blocks the phone). 2) Start menu → type **Allow an app through Windows Firewall** → *Change settings* → tick **Private** on every **Python** row → OK. 3) Phone on the same Wi-Fi, GridSim's black window still open. |
| The scheduled jobs don't seem to run | Open `logs\scheduled.log` in your data folder (*Settings → Your data → Open data folder*) to see what happened; then *Settings → Schedule →* **Turn background jobs on** (old folder way: run **Schedule GridSim** again and press **A**). |
| Anything else | Close the black window and start GridSim again. If an error stays, take a screenshot of the black window. |

## How the numbers are adjusted

When GridSim and the market disagree about a game, who is usually right? That can be measured. Four past seasons
(2022–2025, 959 games) were replayed with only the data available before each game, and each result was compared with
both numbers: the closing betting line, and GridSim's. The answer: **GridSim's disagreement with the line did not
predict results.** Over the four seasons together a blend of the two was not better than the line alone — in one of the four (2025) a half-and-half blend was slightly better, within noise (weight for GridSim's side of a
disagreement: −0.2 ± 0.2 on margins, −0.3 ± 0.2 on win chances, 0.0 ± 0.2 on totals — in other words zero).

So wherever a Kalshi contract is rated, GridSim shows the market's chance (the column **Kalshi**), **GridSim**'s own,
and works with an **adjusted** chance, which is the market's moved toward GridSim's by the weight GridSim has earned —
today, none. The **edge** (adjusted minus cost) is therefore slightly negative: the cost of the fees and the gap
between buy and sell prices. (The one exception: with the sportsbook comparison set up, the market's chance is the
sportsbooks' number whenever it was read together with Kalshi's prices, and then an edge can be positive. See *Kalshi
against the sportsbooks* above.) GridSim's own view is shown as its **lean**. Two things this is good for: a lean
tells you which side of a game GridSim's simulation favours and by how much, and the same-game parlay pricing (how
legs move together) is something the single prices don't tell you.

This is not fixed. GridSim keeps grading its own Kalshi record (Signals → *Ledger record*); if its leans start
beating the closing price, the weight (`market_blend.weight` under *Settings → Config*) should go up, and edges will
appear. **Tuning cannot fix this**: tuning adjusts GridSim's own settings to fit past results as well as possible; it
never sees the market's price, and the market simply knows more (injuries, news, money).

## GridSim learns from its grades

Grading used to be a report card only. Now GridSim uses it. After every week it **replays the finished games** with
only what it knew before each one, and compares with the result. If it has kept getting a team wrong in the same
direction — say a team has beaten GridSim's number by 6 points a game over nine games — it adds part of that miss
(about a third of it, here 2 points) to that team's side in its coming games. A team needs **six graded games** before
anything is added, so nothing changes in the first weeks of a season. Totals get a small fixed correction too:
GridSim's totals sit too close to the average, so each is moved a little away from it (this one does not come from
the season's results, and by itself it changes the accuracy of totals by next to nothing).

It happens by itself (the step is called *Learning from the finished games*; the first time it replays the whole
season so far, which takes a few minutes). The Game page says in one line what was changed for that game, and
*Scorecard → What GridSim has learned from its grades* shows every team.

**What it buys, measured.** Five seasons (2022–2026, 1,295 games) were replayed with and without it, each game
corrected only with what came before it:

- Win chances got better in four of the five seasons and stayed the same in the fifth. The gain comes in the
  second half of the season (from about week 10), once there are enough graded games to learn from.
- Overall it closes about a third of the gap between GridSim and the closing betting line on win chances; in the
  games it actually changes, a bit under half.
- The average miss on margins and totals barely moves (about 0.05 points).
- **It does not make GridSim better than the market**, and GridSim's disagreements with the market still did not
  predict results after the correction. Everything in *How the numbers are adjusted* above still holds.

A lock-in made before this update is graded as it was made; the Scorecard lists the new version on its own line, so
you can see how it does from here on. To switch it off: *Settings → Config → learn → enabled*.

## How much should you trust it?

GridSim's numbers come with honest error bars, and its live record is kept on the Scorecard. In tests on the 2024 and
2025 seasons (weeks 3–18, using only data available before each game) GridSim roughly matched the closing betting line
on win chances and margins in 2025 but was worse on totals, and it was clearly behind in 2024; over both seasons the
closing line was more accurate. The market knows things the model doesn't (injuries the data hasn't caught yet,
offseason changes). Use the differences between GridSim and the market as **questions to look into**, and let the
Scorecard tell you over the season whether GridSim deserves more trust.
