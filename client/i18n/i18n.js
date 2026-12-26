// The language of the client, as window.I18N. A classic script that all pages load first,
// followed by one file per language besides English (de.js), so that the classic lobby and room
// scripts and the ES modules of the game and the tutorial can use it.
//
// The English text itself is the key of a translation: I18N.t('Create Room') looks it up in the
// chosen language, and whatever has no translation stays English. Changing an English text
// therefore needs the same change in every language file; tools/check_translations.py finds
// the texts that were forgotten.
//
// Adding a language: write client/i18n/<code>.js like de.js and add its script tag below that
// of de.js in lobby.html, tutorial.html, room.html, game.html and replay.html. The toggles list it by themselves.

(function () {
    const STORAGE_KEY = 'q4a_language';
    const DEFAULT_LANGUAGE = 'en';

    // code -> { label, name, speech, texts }, see register()
    const definitions = {};
    // What the player chose last; stays DEFAULT_LANGUAGE's until then, whatever the browser prefers.
    let wanted = DEFAULT_LANGUAGE;
    try { wanted = localStorage.getItem(STORAGE_KEY) || DEFAULT_LANGUAGE; } catch (e) { /* ignore */ }

    /** Code of the language on screen ('en', 'de', ...). */
    function language() {
        return definitions[wanted] ? wanted : DEFAULT_LANGUAGE;
    }

    /**
     * Add a language.
     * label: short name on the toggle; name: its own name, for the settings menu;
     * speech: language tag for the referee voice; texts: English text -> translation, with
     * the same {placeholders}; lines of a speech bubble are joined by \n.
     */
    function register(code, definition) {
        definitions[code] = definition;
        if (code === wanted) apply(document);
    }

    /** All languages as [{ code, label, name }], English first. */
    function languages() {
        return Object.keys(definitions).map((code) => ({
            code, label: definitions[code].label, name: definitions[code].name,
        }));
    }

    /**
     * `text` (a string, or the lines of a speech bubble as an array) in the language `code`,
     * with {name} replaced by params.name. Other values (null, undefined) come back unchanged.
     */
    function tIn(code, text, params) {
        if (Array.isArray(text)) return tIn(code, text.join('\n'), params).split('\n');
        if (typeof text !== 'string') return text;
        const texts = (definitions[code] || definitions[DEFAULT_LANGUAGE]).texts;
        const translated = Object.prototype.hasOwnProperty.call(texts, text) ? texts[text] : text;
        if (!params) return translated;
        return translated.replace(/\{(\w+)\}/g, (match, key) => (params[key] === undefined ? match : String(params[key])));
    }

    /** `text` in the language on screen, see tIn(). */
    function t(text, params) {
        return tIn(language(), text, params);
    }

    /** A player's name for display: the "player 3" the server hands out is translated, chosen names are not. */
    function playerName(name) {
        const match = /^player (\d+)$/.exec(name || '');
        return match ? t('player {number}', { number: match[1] }) : name;
    }

    // Marked parts of an element: data attribute -> how to read and write that part.
    const MARKS = {
        'data-i18n': {
            read: (el) => el.textContent.trim().replace(/\s+/g, ' '),
            write: (el, text) => { el.textContent = text; },
        },
    };
    for (const attribute of ['title', 'aria-label', 'placeholder']) {
        MARKS[`data-i18n-${attribute}`] = {
            read: (el) => el.getAttribute(attribute) || '',
            write: (el, text) => el.setAttribute(attribute, text),
        };
    }

    /**
     * Translate the marked elements in `root` and `root` itself. The mark holds the English text;
     * an empty one (<h2 data-i18n>Main Lobby</h2>) takes it from the page the first time.
     */
    function apply(root) {
        for (const mark of Object.keys(MARKS)) {
            const elements = [...root.querySelectorAll(`[${mark}]`)];
            if (root.hasAttribute && root.hasAttribute(mark)) elements.push(root);
            for (const el of elements) {
                if (!el.getAttribute(mark)) el.setAttribute(mark, MARKS[mark].read(el));
                MARKS[mark].write(el, t(el.getAttribute(mark)));
            }
        }
        document.documentElement.lang = language();
    }

    /**
     * Mark `el` with English texts and translate it now and at every later change of the language.
     * texts: { text, title, 'aria-label', placeholder }, each optional.
     */
    function mark(el, texts) {
        for (const [part, text] of Object.entries(texts)) {
            el.setAttribute(part === 'text' ? 'data-i18n' : `data-i18n-${part}`, text);
        }
        apply(el);
    }

    /** Switch the page over and remember it. Texts that are not marked are redrawn on 'language-changed'. */
    function setLanguage(code) {
        if (!definitions[code] || code === language()) return;
        wanted = code;
        try { localStorage.setItem(STORAGE_KEY, code); } catch (e) { /* ignore */ }
        apply(document);
        document.dispatchEvent(new CustomEvent('language-changed'));
    }

    /** Fill `container` with one button per language. */
    function mountToggle(container) {
        container.setAttribute('role', 'group');
        mark(container, { 'aria-label': 'Language' });
        const buttons = languages().map(({ code, label, name }) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'language-btn';
            button.textContent = label;
            button.title = name;
            button.lang = code;
            button.addEventListener('click', () => setLanguage(code));
            container.appendChild(button);
            return button;
        });
        const update = () => buttons.forEach((button) => {
            const active = button.lang === language();
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
        document.addEventListener('language-changed', update);
        update();
    }

    register(DEFAULT_LANGUAGE, { label: 'EN', name: 'English', speech: 'en-US', texts: {} });

    // All languages are registered by then.
    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('.language-toggle').forEach(mountToggle);
    });

    window.I18N = {
        register, languages, setLanguage, t, tIn, apply, mark, playerName,
        get language() { return language(); },
        speechTag: (code) => (definitions[code] || definitions[DEFAULT_LANGUAGE]).speech,
    };
})();
