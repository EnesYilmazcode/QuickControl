"""QuickControl agent profile: reads the screen and acts only through Background (its own drawn cursor)."""
from runtime_profile import install
from rapid_input import install as install_input
from sequence_tool import install as install_sequence
from uia_context import install as install_context
from agent_tools import install as install_agent
from glide import install as install_glide
from qc_background import install as install_background

install()
install_context()
install_input()
install_glide()
install_sequence()
install_agent()
install_background()

# Only the background tool may act on the screen. Tools that move his real mouse,
# type with his keyboard or take focus are never registered, for Claude or Codex.
REAL_INPUT = {'Click', 'Type', 'Scroll', 'Move', 'Drag', 'Shortcut', 'Act', 'Sequence',
              'FillForm', 'MultiSelect', 'MultiEdit', 'OpenBrowser', 'LoginSaved', 'App', 'SurveyMenus'}


def _only_background():
    from windows_mcp import tools

    class Gate:
        def __init__(self, mcp):
            self._mcp = mcp

        def __getattr__(self, name):
            return getattr(self._mcp, name)

        def tool(self, *args, **kwargs):
            if kwargs.get('name') in REAL_INPUT:
                return lambda fn: fn
            return self._mcp.tool(*args, **kwargs)

    original = tools.register_all

    def register_all(mcp, **kwargs):
        return original(Gate(mcp), **kwargs)
    tools.register_all = register_all


_only_background()

from windows_mcp.__main__ import main

if __name__ == '__main__':
    main()
