"""QuickControl agent profile: rapid input plus Observe, Act, SurveyMenus and OpenBrowser."""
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

from windows_mcp.__main__ import main

if __name__ == '__main__':
    main()
