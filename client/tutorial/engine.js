// Tutorial step runner: drives sections/steps defined as data, persists
// progress across page navigations, and handles skip/exit on every step.
// The steps are written in English; every text is translated here (or in bubble_engine.js) when it
// is shown, and the bubble on screen is built anew when the language changes.

import { showBubble, showHero, showHighlight, showHighlights, clearAll, isSmallScreen } from './bubble_engine.js';

const STORAGE_KEY = 'q4a_tutorial';

// Global section order across both pages (for the progress indicator).
export const SECTION_ORDER = ['introduction', 'game_room', 'controls', 'rules'];
export const SECTION_LABELS = {
    introduction: 'Introduction',
    game_room: 'Game Room',
    controls: 'Controls',
    rules: 'Rules',
};

export function loadState() {
    try {
        return JSON.parse(sessionStorage.getItem(STORAGE_KEY)) || null;
    } catch (e) {
        return null;
    }
}

export function saveState(state) {
    try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (e) { /* ignore */ }
}

export function clearState() {
    try {
        sessionStorage.removeItem(STORAGE_KEY);
    } catch (e) { /* ignore */ }
}

function progressLabel(sectionId, stepIndex, stepCount) {
    const sectionNumber = SECTION_ORDER.indexOf(sectionId) + 1;
    // Compact on phones so the skip links keep their full width in the footer.
    if (isSmallScreen()) {
        return `🐾 ${sectionNumber}/${SECTION_ORDER.length} · ${stepIndex + 1}/${stepCount}`;
    }
    return `🐾 ${I18N.t(SECTION_LABELS[sectionId] || sectionId)} ${sectionNumber}/${SECTION_ORDER.length} · ${I18N.t('Step')} ${stepIndex + 1}/${stepCount}`;
}

function resolve(value, context) {
    return (typeof value === 'function') ? value(context) : value;
}

/** A text field of a step (string, lines or a function of the context) in the chosen language. */
function resolveText(value, context) {
    return I18N.t(resolve(value, context));
}

/** Call `listener` at every `eventName` of the document. Returns a stop function. */
function onDocumentEvent(eventName, listener) {
    document.addEventListener(eventName, listener);
    return () => document.removeEventListener(eventName, listener);
}

/** Show a step's congratulation bubble; `onContinue` runs once its button was pressed. */
function showSuccess(step, context, currentAnchor, onContinue) {
    let bubble = null;
    const text = () => resolveText(step.success.text, context);
    const quip = () => resolveText(step.success.quip, context);

    function show() {
        bubble = showBubble({
            text: text(),
            quip: quip(),
            getAnchorRect: currentAnchor ? () => currentAnchor(context) : null,
            getObstacles: context.getObstacles,
            getCriticalRects: context.getCriticalRects,
            isCameraMoving: context.isCameraMoving,
            buttons: [{
                label: 'Continue ›',
                onClick: () => {
                    stopViewUpdates();
                    stopLanguageUpdates();
                    bubble.close();
                    onContinue();
                },
            }],
        });
    }
    show();
    // The view was switched or turned: texts may describe the picture, and everything is
    // elsewhere on screen now.
    const stopViewUpdates = onDocumentEvent('view-changed', () => {
        bubble.setText(text(), quip());
        bubble.reposition();
    });
    const stopLanguageUpdates = onDocumentEvent('language-changed', () => { bubble.close(); show(); });
}

/**
 * Run one step. Resolves with
 * 'done' | 'skip-step' | 'skip-section' | 'prev' | 'prev-section' | 'exit',
 * or 'done-silent' when `when` hides the step.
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
 *   progressUpdates?: {detail: {text?, quip?, hint?, anchor?}}  (server progress events; quip only with text)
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

        /** Put the hint that is due into the bubble; a dynamic one goes first. */
        function updateHint() {
            if (!bubble.setHint) return; // hero cards have no hint
            const dynamicHint = step.dynamicHint ? step.dynamicHint(context) : null;
            bubble.setHint(resolveText(dynamicHint || currentHint, context));
        }

        function showHint(hint) {
            currentHint = hint;
            updateHint();
        }

        function cleanup() {
            finished = true;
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
                pollTimer = setInterval(() => { if (!finished && step.check(context)) finish('done'); }, 150);
            }
        } else if (step.interaction === 'client') {
            bubble = show(baseOptions);
            pollTimer = setInterval(() => {
                if (finished) return;
                if (step.cancel && step.cancel(context)) { finish('skip-step'); return; }
                if (step.dynamicHint) updateHint();
                if (step.check && step.check(context)) finish('done');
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
                    // Lets a step's success message vary by how it was completed.
                    context.outcome = event.outcome || 'default';
                    finish('done');
                } else if (event.event === 'progress' && step.progressUpdates) {
                    const update = step.progressUpdates[event.detail];
                    if (update) {
                        if (update.text && bubble.setText) {
                            currentText = { text: update.text, quip: update.quip };
                            bubble.setText(resolveText(update.text, context), resolveText(update.quip, context));
                        }
                        if (update.hint && bubble.setHint) {
                            showHint(update.hint);
                        }
                        if (update.anchor) {
                            // A different element is being pointed at now, so the
                            // bubble is allowed to move once and settle again.
                            currentAnchor = update.anchor;
                            attachAnchor();
                            if (bubble.reposition) bubble.reposition();
                        }
                    }
                }
            });
        } else {
            bubble = show(baseOptions);
        }

        if (step.hint && step.interaction !== 'client' && bubble && bubble.setHint) {
            hintTimer = setTimeout(() => {
                if (!finished) showHint(step.hint.text);
            }, step.hint.afterMs || 12000);
        }

        // See showSuccess; hero cards stand in the middle and never describe the picture.
        stopViewUpdates = onDocumentEvent('view-changed', () => {
            if (!bubble.setText) return;
            bubble.setText(resolveText(currentText.text, context), resolveText(currentText.quip, context));
            updateHint();
            bubble.reposition();
        });
        stopLanguageUpdates = onDocumentEvent('language-changed', () => {
            baseOptions.text = resolveText(currentText.text, context);
            baseOptions.quip = resolveText(currentText.quip, context);
            baseOptions.progress = progress();
            bubble.close();
            bubble = show(baseOptions);
            updateHint();
        });
    });
}

/**
 * Run a list of sections on the current page.
 * sections: [{id, steps, onSkip?}]
 * context.crossPageBack?: (sectionId, position) => void  — navigate to a section
 *   hosted on another page (position: 0 for its first step, 'last' for its last).
 * Returns 'finished' | 'exit' | 'navigating'.
 */
export async function runSections(sections, context) {
    const saved = loadState() || {};
    // Where this page's sections sit in the whole-tutorial order, so we know
    // whether an earlier section lives on a *different* page.
    const firstGlobalIndex = SECTION_ORDER.indexOf(sections[0].id);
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
        } else if (SECTION_ORDER.indexOf(saved.section) > SECTION_ORDER.indexOf(sections[sections.length - 1].id)) {
            return 'finished'; // saved progress is beyond this page's sections
        }
    }

    // Jump to the previous section, crossing to the previous page when this is
    // the first section on the current page. Returns true if navigation started.
    function goToPreviousSection(atLastStep) {
        if (sectionIndex > 0) return false; // handled in-page by the caller
        if (!canCrossBack) return false;
        context.crossPageBack(SECTION_ORDER[firstGlobalIndex - 1], atLastStep ? 'last' : 0);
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
        // tutorial; ‹‹ unless we are already in its first section. Both may
        // cross to an earlier page when this page hosts a later section.
        context.hasPrevStep = !(sectionIndex === 0 && stepIndex === 0) || canCrossBack;
        context.hasPrevSection = sectionIndex > 0 || canCrossBack;

        const step = section.steps[stepIndex];
        saveState({ active: true, section: section.id, step: stepIndex });
        const progress = () => progressLabel(section.id, stepIndex, section.steps.length);
        const result = await runStep(step, context, progress);
        if (step.onLeave && result !== 'done-silent') step.onLeave(context, result);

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
