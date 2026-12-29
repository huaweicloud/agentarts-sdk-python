"""Remote script template subpackage.

Top-level command modules correspond to standalone SkillManager remote actions.
Install-specific commands and reusable fragments are grouped under install/.
Each command module provides a template body; common.exec_command centrally
renders parameters, composes the sh launcher, dispatches execution, and parses
results. check_env is the only pure-sh template special case, declared
explicitly with template_kind="sh".
"""
