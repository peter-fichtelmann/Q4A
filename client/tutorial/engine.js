// Tutorial step runner: drives sections/steps defined as data, persists
// progress across page navigations, and handles skip/exit on every step.
// The steps are written in English; every text is translated here (or in bubble_engine.js) when it
// is shown, and the bubble on screen is built anew when the language changes.

import { showBubble, showHero, showHighlight, showHighlights, clearAll, isSmallScreen } from './bubble_engine.js';
import { BEGINNER, PARTS } from './parts.js';
import { QUIPS } from './donatella.js';
import { say, sayHint, hush, readingSeconds } from './donatella_voice.js';

const STORAGE_KEY = 'q4a_tutorial';

export const SECTION_LABELS = {
    game_room: 'Game Room',
    controls: 'Controls',
    startup: 'Start of the game',
    rules: 'Rules',
    advanced_rules: 'Advanced rules',
    tactics: 'Tactics',
};

export function loadState() {
    try {
        return JSON.parse(sessionStorage.getItem(STORAGE_KEY)) || null;
    } catch (e) {
        return null;
    }
}

/** Save the progress: { active, section, step, part }. Without `part` the current one goes on. */
export function saveState(state) {
    try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ part: currentPart(), ...state }));
    } catch (e) { /* ignore */ }
}

export function clearState() {
    try {
        sessionStorage.removeItem(STORAGE_KEY);
    } catch (e) { /* ignore */ }
}

/** Id of the part of the tutorial (parts.js) that is being played. */
export function currentPart() {
    const { part } = loadState() || {};
    return Object.prototype.hasOwnProperty.call(PARTS, part) ? part : BEGINNER;
}

/** Go to the game page of a tutorial room for a match without lessons (see steps_game.js). */
export const FREE_PLAY = 'free_play';

/** After the last step of a part: resolves with FREE_PLAY or 'tutorial_room', as the trainee picks. */
export function askWhatNext(partId) {
    return new Promise((resolveChoice) => {
        let card = null;
        function choose(choice) {
            stopLanguageUpdates();
            hush();
            card.close();
            resolveChoice(choice);
        }
        function show() {
            const text = (t) => t(['Finished: {part}.', 'Play freely now, or pick another part?'], { part: t(PARTS[partId].label) });
            card = showHero({
                quip: I18N.t(QUIPS.meow),
                text: text(I18N.t),
                buttons: [
                    { label: '🐾 Free play', onClick: () => choose(FREE_PLAY) },
                    { label: 'Back to the tutorial room', kind: 'secondary', onClick: () => choose('tutorial_room') },
                ],
            });
            say((t) => ({ quip: t(QUIPS.meow), text: text(t) }), { happy: true });
        }
        const stopLanguageUpdates = onDocumentEvent('language-changed', () => { card.close(); show(); });
        show();
    });
}

/** Leave a part for the tutorial room, to pick the next one. */
export function returnToTutorialRoom(partId, finished) {
    clearState();
    window.location.replace(finished ? `/tutorial?finished=${partId}` : '/tutorial');
}

function progressLabel(partId, sectionId, stepIndex, stepCount) {
    const { label, sections } = PARTS[partId];
    if (sections.length === 1) {
        const steps = `${stepIndex + 1}/${stepCount}`;
        return isSmallScreen() ? `🐾 ${steps}` : `🐾 ${I18N.t(label)} · ${I18N.t('Step')} ${steps}`;
    }
    const sectionNumber = sections.indexOf(sectionId) + 1;
    // Compact on phones so the skip links keep their full width in the footer.
    if (isSmallScreen()) {
        return `🐾 ${sectionNumber}/${sections.length} · ${stepIndex + 1}/${stepCount}`;
    }
    return `🐾 ${I18N.t(SECTION_LABELS[sectionId] || sectionId)} ${sectionNumber}/${sections.length} · ${I18N.t('Step')} ${stepIndex + 1}/${stepCount}`;
}

function resolve(value, context) {
    return (typeof value === 'function') ? value(context) : value;
}

/**
 * A text field of a step (string, lines or a function of the context) in the chosen language, or in
 * that of another translation function `t`. Functions that translate themselves use context.t.
 */
function resolveText(value, context, t = I18N.t) {
    return t(resolve(value, { ...context, t }));
}

/** Call `listener` at every `eventName` of the document. Returns a stop function. */
function onDocumentEvent(eventName, listener) {
    document.addEventListener(eventName, listener);
    return () => document.removeEventListener(eventName, listener);
}

/**
 * Keeps a card on screen for at least as long as Donatella needs to read its main text (without quip
 * and hint, and also with the voice off), so that a quick trainee can still read it. What would
 * replace the card waits in line: { run() -> whether a new card is shown, isHint?, onlyNow? }.
 * getText(t): the main text on screen.
 */
function createCardPacer(getText) {
    const waiting = [];
    let shownAt = 0;
    let isRead = false;
    let timer = null;
    let card = 0; // changes with every card, so that a late answer for an old one is ignored

    /** A new card is on screen (or the same one in another language, which is read anew). */
    function start() {
        const mine = ++card;
        shownAt = performance.now();
        isRead = false;
        clearTimeout(timer);
        readingSeconds(getText).catch(() => 0).then((seconds) => {
            if (mine !== card) return;
            timer = setTimeout(() => { isRead = true; runWaiting(); }, shownAt + seconds * 1000 - performance.now());
        });
    }

    function runWaiting() {
        while (isRead && waiting.length) {
            const next = waiting.shift();
            if (next.onlyNow && waiting.some((item) => !item.isHint)) continue; // its moment has passed
            if (next.run()) start();
        }
    }

    return {
        start,
        /** The text changed for another reason: read it anew, unless it had its time already. */
        restart() { if (!isRead) start(); },
        isWaiting: () => waiting.length > 0,
        add(item) { waiting.push(item); runWaiting(); },
        stop() { card += 1; waiting.length = 0; clearTimeout(timer); },
    };
}

/** Show a step's congratulation bubble; `onContinue` runs once its button was pressed. */
function showSuccess(step, context, currentAnchor, onContinue) {
    let bubble = null;
    const text = () => resolveText(step.success.text, context);
    const quip = () => resolveText(step.success.quip, context);
    const spoken = (t) => ({
        quip: resolveText(step.success.quip, context, t),
        text: resolveText(step.success.text, context, t),
    });

    function show() {
        bubble = showBubble({
            text: text(),
            quip: quip(),
            getAnchorRect: currentAnchor ? () => currentAnchor(context) : null,
            getObstacles: context.getObstacles,
            getCriticalRects: context.getCriticalRects,
            isCameraMoving: context.isCameraMoving,
            pinned: step.pinned,
            buttons: [{
                label: 'Continue ›',
                onClick: () => {
                    stopViewUpdates();
                    stopLanguageUpdates();
                    hush();
                    bubble.close();
                    onContinue();
                },
            }],
        });
        say(spoken, { happy: true });
    }
    show();
    // The view was switched or turned: texts may describe the picture, and everything is
    // elsewhere on screen now.
    const stopViewUpdates = onDocumentEvent('view-changed', () => {
        bubble.setText(text(), quip());
        say(spoken, { happy: true, onlyIfNew: true });
        bubble.reposition();
    });
    const stopLanguageUpdates = onDocumentEvent('language-changed', () => { bubble.close(); show(); });
}

/**
 * Run one step. Resolves with
 * 'done' | 'skip-step' | 'skip-section' | 'prev' | 'prev-section' | 'exit',
 * or 'done-silent' when `when` hides the step.
 *
 * A card whose step completes by itself stays until it can have been read (createCardPacer); whatever
 * the trainee clicks happens at once.
 *
 * Step fields:
 *   id, hero?: bool
 *   text: string[] | (ctx) => string[]   (<= 2 short lines; asked again when the view or the language changes)
 *   quip?: string | fn
 *   when?: (ctx) => bool                  (false → step silently skipped)
 *   anchor?: (ctx) => rect|null           (bubble target, also highlighted)
 *   extraHighlight?: (ctx) => rect|rect[]|null
 *   cameraTarget?: (ctx) => {x, y}|null    (what the broadcast camera keeps in the picture beside the trainee; default the volleyball)
 *   scenario?: string                     (sent via ctx.sendScenario on enter)
 *   interaction: 'next' | 'client' | 'server' | 'buttons'
 *   check?: (ctx) => bool                 (client interaction predicate, polled; also ends a 'buttons' step)
 *   cancel?: (ctx) => bool                (client interaction, polled: true skips the step without its success bubble)
 *   allCameras?: bool                     (the camera through the player's eyes is allowed, see context.onStepEnter)
 *   hint?: {afterMs, text: string | fn}
 *   dynamicHint?: (ctx) => string|null    (polled; overrides static hint)
 *   progressUpdates?: {detail: {text?, quip?, hint?, anchor?, onlyNow?}}  (server progress events; quip only with text;
 *     onlyNow: the text describes a moment and is left out if the next one has already come when it is its turn)
 *   pinned?: bool                         (the bubble stays right above the anchor, see showBubble)
 *   success?: {text: string[] | fn, quip?: string | fn}  (congratulation bubble)
 *   buttons?: (ctx, finish) => button[]   (interaction 'buttons'; finish(result))
 *   onEnter?, onSkip?: (ctx) => void
 *   onLeave?: (ctx, result) => void       (step is over, whichever way it ended; after its success bubble)
 */
function runStep(step, context, progress) {
    return new Promise((resolveStep) => {
        if (step.when && !step.when(context)) {
            resolveStep('done-silent');
            return;
        }
        context.outcome = 'default';
        if (context.onStepEnter) context.onStepEnter(step);
        if (step.onEnter) step.onEnter(context);
        if (context.setCameraTarget) context.setCameraTarget(step.cameraTarget ? () => step.cameraTarget(context) : null);
        if (step.scenario && context.sendScenario) context.sendScenario(step.scenario);

        let finished = false;
        let bubble = null;
        let highlight = null;
        let extraHighlight = null;
        let pollTimer = null;
        let hintTimer = null;
        let unsubscribe = null;
        let currentAnchor = step.anchor || null;
        let stopViewUpdates = null;
        let stopLanguageUpdates = null;
        // what the bubble says right now, unresolved: progress events replace it
        let currentText = { text: step.text, quip: step.quip };
        let currentHint = null;
        let shownText = JSON.stringify(resolveText(step.text, context)); // to notice a change

        const pacer = createCardPacer((t) => resolveText(currentText.text, context, t));
        let isMet = false; // the client check or cancel was true once: that counts

        /** For a client check: end the step with `result` once the card was read. */
        function finishWhenRead(result) {
            isMet = true;
            pacer.add({ run() { finish(result); return false; } });
        }

        /** Bring a progress update of the server on screen. Returns whether that is a new card. */
        function showUpdate(update) {
            let isNewCard = false;
            if (update.text && bubble.setText) {
                currentText = { text: update.text, quip: update.quip };
                const text = resolveText(update.text, context);
                isNewCard = JSON.stringify(text) !== shownText;
                shownText = JSON.stringify(text);
                bubble.setText(text, resolveText(update.quip, context));
                sayText(true);
            }
            if (update.hint && bubble.setHint) showHint(update.hint);
            if (update.anchor) {
                // A different element is being pointed at now, so the
                // bubble is allowed to move once and settle again.
                currentAnchor = update.anchor;
                attachAnchor();
                if (bubble.reposition) bubble.reposition();
            }
            return isNewCard;
        }

        /** Put the hint that is due into the bubble; a dynamic one goes first. */
        function updateHint() {
            if (!bubble.setHint) return; // hero cards have no hint
            const hint = (step.dynamicHint ? step.dynamicHint(context) : null) || currentHint;
            bubble.setHint(resolveText(hint, context));
            if (hint) sayHint((t) => resolveText(hint, context, t));
        }

        /** Donatella says what the bubble says; see say() for `onlyIfNew`. */
        function sayText(onlyIfNew = false) {
            say((t) => ({
                quip: resolveText(currentText.quip, context, t),
                text: resolveText(currentText.text, context, t),
            }), { onlyIfNew });
        }

        function showHint(hint) {
            currentHint = hint;
            updateHint();
        }

        function cleanup() {
            finished = true;
            pacer.stop();
            hush();
            if (bubble) bubble.close();
            if (highlight) highlight.close();
            if (extraHighlight) extraHighlight.close();
            if (pollTimer) clearInterval(pollTimer);
            if (hintTimer) clearTimeout(hintTimer);
            if (unsubscribe) unsubscribe();
            if (stopViewUpdates) stopViewUpdates();
            if (stopLanguageUpdates) stopLanguageUpdates();
        }

        function finish(result) {
            if (finished) return;
            cleanup();
            if (result === 'done' && step.success) {
                showSuccess(step, context, currentAnchor, () => resolveStep('done'));
                return;
            }
            resolveStep(result);
        }

        const baseOptions = {
            text: resolveText(step.text, context),
            quip: resolveText(step.quip, context),
            progress: progress(),
            getObstacles: context.getObstacles,
            getCriticalRects: () => {
                const rects = context.getCriticalRects ? context.getCriticalRects() : [];
                // the broadcast view leaves less free pitch: there also keep off the other highlights
                const moving = context.isCameraMoving && context.isCameraMoving();
                const extra = (moving && step.extraHighlight) ? step.extraHighlight(context) : null;
                return extra ? rects.concat(extra) : rects;
            },
            isCameraMoving: context.isCameraMoving,
            pinned: step.pinned,
            showPrevSection: true,
            showPrevStep: true,
            // null when there is nothing earlier on this page → control renders disabled
            onPrevSection: context.hasPrevSection ? () => finish('prev-section') : null,
            onPrevStep: context.hasPrevStep ? () => finish('prev') : null,
            onSkipStep: () => {
                if (step.onSkip) step.onSkip(context);
                finish('skip-step');
            },
            onSkipSection: () => finish('skip-section'),
            onExit: () => finish('exit'),
        };

        function attachAnchor() {
            if (currentAnchor) {
                baseOptions.getAnchorRect = () => currentAnchor(context);
                if (highlight) highlight.close();
                highlight = showHighlight(() => currentAnchor(context));
            } else {
                baseOptions.getAnchorRect = null;
            }
        }
        attachAnchor();
        context.finishPart = () => {
            context.partFinished = true; // for a press while the success bubble is open
            finish('finish-part');
        };
        if (step.extraHighlight) {
            extraHighlight = showHighlights(() => {
                const rects = step.extraHighlight(context);
                if (!rects) return [];
                return Array.isArray(rects) ? rects : [rects];
            });
        }

        const show = step.hero ? showHero : showBubble;

        if (step.interaction === 'next') {
            baseOptions.buttons = [{ label: 'Next ›', onClick: () => finish('done') }];
            bubble = show(baseOptions);
        } else if (step.interaction === 'buttons') {
            baseOptions.buttons = step.buttons(context, finish);
            bubble = show(baseOptions);
            if (step.check) {
                // the same thing can also be done without the bubble's button
                pollTimer = setInterval(() => { if (!finished && !isMet && step.check(context)) finishWhenRead('done'); }, 150);
            }
        } else if (step.interaction === 'client') {
            bubble = show(baseOptions);
            pollTimer = setInterval(() => {
                if (finished) return;
                if (step.dynamicHint) updateHint();
                if (isMet) return;
                if (step.cancel && step.cancel(context)) finishWhenRead('skip-step');
                else if (step.check && step.check(context)) finishWhenRead('done');
            }, 150);
            if (step.hint && bubble.setHint) {
                hintTimer = setTimeout(() => {
                    if (!finished) showHint(step.hint.text);
                }, step.hint.afterMs || 12000);
            }
        } else if (step.interaction === 'server') {
            bubble = show(baseOptions);
            unsubscribe = context.onTutorialEvent((event) => {
                if (finished) return;
                if (event.step !== step.scenario) return;
                if (event.event === 'success') {
                    pacer.add({
                        run() {
                            // Lets a step's success message vary by how it was completed.
                            context.outcome = event.outcome || 'default';
                            finish('done');
                            return false;
                        },
                    });
                } else if (event.event === 'progress' && step.progressUpdates) {
                    const update = step.progressUpdates[event.detail];
                    if (!update) return;
                    // a hint alone leaves the card as it is, but must not overtake a text
                    if (!update.text && !pacer.isWaiting()) showUpdate(update);
                    else pacer.add({ isHint: !update.text, onlyNow: update.onlyNow, run: () => showUpdate(update) });
                }
            });
        } else {
            bubble = show(baseOptions);
        }
        sayText();
        pacer.start();

        if (step.hint && step.interaction !== 'client' && bubble && bubble.setHint) {
            hintTimer = setTimeout(() => {
                if (!finished) showHint(step.hint.text);
            }, step.hint.afterMs || 12000);
        }

        // See showSuccess; hero cards stand in the middle and never describe the picture.
        stopViewUpdates = onDocumentEvent('view-changed', () => {
            if (!bubble.setText) return;
            const text = resolveText(currentText.text, context);
            if (JSON.stringify(text) !== shownText) pacer.restart();
            shownText = JSON.stringify(text);
            bubble.setText(text, resolveText(currentText.quip, context));
            sayText(true);
            updateHint();
            bubble.reposition();
        });
        stopLanguageUpdates = onDocumentEvent('language-changed', () => {
            baseOptions.text = resolveText(currentText.text, context);
            shownText = JSON.stringify(baseOptions.text);
            baseOptions.quip = resolveText(currentText.quip, context);
            baseOptions.progress = progress();
            bubble.close();
            bubble = show(baseOptions);
            sayText();
            pacer.restart();
            updateHint();
        });
    });
}

/**
 * Run the sections of the current page that belong to the part being played.
 * pageSections: [{id, steps, onSkip?}]
 * context.crossPageBack?: (sectionId, position) => void  — navigate to a section
 *   hosted on another page (position: 0 for its first step, 'last' for its last).
 * context.finishPart() (set by the running step) ends the part early, as finished.
 * Returns 'finished' | 'exit' | 'navigating'.
 */
export async function runSections(pageSections, context) {
    const saved = loadState() || {};
    const partId = currentPart();
    const sectionOrder = PARTS[partId].sections;
    const sections = pageSections.filter((section) => sectionOrder.includes(section.id));
    if (!sections.length) return 'exit'; // the part is played on another page
    // Where this page's sections sit in the order of the whole part, so we know
    // whether an earlier section lives on a *different* page.
    const firstGlobalIndex = sectionOrder.indexOf(sections[0].id);
    const canCrossBack = firstGlobalIndex > 0 && typeof context.crossPageBack === 'function';

    let sectionIndex = 0;
    let startStep = 0;
    if (saved.section) {
        const found = sections.findIndex((section) => section.id === saved.section);
        if (found >= 0) {
            sectionIndex = found;
            // 'last' resumes at the final step of that section (used when a ‹ from
            // the next page walks back into this section's end).
            startStep = (saved.step === 'last')
                ? Math.max(0, sections[found].steps.length - 1)
                : (saved.step || 0);
        } else if (sectionOrder.indexOf(saved.section) > sectionOrder.indexOf(sections[sections.length - 1].id)) {
            return 'finished'; // saved progress is beyond this page's sections
        }
    }

    // Jump to the previous section, crossing to the previous page when this is
    // the first section on the current page. Returns true if navigation started.
    function goToPreviousSection(atLastStep) {
        if (sectionIndex > 0) return false; // handled in-page by the caller
        if (!canCrossBack) return false;
        context.crossPageBack(sectionOrder[firstGlobalIndex - 1], atLastStep ? 'last' : 0);
        return true;
    }

    let stepIndex = startStep;
    // Steps hidden by `when` resolve instantly; keep travelling the way the user
    // was going so 'previous' cannot bounce straight forward off a hidden step.
    let direction = 1;

    while (sectionIndex < sections.length) {
        const section = sections[sectionIndex];

        if (stepIndex >= section.steps.length) {
            sectionIndex += 1;
            stepIndex = 0;
            direction = 1;
            continue;
        }
        if (stepIndex < 0) {
            // Walk back into the previous section on this page, or off the page.
            if (sectionIndex === 0) {
                if (goToPreviousSection(true)) return 'navigating';
                stepIndex = 0;
                direction = 1;
                continue;
            }
            sectionIndex -= 1;
            stepIndex = sections[sectionIndex].steps.length - 1;
            continue;
        }

        // ‹ is available unless we are at the very first step of the whole
        // part; ‹‹ unless we are already in its first section. Both may
        // cross to an earlier page when this page hosts a later section.
        context.hasPrevStep = !(sectionIndex === 0 && stepIndex === 0) || canCrossBack;
        context.hasPrevSection = sectionIndex > 0 || canCrossBack;

        const step = section.steps[stepIndex];
        saveState({ active: true, section: section.id, step: stepIndex });
        const progress = () => progressLabel(partId, section.id, stepIndex, section.steps.length);
        const result = await runStep(step, context, progress);
        if (step.onLeave && result !== 'done-silent') step.onLeave(context, result);

        if (context.partFinished) return 'finished';
        if (result === 'exit') {
            clearState();
            clearAll();
            return 'exit';
        }
        if (result === 'prev') {
            if (sectionIndex === 0 && stepIndex === 0) {
                if (goToPreviousSection(true)) return 'navigating';
            } else {
                direction = -1;
                stepIndex -= 1;
            }
            continue;
        }
        if (result === 'prev-section') {
            if (sectionIndex === 0) {
                if (goToPreviousSection(false)) return 'navigating';
            } else {
                sectionIndex -= 1;
                stepIndex = 0;
                direction = 1;
            }
            continue;
        }
        if (result === 'done-silent') {
            stepIndex += direction;   // hidden step: keep going the same way
            continue;
        }
        direction = 1;
        if (result === 'skip-section') {
            if (section.onSkip) section.onSkip(context);
            sectionIndex += 1;
            stepIndex = 0;
            continue;
        }
        stepIndex += 1;   // 'done' and 'skip-step'
    }
    return 'finished';
}
