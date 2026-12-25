// Tutorial loader (classic script, included on lobby/tutorial/room/game pages).
// No-op on the room and game pages unless the tutorial is active; the lobby gets its entry
// button and the tutorial room its parts to pick from.
(function () {
    function tutorialState() {
        try {
            return JSON.parse(sessionStorage.getItem('q4a_tutorial'));
        } catch (e) {
            return null;
        }
    }

    function injectCss() {
        if (document.querySelector('link[href="/client/tutorial/tutorial.css"]')) return;
        var link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = '/client/tutorial/tutorial.css';
        document.head.appendChild(link);
    }

    var path = window.location.pathname;
    var params = new URLSearchParams(window.location.search);
    var state = tutorialState();
    var active = (state && state.active) || params.get('tutorial') === '1';

    function start() {
        var tutorialRoom = path === '/tutorial';
        if (tutorialRoom || path === '/' || path === '/index.html') {
            // No part of the tutorial goes on here after loading the page (the tutorial room
            // saves fresh state once a part starts), so state here is left over from a tutorial
            // abandoned without Exit and would take over the next normal room.
            try {
                sessionStorage.removeItem('q4a_tutorial');
            } catch (e) { /* ignore */ }
            injectCss();
            import(tutorialRoom ? '/client/tutorial/tutorial_room.js' : '/client/tutorial/lobby_tutorial.js');
        } else if (path.indexOf('/room') === 0 && active) {
            injectCss();
            import('/client/tutorial/steps_room.js');
        } else if (path.indexOf('/game') === 0 && active) {
            injectCss();
            import('/client/tutorial/steps_game.js');
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
})();
