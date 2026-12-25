// Main lobby: renders the tutorial button above Create/Join Room. It opens the tutorial room,
// where the trainee picks a part (tutorial_room.js).

function renderButton() {
    const actions = document.querySelector('.actions');
    if (!actions || document.querySelector('.tutorial-entry')) return;

    const wrapper = document.createElement('div');
    wrapper.className = 'tutorial-entry';

    const button = document.createElement('button');
    button.className = 'tut-lobby-btn';
    I18N.mark(button, { text: '🐾 Play the Tutorial' });
    button.addEventListener('click', () => { window.location.href = '/tutorial'; });

    const hint = document.createElement('div');
    hint.className = 'tut-lobby-hint';
    I18N.mark(hint, { text: 'New to Q4A? Mascot Donatella will show you the ropes.' });

    wrapper.appendChild(button);
    wrapper.appendChild(hint);
    actions.parentNode.insertBefore(wrapper, actions);
}

renderButton();
