#!/bin/bash
# Build the synthetic home of this case; see support/home.py.
exec /usr/bin/python3 -I -B "$(dirname "$0")/../support/home.py" "$(basename "$(dirname "$0")")"
