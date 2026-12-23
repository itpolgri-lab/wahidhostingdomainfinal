"""Keep the standard-library tkinter modules available in this frozen app.

The build Python has Tcl scripts installed, but PyInstaller's TclTkInfo probe
fails in this environment and its pre-find hook then removes tkinter from the
module search path. Tcl/Tk runtime files are bundled explicitly in the spec.
"""


def pre_find_module_path(hook_api):
    # Leave the normal Python search paths intact so tkinter can be collected.
    return None
