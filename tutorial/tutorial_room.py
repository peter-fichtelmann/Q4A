"""Setup of tutorial rooms, called by the lobby WebSocket in main.py. room_cleanup.py removes them again."""
import logging

from tutorial.scripted_computer_player import ScriptedComputerPlayer
from tutorial.tutorial_director import TutorialDirector

logger = logging.getLogger('quadball.tutorial')


def setup_tutorial_room(room):
    """Mark a freshly created room as a tutorial room with scripted AI and a director."""
    room.is_tutorial = True
    room.computer_player_class = ScriptedComputerPlayer
    room.tutorial_director = TutorialDirector(room)
    # Switching would pull the trainee off the player the scripted scenarios stage.
    # The player_switch_demo scenario turns it on when it is time to teach it.
    room.player_switch_enabled = False
    logger.info("Tutorial room created: %s", room.room_id)
