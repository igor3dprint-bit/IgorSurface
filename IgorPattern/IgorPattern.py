"""IgorPattern add-in entry point: straight holes, engraving and relief in patterns over walls and faces."""
from .lib import ui
from .commands.pattern import entry as pattern_cmd

COMMANDS = (pattern_cmd,)

def run(context):
    try:
        for c in COMMANDS:
            c.start()
    except Exception:
        ui.error('IgorPattern não iniciou')

def stop(context):
    try:
        for c in COMMANDS:
            c.stop()
        ui.remove_panels()
    except Exception:
        ui.error('IgorPattern não parou direito')
