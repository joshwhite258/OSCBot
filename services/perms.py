# Permissions
# Josh White
# Last Edited: 12/27/2026
# Purpose: Decides who counts as an admin, so every command checks it the same way.

import os

ADMINS_ROLE_ID = int(os.getenv("ADMINS_ROLE_ID", "0") or 0)


# Function: is_admin
# Purpose: The purpose of this function is to check if a user is an admin.
# Inputs: user
# Outputs: True or False
def is_admin(user) -> bool:
    perms = getattr(user, "guild_permissions", None)
    return bool((perms and perms.administrator) or any(r.id == ADMINS_ROLE_ID for r in getattr(user, "roles", [])))
