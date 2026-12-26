// The name and look a player used last, kept in this browser and taken along to the next room.
// Classic script of the lobby and room pages, as window.PlayerProfile.

(function () {
    const STORAGE_KEY = 'q4a_profile';
    const DEFAULT_NAME = /^player \d+$/; // handed out by the server, not chosen

    function load() {
        try { return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}; } catch (e) { return {}; }
    }

    /** Remember the player as the server has them: { name, appearance }. */
    function remember({ name, appearance }) {
        const profile = { ...load(), appearance: appearance || null };
        if (name && !DEFAULT_NAME.test(name)) profile.name = name;
        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(profile)); } catch (e) { /* ignore */ }
    }

    /** The fields for the server's create_room and join_room messages. */
    function identity() {
        const { name, appearance } = load();
        return { name: name || null, appearance: appearance || null };
    }

    window.PlayerProfile = { remember, identity };
})();
