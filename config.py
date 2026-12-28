"""Central configuration of the server: pitch, physics, rules, flag seeker phase and computer player parameters."""
import logging

class Config:
    """
    Constants read by the server, the game logic setup and the computer players (class attributes, no instances).

    Units: lengths in m. The game logic runs in game seconds, GAME_TIME_TO_REAL_TIME_RATIO of them per real second.
    Names ending in _REAL refer to real seconds; the value without the suffix is the one in game seconds that is used.
    GameRoom (main.py) copies the rule parameters to the GameState and the physics parameters to the players and balls.
    """
    JSONL_LOGGING_ENABLED = True # write the room logs (RoomJsonlLogger)
    LOG_MAX_TOTAL_MB = 1000 # size of game_data/logs and game_data/replays together above which the oldest games are DELETED (room_cleanup.limit_logs), None: no limit
    GAME_LOGIC_UPDATE_LOG_LEVEL = logging.WARNING
    # Profiling, once per room: time the steps of GameLogic.update / of the computer player for the given number of
    # ticks / make_move calls from the start tick / move on, then log the TOP_N steps with the largest total time
    GAME_LOGIC_STEP_PROFILING_ENABLED = True
    GAME_LOGIC_STEP_PROFILE_START_TICK = 0
    GAME_LOGIC_STEP_PROFILE_NUM_TICKS = 300
    GAME_LOGIC_STEP_PROFILE_TOP_N = 40
    COMPUTER_PLAYER_STEP_PROFILING_ENABLED = True
    COMPUTER_PLAYER_STEP_PROFILE_START_MOVE = 0
    COMPUTER_PLAYER_STEP_PROFILE_NUM_MOVES = 60
    COMPUTER_PLAYER_STEP_PROFILE_TOP_N = 30
    FPS = 20 # game ticks (logic updates and state broadcasts) per real second; one tick is 1 / FPS * GAME_TIME_TO_REAL_TIME_RATIO game seconds
    GAME_TIME_TO_REAL_TIME_RATIO = 3 # 1 second real time = 3 seconds game time
    PITCH_WIDTH = 33 # y direction
    PITCH_LENGTH = 60 # x direction
    HOOP_X = 13.5 # hoop line of team 0, mirrored for team 1
    KEEPER_ZONE_X = 19 # keeper zone line of team 0, mirrored for team 1
    HOOP_DISTANCES = 2.75 # y distance between the centres of neighbouring hoops
    HOOP_RADIUS = 0.86/2 #  The inner diameter of each hoop loop must be between 81 centimeters and 86 centimeters
    HOOP_THICKNESS = 0.1
    VOLLEYBALL_RADIUS = 1.33 *0.67 / 2 / 3.14 # larger than in rulebook for better accessibility (rulebook: 65 centimeters to 67 centimeters in circumference (approximately 0.106 m))
    DODGEBALL_RADIUS = 1.33 * 0.70 / 2 / 3.14 # larger than in rulebook for better accessibility (rulebook: 68 centimeters and 70 centimeters in circumference (approximately 0.111 m))
    PLAYER_RADIUS = 0.4

    PLAYER_MAX_SPEED_REAL = 5 # m per real second
    PLAYER_MIN_SPEED_REAL = 1 # m per real second, slower than this without stick input, the player stops at once (computer players: COMPUTER_PLAYER_MIN_SPEED)
    PLAYER_THROW_VELOCITY_REAL = 13 # m per real second, throw with full strength
    PLAYER_MIN_THROW_VELOCITY_REAL = PLAYER_MAX_SPEED_REAL + 1 # m per real second, uncharged throw (instant tap); charging raises it linearly up to PLAYER_THROW_VELOCITY_REAL
    PLAYER_ACCELERATION_REAL = 4 # speed in m per real second gained per GAME second at full stick input (without the deacceleration)
    PLAYER_MAX_SPEED = PLAYER_MAX_SPEED_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    PLAYER_MIN_SPEED = PLAYER_MIN_SPEED_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    PLAYER_THROW_VELOCITY = PLAYER_THROW_VELOCITY_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    PLAYER_MIN_THROW_VELOCITY = PLAYER_MIN_THROW_VELOCITY_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    PLAYER_ACCELERATION = PLAYER_ACCELERATION_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    # Motion model for player physics and computer player trajectory estimation:
    # "analytic": deacceleration rate = acceleration / max speed, so max speed is the terminal velocity
    #             and the speed cap never binds; CPU estimates use the exact closed-form tick motion
    #             (computer_player_utility/kinematics.py) incl. ball decay, acceleration and current velocity.
    # "legacy":   deacceleration rate 0.5 with speed cap; CPU estimates assume constant velocities.
    MOTION_MODEL = "analytic"
    PLAYER_DEACCELERATION_RATE_LEGACY = 0.5 # ratio of speed lost per game second
    PLAYER_DEACCELERATION_RATE = PLAYER_ACCELERATION / PLAYER_MAX_SPEED if MOTION_MODEL == "analytic" else PLAYER_DEACCELERATION_RATE_LEGACY
    MOTION_MODEL_MAX_TICKS = 400 # look-ahead horizon of analytic estimates in game ticks (60 game s, enough to cross the pitch)
    MOTION_MODEL_SCAN_STEP = 4 # initial tick step of the scan for when a throw reaches its receiver (kinematics.first_throw_tick, refined by regula falsi), grows for far horizons
    THROW_CHARGE_TIME_REAL = 0.35 # real seconds of holding the throw action until a throw has full strength (shorter: weaker throw)
    THROW_CHARGE_FULL_TICKS = max(1, round(THROW_CHARGE_TIME_REAL * FPS)) # one charge bar per tick
    THROW_CATCH_MARGIN_FACTOR = 0.9 # analytic throws: ball has to reach within this fraction of the catch distance (receiver radius + ball radius)
    PLAYER_MIN_DIR = 0.6 # of 1, dead zone: a smaller stick input counts as none (computer players: COMPUTER_PLAYER_MIN_DIR)

    BALL_DEACCELERATION_RATE_REAL = 0.45 # ratio of speed lost per real second
    BALL_DEACCELERATION_RATE = BALL_DEACCELERATION_RATE_REAL / GAME_TIME_TO_REAL_TIME_RATIO # ratio of speed lost per game second
    BALL_REFLECT_VELOCITY_LOSS = 0.4 # ratio of velocity lost when a dodgeball is reflected by a player

    DODGEBALL_DEAD_VELOCITY_THRESHOLD_REAL = 4 # velocity m/s real when dodgeball becomes dead
    DODGEBALL_DEAD_VELOCITY_THRESHOLD = DODGEBALL_DEAD_VELOCITY_THRESHOLD_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    # A beater without a ball catches an opponent dodgeball instead of being beaten with the probability (DodgeballLogic.catch_probability)
    # (1 - angle / max angle) * ((max velocity - v) / (max velocity - dead velocity)) ** exponent
    # angle: between the way the beater runs (or ran last) and the incoming ball; v: ball velocity at the contact
    DODGEBALL_CATCH_MAX_VELOCITY_REAL = PLAYER_THROW_VELOCITY_REAL # m per real second, a dodgeball this fast is never caught; 0: no catches at all
    DODGEBALL_CATCH_MAX_VELOCITY = DODGEBALL_CATCH_MAX_VELOCITY_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    DODGEBALL_CATCH_MAX_ANGLE_DEG = 90 # from this angle on (from the side or the back) a dodgeball is never caught
    DODGEBALL_CATCH_VELOCITY_EXPONENT = 2 # 1: linear in the ball velocity, larger: fast dodgeballs are caught less often

    SEEKER_DUEL_DISTANCE = 5.0 # m; beats (computer players and throw assist) expect a seeker this close to the flag runner to keep chasing it (circling, SeekerDuel), one farther away to run on straight; from about 4-5 m on both predictions hit equally often for a usual throw (0.6 s)

    # Throw assist for humans (per player toggle in the settings menu): turns a throw onto the pass, beat or shot the human points at
    THROW_ASSIST_MAX_ANGLE_DEG = 7.5 # passes and beats: max angle between the aim and the target (where it is now, or the correct lead); the lead is added on top
    THROW_ASSIST_SEEKER_DUEL_MAX_ANGLE_DEG = 15 # the same for beats on opponent seekers within SEEKER_DUEL_DISTANCE of the flag runner, which circle around it
    THROW_ASSIST_SHOT_MAX_ANGLE_DEG = THROW_ASSIST_MAX_ANGLE_DEG / 2 # max rotation for shots, as hoops do not move
    THROW_ASSIST_SHOT_SEARCH_STEP_DEG = 0.25 # rotation step when searching the smallest rotation through a hoop
    THROW_ASSIST_SAFE_MARGIN = 0.5 # game seconds; passes and shots with at least this time margin are safe, the others risky
    THROW_ASSIST_TIME_MARGIN_CAP = 3.0 # game seconds, cap of the time margins
    THROW_ASSIST_BEAT_DODGE_TIME = 0.97 * GAME_TIME_TO_REAL_TIME_RATIO # game seconds a target needs to dodge, no beats with a longer flight (full throw: about 10 m); beat time margin = this - flight time
    THROW_ASSIST_BEAT_SAFE_TIME = 0.48 * GAME_TIME_TO_REAL_TIME_RATIO # game seconds; beats with at most this flight time (full throw: standing target up to about 6 m away) are safe, longer ones risky
    THROW_ASSIST_BEAT_PRIORITY_BONUS_DEG = 3.0 # between several safe (or several risky) beats the smallest angle is chosen; for an opponent holding a ball or a seeker it counts as this much smaller
    THROW_ASSIST_TEAMMATE_BLOCK_MARGIN = 0.2 # m; a dodgeball option is dropped if a teammate this close to the throw line (+ radii) would reflect it

    # Not seconds: in the own half the timer grows by (velocity threshold - forward velocity) * game seconds, so it is the distance in m
    # the volleyball stays behind the required advance. A standing carrier reaches 15 after about 32 game seconds.
    DELAY_OF_GAME_TIME_LIMIT = 15  # timer value for a delay of game warning/penalty
    DELAY_OF_GAME_VELOCITY_X_THRESHOLD_REAL = 1.4  # m/s in x direction the volleyball must exceed to avoid delay of game; should be slow running speed
    DELAY_OF_GAME_VELOCITY_X_THRESHOLD = DELAY_OF_GAME_VELOCITY_X_THRESHOLD_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    MAX_DELAY_OF_GAME_WARNINGS = 1  # Number of warnings before penalty per team
    NO_DELAY_OF_GAME_OPPONENT_CHASER_SQUARED_DISTANCE_THRESHOLD = 2**2 # m^2, no delay of game with an opponent chaser/keeper this close to the volleyball
    NO_DELAY_OF_GAME_OPPONENT_BEATER_SQUARED_DISTANCE_THRESHOLD = 4**2 # m^2, same for loaded opponent beaters; no effect, as beater-volleyball distances are not calculated (UtilityLogic._calculate_distances)
    STALLED_VOLLEYBALL_TIME_LIMIT = 10  # game seconds a tackled volleyball carrier keeps the ball before it goes to the closest opponent chaser/keeper
    STALLED_VOLLEYBALL_COUNTDOWN = 5  # last game seconds of the stalled volleyball limit that are counted down next to the ball
    STALLED_VOLLEYBALL_TACKLE_GRACE = 2  # game seconds without a new tackle after which the carrier counts as free again (a tackle lasts one tick, held tackles renew it)
    TURNOVER_THROW_BLOCK_TIME_REAL = 1  # real seconds a player receiving a turnover ball cannot throw (the tackle button is also the throw button)
    TURNOVER_THROW_BLOCK_TIME = TURNOVER_THROW_BLOCK_TIME_REAL * GAME_TIME_TO_REAL_TIME_RATIO
    STALLED_TURNOVER_TACKLE_IMMUNITY_TIME_REAL = 0.5  # real seconds the player receiving a stalled volleyball turnover cannot be tackled
    STALLED_TURNOVER_TACKLE_IMMUNITY_TIME = STALLED_TURNOVER_TACKLE_IMMUNITY_TIME_REAL * GAME_TIME_TO_REAL_TIME_RATIO
    RESET_DRIVE_START_GRACE_REAL = 1.0  # real seconds after the start of a drive in which its initiator may move the volleyball back across restrictor lines without a reset
    RESET_DRIVE_START_GRACE = RESET_DRIVE_START_GRACE_REAL * GAME_TIME_TO_REAL_TIME_RATIO
    ALIVE_KEEPER_BOUNDARY_PROTECTION_TIME_REAL = 2.0  # real seconds a keeper who made the volleyball alive cannot carry it out of bounds (the auto-fetch may run them into the boundary)
    ALIVE_KEEPER_BOUNDARY_PROTECTION_TIME = ALIVE_KEEPER_BOUNDARY_PROTECTION_TIME_REAL * GAME_TIME_TO_REAL_TIME_RATIO

    # an upper limit in m^2 despite its name; should be at least (4 * PLAYER_RADIUS)**2, the free way zones of BoundaryLogic
    MIN_SQUARED_DISTANCE_PLAYER_PLAYER_CALCULATION = 4 # only calculate and store distances for player pairs that are within this squared distance to save on calculations and memory, since distant players won't interact with each other

    BEAT_ATTEMPT_TIME_LIMIT = 6 # game seconds ball has time to beat player before potential third dodgeball interference
    
    VOLLEYBALL_RUNNER_STARTING_Y = 8.25 # y of the dodgeball that starts on the midline (the volleyball starts in the pitch centre)
    # Startup of a game (GameStartup), in real seconds and m
    STARTUP_TIME_LIMIT = 20 # to choose the starting position and to confirm being ready; default of a new room, None: no limit
    STARTUP_TIME_LIMIT_RANGE = (5, 120) # what the room creator can choose
    LOBBY_ABSENCE_TIME_LIMIT = 60 # until a player who left the room lobby is removed from the room
    ABSENT_PLAYER_TIME_LIMIT = 15 # after the start until the computer steers the player of a human who has not opened the game page
    STARTUP_CALL_INTERVAL = 2.0 # between "Sticks down!", "Ready!" and "Sticks up!"
    STARTUP_QUIET_TIME = 1.5 # between the last team being ready and "Sticks down!"; the clients fade out their music (audio.js, BACKGROUND_FADE_MS)
    STARTUP_RUNNER_ZONE_X = 2.0 # the starting runner zone and the volleyball runner starting line reach this far from the midline to both sides
    STARTUP_RUNNER_MIDLINE_DISTANCE = 0.5 # inside shoulder of a designated runner to the midline
    STARTUP_KEEPER_LINE_DISTANCE = 1.5 # player starting in the opponents' half to the keeper zone line
    STARTUP_OPPONENT_DISTANCE = 1.0 # between opponents on the starting sideline, shoulder to shoulder
    SEEKER_FLOOR_MINUTES_CHOICES = (20, 10, 5) # game minutes the room creator can choose instead of SEEKER_FLOOR_SECONDS; the flag runner enters as much earlier as with the defaults
    SEEKER_FLOOR_SECONDS = 20 * 60  # 20 minutes game time before seeker can enter
    FLAG_RUNNER_FLOOR_SECONDS = 19 * 60  # 19 minutes game time before flag runner can enter
    FLAG_RUNNER_RADIUS = PLAYER_RADIUS
    STATS_FLAG_RUNNER_DISTANCE = 2.0 # m, up to which a seeker counts as at the flag runner in the match statistics
    FLAG_RUNNER_MAX_SPEED_REAL = 2.5  # m per real second
    FLAG_RUNNER_MAX_SPEED = FLAG_RUNNER_MAX_SPEED_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    FLAG_RUNNER_MIN_SPEED = 0  # computer driven, so no minimum speed like for computer players
    FLAG_RUNNER_ACCELERATION_REAL = 6  # speed in m per real second gained per GAME second, like PLAYER_ACCELERATION_REAL
    FLAG_RUNNER_ACCELERATION = FLAG_RUNNER_ACCELERATION_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    FLAG_RUNNER_DEACCELERATION_RATE = 0.5  # ratio of speed lost per game second
    FLAG_RUNNER_MIN_DIR = 0  # computer driven, so no minimum direction like for computer players
    FLAG_RUNNER_RANDOM_DIRECTION_FACTOR = 0.5  # how much randomness is added to the flag runner's direction
    FLAG_RUNNER_SEEKER_AVOIDANCE_FACTOR = 0.5  # how strongly the flag runner avoids seekers
    FLAG_RUNNER_BOUNDARY_AVOIDANCE_FACTOR = 5.0  # how strongly the flag runner avoids pitch boundaries
    FLAG_RUNNER_BOUNDARY_EPSILON = 1e-5  # prevents division by zero in boundary avoidance
    FLAG_RUNNER_INTERACTION_TIME_THRESHOLD = 2.0  # game seconds of unbroken contact with the flag runner a seeker needs for one catch attempt
    FLAG_RUNNER_CATCH_PROBABILITY = 1 / 20 # probability that a catch attempt succeeds; after a failed one the contact time starts again at 0
    # The flag runner gets easier to catch the longer the seekers are on pitch (FlagRunnerLogic)
    FLAG_RUNNER_FATIGUE_PER_MINUTE = 0.03  # gain of catch probability per game minute with the seekers on pitch, relative to FLAG_RUNNER_CATCH_PROBABILITY (linear); the flag runner does not get slower
    # Handicaps of the rulebook, cumulative: game seconds after the seekers entered (rulebook: 25, 30 and 35 minutes with seekers from 20 minutes on); from their entry on it stays between the keeper zone lines
    FLAG_RUNNER_MIDLINE_HANDICAP_SECONDS = 5 * 60  # stays within FLAG_RUNNER_HANDICAP_DISTANCE of the midline
    FLAG_RUNNER_ONE_ARM_HANDICAP_SECONDS = 10 * 60  # uses one arm only: FLAG_RUNNER_CATCH_PROBABILITY is added once more
    FLAG_RUNNER_RUNNER_LINE_HANDICAP_SECONDS = 15 * 60  # stays also within FLAG_RUNNER_HANDICAP_DISTANCE of the volleyball runner starting line
    FLAG_RUNNER_HANDICAP_DISTANCE = 1.5  # m
    FLAG_CATCH_CONTINUE_TIMER_REAL_SECONDS = 20.0  # real seconds the game pauses after a flag catch before it continues (overtime) or ends, to show an information message; the first half also has to fit the 9 s slow motion replay (client/js_game-client/match_replay.js)
    FLAG_CATCH_CONTINUE_TIMER = FLAG_CATCH_CONTINUE_TIMER_REAL_SECONDS * GAME_TIME_TO_REAL_TIME_RATIO
    # Tutorial only, restored when the next scenario starts. The elastic collision
    # pushes seeker and runner apart on contact, so holding the live 2 s of unbroken
    # contact is rare: a seeker chasing head-on earns a roll only every ~9 s, which
    # even at 1/3 leaves the catch demo taking half a minute or more. A shorter
    # threshold is what makes it land in ~10 s while still needing luck.
    TUTORIAL_FLAG_RUNNER_CATCH_PROBABILITY = 1 / 3
    TUTORIAL_FLAG_RUNNER_INTERACTION_TIME_THRESHOLD = 1.0


    N_CHASERS_TEAM_0 = 3
    N_CHASERS_TEAM_1 = 3
    N_KEEPERS_TEAM_0 = 1
    N_KEEPERS_TEAM_1 = 1
    N_BEATERS_TEAM_0 = 2
    N_BEATERS_TEAM_1 = 2
    N_SEEKERS_TEAM_0 = 1
    N_SEEKERS_TEAM_1 = 1


    COMPUTER_PLAYER_TICK_RATE = 5 # number of game ticks between computer player updates
    COMPUTER_PLAYER_MIN_DIR = 0
    COMPUTER_PLAYER_MIN_SPEED_REAL = 0
    COMPUTER_PLAYER_MIN_SPEED = COMPUTER_PLAYER_MIN_SPEED_REAL / GAME_TIME_TO_REAL_TIME_RATIO
    COMPUTER_PLAYER_LOG_LEVEL = logging.WARNING # logging.INFO: the decisions of the computer players are written to *_computer_player.log
    COMPUTER_PLAYER_DEFAULT_SKILL = 'medium' # skill level of a team's computer players in a new room (a key of skill_kwargs['levels']), set per team in the room lobby
    COMPUTER_PLAYER_KWARGS = { # constructor arguments of the ComputerPlayerOrchestrator, which passes the nested dicts on to the named classes
        'skill_kwargs': { # TeamSkill: what differs between the skill levels of a team's computer players
            'noise_hold_time': 2.0, # game seconds a decision noise value of one (variable, player, target) is kept before it is redrawn (+-25 %)
            'chance_hold_time': 4.5, # game seconds the decision to beat / to tackle the volleyball holder (beat_probability, tackle_probability) is kept per (player, holder) before it is redrawn (+-25 %)
            'decision_noise': { # the only variables that get noise: standard deviation at noise_scale 1, in the unit of the variable; used for the decision only, never for aim or motion
                'shot_time_margin': 0.3, # game seconds, ScoreAttempter: time margin of a shot at a hoop
                'pass_time_margin': 0.3, # game seconds, PassEvaluator: time margin of a pass
                'pass_position_penalty': 0.3, # relative (penalty * exp(noise)), base attack: ranking of the pass receivers
                'beater_throw_distance': 1.0, # m, BeaterThrowDecider: distance to the volleyball holder / loaded opponent beater
                'cherry_pick_distance': 0.5, # m, CherryPicker: distance to the cherry pick target
            },
            'levels': { # 'high' is the computer player without any handicap
                # noise_scale: factor of the decision noise (a number, or {variable: factor} with 0 for the others)
                # dodge_probability: share of the opponent dodgeball throws that are sidestepped, decided once per player and throw
                # aim_error_deg: standard deviation of the angle error of shots, passes and beats
                # reaction_time: game seconds a chance to shoot, pass, beat or intercept has to last before it is taken (0 for all levels: every level decides at each computer player step)
                # anticipation: play against where a pass in flight will be caught (incl. interception runs, contesting a loose volleyball, tackle support)
                # defence_delay: game seconds the defence lags behind the volleyball: chasers, keeper and beaters position against where it was, and go for a pass or shot only that much later
                # beat_probability: share of the chances to throw at the volleyball holder that defending beaters take
                # tackle_probability: share of the contacts with the volleyball holder that chasers/keepers use to tackle
                # guard_angle_error_deg: standard deviation of the angle around their hoop by which hoop chasers stand beside the line hoop -> volleyball (high guard: around the guarded opponent, beside its passing lane)
                # high_guard_throw_distance: m, beaters throw at the volleyball carrier from this close in the high guard (otherwise beater_throw_threshold_volleyball_holder)
                # high_guard_mark_distance: m, guards of the high guard stand this far from their opponent in its passing lane
                'low': {'noise_scale': 1.2, 'dodge_probability': 0.0, 'aim_error_deg': 6.0, 'reaction_time': 0.0, 'anticipation': False,
                        'defence_delay': 1.5, 'beat_probability': 0.4, 'tackle_probability': 0.7, 'guard_angle_error_deg': 20.0,
                        'high_guard_throw_distance': 6.0, 'high_guard_mark_distance': 2.5},
                'medium': {'noise_scale': 0.6, 'dodge_probability': 0.5, 'aim_error_deg': 3.0, 'reaction_time': 0.0, 'anticipation': True,
                           'defence_delay': 0.4, 'beat_probability': 0.9, 'tackle_probability': 0.95, 'guard_angle_error_deg': 6.0,
                           'high_guard_throw_distance': 5.0, 'high_guard_mark_distance': 1.6},
                'high': {'noise_scale': 0.0, 'dodge_probability': 1.0, 'aim_error_deg': 0.0, 'reaction_time': 0.0, 'anticipation': True,
                         'defence_delay': 0.0, 'beat_probability': 1.0, 'tackle_probability': 1.0, 'guard_angle_error_deg': 0.0,
                         'high_guard_throw_distance': 4.0, 'high_guard_mark_distance': 1.0},
            },
        },
        # 'throwing_probability': 0.3, # for RandomComputerPlayer, probability of throwing each tick
        'move_buffer_factor_x': 1.4, # MoveAroundHoopBlockage: detours around the own hoops pass the blockage zone at this factor times its half width in x (player + volleyball radius)
        'move_buffer_factor_y': 1.4, # same in y (half width: hoop + player radius); also the distance of the hoop chasers from their hoops
        'scoring_kwargs': { # ScoreAttempter, shared by the base attack and the moves
            'score_squared_max_distance': 8**2, # maximum squared distance from volleyball to consider scoring
            'scoring_threshold': 0.95, # minimum interception score (chance of not being intercepted) to attempt a score ('beam' model)
            'interception_model': 'time_margin', # 'beam' (angle cone) or 'time_margin' (defender reach time vs shot arrival with ball decay)
            'shot_time_margin': 0.0, # game seconds, shoot if the fastest defender reaches the shot at least this much after it passes the hoop ('time_margin' model; tuned with intercept_margin on)
            'min_shot_angle': 20, # degrees, never shoot at a hoop seen at less than this angle to the hoop line (from far to the side)
            'angle_scaled_risk': True, # allowed interception risk scales with sin(angle to the hoop line): 90° the plain threshold, 20° about a third
            'shot_risk_time_scale': 0.1, # game seconds, logistic scale turning a time margin into an interception risk ('time_margin' model with angle_scaled_risk)
        },
        'passing_kwargs': { # PassEvaluator, shared by the base attack and the moves
            'passing_evade_vector_position_penalty_weight': 100, # pass-to-player score = squared distance to closest attack hoop + weight * squared evade vector magnitude
            'interception_model': 'time_margin', # 'beam' (angle cone) or 'time_margin' (defender reach time vs receiver reach time with ball decay)
            'pass_time_margin': 0.25, # game seconds, pass if the receiver reaches the ball at least this much before the fastest defender ('time_margin' model; tuned with intercept_margin on)
            'active_receiver': True, # the receiver runs to the ball like the defenders, instead of keeping its stick input
        },
        'action_evaluator_kwargs': { # ActionEvaluator: carrier (base attack and moves) rates shoot, pass and hold as goal probabilities; everything below decision_model is only used with 'value'
            'decision_model': 'rules', # 'rules': shoot if safe enough, else pass to the first safe receiver by position penalty; 'value': ActionEvaluator
            'near_hoop_distance': 12.0, # m, receivers/carriers closer than this to an opponent hoop get the detailed shot model, farther ones a cheap estimate
            'pass_risk_time_scale': 0.25, # game seconds, logistic scale turning the pass time margin into an interception risk (only without a pass_completion_model)
            'reach_risk_time_scale': 0.5, # game seconds, logistic scale of the race to the shooting spot against the defenders
            'approach_decay': 8.0, # m, value decay with the distance still to run to the shooting spot
            'far_shot_success': 0.7, # assumed shot success from the shooting spot for positions beyond near_hoop_distance (cheap estimate)
            'tier_blend_width': 2.0, # m, near and far values are blended linearly over this band around near_hoop_distance (continuous value)
            'pressure_distance': 4.0, # m, an opponent chaser/keeper closer than this lowers the value
            'held_risk_distance': 5.0, # m, a loaded opponent beater this far away means dodgeball risk 0.5 (closer more)
            'held_risk_width': 1.0, # m, logistic width of the held dodgeball risk
            'flying_risk_horizon': 2.0, # game seconds, opponent dodgeballs in flight arriving later are ignored
            'flying_risk_undodgeable': 1.0, # dodgeball risk of a flying dodgeball the player cannot sidestep in time
            'flying_risk_dodgeable': 0.3, # dodgeball risk of a flying dodgeball the player can sidestep
            'hold_discount': 0.9, # holding the volleyball is worth this fraction of the carrier's position value
            'possession_value': 0.45, # goal probability of keeping the volleyball anywhere (about the measured goals per possession); a lost pass or missed shot ends it
            'decision_margin': 0.005, # a shot or pass must beat hold * (1 + decision_margin_relative) + decision_margin
            'decision_margin_relative': 0.1,
            'decision_temperature': 0.0, # > 0: softmax among the options within the decision margin of the best
            'max_pass_candidates': 3, # receivers evaluated in detail (chosen by the cheap estimate)
            'min_pass_completion': 0.8, # passes below this completion probability are never played (value model vs rules: 0 -> -0.18..-0.34, 0.8 -> -0.07, 0.9 -> -0.19 goals per game)
            # logistic models fitted to 74k logged CPU passes/shots (900 headless games, rules / exploratory / value play, charged throws);
            # features: time margin (clipped to +-3 game s), distance (m), sin(angle to the hoop line) / catch time (game s), strength ratio, plus derived terms
            'shot_success_model': {"intercept": 1.45611, "time_margin": 7.99642, "distance": 0.20816, "sin_angle": -5.1274, "time_margin_sq": 0.06604, "time_margin_pos": -8.46336, "margin_capped": -0.99466, "distance_sq": 0.00061, "time_margin_x_distance": 0.00347, "sin_angle_sq": 3.08142, "time_margin_x_sin_angle": 0.74283},
            'pass_completion_model': {"intercept": 6.81163, "time_margin": 2.7471, "distance": 0.03301, "catch_time": -0.82446, "strength_ratio": -16.32672, "time_margin_sq": -0.65543, "time_margin_pos": 1.93795, "margin_capped": 0.72382, "distance_sq": 0.00487, "time_margin_x_distance": 0.04753, "catch_time_sq": 0.03035, "time_margin_x_catch_time": 0.07193, "strength_ratio_sq": 12.3361, "time_margin_x_strength_ratio": -3.12282},
        },
        'diamond_attack_kwargs': {
            'chaser_keeper': {
                'chaser_evade_beater_weight': 16, # opponent evade vectors have magnitude weight / distance^2
                'chaser_evade_chaser_keeper_weight': 4,
                'chaser_evade_opponent_max_magnitude': 2, # cap of each opponent's evade vector after the weight
                'chaser_evade_teamate_chaser_keeper_weight': 1.5,
                'chaser_pull_teammate_chaser_keeper_distance': 12, # m, beyond this the quadratic pull to a teammate outweighs the teammate evasion (max passing distance)
                'volleyball_holder_evade_own_hoop_weight': (0.5, 1.0), # first weight x-axis, second weight y-axis. Larger y because of hoop radius
                'positioning_boundary_buffer_distance': 3, # distance from boundary at which to start evading boundary
                'passing_threshold': 0.95, # minimum interception score (chance of not being intercepted) to attempt a pass ('beam' model only; 'time_margin' uses pass_time_margin)
                'passing_squared_max_distance': 20**2, # maximum squared distance from volleyball to consider passing (also used by moves)
                'chaser_pull_closest_teammates': 2, # only this many closest teammates not knocked out pull (None: all)
                'tackle_support_players': 2, # closest off-ball teammates moving to support spots while the own carrier is tackled (None: off)
                'tackle_support_window': 1.0, # game seconds after a tackle the carrier counts as tackled
                'tackle_support_distance': 4.0, # m, support spots around the carrier
                'tackle_support_max_distance': 12.0, # m, only teammates this close to the carrier support
                'tackle_support_margin_cap': 1.0, # game seconds, a better pass time margin of a spot does not count
                'tackle_support_travel_weight': 0.3, # spot rating lost per game second of running to it
                'tackle_support_spacing': 2.0, # m, minimum distance between the spots of two supporters
            },
            'beater': {
                'unloaded_beater_evade_loaded_opponent_beater_weight': -20, # negative for anti-evade: get close to loaded opponent beaters to try to get the ball from them (unloaded opponent beaters are only evaded by loaded beaters)
                'loaded_beater_evade_loaded_opponent_beater_weight': -15,
                'loaded_beater_evade_unloaded_opponent_beater_weight': 4.0,
                'anticipate_volleyball': True, # during a pass, move to where the volleyball will be caught
            },
        },
        'hoop_defence_kwargs': {
            'chaser_keeper': {
                'anticipate_volleyball': True, # position against where a pass in flight will be caught (hoop assignment, in front/behind)
                'orient_to_volleyball': True, # hoop chasers stand on the line hoop -> volleyball instead of straight in front of the hoop
                'between_hoops_fraction': None, # volleyball's y between two hoops: hoop chasers move this fraction of the way to its y (None: off; all three hoops are covered)
                'stable_hoop_assignment': True, # chasers keep their hoops (least total distance) instead of the closest hoop to the volleyball taking its closest chaser first
            },
            'beater': {
                'beater_evade_beater_buddy_weight': 3,
                'beater_evade_volleyball_weight': -3.5, # negative for anti-evade
                'beater_evade_chaser_keeper_weight': -0.5, # negative for anti-evade
                'loaded_beater_evade_beater_weight': 2, # loaded beaters evade other beaters
                'unloaded_beater_evade_beater_weight': -2, # unloaded beaters try to make contact with other close opponent beaters
                'unloaded_beater_max_x_to_midline': 8, # m, unloaded beaters only go for opponent beaters while farther than this from the midline (11: only inside the keeper zone, 0: up to the midline)
                'positioning_boundary_buffer_distance': 3, # distance from boundary at which to start evading boundary
                'anticipate_volleyball': True, # during a pass, the pull to the volleyball goes to where it will be caught
                'throw_at_receiver': True, # throw at the expected receiver of a pass in flight like at a holder
            },
        },
        'box_defence_probability': 0.5, # chance that a team uses the box defence instead of the hoop defence for chasers/keeper, drawn each time it starts defending
        'box_defence_kwargs': {
            'chaser_keeper': {
                'marking_distance': 1.5, # m from the marked opponent towards the volleyball (passing lane)
                'marking_max_distance': 10, # m, only opponent chasers/keepers this close to the volleyball are marked
                'hoop_clearance_x': 1.0, # m, box players stay at least this far in front of the hoops
                'min_defender_distance': 3.0, # m, the marker keeps at least this distance from the defender going for the volleyball
                'max_y_offset': 7.0, # m, pressers/markers stay within this y distance of the centre hoop; opponents further to the sides are not marked
                'assign_by_total_distance': False, # presser and marker by the smaller sum of distances to the volleyball and the marking position
                'anticipate_volleyball': True, # like hoop_defence_kwargs; the expected receiver of a pass is pressed
                'orient_to_volleyball': True, # like hoop_defence_kwargs, for the hoop chasers
                'between_hoops_fraction': 0.5, # like hoop_defence_kwargs, for the hoop chasers
                'stable_hoop_assignment': True, # like hoop_defence_kwargs, for the hoop chasers
                'split_at_centre_y': True, # the two box players in front of the hoops stay on their side of the centre hoop's y
            },
        },
        'high_guard_probability': 0.3, # chance that a team may play the high guard in a defence, drawn each time it starts defending; it then replaces the hoop or box defence while its conditions hold (humans can also choose it, then it is played without the conditions)
        'high_guard_kwargs': { # aggressive defence with dodgeball control: beaters go for the volleyball carrier, chasers/keeper deny the passes; see also high_guard_* of the skill levels
            'conditions': { # HighGuardConditions
                'min_players_behind': 3, # start: chasers/keepers on stick closer to their own hoops than the volleyball
                'beater_tolerance': 4.0, # m, start and going on: a loaded beater is at most this much farther from the own hoops than the volleyball carrier
                'max_unguarded': 2, # end: this many opponent chasers/keepers without the volleyball are unguarded due to knocked out guards
                'flying_lane_margin': 1.0, # m, a thrown dodgeball passing the carrier this close (+ radii) keeps the high guard going
            },
            'chaser_keeper': {
                'guard_lead_time': 0.5, # game seconds, guards run to where their opponent will be after this time
                'keep_opponent_bonus': 1.5, # m, the opponent a guard already has counts this much closer in the assignment
            },
            'beater': { # in addition to hoop_defence_kwargs['beater'], which hold for unloaded beaters
                'goal_side_distance': 3.0, # m, loaded beaters run to a spot this far from the carrier on the side of the own hoops
                'side_offset': 2.0, # m, two loaded beaters come from this far to both sides
                'max_lead_time': 2.0, # game seconds, the carrier's velocity is extrapolated for at most this long
                'keeper_zone_wait_distance': 1.5, # m, they wait this far in front of the keeper zone line for a keeper in its keeper zone (immune)
                'immune_distance': 3.0, # m, and this far from other immune carriers and from a dead volleyball
            },
        },
        'beater_throw_kwargs': { # BeaterThrowDecider
            'teammate_block_margin': 0.2, # m; no throw if a teammate is this close to the throw line (+ radii), as it would reflect the dodgeball (None: off)
        },
        'dodgeball_assigner_kwargs': { # DodgeballAssigner
            'missed_throw_lane_margin': 0.5, # m; a thrown dodgeball with no opponent this close to its path (+ radii) is fetched by the throwing team right away (None: only once dead)
        },
        'dodgeball_pass_fetch_kwargs': { # DodgeballPassFetch: a loaded beater passes to its unloaded teammate and fetches a free dodgeball close to it (None: off)
            'fetch_distance': 6.0, # m, free dodgeball at most this far from the passer
            'carrier_distance_ratio': 0.5, # in defence the fetch distance is this times the passer's distance to the volleyball carrier (at most fetch_distance)
            'max_pass_distance': 12.0, # m, teammate at most this far from the passer
            'reach_margin': 0.5, # game s, the passer reaches the free dodgeball at least this much before its teammate and every opponent beater
            'max_duration': 6.0, # game s, timeout (longer for a fetch that takes longer)
            'sure_reach_margin': 1.0, # game s, a free dodgeball the passer reaches this much before every opponent beater is fetched beyond fetch_distance too (None: off)
            'max_fetch_time': 8.0, # game s, the passer reaches such a farther dodgeball within this time
            'own_hoop_drop_offset': 2.0, # m in front of the own centre hoop, where the dodgeball is thrown for a knocked out teammate (None: only passes to teammates on pitch)
            'min_seeker_distance': 5.0, # m, with a seeker focus only a passer at least this far from the opponent seeker (its target, see throw_distance of the seeker focus) goes for a second dodgeball (None: no pass and fetch with a seeker focus)
        },
        'beater_throw_threshold_volleyball_holder': 5, # distance in m for beater to throw at volleyball holder
        'beater_throw_threshold_loaded_beater': 4, # distance in m for beater to throw at loaded opponent beater
        'charged_throw_kwargs': { # throws are charged (Config.THROW_CHARGE_TIME_REAL) before they leave
            'unaware_ticks': None, # charge ticks the players keep their input before going for the ball in the throw estimates (None: the whole charge, nobody sees it; A/B: whole charge +1.48 vs 5 ticks, 5 ticks +1.27 vs 0)
        },
        'intercept_margin': 0.0, # game seconds; every defender that reaches a pass/shot in flight at most this much after the receiver (or the hoop) goes for it (None: only the fastest player and the contester)
        'volleyball_boundary_margin': 0.05, # m; chasers/keepers holding or going for a live volleyball brake in time to stop this far in front of the boundary line (None: off, they may carry it out of bounds)
        'possession_kwargs': { # VolleyballPossessionCalculator, loose volleyball
            'possession_switch_margin': 0.0, # game seconds the other team has to be faster to take over the predicted possession
            'loose_ball_contest_margin': 0.45, # game seconds; the other team's fastest player also races for the volleyball if at most this much slower (None: off)
        },
        'dodge_kwargs': { # DodgeballDodger
            'dodge_horizon': 2.0, # game seconds; CPU players sidestep an opponent dodgeball that would hit them within this time (None: off)
            'dodge_buffer': 0.3, # m added to the hit distance (player radius + ball radius)
            'catch_threshold': 0.35, # an unloaded beater that would dodge runs at the dodgeball instead if it then catches it with at least this probability (None: always dodge)
        },
        'cherry_pick_kwargs': { # CherryPicker, close beats of unprotected opponent chasers/keepers by loaded beaters
            'cherry_pick_distance': 1.5, # m, throw when the target is this close (None: off)
            'follow_distance': 3.0, # m, follow a target this close until it is within the cherry pick distance (None: no following)
            'follow_duration': 1.5 * GAME_TIME_TO_REAL_TIME_RATIO, # game seconds, give up following after 1.5 real seconds
            'protection_radius': 4.0, # m, no loaded opponent beater this close to the target or the beater
            'recovery_margin': 1.0, # m, the beater is closer to the target (rebound) than every opponent beater by this
            'own_hoop_safe_distance': 15.0, # m, on defence only when the volleyball is at least this far from the own hoops
            'include_seekers': True, # the opponent seeker is a cherry pick target too while the seekers are on pitch
            'protect_carrier_distance': 2.0, # m, on attack an opponent chaser/keeper this close to the own carrier is followed and beaten with priority (None: off)
        },
        'beater_seeker_focus_kwargs': { # BeaterSeekerFocus, once the seekers are on pitch
            'seeker_focus_beaters': 2, # beaters per team (closest to the own seeker) that play the seeker game instead of the volleyball game; 0: off
            'guard_distance': 2.0, # m, focus beaters stand this far from the own seeker towards the closest loaded opponent beater
            'throw_distance': 5.0, # m, focus beaters only throw at these seeker threats this close (at the volleyball holder: beater_throw_threshold_volleyball_holder)
            'loaded_beater_threat_distance': 8.0, # m, loaded opponent beaters this close to the own seeker are beaten
            'opponent_seeker_threat_distance': 4.0, # m, the opponent seeker is beaten when this close to the flag runner
            'seeker_focus_probability': 2 / 3, # chance that a team plays the seeker phase with seeker focus beaters (otherwise all beaters keep the volleyball focus), drawn when the seekers enter
        },
        'move_request_kwargs': { # attack moves requested by a human teammate (game seconds)
            'timeout': 4.0, # a request that cannot start within this time is dropped
            'duration_factor': 2.0, # requested volleyball moves may start far from the opponent hoops and get this many times their max_duration
            'pass_patience': 3.0, # the carrier of a requested shift waits this long for a good pass, then plays the least risky one
        },
        'moves': { # sampled by the ComputerPlayerOrchestrator; times in game seconds; each pass_interception_threshold is for the 'beam' model only ('time_margin' uses pass_time_margin)
            'volleyball_shift': {
                'start_probability_per_second': 0.2, # probability that the move is tried within one game second
                'cooldown': 3, # after the move ended, before the same team may start it again
                'max_duration': 12, # timeout
                'attack_line_fraction': 0.6, # participants must be past 3/5 of the pitch seen from their own end
                'min_participants': 3, # on-stick CPU chasers/keepers past the attack line, carrier included
                'pass_interception_threshold': 1.0, # >= 1: no opponent chaser/keeper in the interception cone
                'loaded_beater_radius': 7, # m, no loaded opponent beater this close to the receiver
                'max_pass_penalty_worsening': 100, # m^2, how much worse the receiver's pass-to-player score may be than the carrier's (e.g. 10 m -> 14 m from the hoops)
                'delay_of_game_fraction': 0.5, # stop once the delay of game timer reaches this fraction of the limit
            },
            'volleyball_drive': {
                'start_probability_per_second': 0.05, # probability that the move is tried within one game second
                'cooldown': 3, # after the move ended, before the same team may start it again
                'max_duration': 5 * GAME_TIME_TO_REAL_TIME_RATIO, # timeout, 5 real seconds
                'min_chaser_keepers': 3, # chasers/keepers of the team not knocked out
                'dodgeball_pass_distance': 3, # m, pass when an opponent live dodgeball is closer than this to the carrier
                'tackle_window': 1.0, # pass when the carrier was tackled within this time (tackles are one-shot actions)
                'pass_interception_threshold': 0.95, # minimum interception score of the pass
                'hoop_switch_margin': 0.2, # interception score another hoop must be better by to change the target hoop
            },
            'volleyball_shift_drive': { # volleyball_shift, then volleyball_drive for the new carrier if the second pass was caught
                'start_probability_per_second': 0.3, # probability that the move is tried within one game second
                'cooldown': 3,
                'shift': {
                    'max_duration': 12,
                    'attack_line_fraction': 0.6,
                    'min_participants': 3,
                    'pass_interception_threshold': 1.0,
                    'loaded_beater_radius': 7,
                    'max_pass_penalty_worsening': 100,
                    'delay_of_game_fraction': 0.5,
                },
                'drive': {
                    'max_duration': 5 * GAME_TIME_TO_REAL_TIME_RATIO,
                    'min_chaser_keepers': 3,
                    'dodgeball_pass_distance': 3,
                    'tackle_window': 1.0,
                    'pass_interception_threshold': 0.95,
                    'hoop_switch_margin': 0.2,
                },
            },
            'volleyball_crossing_drive': { # volleyball_crossing (scissors in front of a defender), then volleyball_drive after the exit run
                'start_probability_per_second': 0.3, # probability that the move is tried within one game second
                'cooldown': 3,
                'crossing': {
                    'max_duration': 15, # timeout of the crossing incl. exit run
                    'teammate_max_distance': 20, # m, receiver at most this far from the carrier (max passing distance)
                    'teammate_min_lateral': 2, # m, receiver at least this far to the side (y) of the carrier, so the paths cross
                    'opponent_max_distance': 10, # m, defender at most this far from the midpoint of carrier and receiver
                    'crossing_distance': 1.6, # m, crossing point in front of the defender (towards the attackers)
                    'min_approach_distance': 1.5, # m, both runners at least this far behind the crossing point at the start
                    'hoop_clearance': 2.0, # m, crossing point at least this far in front of the opponent hoop line
                    'receiver_behind_distance': 1.0, # m, the receiver crosses this far behind the carrier's crossing point (no contact)
                    'receiver_time_gap': 0.5, # game s the receiver reaches its crossing point after the carrier reaches its own
                    'min_stick_input': 0.2, # lowest stick input when slowing down to keep the timing (low, so the carrier can wait for a far receiver)
                    'loaded_beater_path_distance': 4, # m, no loaded opponent beater this close to the paths to the crossing point
                    'blocking_path_distance': 1.5, # m, no other opponent chaser/keeper this close to the paths to the crossing point
                    'exit_angle': 45, # degrees of the exit lines from the attack direction
                    'opponent_prediction_time': 1.0, # game s; pass if the defender will then be closer to the carrier than to the receiver, else dummy
                    'pass_interception_threshold': 0.95, # minimum interception score of the pass at the crossing
                    'max_pass_distance': 4, # m, carrier-receiver distance at the crossing above which the move fails (out of sync)
                    'exit_duration': 2.0, # game s the holder runs its exit line before the drive starts
                    'tackle_window': 1.0, # carrier counts as tackled this long after a tackle
                },
                'drive': {
                    'max_duration': 5 * GAME_TIME_TO_REAL_TIME_RATIO,
                    'min_chaser_keepers': 3,
                    'dodgeball_pass_distance': 3,
                    'tackle_window': 1.0,
                    'pass_interception_threshold': 0.95,
                    'hoop_switch_margin': 0.2,
                },
            },
            'volleyball_block_drive': { # volleyball_block (a teammate screens the one defender who could intercept the drive), then volleyball_drive once the defender is passed
                'start_probability_per_second': 0.3,
                'cooldown': 3,
                'block': {
                    'max_duration': 10, # timeout of the block phase
                    'blocker_max_distance': 20, # m, blocker at most this far from the carrier (max passing distance)
                    'block_offset': 0.9, # m, the screen spot is this far beside the defender, on the side the blocker comes from (about body contact)
                    'block_set_width': 0.8, # m, block counts as set once the blocker is this close to the screen spot
                    'max_lead_time': 1.5, # game s, the blocker aims at the screen spot moved by the defender's velocity times its arrival time, at most this
                    'max_setup_time': 4.0, # game s, the blocker reaches the screen spot within this time at the start
                    'unset_stick_input': 0.2, # lowest carrier stick input while waiting for the screen (the carrier is synced to reach the lane when it stands)
                    'screen_clearance': 1.5, # m, the carrier's lane is this far beyond the screen spot
                    'loaded_beater_path_distance': 4, # m, no loaded opponent beater this close to the carrier's run to the lane at the start
                    'second_interceptor_margin': 0.0, # game s, the next opponent can intercept the run at least this much later than the blocked defender (0: no condition; CPU defenders cluster, gaps are mostly < 0.5 s)
                    'min_defender_hoop_distance': 3.0, # m, the defender is at least this far from the target hoop (no hoop guard)
                    'min_defender_distance': 3.0, # m, the defender is at least this far from the carrier at the start
                    'max_defender_closing_speed': 1.0, # m/s, the defender runs at the carrier at most this fast at the start (a pressing defender cannot be screened)
                    'tackle_window': 1.0, # carrier counts as tackled this long after a tackle
                },
                'drive': {
                    'max_duration': 5 * GAME_TIME_TO_REAL_TIME_RATIO,
                    'min_chaser_keepers': 3,
                    'dodgeball_pass_distance': 3,
                    'tackle_window': 1.0,
                    'pass_interception_threshold': 0.95,
                    'hoop_switch_margin': 0.2,
                },
            },
            # attack beater tactics (exclusive group 'beater_tactic': at most one per team at a time)
            'beater_get_control': { # one dodgeball: corner a loaded opponent beater, the unloaded beater catches a missed throw behind it
                'start_probability_per_second': 0.1,
                'cooldown': 3,
                'max_duration': 20, # timeout
                'max_target_distance': 15.0, # m, loaded opponent beater at most this far from the own loaded beater at the start
                'catch_distance': 3.0, # m, catch spot of the unloaded beater behind the target on the throw line
                'unloaded_evade_target_weight': 1.0, # the unloaded beater evades the target on the way to the catch spot
                'loaded_evade_unloaded_opponent_weight': 1.0, # the loaded beater evades the opponent unloaded beater
                'throw_distance': 4.0, # m, the loaded beater throws at the target this close
                'set_distance': 1.5, # m, the catcher counts as set this close to its spot
                'max_wait': 1.5, # game s in throw range waiting for the catcher before throwing anyway
                'recover_duration': 4.0, # game s after the release to win the dodgeballs
            },
            'beater_cherry_pick_claim': { # one dodgeball: the loaded beater holds a backup spot between midline and opponent keeper zone, cherry-picks and claims the rebound
                'start_probability_per_second': 0.1,
                'cooldown': 3,
                'max_duration': 20, # timeout
                'band_margin': 1.0, # m, band from the midline + this to the opponent keeper line - this
                'backup_distance': 4.0, # m behind the volleyball towards the own centre hoop
                'evade_unloaded_beater_weight': 4.0, # evade unloaded opponent beaters while holding
                'cherry_pick_distance': 2.0, # m, throw at a target this close
                'follow_distance': 4.0, # m, follow a target this close while in the band
                'protection_radius': 4.0, # m, no loaded opponent beater this close to the target
                'recovery_margin': 1.0, # m, closer to the target (rebound) than every other opponent beater by this
                'rebound_duration': 6.0, # game s after the release to get the dodgeball back
            },
            'beater_ready_go': { # two dodgeballs: both beaters go for an opponent beater from two sides, one throw at a time
                'start_probability_per_second': 0.1,
                'cooldown': 3,
                'max_duration': 20, # timeout
                'max_target_distance': 20.0, # m, target opponent beater at most this far from the midpoint of the own beaters (a loaded one, else the closest unloaded one)
                'approach_distance': 3.0, # m, approach spots this far in front of the target
                'side_offset': 2.0, # m, approach spots this far to both sides
                'throw_distance': 4.0, # m, throw at the target this close
                'evade_unloaded_beater_weight': 4.0, # evade the opponent unloaded beater (not the target)
                'retarget': True, # after a beat, go on once against the other opponent beater
            },
            'beater_unloaded_attack': { # two dodgeballs before the keeper zone: one dodgeball down at the midline and guarded, the other beater tackles unloaded
                'start_probability_per_second': 0.2,
                'cooldown': 3,
                'max_duration': 25, # timeout
                'keeper_line_trigger_distance': 6.0, # m, the leading own beater at most this far before the opponent keeper line
                'drop_offset': 1.0, # m, the dodgeball comes to rest this far before the midline (own side)
                'guard_distance': 1.5, # m, the guard stands this far from the midline dodgeball towards the closest opponent beater
                'protect_throw_distance': 4.0, # m, beat opponent beaters this close to the midline dodgeball
                'own_hoop_drop_offset': 2.0, # m, hand back dodgeball comes to rest this far in front of the own centre hoop
            },
        },
    }


  