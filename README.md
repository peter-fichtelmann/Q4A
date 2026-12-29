
# Q4A - Quadball for All

Welcome to the Q4A (Quadball for All) repository — a lightweight, server-authoritative online implementation of quadball (formerly Quidditch). Play with friends or against computer players, right in your browser on PC or mobile.

Play the game on [https://q4a.onrender.com/](https://q4a.onrender.com/). New to quadball? Click **Play the Tutorial** in the main lobby.

Contents: [Installation](#local-installation-guide-on-your-own-pc) · [Controls](#controls) · [Features](#features) · [How it works](#how-it-works) · [Project structure](#project-structure) · [Development](#development) · [Contributing](#how-to-contribute)

## Local Installation Guide on your own PC

This guide will help you set up and run Q4A on your computer, even if you're new to programming.

### Prerequisites

You'll need to install a few tools first:

#### 1. Install Git (if you don't have it)
- **Windows**: Download from [git-scm.com](https://git-scm.com/download/win) and run the installer
- **macOS**: Download from [git-scm.com](https://git-scm.com/download/mac) or install via Homebrew: `brew install git`
- **Linux**: Use your package manager, e.g., `sudo apt install git` (Ubuntu/Debian) or `sudo yum install git` (CentOS/RHEL)

#### 2. Install Python 3.12 (if you don't have it)
- Download from [python.org](https://www.python.org/downloads/)
- **Important**: During installation, make sure to check "Add Python to PATH"
- To verify installation, open a terminal/command prompt and run: `python --version`

### Setup Instructions

#### Step 1: Clone the Repository
Open a terminal/command prompt and run:
```bash
git clone https://github.com/peter-fichtelmann/Q4A.git
cd Q4A
```

#### Step 2: Create a Python Virtual Environment
This keeps the project dependencies separate from your system Python:

**Windows:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS/Linux:**
```bash
python -m venv .venv
source .venv/bin/activate
```

You should see `(.venv)` at the beginning of your command prompt, indicating the virtual environment is active.

#### Step 3: Install Dependencies
From the repository root (the `Q4A` folder):
```bash
pip install -r requirements.txt
```

#### Step 4: Start the Server
```bash
python main.py
```

You should see output indicating the server is running. The game will be available at `http://localhost:8000`

#### Step 5: Play the Game
1. Open your web browser
2. Go to `http://localhost:8000`
3. Create a room, drag your player to a team and position in the room lobby, and start the game! Choose your starting position on the sideline and confirm that you are ready. Others join with your room ID; the computer plays the free positions.
4. New to quadball? Click **Play the Tutorial** in the main lobby and pick the beginner tutorial (game room, controls, start of the game, rules), the advanced tutorial (special rules, tactics and moves) or a single part — Donatella will guide you through it step by step. Afterwards you can go on in free play or return to the tutorial room. Donatella also speaks, with a lynx accent and meows; `🔊` in the speech bubbles turns the voice off. It also says the name you enter: in its own voice after `python tools/setup_voice.py` on the server, otherwise in a voice of your browser.

### Stopping the Server
Press `Ctrl+C` in the terminal where the server is running to stop it.

## Controls

| Action | Keyboard / mouse | Touch |
|---|---|---|
| Move | `W` `A` `S` `D` or arrow keys, otherwise the player runs towards the mouse cursor | joystick, appears under your finger on the left third of the pitch |
| Throw (with a ball) | hold `Space` or the left mouse button to charge, release to throw | hold on the rest of the pitch, lift to throw |
| Tackle (without a ball) | press `Space` or the left mouse button, hold to keep tackling | tap on the rest of the pitch, hold to keep tackling |
| Claim the third dodgeball | `C` or the CLAIM button | CLAIM button |
| Before the game: confirm your starting position, or that you are ready | `Space` or the left mouse button | tap on the rest of the pitch |
| Switch to a computer-controlled teammate, same position | `Q` or `⇆` | `⇆` |
| Switch to the next position | `E` or `⇅` | `⇅` |
| Defence tactic of your team: Hoop, Box, High guard | `T`, the mouse wheel or `🛡` | `🛡` |
| Beaters in the seeker phase: Seeker focus, Seeker in attack, Volleyball focus | `G` or <img src="client/assets/icons/flag_runner.svg" alt="flag runner" width="20"> | <img src="client/assets/icons/flag_runner.svg" alt="flag runner" width="20"> |
| Ask your computer teammates for a move | `R`, the middle mouse button or `📋`, then `1` to `8` or a click | `📋`, then tap the move |
| Switch the camera: top-down view, 3D broadcast camera, 3D view through a player's eyes | `V` or `🎥` | `🎥` |
| Turn the 3D camera | hold the right mouse button and drag, or drag `↻` (click `↻` to reset) | drag `↻` (tap to reset) |
| Fullscreen | `F` or `⛶` | `⛶` or double tap on the right side |
| Mute | `🔊` | `🔊` |
| Settings (pauses the game for everybody) | `Esc` or `⚙` | `⚙` |

A gamepad works as well: left stick to run, `A` to throw or tackle, `X` to claim the third dodgeball, `LB` / `RB` to switch the player like `Q` / `E`, `Y` for the camera and `Start` for the settings.

Through a player's eyes the camera turns with your steering: run to the left and it turns left, run backwards (`S`) and it stays. Move the mouse cursor to the lower edge to stop; `↻` turns you to the volleyball. Spectators look through the player who was closest to the volleyball when they switched to this camera, and go on to others with `Q` / `⇆` (same position, both teams) and `E` / `⇅` (next position). In the tutorial this camera is only available while the cameras are explained.

The keeper announces the defence tactic in a speech bubble when your team starts to defend. Only your team and the spectators see it. You can change it at any time: while you defend it is announced again, while you attack it counts for the next defence. The computer picks a tactic for each defence until somebody in your team chooses one, which then stays. In the high guard the beaters go for the volleyball carrier while the others guard its teammates. The computer only plays it with two dodgeballs in a good position; if you choose it, your team plays it at once and until it wins the volleyball or concedes a goal. With several humans in a team the last choice counts. While you attack, the choice is only shown when you change it yourself.

While your team attacks, you can ask for a move: shift, crossing, block or drive with the volleyball, or one of the beater tactics. Your teammates then play it even if the situation is not good for it; moves that are impossible right now are grey (e.g. both beaters need a dodgeball for "Ready go"). If you hold the volleyball yourself, a block or crossing is run around you, and shift and drive are not available. `R` and the middle mouse button open the moves at the cursor; while they are open, a player steered with the mouse keeps following it, and a click or tap beside them closes them without a throw.

While the seekers are on pitch, <img src="client/assets/icons/flag_runner.svg" alt="flag runner" width="20"> tells your beaters whom to help: always the seeker (Seeker focus), the seeker while your team attacks and the hoops while it defends (Seeker in attack), or never the seeker (Volleyball focus). While they help the seeker, the beater moves are not available. Until somebody in your team chooses, the computer decides when the seekers enter. In the tutorial there are tactics in the part about them and in free play.

A throw reaches full strength after 0.35 seconds and then leaves by itself; releasing earlier gives a weaker throw. The ball goes where you aim when it leaves, so you can follow a target while charging.

The settings menu has the language, the volume, the throw assist (turns your throws onto the pass, beat or shot you point at, with the lead for moving players), the names above human players, the camera, vibration on phones, the statistics of the game, a way back into the room lobby (teams, positions, computer skill) and leaving the game. It is not available in the tutorial.

## Features

- **Start of the game** by the rulebook: line-up on the sideline, starting positions chosen in rule order (green where allowed, red where not), both teams asked if they are ready, then "Sticks down!", "Ready!" and "Sticks up!" with a whistle. Who runs for the volleyball and the dodgeball and who starts in the opponents' half is set with switches in the room lobby. False starts are not possible.
- **Rules and physics**
	- Movement with acceleration and deceleration, player collisions and tackles
	- Volleyball: passing, charged throws, interceptions, goals and inbounding
	- Dodgeballs: beats, catches by beaters without a dodgeball (the slower and the more head-on the throw, the likelier), keeper immunity, claiming the third dodgeball
	- Seekers and a flag runner, who enter after 20 and 19 minutes of game time (10 or 5 minutes for a shorter game, set in the room); flag catches and overtime. While the seekers are on the pitch, the flag runner gets easier to catch and gets the handicaps of the rulebook: between the keeper zone lines, after 5 minutes close to the midline, after 10 minutes with one arm only, after 15 minutes also close to the volleyball runner starting line
	- Delay of game, resets, stalled volleyball, protected keeper and third-dodgeball interference
	- Pitch boundaries and hoop blockage against goaltending
- **Computer players** fill every position without a human, with tactics for attack, defence, beaters and seekers. Each team can be set to low, medium or high skill.
- **Rooms**: create a room and share its invite link or ID. A public room is listed in the main lobby for everybody, a new room is private until its creator makes it public in the room settings. Drag your player to a team and position or to the spectators, and name your player and team. Names are checked for foul language. The browser remembers your name and look.
- **Lost connections**: the computer takes over the player until you are back, and the page reconnects by itself.
- **Rematch** after the game in a new room with the same teams, positions and settings.
- **Statistics** while the game is paused, at its end and at every moment of its replay, per team, per player on the pitch and per person who steered them: goals, catches, possession, throws and their accuracy, knockouts, distance, tackles and more.
- **Interactive tutorial** with Donatella as your guide, for beginners from the first steps to the flag catch, and for advanced players with special rules, tactics and moves.
- **Appearance of the players** in the 3D views: the pen (`✎`) at each position in the room lobby opens a popup with a 3D preview, colours, hairstyles, beards, glasses, body height and a slider for every feature of the face. Body heights are normally distributed (170 ± 10 cm) and only change the picture, not the game. You can edit your own look and those of the computer players; everything else is random.
- **Game room settings** (`⚙` on the left of the room lobby): your language, whether the room is public, when the seekers enter, and the time limit for choosing a starting position and being ready (20 seconds, can be switched off). All but the language are up to the room creator.
- **English and German**, switched in the main lobby, the game room settings or the settings menu; each player has their own language. The referee speaks it too if the browser has a voice for it, otherwise English.
- **Browser client** for PC and mobile, with a top-down view, an optional 3D broadcast camera and a 3D view through a player's eyes, crowd sounds and spoken referee calls.

Game time runs three times as fast as real time (`Config.GAME_TIME_TO_REAL_TIME_RATIO`).

## How It Works

![Diagram: clients send player actions to the server, the server updates the GameState and sends it back to every client](images/explanation_game_mechanics_light_mode.png#gh-light-mode-only)
![Diagram: clients send player actions to the server, the server updates the GameState and sends it back to every client](images/explanation_game_mechanics_dark_mode.png#gh-dark-mode-only)

- **Server-authoritative:** the server owns the one true version of the game. Clients only send inputs and display what the server tells them.
- **GameState:** holds every entity on the pitch (players, volleyball, dodgeballs, hoops, flag runner) along with attributes such as position, velocity and whether a player is knocked out.
- **GameLogic:** the server runs the rules and physics on the GameState in each frame (`Config.FPS`, 20 per second by default). It moves players and balls, resolves collisions, beats and scoring, and then writes the updated GameState back.
- **Player actions (client → server):** each client sends its player's inputs, such as moving, throwing and tackling, over a WebSocket.
- **State updates (server → clients):** after each frame, the server sends the changes of the state in a compact binary format to every client in the room (the whole state once, when a client connects).
- **Render:** each client draws the GameState it receives and predicts the short time until the next one. Every player sees the same game, no matter how many clients are connected.

### Computer players

Computer players decide every `Config.COMPUTER_PLAYER_TICK_RATE` frames (5 by default). `ComputerPlayerOrchestrator.make_move` goes through these steps:

1. Work out which team attacks: the team in possession or, for a loose volleyball, the team expected to reach it first.
2. Continue or start **moves**, i.e. rehearsed plays of a few players such as a crossing. Those a human asked for come first and skip most start conditions (`move_request_kwargs`). A player in a move is left out of the steps 3 to 5.
3. Send beaters to free dodgeballs.
4. Run the **base strategies** for everybody else: hoop or box defence (drawn, or chosen by the humans of the team) or the high guard, diamond attack and the beater strategies.
5. Send chasers and keepers to a loose volleyball or a pass they can intercept.
6. Steer the players in moves, then the seekers.
7. Brake chasers and keepers at the pitch boundary, so that they do not carry a live volleyball over the line.
8. Let players sidestep dodgeballs thrown at them. This comes last and can override every other step.

The skill level of a team adds decision noise and aim errors, and changes how often its players dodge and whether they anticipate passes. Below high, the defence also reacts late to the volleyball, guards the hoops less precisely and misses some tackles and beats. In the high guard it also stays farther away from the opponents and beats from a larger distance.

### Server endpoints

| Endpoint | Purpose |
|---|---|
| `GET /`, `/room`, `/game`, `/replay` | the lobby, room, game and replay pages |
| `GET /api/rooms` | public rooms that can be joined |
| `GET /api/rooms/{room_id}/bandwidth` | total traffic sent to the players of a room |
| `GET /api/rooms/{room_id}/bandwidth_rate` | the same as a rate over the last seconds (`window`, default 5) |
| `GET /api/replays/{room_id}` | the recording of a finished game (format in `game_replay.py`) |
| `GET /license` | the license texts |
| `GET /health-check` | `{"status": "ok"}` |
| `WS /ws/lobby` | main lobby and room lobby (JSON) |
| `WS /ws/game/{room_id}/{player_id}` | the running game (binary states and directions, JSON for everything else) |

The message types are listed in the docstrings of the two WebSocket handlers in `main.py`, the binary state format in the docstring of `StateEncoder` in `state_broadcast.py`.

## Project Structure

- `main.py` — FastAPI server: pages, lobby and game WebSockets, room management and the game loop
- `config.py` — all constants: physics, timings, team sizes, computer players, logging
- `player_switch.py` — lets a human hand their player to the computer and take over a teammate
- `room_cleanup.py` — removes abandoned rooms and keeps the logs and recordings below their size limit
- `room_jsonl_logger.py` — writes and reads the per-room game logs
- `game_replay.py` — rebuilds finished games from these logs for the replay room
- `replay_stats.py` — counts the statistics of a logged game, for its replay
- `state_broadcast.py` — binary state the clients get of each tick, in games and replays
- `core/` — game state and rules
	- `entities.py` — `Player`, `VolleyBall`, `DodgeBall`, `FlagRunner`, `Hoop`, `Vector2`, ...
	- `game_state.py` — `GameState` with all entities of a game and helper functions
	- `game_startup.py` — the line-up before the game until "Sticks up!"
	- `match_stats.py` — counts the statistics of a game
	- `game_logic/` — the rules, split by topic and run by `game_logic.py` in each frame
		- `basic_logic.py` — movement of players and balls
		- `boundary_logic.py` — pitch boundaries and hoop blockage
		- `volleyball_logic.py` — possession, scoring, inbounding
		- `dodgeball_logic.py` — dodgeball pickups, beats, third dodgeball
		- `flag_runner_logic.py` — flag runner movement, flag catches and overtime
		- `physical_contact_logic.py` — player collisions and tackles
		- `penalty_logic.py` — delay of game, turnovers, third-dodgeball interference
		- `process_action_logic.py` — player actions (throw, tackle, claim, ...)
		- `utility_logic.py` — shared geometry helpers
- `computer_player/` — computer players
	- `computer_player_orchestrator.py` — runs one decision step for all computer players (see above)
	- `skill.py` — skill levels
	- `diamond_attack.py`, `hoop_defence.py`, `box_defence.py`, `high_guard.py` — base strategies for attack and defence
	- `cherry_picker.py`, `dodgeball_assigner.py`, `dodgeball_pass_fetch.py`, `dodgeball_dodger.py` — close beats, fetching, passing and dodging dodgeballs
	- `seeker_director.py`, `beater_seeker_focus.py` — the game after the seekers have entered
	- `volleyball_possession_calculator.py` — predicts who gets a loose volleyball
	- `moves/` — rehearsed plays: shift, drive, crossing and block for the volleyball, and the beater tactics
	- `computer_player_utility/` — motion prediction (also of the seekers circling the flag runner), interceptions, pass and shot decisions, the way around the own hoops, braking at the pitch boundary, and the throw assist for humans
- `tutorial/` — server side of the tutorial: rooms, the scenes of each step (`tactics_scenes.py`: those about tactics and moves), scripted computer players
- `name_filter/` — foul-language check for player and team names, with its word lists
- `tools/` — scripts for development (see below)
- `client/` — browser client, served at `/client`; plain JavaScript without a build step
	- `lobby.html` / `lobby_client.js` — main lobby: create or join a room, list of the public rooms, open the tutorial room
	- `player_token.js` — the secret that proves to the server which player this browser is
	- `profile.js` — your name and look, remembered by the browser
	- `room_music.js` — background music of the main lobby, the tutorial room and the game room, and its button
	- `tutorial.html` — tutorial room: Donatella's greeting, pick the beginner or advanced tutorial or a part of it
	- `room.html` / `room_client.js` — room lobby: teams, positions, names, computer skill, starting roles and room settings
	- `game.html` — game page, loads `js_game-client/main.js`
	- `styles.css`, `client_palette.js` — shared styles and colors
	- `appearance_editor.js` — popup of the room lobby to edit how a player looks in the 3D views
	- `i18n/` — languages: `i18n.js` looks up the texts, `de.js` has the German ones
	- `js_game-client/` — the game client (ES modules)
		- `main.js` — entry point
		- `network.js` — WebSocket connection, applying the server's messages to the state
		- `state_stream.js` — decoding the binary states (games and replays)
		- `connection_notice.js` — notice of a lost connection or a game that is gone
		- `input.js`, `gamepad.js` — keyboard, mouse and joystick; gamepad
		- `vibration.js` — vibration of phones
		- `state.js`, `render_state.js` — runtime state, and the predicted state that is drawn
		- `rendering.js` — top-down picture and the HUD of all views
		- `view.js`, `view_buttons.js` — switching and turning the camera
		- `button_column.js` — order and places of the buttons at the right edge
		- `followed_player.js` — whose eyes the player view looks through
		- `broadcast/` — the 3D views: broadcast camera and player's eyes (three.js)
		- `audio.js` — line-up music, crowd sounds, referee voice, volume
		- `penalty_announcements.js`, `match_popups.js` — referee calls, flag catch and game over boxes
		- `match_stats.js` — panel with the statistics
		- `startup.js` — box, music, referee calls and whistle of the line-up before the game
		- `match_replay.js` — slow motion replays of a flag catch and of the goal that ends the overtime, in their boxes
		- `tactics.js` — defence tactic, seeker tactic and moves: icons, chip and the keeper's speech bubble
		- `voices.js` — picks the browser's speech voices, for the referee and Donatella
		- `claim.js`, `player_switch.js`, `settings.js`, `fullscreen.js` — buttons and the settings menu
		- `config.js`, `palette.js`, `viewport.js`, `utils.js` — sizes, colors, canvas size, helpers
	- `replay/` — the replay room: loading a recording, playing it, timeline with the events, statistics at the moment shown
	- `tutorial/` — client side of the tutorial (Donatella and its voice in `donatella_voice.js`, speech bubbles, steps)
	- `assets/` — the sounds, the music, Donatella's voice and the icons the game uses
	- `vendor/three/` — vendored three.js build
- `assets/` — original sound recordings
- `images/` — graphics for this README
- `voice/` — Donatella's voice: how a computer voice becomes a lynx, and the recording of entered names (optional, see `tools/setup_voice.py`)
- `requirements.txt`, `render.yaml` — Python dependencies, deployment on Render

## Development

- The game is tuned in `config.py`; its comments give the units. Times are in game seconds unless the name contains `REAL`.
- The server listens on port 8000; set the `PORT` environment variable to change it.
- The API documentation generated by FastAPI is at `http://localhost:8000/docs`.
- Games are logged to `game_data/logs/` (git-ignored) while `Config.JSONL_LOGGING_ENABLED` is set: the state of every tick as gzipped JSON lines (`*_state.jsonl.gz`, `gzip -dc` shows them, `RoomJsonlStateReader` rebuilds the game states) and the decisions of the computer players as text. The replay room needs these logs; the recordings built from them are kept in `game_data/replays/`. Together they may take `Config.LOG_MAX_TOTAL_MB` (1000 MB): above that the oldest games are deleted **permanently**, when the server starts and when a room is removed. Files of the last 24 hours are always kept.

### Languages

The texts in the client are written in English, and the English text is the key of its translation: `I18N.t('Create Room')` in scripts, `data-i18n` on HTML elements. Without a translation the English text is shown.

- **Changing or adding a text:** also change it in every language file in `client/i18n/`; `python tools/check_translations.py` lists what is missing. Texts of the tutorial are spoken: `python tools/donatella_voice.py` records the new ones (after `python tools/setup_voice.py`, once per computer); until then a voice of the browser reads them.
- **Adding a language:** copy `client/i18n/de.js` to `client/i18n/<code>.js`, translate the values and add its script tag after the one of `de.js` in `lobby.html`, `tutorial.html`, `room.html`, `game.html` and `replay.html`. The language buttons and the settings menu then list it by themselves.

### Scripts

There is no automated test suite. These scripts help to check changes; run them from the repository root:

| Script | Purpose | Extra packages |
|---|---|---|
| `tools/replay_viewer.py` | replay a logged game: pause, rewind, jump to a game tick | `numpy`, `matplotlib` |
| `tools/cpu_ab_benchmark.py` | let two computer player settings or skill levels play against each other without a browser | – |
| `tools/cpu_skill_ablation.py` | measure what each part of a skill level is worth in goals | – |
| `tools/collect_cpu_throws.py` | collect passes and shots of computer players as CSV | – |
| `tools/fit_cpu_throw_models.py` | fit the pass and shot models to that CSV | `numpy`, `scikit-learn` |
| `tools/check_translations.py` | list texts without a translation and outdated translations | – |
| `tools/setup_voice.py` | install Donatella's voice in `~/.q4a_voice` (about 330 MB): for the next tool, and for a server that says the names of trainees | – |
| `tools/donatella_voice.py` | record Donatella's voice for new or changed texts of the tutorial | installed by `setup_voice.py` |
| `name_filter/build_external_blacklist.py` | rebuild the generated word list of the name filter from downloaded sources (see its docstring) | – |

For example:

```bash
python tools/replay_viewer.py
python tools/cpu_ab_benchmark.py --skill-a high --skill-b low --seeds 1-5
```

## Roadmap

- Player strengths/weaknesses adjustment
- Saving and loading of games

## License

The code may be used, changed and shared for non-commercial purposes, on terms based on the MIT License; ask before any commercial use. The sounds, the music, three.js and the word lists of the name filter have their own licenses. See [LICENSE](LICENSE) and the credits in the main lobby.

Music: "[Battle Theme A](https://opengameart.org/content/battle-theme-a)" by cynicmusic / The Cynic Project, [cynicmusic.com](https://cynicmusic.com) [pixelsphere.org](https://pixelsphere.org)

"Inspired"<br>
Kevin MacLeod ([incompetech.com](https://incompetech.com))<br>
Licensed under Creative Commons: By Attribution 4.0<br>
http://creativecommons.org/licenses/by/4.0/

## How to Contribute

- File an issue for bugs or feature requests.
- Fork and open a pull request for code changes; keep changes small and focused.
- Contact the developer team with your ideas.

Enjoy hacking on Q4A — ping me what you'd like next.
