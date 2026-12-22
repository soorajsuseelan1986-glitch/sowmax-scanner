#!/bin/sh
# Starts the home order agent: sends Alice Blue orders from this computer's static IP.
# Needs SITE_URL and AGENT_TOKEN in .env (see README, "Trading with Alice Blue").
cd "$(dirname "$0")"
exec .venv/bin/python home_agent.py
