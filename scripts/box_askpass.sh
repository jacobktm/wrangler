#!/bin/sh
# The one place the hub's one-time box password reaches ssh.
#
# ssh runs this when hub/boxes.py sets SSH_ASKPASS to it and SSH_ASKPASS_REQUIRE=force: the hub has no terminal to
# answer a password prompt on, and the alternative ways to hand ssh a password are worse - a command-line argument
# sits in the box's process list for the whole session, and a file holding it outlives the session.  This script
# prints what its own environment was given, which exists only for the one process ssh starts for the one session
# that installs the hub's key.
#
# Keep this script free of logging and free of the password itself.  Anything it prints goes to ssh, and hub/boxes.py
# redacts the password from everything it keeps, but the cheap way to leak a secret is to "just record" it.
printf '%s\n' "${GUI_TESTING_BOX_PASSWORD:-}"
