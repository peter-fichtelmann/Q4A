// The secret that proves to the server which player this browser is. The player ids in the page
// addresses are known to the whole room, so they are not enough; the token is never put into an
// address, which people share. Classic script of all pages that open a room, as window.PlayerToken.

(function () {
    const STORAGE_KEY = 'q4a_player_tokens';
    const MAX_TOKENS = 20; // the last ones, older rooms are gone
    // For browsers that do not store anything: lasts as long as the page.
    let unsaved = [];

    /** [[player id, token], ...], the newest last. */
    function load() {
        try {
            const tokens = JSON.parse(localStorage.getItem(STORAGE_KEY));
            return Array.isArray(tokens) ? tokens : unsaved;
        } catch (e) { return unsaved; }
    }

    /** Keep the token of a room_created or join_successful message. */
    function remember(playerId, token) {
        unsaved = [...load().filter(([id]) => id !== playerId), [playerId, token]].slice(-MAX_TOKENS);
        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(unsaved)); } catch (e) { /* ignore */ }
    }

    /** The token of a player, or null if this browser is not that player. */
    function get(playerId) {
        const entry = load().find(([id]) => id === playerId);
        return entry ? entry[1] : null;
    }

    window.PlayerToken = { remember, get };
})();
