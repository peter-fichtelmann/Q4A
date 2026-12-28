// The parts of the tutorial that the tutorial room (/tutorial) offers. Each one plays some of
// the sections of the beginner or the advanced tutorial; there are no steps of its own.

export const BEGINNER = 'beginner';

/**
 * Part id -> { label, text (for the tutorial room, in English),
 *   sections (in playing order), page ('room' | 'game': where the first one is played) }
 */
export const PARTS = {
    beginner: {
        label: 'Beginner tutorial',
        text: 'Everything for your first game, step by step.',
        sections: ['game_room', 'controls', 'startup', 'rules'],
        page: 'room',
    },
    advanced: {
        label: 'Advanced tutorial',
        text: 'Special rules, and tactics and moves for your team.',
        sections: ['advanced_rules', 'tactics'],
        page: 'game',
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
        text: 'Positions, beats, the keeper and the flag runner.',
        sections: ['rules'],
        page: 'game',
    },
    advanced_rules: {
        label: 'Advanced - Rules',
        text: 'Stalled ball, delay of game, resets and the third dodgeball.',
        sections: ['advanced_rules'],
        page: 'game',
    },
    tactics: {
        label: 'Advanced - Tactics',
        text: 'Choose how your team defends and ask for attack moves.',
        sections: ['tactics'],
        page: 'game',
    },
};
