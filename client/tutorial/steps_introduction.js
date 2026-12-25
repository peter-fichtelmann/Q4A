// Tutorial section 'introduction': on the room page in the complete tutorial, in the tutorial
// room itself as the part "Lobby".

import { QUIPS } from './donatella.js';

export const introductionSection = {
    id: 'introduction',
    steps: [
        {
            id: 'meet_donatella',
            hero: true,
            quip: QUIPS.meow,
            text: ["I'm Donatella — lynx, mascot, legend.", "And you, trainee, are my next champion."],
            interaction: 'next',
        },
        {
            id: 'objective',
            hero: true,
            quip: QUIPS.stepByStep,
            text: ['Quadball is a fast-paced team sport.', 'With 4 balls and 4 different positions it will never be the same.'],
            interaction: 'next',
        },
    ],
};
