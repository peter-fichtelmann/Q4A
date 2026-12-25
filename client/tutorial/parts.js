// The parts of the tutorial that the tutorial room (/tutorial) offers. Each one plays some of
// the sections of the complete tutorial; there are no steps of its own.

export const COMPLETE = 'complete';

/**
 * Part id -> { label, text (for the tutorial room, in English),
 *   sections (in playing order), page ('tutorial' | 'room' | 'game': where the first one is played) }
 */
export const PARTS = {
    complete: {
        label: 'Complete tutorial',
        text: 'All parts, one after the other.',
        sections: ['introduction', 'game_room', 'controls', 'startup', 'rules'],
        page: 'room',
    },
    lobby: {
        label: 'Lobby',
        text: 'Meet Donatella and quadball.',
        sections: ['introduction'],
        page: 'tutorial',
    },
    game_room: {
        label: 'Game Room',
        text: 'Positions, computer skill, your name and the start.',
        sections: ['game_room'],
        page: 'room',
    },
    controls: {
        label: 'Game - Controls',
        text: 'Move, pass, score, tackle and the cameras.',
        sections: ['controls'],
        page: 'game',
    },
    startup: {
        label: 'Game - Start',
        text: 'The line-up and "Sticks up!" at the start of each game.',
        sections: ['startup'],
        page: 'game',
    },
    rules: {
        label: 'Game - Rules',
        text: 'Positions, beats, fouls and the flag runner.',
        sections: ['rules'],
        page: 'game',
    },
};
