// The client's colours in one place, as window.CLIENT_COLORS. A classic script that the
// room and game pages load first; read by room_client.js and js_game-client/palette.js.
// Team a is team 0, team b is team 1.
(function () {
    const CLIENT_COLORS = {
        teams: {
            a: '#c878ff',
            b: '#ff9632'
        },
        roles: {
            keeper: '#7cfc00',
            chaser: '#ffffff',
            beater: '#000000',
            seeker: '#ffff00'
        },
        balls: {
            volleyball: '#e6e6e6',
            dodgeball: '#ff0064'
        },
        flagRunner: '#ffff00',
        selectedPlayer: '#ffff00',
        immunityShield: '#808080',
        claimLine: '#ff0000',
        // starting positions before the game
        positionAllowed: '#00e676',
        positionForbidden: '#ff1744'
    };

    window.CLIENT_COLORS = CLIENT_COLORS;
})();
